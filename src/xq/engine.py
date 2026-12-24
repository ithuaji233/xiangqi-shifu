"""M5 引擎层：UciSession（子进程读写/自愈）、MainEngine（多线程主分析）、能力探测。

实测（Pikafish 2026-09-06，见 HANDOFF.md 实测坑表）：
- 非法 FEN 输出 `info string CRITICAL ERROR ...` 后进程退出 → 必须前置 7 项校验 + 进程自愈；
- `go depth`/`go nodes` + Threads=1 在**冷 TT**下完全确定（同局面 3 次 bestmove/score/pv/nodes 一致）；
  热 TT 会改变固定深度结果（同一进程连跑 depth 12：冷 c3c4 cp27 → 热 h2e2 cp25），故探针每步清 TT；
- 本版本不输出 `currmove` 行（go depth 12 / go infinite 4.3s 均无）→ 能力探测如实标不支持；
- `eval` / `d` 用 `isready` 作同步屏障（顺序执行保证屏障前输出已刷新）。
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import Config, get_config
from .core.board import Position, opposite
from .core.rules import validate_position
from .probe.parsers import (
    collect_search,
    parse_bestmove,
    parse_d,
    parse_eval,
    parse_info,
)

CREATE_NO_WINDOW = 0x08000000
EXPECTED_OPTIONS = (
    "Debug Log File", "NumaPolicy", "Threads", "Hash", "Clear Hash", "Ponder",
    "MultiPV", "Move Overhead", "nodestime", "UCI_ShowWDL", "EvalFile",
)
REQUIRED_OPTIONS = ("Threads", "Hash", "MultiPV", "UCI_ShowWDL", "EvalFile", "nodestime")
# 红先一步杀（车九进一 a8a0）：`go mate 3 movetime 1500` 实测返回 score mate 1
MATE_FEN = "4k4/R4R3/9/9/9/9/9/9/9/3K5 w - - 0 1"
# 黑方被将军（红车 e1 将 e9），`eval` 实测只输出 `Final evaluation: none (in check)`
IN_CHECK_FEN = "4k4/9/9/9/9/9/9/9/4R4/3K5 b - - 0 1"
# 黑方只剩 1 个合法着法 a8e8（车挡 e 线）
FORCED_FEN = "4k4/r6N1/9/9/9/9/9/3R5/4R4/4K4 b - - 0 1"


class EngineError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class UciSession:
    """一个 UCI 引擎子进程：读线程 + 队列（EOF 用 None 哨兵标记）。"""

    def __init__(self, exe: str | Path, cwd: str | Path | None = None):
        self.exe = str(exe)
        self.cwd = str(cwd or Path(exe).parent)
        self.proc: subprocess.Popen[str] | None = None
        self.q: queue.Queue[str | None] = queue.Queue()
        self.raw: list[str] = []
        self._eof = False
        self._start()

    def _start(self) -> None:
        flags = CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            [self.exe],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=self.cwd,
            creationflags=flags,
        )
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self) -> None:
        proc = self.proc
        if proc is None or proc.stdout is None:
            self.q.put(None)
            return
        try:
            for line in proc.stdout:
                self.q.put(line.rstrip("\r\n"))
        except (OSError, ValueError):
            pass
        finally:
            self.q.put(None)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def exit_code(self) -> int | None:
        return None if self.proc is None else self.proc.poll()

    def send(self, cmd: str) -> None:
        proc = self.proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            raise EngineError("E303", f"引擎进程不可用（exit={self.exit_code}）")
        try:
            proc.stdin.write(cmd + "\n")
            proc.stdin.flush()
        except OSError as exc:
            raise EngineError("E303", f"引擎写入失败: {exc}") from exc
        self.raw.append(">> " + cmd)

    def wait(self, prefix: str, timeout: float = 15.0) -> list[str]:
        """读行直到某行以 prefix 开头；超时返回已读行（调用方检查末行）；进程退出追加 EXITED 标记。"""
        if self._eof:
            return [f"<<PROCESS EXITED code={self.exit_code}>>"]
        lines: list[str] = []
        deadline = time.monotonic() + timeout
        while True:
            remain = deadline - time.monotonic()
            if remain <= 0:
                return lines
            try:
                line = self.q.get(timeout=min(0.05, remain))
            except queue.Empty:
                continue
            if line is None:
                self._eof = True
                lines.append(f"<<PROCESS EXITED code={self.exit_code}>>")
                return lines
            lines.append(line)
            self.raw.append("<< " + line)
            if line.startswith(prefix):
                return lines

    def drain(self, sec: float = 0.3) -> list[str]:
        lines: list[str] = []
        deadline = time.monotonic() + sec
        while not self._eof:
            remain = deadline - time.monotonic()
            if remain <= 0:
                break
            try:
                line = self.q.get(timeout=min(0.03, remain))
            except queue.Empty:
                continue
            if line is None:
                self._eof = True
                break
            lines.append(line)
            self.raw.append("<< " + line)
        return lines

    def stop(self) -> None:
        if self.alive():
            try:
                self.send("stop")
            except EngineError:
                pass

    def close(self) -> None:
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.write("quit\n")
                    proc.stdin.flush()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass
        for stream in (proc.stdin, proc.stdout):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass
        self.proc = None


def uci_handshake(
    session: UciSession,
    nnue: Path,
    *,
    threads: int = 1,
    hash_mb: int = 256,
    multipv: int = 1,
    show_wdl: bool = True,
    nodestime: int | None = None,
    eval_file: str | None = None,
) -> dict[str, Any]:
    """标准握手：uci → setoption(EvalFile/Threads/Hash/MultiPV/WDL/nodestime) → isready。"""
    session.send("uci")
    lines = session.wait("uciok", 15)
    if not lines or not lines[-1].startswith("uciok"):
        raise EngineError("E301", "引擎握手超时（uci → uciok）")
    id_name = next((l[len("id name "):].strip() for l in lines if l.startswith("id name ")), "unknown")
    options = [
        l[len("option name "):].split(" type ")[0].strip()
        for l in lines
        if l.startswith("option name ")
    ]
    cmds = [
        f"setoption name EvalFile value {eval_file or nnue}",
        f"setoption name Threads value {threads}",
        f"setoption name Hash value {hash_mb}",
        f"setoption name MultiPV value {multipv}",
    ]
    if show_wdl:
        cmds.append("setoption name UCI_ShowWDL value true")
    if nodestime is not None:
        cmds.append(f"setoption name nodestime value {nodestime}")
    for c in cmds:
        session.send(c)
    session.send("isready")
    rl = session.wait("readyok", 15)
    if not rl or not rl[-1].startswith("readyok"):
        raise EngineError("E301", "引擎握手超时（isready → readyok）")
    return {"id_name": id_name, "options": options}


def _sync_cmd(session: UciSession, commands: list[str], timeout: float = 10.0) -> list[str]:
    """同步命令（eval / d）：追加 isready 作屏障，返回屏障前的输出行。"""
    for c in commands:
        session.send(c)
    session.send("isready")
    lines = session.wait("readyok", timeout)
    return [l for l in lines if not l.startswith("readyok")]


@dataclass
class AnalysisResult:
    fen: str
    side: str
    bestmove: str | None
    ponder: str | None
    lines: list[dict[str, Any]] = field(default_factory=list)
    trajectory: list[dict[str, Any]] = field(default_factory=list)
    searchmoves: list[str] | None = None
    raw_lines: list[str] = field(default_factory=list)
    elapsed_ms: int = 0
    aborted: bool = False
    commands: list[str] = field(default_factory=list)


class MainEngine:
    """主分析会话（默认多线程 + movetime + MultiPV=3）；探针可另建 threads=1 实例或用 ProbeSession。"""

    def __init__(
        self,
        cfg: Config | None = None,
        *,
        exe: str | Path | None = None,
        nnue: str | Path | None = None,
        threads: int | None = None,
        hash_mb: int | None = None,
        multipv: int | None = None,
        show_wdl: bool = True,
        nodestime: int | None = None,
    ):
        cfg = cfg or get_config()
        exe_rel = exe if exe is not None else cfg.get("engine.path", "bin/pikafish.exe")
        nnue_rel = nnue if nnue is not None else cfg.get("engine.eval_file", "bin/pikafish.nnue")
        self.exe = Path(exe_rel) if Path(exe_rel).is_absolute() else cfg.resolve(exe_rel)
        self.nnue = Path(nnue_rel) if Path(nnue_rel).is_absolute() else cfg.resolve(nnue_rel)
        self.threads = int(threads if threads is not None else cfg.get("engine.threads", 4))
        self.hash_mb = int(hash_mb if hash_mb is not None else cfg.get("engine.hash_mb", 512))
        self.multipv = int(multipv if multipv is not None else cfg.get("engine.multipv", 3))
        self.movetime_ms = int(cfg.get("engine.movetime_ms", 5000))
        self.show_wdl = show_wdl
        self.nodestime = nodestime
        self.session: UciSession | None = None
        self.engine_id = "unknown"
        self.options: list[str] = []
        self.dead = False
        self.restarts = 0
        self._current_multipv = self.multipv
        self._stop_event = threading.Event()

    # ---------- 生命周期 ----------
    def start(self) -> None:
        if not self.exe.exists():
            raise EngineError("E301", f"未找到引擎可执行文件：{self.exe}")
        if not self.nnue.exists():
            raise EngineError("E301", f"未找到 NNUE 权重：{self.nnue}")
        self.session = UciSession(self.exe)
        try:
            info = uci_handshake(
                self.session, self.nnue, threads=self.threads, hash_mb=self.hash_mb,
                multipv=self.multipv, show_wdl=self.show_wdl, nodestime=self.nodestime,
            )
        except EngineError:
            self._close_session()
            raise
        self.engine_id = info["id_name"]
        self.options = info["options"]
        self._current_multipv = self.multipv
        self.dead = False

    def _close_session(self) -> None:
        if self.session is not None:
            try:
                self.session.close()
            except Exception:
                pass
            self.session = None

    def _restart(self) -> None:
        """重建进程并重放选项；连续 2 次失败 → E303。"""
        self._close_session()
        last: EngineError | None = None
        for _ in range(2):
            try:
                self.start()
                self.restarts += 1
                return
            except EngineError as exc:
                last = exc
                self._close_session()
        raise EngineError("E303", f"引擎连续 2 次重启失败：{last.message if last else ''}")

    def close(self) -> None:
        self._close_session()

    # ---------- 执行 ----------
    def _check_health(self, lines: list[str]) -> list[str]:
        critical = any("CRITICAL ERROR" in l for l in lines)
        exited = any(l.startswith("<<PROCESS EXITED") for l in lines)
        if critical or exited:
            self.dead = True
            reason = next((l for l in lines if "CRITICAL ERROR" in l), "引擎进程意外退出")
            self._restart()  # 失败会抛 E303
            raise EngineError("E302", f"引擎拒绝局面/异常（已重启）：{reason[:160]}")
        return lines

    def _run(self, commands: list[str], until: str, timeout: float) -> list[str]:
        if self.session is None or self.dead:
            self._restart()
        assert self.session is not None
        try:
            for c in commands:
                self.session.send(c)
        except EngineError:
            self._restart()
            assert self.session is not None
            for c in commands:
                self.session.send(c)
        assert self.session is not None
        lines = self.session.wait(until, timeout)
        return self._check_health(lines)

    def probe_cmd(self, commands: list[str], timeout: float = 10.0) -> list[str]:
        """eval / d 等同步命令：追加 isready 屏障。"""
        lines, _, _ = self.run_sync(commands, timeout=timeout)
        return lines

    def run_sync(self, commands: list[str], timeout: float = 10.0) -> tuple[list[str], list[str], int]:
        """同步命令（eval / d）：返回 (输出行, 实际发送命令, 耗时 ms)。"""
        cmds = list(commands)
        t0 = time.monotonic()
        lines = self._run(cmds + ["isready"], "readyok", timeout)
        elapsed = int((time.monotonic() - t0) * 1000)
        return [l for l in lines if not l.startswith("readyok")], cmds, elapsed

    def request_stop(self) -> None:
        """取消当前搜索（可从其它线程调用）。"""
        self._stop_event.set()
        if self.session is not None and self.session.alive():
            self.session.stop()

    def stop_search(self) -> None:
        self.request_stop()
        if self.session is not None and self.session.alive() and not self.dead:
            try:
                self.session.wait("bestmove", 2.0)
            except Exception:
                pass

    def analyze(
        self,
        pos: Position,
        *,
        multipv: int | None = None,
        movetime_ms: int | None = None,
        depth: int | None = None,
        nodes: int | None = None,
        mate: int | None = None,
        moves: list[str] | None = None,
        searchmoves: list[str] | None = None,
        cold: bool = False,
        timeout_s: float | None = None,
    ) -> AnalysisResult:
        """主分析/探针搜索：go [mate N movetime T] | nodes | depth | movetime；分数归红方视角。

        cold=True → 搜索前清空置换表（Clear Hash + ucinewgame），并把这两条写进 commands，
        保证任何人在全新引擎重放 commands 得到逐位相同的结果（R5）。
        """
        problems = validate_position(pos)
        if problems:
            raise EngineError("E202", "；".join(p.message for p in problems[:4]))
        self._stop_event.clear()
        mpv = int(multipv or self.multipv)
        position_cmd = "position fen " + pos.to_fen()
        if moves:
            position_cmd += " moves " + " ".join(moves)
        side_eff = opposite(pos.side) if moves and len(moves) % 2 == 1 else pos.side
        if mate is not None:
            mt = int(movetime_ms if movetime_ms is not None else 1200)
            go_cmd = f"go mate {int(mate)} movetime {mt}"
            budget_ms = mt + 2500
        elif nodes is not None:
            go_cmd = f"go nodes {int(nodes)}"
            budget_ms = int(nodes) // 50 + 5000
        elif depth is not None:
            go_cmd = f"go depth {int(depth)}"
            budget_ms = int(depth) * 1500 + 4000
        else:
            mt = int(movetime_ms if movetime_ms is not None else self.movetime_ms)
            go_cmd = f"go movetime {mt}"
            budget_ms = mt + 5000
        if searchmoves:
            go_cmd += " searchmoves " + " ".join(searchmoves)
        cmds: list[str] = []
        if cold:
            cmds += ["setoption name Clear Hash", "ucinewgame"]
        cmds.append(f"setoption name MultiPV value {mpv}")
        cmds.append(position_cmd)
        cmds.append(go_cmd)
        timeout = float(timeout_s) if timeout_s is not None else budget_ms / 1000.0 + 4.0
        t0 = time.monotonic()
        lines = self._run(cmds, "bestmove", timeout)
        elapsed = int((time.monotonic() - t0) * 1000)
        self._current_multipv = mpv
        got_best = bool(lines) and lines[-1].startswith("bestmove")
        aborted = (not got_best) or self._stop_event.is_set()
        if not got_best and not self.dead and self.session is not None and self.session.alive():
            # 超时未返回 bestmove：主动 stop 并收尾，避免残留搜索阻塞下一次命令
            try:
                self.session.stop()
                self.session.wait("bestmove", 2.0)
            except Exception:
                pass
        infos = [
            p for p in (parse_info(l) for l in lines if l.startswith("info "))
            if p and p["type"] == "info"
        ]
        trajectory, finals = collect_search(infos, side_eff, aborted=aborted)
        bm = pm = None
        if got_best:
            parsed = parse_bestmove(lines[-1]) or {}
            bm, pm = parsed.get("bestmove"), parsed.get("ponder")
        return AnalysisResult(
            fen=pos.to_fen(),
            side=side_eff,
            bestmove=bm,
            ponder=pm,
            lines=finals,
            trajectory=trajectory,
            searchmoves=list(searchmoves) if searchmoves else None,
            raw_lines=lines,
            elapsed_ms=elapsed,
            aborted=aborted,
            commands=cmds,
        )


def _cap_determinism(session: UciSession) -> dict[str, Any]:
    """冷 TT 下同局面 Threads=1 go depth 12 ×3：bestmove / score / pv 必须完全一致。"""
    runs: list[dict[str, Any]] = []
    for _ in range(3):
        _sync_cmd(session, ["setoption name Clear Hash", "ucinewgame"])
        session.send("position startpos")
        session.send("go depth 12")
        lines = session.wait("bestmove", 30)
        got_best = bool(lines) and lines[-1].startswith("bestmove")
        infos = [
            p for p in (parse_info(l) for l in lines if l.startswith("info "))
            if p and p["type"] == "info"
        ]
        _, finals = collect_search(infos, "w")
        bm = (parse_bestmove(lines[-1]) or {}).get("bestmove") if got_best else None
        top = finals[0] if finals else {}
        runs.append({
            "bestmove": bm,
            "score_type": top.get("score_type"),
            "score_red": top.get("score_red"),
            "pv": top.get("pv", []),
        })
    same = all(r == runs[0] for r in runs[1:]) and runs[0]["bestmove"] is not None
    return {"ok": same, "runs": runs}


def probe_capabilities(cfg: Config | None = None, save_path: str | Path | None = None) -> dict[str, Any]:
    """9 项能力探测 → bin/engine_capabilities.json；缺失能力 → 对应探针 unsupported（禁止伪造）。"""
    cfg = cfg or get_config()
    exe = cfg.resolve(cfg.get("engine.path", "bin/pikafish.exe"))
    nnue = cfg.resolve(cfg.get("engine.eval_file", "bin/pikafish.nnue"))
    if not exe.exists():
        raise EngineError("E301", f"未找到引擎可执行文件：{exe}")
    if not nnue.exists():
        raise EngineError("E301", f"未找到 NNUE 权重：{nnue}")
    session = UciSession(exe)
    checks: dict[str, dict[str, Any]] = {}
    engine_id = "unknown"
    options: list[str] = []
    try:
        info = uci_handshake(session, nnue, threads=1, hash_mb=256, multipv=1, show_wdl=True, nodestime=0)
        engine_id = info["id_name"]
        options = info["options"]
        checks["version"] = {"ok": engine_id != "unknown", "detail": engine_id}
        missing = [o for o in REQUIRED_OPTIONS if o not in options]
        checks["options"] = {"ok": not missing, "missing": missing, "expected_extra_missing": [o for o in EXPECTED_OPTIONS if o not in options]}

        session.send("position startpos")
        session.send("go depth 6")
        wl = session.wait("bestmove", 20)
        checks["wdl"] = {"ok": any(l.startswith("info ") and " wdl " in l for l in wl)}

        ev = parse_eval(_sync_cmd(session, ["position startpos", "eval"]))
        checks["static_eval"] = {
            "ok": bool(ev["available"]),
            "static_red_cp": ev["static_red_cp"],
            "final_red_cp": ev["final_red_cp"],
            "used_bucket": ev["used_bucket"],
        }

        ev_chk = parse_eval(_sync_cmd(session, [f"position fen {IN_CHECK_FEN}", "eval"]))
        checks["in_check_eval"] = {"ok": bool(ev_chk["in_check"]), "sample": ev_chk["final_line"]}

        d_lines = _sync_cmd(session, ["d"])
        d = parse_d(d_lines)
        checks["d_fields"] = {
            "ok": bool(d["fen"]) and bool(d["key"]) and bool(d["has_checkers_line"]),
            "key": d["key"],
        }

        session.send("position startpos")
        session.send("go depth 12")
        so = session.wait("bestmove", 30)
        checks["search_order"] = {
            "ok": any("currmove" in l for l in so),
            "note": "" if any("currmove" in l for l in so) else "go depth 12 未输出 currmove 行（本版本不提供）",
        }

        t0 = time.monotonic()
        session.send(f"position fen {MATE_FEN}")
        session.send("go mate 5 movetime 1200")
        ml = session.wait("bestmove", 6.0)
        mate_elapsed = int((time.monotonic() - t0) * 1000)
        mate_val: int | None = None
        for l in ml:
            p = parse_info(l)
            if p and p.get("type") == "info" and p.get("score_type") == "mate":
                mate_val = p.get("score")
        checks["mate_semantics"] = {
            "ok": mate_val is not None and mate_elapsed <= 2500,
            "mate": mate_val,
            "elapsed_ms": mate_elapsed,
        }

        checks["determinism"] = _cap_determinism(session)
    finally:
        session.close()

    ok_names = [k for k, v in checks.items() if v.get("ok")]
    sig = engine_id + "|" + ",".join(f"{k}:{v.get('ok')}" for k, v in sorted(checks.items()))
    caps: dict[str, Any] = {
        "engine_version": engine_id,
        "capabilities_version": "cap-" + hashlib.sha1(sig.encode("utf-8")).hexdigest()[:10],
        "probed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "options": options,
        "checks": checks,
        "ok_list": ok_names,
        "threads": 1,
        "hash_mb": 256,
    }
    target = Path(save_path) if save_path is not None else cfg.resolve("bin/engine_capabilities.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(caps, ensure_ascii=False, indent=2), encoding="utf-8")
    return caps


def cap_supported(caps: dict[str, Any] | None, name: str) -> bool:
    """能力查询：caps 为 None 或缺少该项 → 视为不支持（禁止伪造）。"""
    if not caps:
        return False
    return bool((caps.get("checks") or {}).get(name, {}).get("ok"))

"""探针会话：Threads=1 / Hash=256 / nodestime=0 / UCI_ShowWDL=true，独立进程。

与 v3.0 §7.2 的偏差（实测依据见 HANDOFF.md 实测坑表）：
v3.0 要求链中途不 Clear Hash/ucinewgame；但 Pikafish 2026-09-06 在热 TT 下
`Threads=1 go depth 12` 同局面连续三次结果不一致（cold c3c4 cp27 → hot h2e2 cp25），
违反 R5“可复现”。因此本实现每个探针搜索前都清空置换表（Clear Hash + ucinewgame），
且把这两条写进 ProbeResult.commands —— 任何人在全新引擎里按 commands 重放可逐位复现。
"""
from __future__ import annotations

from typing import Any

from ..config import Config, get_config
from ..core.board import Position
from ..engine import AnalysisResult, MainEngine
from .parsers import parse_d, parse_eval


def position_command(pos: Position, moves: list[str] | None = None) -> str:
    cmd = "position fen " + pos.to_fen()
    if moves:
        cmd += " moves " + " ".join(moves)
    return cmd


class ProbeSession:
    def __init__(self, cfg: Config | None = None, *, caps: dict[str, Any] | None = None):
        cfg = cfg or get_config()
        self.cfg = cfg
        self.hash_mb = int(cfg.get("probe.hash_mb", 256))
        self.depth = int(cfg.get("probe.depth", 12))
        self.engine = MainEngine(
            cfg, threads=1, hash_mb=self.hash_mb, multipv=1, show_wdl=True, nodestime=0
        )
        self.caps = caps
        self._keys: dict[str, str] = {}

    @property
    def engine_id(self) -> str:
        return self.engine.engine_id

    def start(self) -> None:
        self.engine.start()

    def close(self) -> None:
        self.engine.close()

    def request_stop(self) -> None:
        self.engine.request_stop()

    def stop_search(self) -> None:
        self.engine.stop_search()

    def eval(self, pos: Position, moves: list[str] | None = None) -> tuple[dict[str, Any], list[str], list[str], int]:
        cmd = position_command(pos, moves)
        lines, sent, elapsed = self.engine.run_sync([cmd, "eval"])
        return parse_eval(lines), lines, sent, elapsed

    def d(self, pos: Position, moves: list[str] | None = None) -> tuple[dict[str, Any], list[str], list[str], int]:
        cmd = position_command(pos, moves)
        lines, sent, elapsed = self.engine.run_sync([cmd, "d"])
        return parse_d(lines), lines, sent, elapsed

    def fen_key(self, pos: Position, moves: list[str] | None = None) -> str | None:
        """局面身份：`d` 输出的 Key（含走子方；比 FEN 字符串可靠）。"""
        cmd = position_command(pos, moves)
        if cmd in self._keys:
            return self._keys[cmd]
        parsed, _, _, _ = self.d(pos, moves)
        key = parsed.get("key")
        if key:
            self._keys[cmd] = key
        return key

    def search(
        self,
        pos: Position,
        *,
        depth: int | None = None,
        nodes: int | None = None,
        mate: int | None = None,
        movetime_ms: int | None = None,
        multipv: int = 1,
        moves: list[str] | None = None,
        searchmoves: list[str] | None = None,
        timeout_s: float | None = None,
    ) -> AnalysisResult:
        """单线程冷 TT 搜索（确定性）；命令写入 AnalysisResult.commands 供重放。"""
        return self.engine.analyze(
            pos,
            multipv=multipv,
            depth=depth,
            nodes=nodes,
            mate=mate,
            movetime_ms=movetime_ms,
            moves=moves,
            searchmoves=searchmoves,
            cold=True,
            timeout_s=timeout_s,
        )

    def replay(self, commands: list[str], timeout: float = 20.0) -> list[str]:
        """按留档 commands 原样重放（R5 验证）。"""
        cmds = [c for c in commands if c and not c.startswith("(")]
        last = cmds[-1].strip() if cmds else ""
        if last.startswith("go "):
            try:
                return self.engine._run(cmds, "bestmove", timeout)
            except Exception:
                return []
        try:
            lines = self.engine._run(cmds + ["isready"], "readyok", timeout)
        except Exception:
            return []
        return [l for l in lines if not l.startswith("readyok")]

"""服务编排（M8）：识别→校验→确认→主分析→探针→链→事实→LLM→归档。

- 并发度恒为 1（同一时刻只允许一个分析任务）；取消（stop）→ 当前探针 aborted，链保留已完成步；
- 按 §9.2 WS 事件类型逐段推送（state.status / state.board / engine.* / chain.* / facts.ready /
  llm.token / llm.done / blind.result / history.append / session.reset / engine.health / probe.position）；
- 所有对外 payload 只含 JSON 结构化数据，严禁图像字段（R4）。
"""
from __future__ import annotations

import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

import yaml

from . import replay_ops
from .capture import AdbSource, CaptureError, HttpSource, ReplaySource
from .config import Config, get_config
from .core.board import Position, ij_to_sq
from .core.legal import is_legal_move
from .core.notation import move_to_cn
from .core.rules import validate_position
from .engine import EngineError, MainEngine
from .export import export_format
from .facts import build_facts
from .llm import Commentator, fallback_template
from .probe.orchestrator import Orchestrator, ProbeCache, load_caps
from .probe.session import ProbeSession
from .protocol import Chain, ChainStep, FactsPack
from .reader import (
    Profile,
    TemplateSet,
    canon_of_screen,
    detect_screen_flip,
    grid_to_position,
    recognize,
)
from .store import Store
from .validate import diff_step, strict_validate

LEVELS = ("off", "fast", "standard", "deep")
DIFFICULTIES = ("beginner", "intermediate", "research")


class Pipeline:
    def __init__(
        self,
        cfg: Config | None = None,
        *,
        store: Store | None = None,
        emit: Callable[[str, dict[str, Any]], None] | None = None,
        golden_dir: str | Path | None = None,
        start_engines: bool = True,
    ):
        self.cfg = cfg or get_config()
        self._emit_cb = emit or (lambda _t, _p: None)
        db_rel = str(self.cfg.get("ui.store_path", "data/xq.db"))
        self.store = store or Store(self.cfg.resolve(db_rel))
        self.session_id: int = self.store.latest_session() or self.store.create_session()
        self.history: list[dict[str, Any]] = self.store.history(self.session_id)
        self.moves_history: list[dict[str, Any]] = []
        self.settings = self._default_settings()

        # 视觉
        self.profile: Profile | None = None
        self.templates: TemplateSet | None = None
        self.replay: ReplaySource | None = None
        self._replay_idx = 0
        self._init_vision(golden_dir)

        # 引擎
        self.caps: dict[str, Any] = load_caps(self.cfg)
        self.cache = ProbeCache()
        self.main_engine: MainEngine | None = None
        self.probe_session: ProbeSession | None = None
        self.orchestrator: Orchestrator | None = None
        self.engine_health: dict[str, Any] = {"ok": False, "message": "引擎未启动", "code": None}
        try:
            self.commentator: Commentator | None = Commentator(self.cfg)
        except Exception as exc:  # 提示词缺失等
            self.commentator = None
            self._llm_init_error = f"{type(exc).__name__}: {exc}"
        else:
            self._llm_init_error = ""

        # 当前状态
        self.pos: Position | None = None
        self.prev_pos: Position | None = None
        self.prev_side: str | None = None
        self.chain_start: Position | None = None
        self.chain_moves: list[str] = []
        self.history_known = False
        self.move_opp: dict[str, Any] | None = None
        self.ply = 0
        self.recognition: dict[str, Any] = {}
        self.engine_lines: list[dict[str, Any]] = []
        self.trajectory: list[dict[str, Any]] = []
        self.bestmove: str | None = None
        self.ponder: str | None = None
        self.chain: Chain | None = None
        self.facts: FactsPack | None = None
        self.commentary: dict[str, Any] | None = None
        self.probe_view: dict[str, Any] | None = None
        self.blind: dict[str, Any] = {"active": False, "result": None}
        self.status: dict[str, Any] = {
            "stage": "idle", "message": "就绪", "error_code": None,
            "probe_progress": {"done": 0, "total": 0},
        }
        self.last_analysis_id: int | None = None
        self.last_position_id: int | None = None

        # 任务控制
        self.busy = False
        self.cancel_event: threading.Event | None = None
        self._task_lock = threading.Lock()
        self._lock = threading.RLock()
        self._glossary_cache: dict[str, Any] | None = None
        self._llm_disabled = False

        if start_engines:
            self.start()

    # ------------------------------------------------------------------ 初始化辅助
    def _default_settings(self) -> dict[str, Any]:
        cfg = self.cfg
        lvl = str(cfg.get("probe.level", "standard") or "standard").lower()
        diff = str(cfg.get("llm.difficulty", "beginner") or "beginner").lower()
        return {
            "chain_level": lvl if lvl in LEVELS else "standard",
            "difficulty": diff if diff in DIFFICULTIES else "beginner",
            "movetime_ms": int(cfg.get("engine.movetime_ms", 5000)),
            "my_side": "w",
            "orientation": "red",
            "board_theme": str(cfg.get("ui.board_theme", "gmchess_wood")),
            "show_secondary_arrows": bool(cfg.get("ui.show_secondary_arrows", True)),
            "show_threat_arrow": bool(cfg.get("ui.show_threat_arrow", True)),
            "chain_panel_expanded": bool(cfg.get("ui.chain_panel_expanded", True)),
            "show_probe_commands": bool(cfg.get("ui.show_probe_commands", False)),
            "auto_confirm_when_confident": bool(cfg.get("ui.auto_confirm_when_confident", True)),
            "capture_channel": str(cfg.get("capture.channel", "replay") or "replay"),
            "stream_url": str(cfg.get("capture.stream_url", "") or ""),
        }

    def _init_vision(self, golden_dir: str | Path | None) -> None:
        profiles_dir = self.cfg.resolve("profiles")
        golden = (Path(golden_dir) if golden_dir
                  else self.cfg.resolve(str(self.cfg.get("capture.replay_dir", "tests/golden/jj_xiangqi_720x1600"))))
        if (golden / "manifest.json").exists():
            try:
                self.replay = ReplaySource(golden)
            except Exception:
                self.replay = None
        pid = self.replay.profile_id if self.replay else ""
        cand: Path | None = None
        if pid and (profiles_dir / f"{pid}.json").exists():
            cand = profiles_dir / f"{pid}.json"
        elif profiles_dir.exists():
            jsons = sorted(profiles_dir.glob("*.json"))
            cand = jsons[-1] if jsons else None
        if cand is not None:
            try:
                self.profile = Profile.from_json(cand)
            except Exception:
                self.profile = None
        if self.profile is None:
            return
        tpl_path = profiles_dir / f"templates_{self.profile.profile_id}.npz"
        if tpl_path.exists():
            try:
                self.templates = TemplateSet.load(tpl_path)
            except Exception:
                self.templates = None
        if self.templates is None and self.replay is not None:
            try:
                fen = str(self.replay.bootstrap.get("fen", ""))
                img = self.replay.bootstrap_image()
                if fen:
                    self.templates = TemplateSet.bootstrap(img, self.profile, fen)
                    self.templates.save(tpl_path)
            except Exception:
                self.templates = None

    # ------------------------------------------------------------------ 引擎生命周期
    def start(self) -> dict[str, Any]:
        if self.main_engine is not None or self.probe_session is not None:
            self.close()
        try:
            self.main_engine = MainEngine(self.cfg)
            self.main_engine.start()
            self.probe_session = ProbeSession(self.cfg, caps=self.caps)
            self.probe_session.start()
            self.orchestrator = Orchestrator(self.probe_session, self.cfg, caps=self.caps, cache=self.cache)
            self.engine_health = {
                "ok": True,
                "code": None,
                "engine_id": self.main_engine.engine_id,
                "probe_engine_id": self.probe_session.engine_id,
                "capabilities_version": self.caps.get("capabilities_version", ""),
                "message": "ok",
            }
        except EngineError as exc:
            self.engine_health = {"ok": False, "code": exc.code, "message": exc.message}
        except Exception as exc:
            self.engine_health = {"ok": False, "code": "E301", "message": f"{type(exc).__name__}: {exc}"}
        self._emit("engine.health", dict(self.engine_health))
        return self.engine_health

    def _ensure_engine(self) -> None:
        alive = bool(
            self.main_engine is not None and self.probe_session is not None
            and self.main_engine.session is not None and self.main_engine.session.alive()
            and self.probe_session.engine.session is not None and self.probe_session.engine.session.alive()
            and self.orchestrator is not None
        )
        if not alive:
            self.start()
        if not self.engine_health.get("ok"):
            raise EngineError(str(self.engine_health.get("code") or "E301"),
                              str(self.engine_health.get("message") or "引擎未就绪"))

    def close(self) -> None:
        for eng in (self.main_engine, self.probe_session):
            if eng is not None:
                try:
                    eng.close()
                except Exception:
                    pass
        self.main_engine = None
        self.probe_session = None
        self.orchestrator = None

    # ------------------------------------------------------------------ 事件/状态
    def _emit(self, typ: str, payload: dict[str, Any]) -> None:
        try:
            self._emit_cb(typ, payload)
        except Exception:
            pass

    def _set_status(self, stage: str, message: str = "", error_code: str | None = None,
                    progress: dict[str, int] | None = None) -> None:
        self.status = {
            "stage": stage,
            "message": message,
            "error_code": error_code,
            "probe_progress": progress or {"done": 0, "total": 0},
        }
        self._emit("state.status", dict(self.status))

    def _cancelled(self) -> bool:
        return self.cancel_event is not None and self.cancel_event.is_set()

    def _my_side(self) -> str:
        side = str(self.settings.get("my_side", "w") or "w")
        return side if side in ("w", "b") else "w"

    @staticmethod
    def _orientation_for(side: str) -> str:
        return "black" if side == "b" else "red"

    def board_payload(self) -> dict[str, Any]:
        pos = self.pos
        rec = self.recognition or {}
        side = self._my_side()
        return {
            "fen": pos.to_fen() if pos is not None else "",
            "board_fen": pos.board_fen() if pos is not None else "",
            "side": side,
            "my_side": side,
            "orientation": self._orientation_for(side),
            "ply": int(self.ply),
            "confidence": rec.get("confidence", 1.0),
            "low_conf_cells": rec.get("low_conf_cells", []),
            "problems": rec.get("problems", []),
            "profile_id": rec.get("profile_id") or (self.profile.profile_id if self.profile else ""),
            "valid": bool(rec.get("valid", True)),
            "side_known": bool(rec.get("side_known", False)),
            "countdown": rec.get("countdown"),
            "pieces": rec.get("pieces", 0),
            "blind": bool(self.blind.get("active")),
        }

    # ------------------------------------------------------------------ 采集/识别
    def _capture(self, frame: str | int | None = None) -> tuple[Any, dict[str, Any]]:
        channel = str(self.cfg.get("capture.channel", "replay") or "replay")
        if channel in ("screencap", "http"):
            if self.profile is None:
                raise CaptureError("E202", "缺少标定 profile，请先在 /calibrate 完成标定")
            gap = int(self.cfg.get("capture.stable_gap_ms", 180))
            tries = int(self.cfg.get("capture.stable_tries", 3))
            if channel == "http":
                src = HttpSource(str(self.cfg.get("capture.stream_url", "") or ""))
                img = src.capture_stable(self.profile.roi(), gap, tries,
                                         target_size=(self.profile.width, self.profile.height))
            else:
                adb = AdbSource(self.cfg.get("device.serial"))
                img = adb.capture_stable(self.profile.roi(), gap, tries)
            return img, {"countdown": None, "file": None}
        if self.replay is None:
            raise CaptureError("E103", "当前为 replay 通道但找不到回放目录")
        frames = self.replay.frames()
        if not frames:
            raise CaptureError("E103", "回放目录为空")
        if isinstance(frame, int) and not isinstance(frame, bool):
            self._replay_idx = max(0, min(len(frames) - 1, frame))
        elif isinstance(frame, str) and frame:
            idx = next((i for i, f in enumerate(frames)
                        if f.countdown == frame or f.file == frame), None)
            if idx is None:
                raise CaptureError("E204", f"回放清单中找不到帧：{frame}")
            self._replay_idx = idx
        idx = min(self._replay_idx, len(frames) - 1)
        ref = frames[idx]
        self._replay_idx = (idx + 1) % len(frames)
        return self.replay.load(ref), {"countdown": ref.countdown, "file": ref.file}

    def _recognize(self, img: Any, meta: dict[str, Any]) -> tuple[Position, dict[str, Any]]:
        if self.profile is None or self.templates is None:
            raise CaptureError("E202", "缺少标定 profile 或模板，请先完成标定/模板自举")
        prof_probs = self.profile.check_image(img)
        rec = recognize(img, self.profile, self.templates)
        flip = detect_screen_flip(rec.get("grid") or [], self.profile.flip)
        pos_w = grid_to_position(rec["grid"], flip, "w")
        side = self._my_side()
        side_known = True
        pos = pos_w.copy()
        pos.side = side
        self.settings["orientation"] = self._orientation_for(side)
        sv = strict_validate(pos)
        low_conf_cells: list[dict[str, Any]] = []
        for lc in rec.get("low_conf", []):
            i, j = canon_of_screen(int(lc["k"]), int(lc["r"]), flip)
            low_conf_cells.append({
                "square": ij_to_sq(i, j),
                "r": lc.get("r"), "k": lc.get("k"),
                "code": lc.get("code"), "iou": lc.get("iou"), "margin": lc.get("margin"),
                "reason": lc.get("reason", "low_confidence"),
            })
        problems: list[dict[str, Any]] = [{"code": "E202", "message": m} for m in prof_probs]
        problems += list(sv.get("problems") or [])
        if low_conf_cells:
            problems.append({"code": "E203", "message": f"有 {len(low_conf_cells)} 个格子不确定"})
        conf = round(float(rec.get("min_iou") or 0.0), 3)
        rec_out: dict[str, Any] = {
            "fen": pos.to_fen(),
            "board_fen": pos.board_fen(),
            "side": side,
            "side_known": side_known,
            "confidence": conf,
            "low_conf_cells": low_conf_cells,
            "problems": problems,
            "valid": bool(sv.get("ok", False)),
            "pieces": int(rec.get("pieces", 0)),
            "profile_id": self.profile.profile_id,
            "ply": int(self.ply),
            "countdown": meta.get("countdown"),
            "method": "manual_my_side",
            "flip": bool(flip),
            "grid": rec.get("grid"),
        }
        # 历史追踪（仅合法局面）
        if sv.get("ok", False):
            if self.prev_pos is not None:
                d = diff_step(self.prev_pos, pos)
                if d.get("status") == "one" and d.get("move"):
                    mv = d["move"]
                    if self.chain_start is None:
                        self.chain_start = self.prev_pos.copy()
                        self.chain_moves = []
                    self.chain_moves.append(mv["iccs"])
                    self.move_opp = {
                        "iccs": mv["iccs"], "cn": mv.get("cn", ""),
                        "captured": mv.get("captured"),
                        "side": mv.get("side") or ("b" if side == "w" else "w"),
                    }
                    self.history_known = True
                    self.moves_history.append({
                        "iccs": mv["iccs"], "cn": mv.get("cn", ""),
                        "side": mv.get("side") or ("b" if side == "w" else "w"),
                    })
                    self.ply = len(self.chain_moves)
                elif d.get("status") == "unknown":
                    self.chain_start = None
                    self.chain_moves = []
                    self.history_known = False
                    self.move_opp = None
                # status == "same"：重复识别同一局面，保留历史链状态
            self.prev_pos = pos.copy()
            self.prev_side = side
            rec_out["ply"] = int(self.ply)
        return pos, rec_out

    # ------------------------------------------------------------------ 主分析
    def _engine_line_pub(self, ln: dict[str, Any], pos: Position) -> dict[str, Any]:
        pv = list(ln.get("pv") or [])
        best_iccs = pv[0] if pv else None
        best_cn = ""
        if best_iccs:
            try:
                best_cn = move_to_cn(pos, best_iccs)
            except Exception:
                best_cn = ""
        return {
            "multipv": int(ln.get("multipv") or 1),
            "depth": int(ln.get("depth") or 0),
            "seldepth": ln.get("seldepth"),
            "score_type": ln.get("score_type"),
            "score_red": ln.get("score_red"),
            "wdl_red": ln.get("wdl_red"),
            "bound": ln.get("bound"),
            "inexact": bool(ln.get("inexact")),
            "reused": bool(ln.get("reused")),
            "pv": pv,
            "best_iccs": best_iccs,
            "best_cn": best_cn,
            "nps": ln.get("nps"),
            "nodes": ln.get("nodes"),
            "time_ms": ln.get("time_ms"),
        }

    def _trajectory_pub(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in self.trajectory:
            pv = p.get("pv") or []
            out.append({
                "depth": int(p.get("depth") or 0),
                "multipv": int(p.get("multipv") or 1),
                "score_type": p.get("score_type"),
                "score_red": p.get("score_red"),
                "pv0": pv[0] if pv else None,
                "seldepth": p.get("seldepth"),
                "bound": p.get("bound"),
                "reused": bool(p.get("reused")),
                "inexact": bool(p.get("inexact")),
            })
        return out

    def _emit_engine_done(self, pos: Position) -> None:
        lines_pub = [self._engine_line_pub(ln, pos) for ln in self.engine_lines]
        self._emit("engine.done", {
            "bestmove": self.bestmove,
            "ponder": self.ponder,
            "lines": lines_pub,
        })

    # ------------------------------------------------------------------ 任务入口
    def start_analyze(
        self,
        level: str | None = None,
        *,
        user_move: str | None = None,
        blind: bool = False,
        frame: str | int | None = None,
        confirm: bool = False,
        use_current: bool = False,
        multipv: int | None = None,
        movetime_ms: int | None = None,
    ) -> tuple[bool, str]:
        with self._task_lock:
            if self.busy:
                return False, "busy"
            self.busy = True
            self.cancel_event = threading.Event()
        self._set_status("capturing", "开始分析…")
        th = threading.Thread(
            target=self._task_wrapper,
            kwargs={
                "level": level, "user_move": user_move, "blind": blind,
                "frame": frame, "confirm": confirm, "use_current": use_current,
                "multipv": multipv, "movetime_ms": movetime_ms,
            },
            daemon=True,
            name="xq-pipeline",
        )
        th.start()
        return True, "started"

    def run_sync(
        self,
        level: str | None = None,
        *,
        user_move: str | None = None,
        blind: bool = False,
        frame: str | int | None = None,
        confirm: bool = True,
        use_current: bool = False,
    ) -> bool:
        """离线调试用同步入口（--debug-replay / tools/debug_pipeline.py）。"""
        with self._task_lock:
            if self.busy:
                return False
            self.busy = True
            self.cancel_event = threading.Event()
        try:
            self._task_wrapper(level=level, user_move=user_move, blind=blind,
                               frame=frame, confirm=confirm, use_current=use_current)
            return True
        finally:
            with self._task_lock:
                self.busy = False
                self.cancel_event = None

    def _task_wrapper(self, **kw: Any) -> None:
        cancelled = False
        try:
            self._run_task(**kw)
        except Exception as exc:  # 最后防线
            traceback.print_exc()
            self._fail("E500", f"内部错误：{type(exc).__name__}: {exc}")
        finally:
            cancelled = self._cancelled()
            with self._task_lock:
                self.busy = False
                self.cancel_event = None
            if cancelled and self.status.get("stage") not in ("done",):
                self._set_status("idle", "已停止（保留已完成步骤）")

    def _fail(self, code: str, message: str) -> None:
        self._set_status("idle", message, error_code=code)

    def stop(self) -> dict[str, Any]:
        with self._task_lock:
            busy = self.busy
            ev = self.cancel_event
        if not busy:
            return {"ok": True, "stopping": False}
        if ev is not None:
            ev.set()
        for eng in (self.main_engine, self.probe_session):
            if eng is not None:
                try:
                    eng.request_stop()
                except Exception:
                    pass
        return {"ok": True, "stopping": True}

    def _run_task(
        self,
        *,
        level: str | None = None,
        user_move: str | None = None,
        blind: bool = False,
        frame: str | int | None = None,
        confirm: bool = False,
        use_current: bool = False,
        multipv: int | None = None,
        movetime_ms: int | None = None,
    ) -> None:
        t0 = time.monotonic()
        lvl = str(level or self.settings.get("chain_level") or self.cfg.get("probe.level", "standard")).lower()
        if lvl not in LEVELS:
            lvl = "standard"
        self.settings["chain_level"] = lvl
        self.probe_view = None
        elapsed: dict[str, Any] = {}
        try:
            if use_current:
                if self.pos is None:
                    self._fail("E202", "当前没有可分析的棋盘局面")
                    return
                pos = self.pos
            else:
                self._set_status("capturing", "正在抓取画面…")
                tc = time.monotonic()
                img, meta = self._capture(frame)
                elapsed["capture_ms"] = int((time.monotonic() - tc) * 1000)
                if self._cancelled():
                    return
                self._set_status("recognizing", "正在识别棋盘…")
                tr = time.monotonic()
                pos, rec = self._recognize(img, meta)
                elapsed["recognize_ms"] = int((time.monotonic() - tr) * 1000)
                self.pos = pos
                self.recognition = rec
                self.probe_view = None
                # 归档位置
                try:
                    self.last_position_id = self.store.add_position(
                        self.session_id,
                        fen=pos.to_fen(), side=pos.side, board_fen=pos.board_fen(),
                        ply=self.ply, confidence=rec.get("confidence", 1.0),
                        countdown=rec.get("countdown"),
                        profile_id=rec.get("profile_id", ""), recognition=rec,
                    )
                except Exception:
                    self.last_position_id = None
                self._emit("state.board", self.board_payload())
                problems = list(rec.get("problems") or [])
                if problems or not rec.get("valid", False):
                    if not confirm:
                        code = "E202" if not rec.get("valid", False) else str(problems[0].get("code") or "E203")
                        msg = str(problems[0].get("message")) if problems else "局面非法，请修正"
                        self._set_status("confirming", msg, error_code=code)
                        return
            if blind and not user_move:
                self.blind = {"active": True, "result": None}
                self._emit("state.board", self.board_payload())
                self._set_status("blind_waiting", "盲测：请先拖一步你的走法（引擎区与链已遮罩）")
                return
            self.blind["active"] = bool(blind and not user_move)
            if self._cancelled():
                return

            # ---- 主分析
            self._ensure_engine()
            assert self.main_engine is not None and self.orchestrator is not None
            self._set_status("thinking", "主引擎分析中…")
            tm = time.monotonic()
            mpv = int(multipv) if multipv in (1, 2, 3, 4, 5) else int(self.cfg.get("engine.multipv", 3))
            mt = int(movetime_ms) if movetime_ms in (1000, 2000, 3000, 5000, 8000, 12000, 20000) else int(
                self.settings.get("movetime_ms") or self.cfg.get("engine.movetime_ms", 5000))
            main = self.main_engine.analyze(pos, multipv=mpv, movetime_ms=mt)
            elapsed["main_ms"] = int((time.monotonic() - tm) * 1000)
            self.engine_lines = list(main.lines)
            self.trajectory = list(main.trajectory)
            self.bestmove = main.bestmove
            self.ponder = main.ponder
            for ln in self.engine_lines:
                pub = self._engine_line_pub(ln, pos)
                self._emit("engine.info", {
                    "multipv": pub["multipv"], "depth": pub["depth"], "seldepth": pub["seldepth"],
                    "score_type": pub["score_type"], "score_red": pub["score_red"],
                    "wdl_red": pub["wdl_red"], "bound": pub["bound"], "inexact": pub["inexact"],
                    "pv": pub["pv"], "nps": pub["nps"], "nodes": pub["nodes"],
                })
            self._emit("engine.trajectory", {"points": self._trajectory_pub()})
            self._emit_engine_done(pos)
            if self._cancelled():
                return
            if not self.engine_lines:
                self._fail("E301", "引擎未返回有效分析行")
                return

            # ---- 探针链
            self._set_status("probing", "逻辑链探针运行中…", progress={"done": 0, "total": 0})
            step_n = {"n": 0}

            def on_step(step: ChainStep) -> None:
                step_n["n"] += 1
                self._emit("chain.step", step.model_dump())
                self._emit("state.status", {
                    "stage": "probing", "message": "逻辑链探针运行中…", "error_code": None,
                    "probe_progress": {"done": step_n["n"], "total": 0},
                })

            prev_pos = self.prev_pos if (self.history_known and self.prev_pos is not None) else None
            move_opp = dict(self.move_opp) if (self.history_known and self.move_opp) else None
            tp = time.monotonic()
            run = self.orchestrator.run(
                pos=pos, main=main, my_side=pos.side,
                prev_pos=prev_pos, move_opp=move_opp,
                history_known=bool(self.history_known),
                history_start=self.chain_start if self.history_known else None,
                history_moves=list(self.chain_moves) if self.history_known else None,
                user_move=user_move, level=lvl,
                cancel_event=self.cancel_event, on_step=on_step,
            )
            elapsed["probe_ms"] = int((time.monotonic() - tp) * 1000)
            chain = run.chain
            self.chain = chain
            total_steps = len(chain.steps)
            self._emit("chain.done", {
                "steps": [s.model_dump() for s in chain.steps],
                "budget_used_ms": chain.budget.used_ms,
                "skipped": [s.model_dump() for s in chain.skipped],
                "capabilities_version": self.caps.get("capabilities_version", ""),
                "engine_version": chain.engine_version,
                "consistency_checks": [c.model_dump() for c in chain.consistency_checks],
                "errors": list(chain.errors),
            })
            if self._cancelled():
                # 取消：保留已完成步与 aborted 步，落盘部分链，不做事实/解说
                try:
                    aid = self.store.add_analysis(
                        self.session_id, self.last_position_id, fen=pos.to_fen(), side=pos.side,
                        chain_level=lvl, bestmove=self.bestmove, ponder=self.ponder,
                        engine_version=chain.engine_version, lines=self.engine_lines,
                        trajectory=self.trajectory, chain=chain, facts=None, commentary_text="",
                        commentary={"degraded": True, "degraded_reason": "cancelled", "text": ""},
                        recognition=self.recognition, elapsed=elapsed,
                    )
                    self.last_analysis_id = aid
                    self.store.add_probe_runs(aid, run.results)
                except Exception:
                    pass
                return

            # ---- 事实包
            facts = build_facts(
                pos, main, chain,
                my_side=pos.side, difficulty=self.settings.get("difficulty"),
                history_known=bool(self.history_known), prev_pos=prev_pos, move_opp=move_opp,
                ply=self.ply, engine_version=chain.engine_version or str(self.engine_health.get("engine_id") or ""),
                capabilities_version=str(self.caps.get("capabilities_version", "")),
                movetime_ms=mt, multipv=mpv,
                history_start=self.chain_start if self.history_known else None,
                history_moves=list(self.chain_moves) if self.history_known else None,
                user_move=user_move, cfg=self.cfg,
            )
            self.facts = facts
            self._emit("facts.ready", facts.model_dump(by_alias=True))

            # ---- 解说
            self._set_status("narrating", "解说生成中…")
            tl = time.monotonic()
            if self.commentator is not None and not self._llm_disabled:
                def on_token(tok: str) -> None:
                    self._emit("llm.token", {"text": tok})

                res = self.commentator.generate(
                    facts, chain, difficulty=self.settings.get("difficulty"),
                    cancel_event=self.cancel_event, on_token=on_token,
                )
                self.commentary = {
                    "text": res.text, "degraded": res.degraded,
                    "degraded_reason": res.degraded_reason, "error_code": res.error_code,
                    "validation": res.validation, "attempts": res.attempts,
                    "model": res.model, "cached": res.cached,
                    "prompt_version": res.prompt_version, "tokens_today": res.tokens_today,
                }
            else:
                self.commentary = {
                    "text": fallback_template(facts, chain), "degraded": True,
                    "degraded_reason": self._llm_init_error or "disabled",
                    "error_code": None, "validation": None, "attempts": 0,
                    "model": "", "cached": False, "prompt_version": "", "tokens_today": 0,
                }
            elapsed["llm_ms"] = int((time.monotonic() - tl) * 1000)
            elapsed["total_ms"] = int((time.monotonic() - t0) * 1000)
            self._emit("llm.done", self.commentary)

            # ---- 归档
            try:
                aid = self.store.add_analysis(
                    self.session_id, self.last_position_id, fen=pos.to_fen(), side=pos.side,
                    chain_level=lvl, bestmove=self.bestmove, ponder=self.ponder,
                    engine_version=chain.engine_version, lines=self.engine_lines,
                    trajectory=self.trajectory, chain=chain, facts=facts,
                    commentary_text=self.commentary.get("text", ""), commentary=self.commentary,
                    recognition=self.recognition, elapsed=elapsed,
                )
                self.last_analysis_id = aid
                self.store.add_probe_runs(aid, run.results)
                data = self.store.get_analysis(aid)
                if data is not None:
                    entry = Store.summary_of(data)
                    self.history.append(entry)
                    self._emit("history.append", {"analysis": entry})
            except Exception:
                traceback.print_exc()

            # ---- 盲测结果
            if user_move:
                p14 = next((s for s in chain.steps if s.probe == "P14"), None)
                m = p14.measurement if p14 is not None else {}
                payload = {
                    "user_move": m.get("user_move") or user_move,
                    "user_cn": m.get("user_cn"),
                    "user_score_type": m.get("user_score_type"),
                    "user_score_red": m.get("user_score_red"),
                    "best_move": m.get("best_iccs"),
                    "best_cn": m.get("best_cn"),
                    "best_score_type": m.get("best_score_type"),
                    "best_score_red": m.get("best_score_red"),
                    "cp_loss": m.get("cp_loss"),
                    "punish_move": m.get("punish_iccs"),
                    "punish_cn": m.get("punish_cn"),
                    "punish_pv": m.get("punish_pv") or [],
                }
                self.blind = {"active": False, "result": payload}
                self._emit("blind.result", payload)

            self._set_status("done", "分析完成", progress={"done": total_steps, "total": total_steps})
        except EngineError as exc:
            self._fail(exc.code, exc.message)
            self._emit("engine.health", dict(self.engine_health))
        except CaptureError as exc:
            self._fail(exc.code, exc.message)
        except Exception as exc:
            traceback.print_exc()
            self._fail("E500", f"内部错误：{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------ 交互操作
    def set_side(self, side: str) -> dict[str, Any]:
        if side not in ("w", "b"):
            return {"ok": False, "error": "E202", "message": "side 必须为 w 或 b"}
        if self.pos is not None:
            self.pos.side = side
            self.settings["my_side"] = side
            self.settings["orientation"] = self._orientation_for(side)
            if self.recognition:
                self.recognition["side"] = side
                self.recognition["fen"] = self.pos.to_fen()
            self._emit("state.board", self.board_payload())
        else:
            self.settings["my_side"] = side
            self.settings["orientation"] = self._orientation_for(side)
        return {"ok": True, "side": side, "orientation": self._orientation_for(side), "board": self.board_payload()}

    def set_orientation(self, orientation: str) -> dict[str, Any]:
        if orientation not in ("red", "black"):
            return {"ok": False, "error": "orientation 必须为 red 或 black"}
        self.settings["orientation"] = orientation
        self._emit("state.board", self.board_payload())
        return {"ok": True, "orientation": orientation}

    def correct_board(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            if payload.get("fen"):
                pos = Position.from_fen(str(payload["fen"]).strip())
            elif payload.get("board_fen"):
                side = str(payload.get("side") or (self.pos.side if self.pos is not None else "w"))
                pos = Position.from_fen(f"{str(payload['board_fen']).strip()} {side} - - 0 1")
            elif payload.get("grid"):
                grid = payload["grid"]
                if len(grid) != 10 or any(len(row) != 9 for row in grid):
                    return {"ok": False, "error": "E202", "message": "grid 必须为 10×9", "problems": []}
                cells = [[(str(c) if c else None) for c in row] for row in grid]
                side = str(payload.get("side") or (self.pos.side if self.pos is not None else "w"))
                pos = Position(cells=cells, side=side)
            else:
                return {"ok": False, "error": "E202", "message": "缺少 fen / board_fen / grid", "problems": []}
        except Exception as exc:
            return {"ok": False, "error": "E202", "message": f"FEN 非法：{exc}", "problems": []}
        if payload.get("side") in ("w", "b"):
            pos.side = str(payload["side"])
        self.settings["my_side"] = pos.side if pos.side in ("w", "b") else self._my_side()
        problems = validate_position(pos)
        if problems:
            return {"ok": False, "error": "E202", "message": "局面非法",
                    "problems": [p.dict() for p in problems]}
        self.pos = pos
        self.settings["orientation"] = self._orientation_for(pos.side)
        self.recognition = {
            **self.recognition,
            "fen": pos.to_fen(), "board_fen": pos.board_fen(), "side": pos.side,
            "valid": True, "problems": [], "low_conf_cells": [], "confidence": 1.0,
            "side_known": True, "pieces": len(pos.pieces()),
        }
        self.chain_start = None
        self.chain_moves = []
        self.history_known = False
        self.move_opp = None
        self.prev_pos = None
        self.prev_side = None
        self._emit("state.board", self.board_payload())
        return {"ok": True, "board": self.board_payload()}

    def blind_submit(self, move: str, level: str | None = None) -> dict[str, Any]:
        if self.pos is None:
            return {"ok": False, "error": "E202", "message": "当前没有棋盘局面，请先开始盲测"}
        mv = str(move or "").strip().lower().replace("-", "")
        if len(mv) != 4 or not is_legal_move(self.pos, mv):
            return {"ok": False, "error": "E202", "message": f"不合法的走法：{move}"}
        ok, why = self.start_analyze(level, user_move=mv, blind=True, use_current=True, confirm=True)
        if not ok:
            return {"ok": False, "error": "busy", "message": "已有分析任务进行中"}
        return {"ok": True, "move": mv, "cn": _safe_cn(self.pos, mv)}

    def new_session(self) -> dict[str, Any]:
        self.stop()
        self.session_id = self.store.create_session(profile_id=self.profile.profile_id if self.profile else "")
        self.history = []
        self.moves_history = []
        self.pos = None
        self.prev_pos = None
        self.prev_side = None
        self.chain_start = None
        self.chain_moves = []
        self.history_known = False
        self.move_opp = None
        self.ply = 0
        self.recognition = {}
        self.engine_lines = []
        self.trajectory = []
        self.bestmove = None
        self.ponder = None
        self.chain = None
        self.facts = None
        self.commentary = None
        self.probe_view = None
        self.blind = {"active": False, "result": None}
        self.last_analysis_id = None
        self.last_position_id = None
        self._replay_idx = 0
        self._emit("session.reset", {"session_id": self.session_id})
        self._emit("state.board", self.board_payload())
        self._set_status("idle", "新对局已开始")
        return {"ok": True, "session_id": self.session_id}

    def replay_analysis(self, analysis_id: int | None) -> dict[str, Any] | None:
        if analysis_id is None:
            data = self.store.latest_analysis(self.session_id)
        else:
            data = self.store.get_analysis(int(analysis_id))
        if data is None:
            return None
        try:
            self.pos = Position.from_fen(str(data.get("fen") or ""))
        except Exception:
            return None
        self.pos.side = self._my_side()
        self.settings["orientation"] = self._orientation_for(self.pos.side)
        rec = dict(data.get("recognition") or {})
        rec.update({"fen": self.pos.to_fen(), "side": self.pos.side, "valid": True})
        self.recognition = rec
        self.engine_lines = list(data.get("lines") or [])
        self.trajectory = list(data.get("trajectory") or [])
        self.bestmove = data.get("bestmove")
        self.ponder = data.get("ponder")
        chain: Chain | None = None
        cj = data.get("chain") or {}
        if isinstance(cj, dict) and cj.get("steps") is not None:
            try:
                chain = Chain.model_validate(cj)
            except Exception:
                chain = None
        self.chain = chain
        facts: FactsPack | None = None
        fj = data.get("facts") or {}
        if isinstance(fj, dict) and fj.get("meta") and fj.get("position"):
            try:
                facts = FactsPack.model_validate(fj)
            except Exception:
                facts = None
        self.facts = facts
        commentary = dict(data.get("commentary") or {})
        if not commentary.get("text"):
            commentary["text"] = data.get("commentary_text") or ""
        self.commentary = commentary or None
        self.last_analysis_id = int(data["id"])
        self.probe_view = None
        self._emit("state.board", self.board_payload())
        if chain is not None:
            self._emit("chain.done", {
                "steps": [s.model_dump() for s in chain.steps],
                "budget_used_ms": chain.budget.used_ms,
                "skipped": [s.model_dump() for s in chain.skipped],
                "capabilities_version": self.caps.get("capabilities_version", ""),
                "engine_version": chain.engine_version,
                "consistency_checks": [c.model_dump() for c in chain.consistency_checks],
                "errors": list(chain.errors),
            })
        if facts is not None:
            self._emit("facts.ready", facts.model_dump(by_alias=True))
        if self.commentary:
            self._emit("llm.done", self.commentary)
        self._set_status("done", "已回看历史分析")
        return data

    # ------------------------------------------------------------------ 链操作（R5）
    def _find_step(self, step_id: str) -> ChainStep | None:
        if self.chain is None:
            return None
        return next((s for s in self.chain.steps if s.id == step_id), None)

    def probe_position(self, step_id: str) -> dict[str, Any]:
        return replay_ops.probe_position(self, step_id)

    def step_commands(self, step_id: str) -> dict[str, Any] | None:
        return replay_ops.step_commands(self, step_id)

    def replay_step(self, step_id: str) -> dict[str, Any]:
        return replay_ops.replay_step(self, step_id)

    # ------------------------------------------------------------------ 设置/历史/导出/健康
    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        changed = []
        for k in ("chain_level", "difficulty", "my_side", "orientation", "board_theme", "movetime_ms",
                  "show_secondary_arrows", "show_threat_arrow", "chain_panel_expanded",
                  "show_probe_commands", "auto_confirm_when_confident",
                  "capture_channel", "stream_url"):
            if k not in payload:
                continue
            v = payload[k]
            if k == "chain_level" and str(v) not in LEVELS:
                continue
            if k == "difficulty" and str(v) not in DIFFICULTIES:
                continue
            if k == "my_side" and str(v) not in ("w", "b"):
                continue
            if k == "orientation" and str(v) not in ("red", "black"):
                continue
            if k == "capture_channel" and str(v) not in ("replay", "screencap", "http"):
                continue
            if k == "stream_url":
                v = str(v or "").strip()
                if len(v) > 300 or any(ch.isspace() for ch in v):
                    continue
            if k in ("show_secondary_arrows", "show_threat_arrow", "chain_panel_expanded",
                     "show_probe_commands", "auto_confirm_when_confident"):
                v = bool(v)
            if k == "movetime_ms":
                try:
                    v = int(v)
                except (TypeError, ValueError):
                    continue
                if v not in (1000, 2000, 3000, 5000, 8000, 12000, 20000):
                    continue
            self.settings[k] = v
            changed.append(k)
        if "capture_channel" in changed or "stream_url" in changed:
            cap = self.cfg.data.setdefault("capture", {})
            if not isinstance(cap, dict):
                cap = {}
                self.cfg.data["capture"] = cap
            cap["channel"] = str(self.settings.get("capture_channel", "http"))
            cap["stream_url"] = str(self.settings.get("stream_url", "") or "")
            self._persist_capture()
        if "my_side" in changed:
            side = self._my_side()
            self.settings["orientation"] = self._orientation_for(side)
            if self.pos is not None:
                self.pos.side = side
                if self.recognition:
                    self.recognition["side"] = side
                    self.recognition["fen"] = self.pos.to_fen()
            self._emit("state.board", self.board_payload())
        elif "orientation" in changed:
            self._emit("state.board", self.board_payload())
        return {"ok": True, "settings": dict(self.settings), "changed": changed, "orientation": self.settings.get("orientation")}

    def _persist_capture(self) -> None:
        """把视频来源与推流地址写入 config.local.yaml，重启后仍然生效。"""
        path = self.cfg.resolve("config.local.yaml")
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        cap = data.get("capture")
        if not isinstance(cap, dict):
            cap = {}
            data["capture"] = cap
        cap["channel"] = str(self.settings.get("capture_channel", "http"))
        cap["stream_url"] = str(self.settings.get("stream_url", "") or "")
        try:
            path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        except Exception:
            pass

    def history_list(self) -> list[dict[str, Any]]:
        return list(self.history)

    def _current_data(self) -> dict[str, Any] | None:
        if self.last_analysis_id is not None:
            data = self.store.get_analysis(self.last_analysis_id)
            if data is not None:
                return data
        if self.pos is None:
            return None
        return {
            "id": None, "created_at": time.time(), "fen": self.pos.to_fen(),
            "side": self.pos.side, "chain_level": self.settings.get("chain_level"),
            "bestmove": self.bestmove, "ponder": self.ponder,
            "lines": self.engine_lines, "trajectory": self.trajectory,
            "chain": self.chain.model_dump() if self.chain is not None else {},
            "facts": self.facts.model_dump(by_alias=True) if self.facts is not None else {},
            "commentary_text": (self.commentary or {}).get("text", ""),
            "commentary": self.commentary or {}, "recognition": self.recognition,
        }

    def export(self, fmt: str, analysis_id: int | None = None) -> dict[str, Any] | None:
        if analysis_id is not None:
            data = self.store.get_analysis(int(analysis_id))
            moves = self.moves_history
        else:
            data = self._current_data()
            moves = self.moves_history
        if data is None:
            return None
        return export_format(fmt, data, moves=moves, glossary=self.glossary())

    def glossary(self) -> dict[str, Any]:
        if self._glossary_cache is None:
            path = self.cfg.resolve("glossary.yaml")
            try:
                raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except Exception:
                raw = {}
            terms: dict[str, Any] = {}
            items = raw.get("terms") if isinstance(raw, dict) else raw
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict) and it.get("term"):
                        terms[str(it["term"])] = it
            elif isinstance(items, dict):
                terms = {str(k): v for k, v in items.items()}
            self._glossary_cache = {"terms": terms, "raw": raw}
        return {"terms": self._glossary_cache["terms"]}

    def get_state(self) -> dict[str, Any]:
        pos = self.pos
        lines_pub = [self._engine_line_pub(ln, pos) for ln in self.engine_lines] if pos is not None else []
        last_info = None
        if lines_pub:
            top = lines_pub[0]
            last_info = {
                "multipv": top["multipv"], "depth": top["depth"], "seldepth": top["seldepth"],
                "score_type": top["score_type"], "score_red": top["score_red"],
                "wdl_red": top["wdl_red"], "bound": top["bound"], "inexact": top["inexact"],
                "pv": top["pv"], "nps": top["nps"], "nodes": top["nodes"],
            }
        return {
            "version": "3.1.0",
            "board": self.board_payload(),
            "status": dict(self.status),
            "engine": {
                "bestmove": self.bestmove,
                "ponder": self.ponder,
                "lines": lines_pub,
                "trajectory": self._trajectory_pub(),
                "info": last_info,
                "health": dict(self.engine_health),
            },
            "chain": self.chain.model_dump() if self.chain is not None else None,
            "facts": self.facts.model_dump(by_alias=True) if self.facts is not None else None,
            "commentary": self.commentary,
            "history": list(self.history),
            "settings": dict(self.settings),
            "blind": self.blind,
            "probe_view": self.probe_view,
            "session": {
                "id": self.session_id,
                "analysis_id": self.last_analysis_id,
                "moves": list(self.moves_history),
            },
            "busy": bool(self.busy),
        }

    def test_llm(self) -> dict[str, Any]:
        """实际调用一次 LLM 验证连通性（供前端「测试模型」按钮）。"""
        if self.commentator is None:
            return {
                "ok": False,
                "error": "E405",
                "message": f"解说器未初始化：{self._llm_init_error or '未知原因'}",
                "model": str(self.cfg.get("llm.model", "")),
                "base_url": str(self.cfg.get("llm.base_url", "")),
                "configured": False,
                "latency_ms": 0,
                "reply": "",
            }
        return self.commentator.test_connection()

    def health(self) -> dict[str, Any]:
        caps = self.caps or {}
        checks = caps.get("checks") or {}
        try:
            from .config import api_key
            key_ok = bool(api_key(self.cfg))
        except Exception:
            key_ok = False
        return {
            "ok": bool(self.engine_health.get("ok")),
            "version": "3.1.0",
            "engine": dict(self.engine_health),
            "capabilities": {
                "engine_version": caps.get("engine_version", ""),
                "capabilities_version": caps.get("capabilities_version", ""),
                "ok_list": caps.get("ok_list", []),
                "unsupported": [k for k, v in checks.items() if isinstance(v, dict) and v.get("ok") is False],
            },
            "llm": {
                "configured": key_ok,
                "model": str(self.cfg.get("llm.model", "")),
                "base_url": str(self.cfg.get("llm.base_url", "")),
                "difficulty": self.settings.get("difficulty"),
            },
            "capture": {
                "channel": str(self.cfg.get("capture.channel", "replay")),
                "stream_url": str(self.cfg.get("capture.stream_url", "") or ""),
                "replay_frames": len(self.replay.frames()) if self.replay is not None else 0,
            },
            "profile_id": self.profile.profile_id if self.profile is not None else "",
            "busy": bool(self.busy),
            "store": str(self.store.path),
        }

    # ------------------------------------------------------------------ 调试落盘
    def dump_debug(self, out_dir: str | Path) -> dict[str, Any]:
        return replay_ops.dump_debug(self, out_dir)


def _safe_cn(pos: Position, iccs: str) -> str:
    try:
        return move_to_cn(pos, iccs)
    except Exception:
        return iccs

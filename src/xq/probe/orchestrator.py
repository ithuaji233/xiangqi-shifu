"""探针编排器：按档位/预算调度 P0–P14，带结果缓存与命令日志（R5）。

阶段顺序（v3.0 §7.3）：
- 阶段 0 free ：P10 轨迹 / P11 ponder / P13 将军双源 / P0 静态基线 / P9 战术含量
- 阶段 1 cheap：P1 深浅对照
- 阶段 2 mid  ：P3 停一手 / P7 对方失误（必有，缺历史则 skipped），
               P2/P6/P8/P5/P4/P12 条件触发；P14 盲测（有 user_move 时）
- 阶段 3     ：build_chain + 5 类一致性检查

与 v3.0 档位对应的探针集合：
- off      ：不跑任何探针
- fast     ：P10 P11 P13 P0 P9 P1（free + cheap）
- standard ：+ P3/P7 + P2/P6/P8/P5/P4/P12/P14（条件触发）
- deep     ：budget = hard_deadline（6000ms），P2 必跑、P6 必跑、P4 必跑

所有探针搜索走 ProbeSession（Threads=1 + 冷 TT），commands 可原样重放。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..chain import build_chain, step_from_result
from ..config import Config, get_config
from ..core.attacks import checkers_of, find_hanging
from ..core.board import Position, opposite
from ..core.rules import validate_position
from ..engine import AnalysisResult, EngineError
from ..protocol import Chain, ChainStep
from . import probes as P
from .probes import BudgetOut, ProbeContext, ProbeResult
from .session import ProbeSession


def load_caps(cfg: Config | None = None) -> dict[str, Any]:
    """读取 bin/engine_capabilities.json（缺失返回 {} → 对应能力视为不支持）。"""
    cfg = cfg or get_config()
    path = cfg.resolve("bin/engine_capabilities.json")
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class ProbeCache:
    """进程内探针缓存：key = sha1(engine_key + probe + spec + threads + engine_version)。"""

    def __init__(self) -> None:
        self._d: dict[str, list[dict[str, Any]]] = {}

    @staticmethod
    def make_key(
        engine_key: str,
        probe: str,
        spec: dict[str, Any] | None = None,
        *,
        threads: int = 1,
        engine_version: str = "",
    ) -> str:
        payload = {
            "k": engine_key or "",
            "p": probe,
            "s": spec or {},
            "t": int(threads),
            "v": engine_version or "",
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def get(self, key: str) -> list[dict[str, Any]] | None:
        return self._d.get(key)

    def put(self, key: str, results: list[ProbeResult]) -> None:
        self._d[key] = [r.to_dict() for r in results]

    def clear(self) -> None:
        self._d.clear()

    @property
    def size(self) -> int:
        return len(self._d)


@dataclass
class RunResult:
    chain: Chain
    results: list[ProbeResult] = field(default_factory=list)
    context: ProbeContext | None = None
    run_id: str = ""
    log_dir: str | None = None


class Orchestrator:
    def __init__(
        self,
        sess: ProbeSession,
        cfg: Config | None = None,
        *,
        caps: dict[str, Any] | None = None,
        cache: ProbeCache | None = None,
        log_root: str | Path | None = None,
    ):
        self.cfg = cfg or get_config()
        self.sess = sess
        self.caps: dict[str, Any] = caps if caps is not None else load_caps(self.cfg)
        self.cache = cache if cache is not None else ProbeCache()
        self.keep_logs = bool(self.cfg.get("probe.keep_uci_logs", True))
        root = log_root if log_root is not None else self.cfg.resolve("probe_logs")
        self.log_root = Path(root)
        # 运行期状态（每次 run 重置）
        self.results: list[ProbeResult] = []
        self.skipped: list[dict[str, str]] = []
        self.used_ms = 0
        self.budget_limit_ms = 2500
        self.hard_deadline = 0.0
        self.cancel_event: Any = None
        self.log_dir: Path | None = None
        self.on_step: Callable[[ChainStep], None] | None = None
        self.ctx: ProbeContext | None = None

    # ------------------------------------------------------------------ 入口
    def run(
        self,
        *,
        pos: Position,
        main: AnalysisResult,
        my_side: str | None = None,
        prev_pos: Position | None = None,
        move_opp: dict[str, Any] | None = None,
        history_known: bool = False,
        history_start: Position | None = None,
        history_moves: list[str] | None = None,
        user_move: str | None = None,
        level: str | None = None,
        cancel_event: Any = None,
        run_id: str | None = None,
        on_step: Callable[[ChainStep], None] | None = None,
    ) -> RunResult:
        cfg = self.cfg
        lvl = str(level or cfg.get("probe.level", "standard") or "standard").strip().lower()
        if lvl not in ("off", "fast", "standard", "deep"):
            lvl = "standard"
        budget_ms = int(cfg.get("probe.budget_ms", 2500))
        hard_ms = int(cfg.get("probe.hard_deadline_ms", 6000))
        if lvl == "deep":
            budget_ms = hard_ms
        elif lvl == "fast":
            budget_ms = min(budget_ms, 1500)
        start = time.monotonic()

        side = my_side or pos.side
        checkers = checkers_of(pos)
        in_check = bool(checkers)
        hanging = find_hanging(pos, side)
        ctx = ProbeContext(
            pos=pos, main=main, my_side=side, cfg=cfg, caps=self.caps, level=lvl,
            prev_pos=prev_pos, move_opp=move_opp, history_known=history_known,
            history_start=history_start, history_moves=list(history_moves or []),
            user_move=user_move, hanging=hanging, in_check=in_check, checkers=checkers,
        )
        self.results = []
        self.skipped = []
        self.used_ms = 0
        self.budget_limit_ms = budget_ms
        self.hard_deadline = start + hard_ms / 1000.0
        self.cancel_event = cancel_event
        self.on_step = on_step
        self.ctx = ctx
        rid = run_id or (time.strftime("%Y%m%d-%H%M%S") + f"-{int((start % 1) * 1000):03d}")
        self.log_dir = (self.log_root / rid) if self.keep_logs else None

        if lvl == "off":
            chain = build_chain(
                [], skipped=[], engine_version=self.sess.engine_id or "",
                budget_limit_ms=budget_ms, used_ms=0, hash_mb=self.sess.hash_mb,
            )
            return RunResult(chain=chain, results=[], context=ctx, run_id=rid,
                             log_dir=str(self.log_dir) if self.log_dir else None)

        dl = self.hard_deadline

        # 阶段 0 · free（不额外跑搜索）
        self._exec("P10", lambda: P.p10_trajectory(self.sess, ctx, dl))
        self._exec("P11", lambda: P.p11_ponder(self.sess, ctx, dl))
        self._exec("P13", lambda: P.p13_checkers(self.sess, ctx, dl),
                   key_pos=ctx.pos, spec={"cmd": "d"})
        r_p0 = self._exec(
            "P0", lambda: P.p0_static(self.sess, ctx, dl),
            key_pos=None if in_check else ctx.pos, spec={"cmd": "eval"},
        )
        ctx.state["P0"] = r_p0[0] if r_p0 else None
        self._exec("P9", lambda: P.p9_tactical_gap(self.sess, ctx, dl))

        # 阶段 1 · cheap
        self._run_p1(dl)

        # 阶段 2 · mid
        if lvl in ("standard", "deep"):
            self._run_mid(dl, lvl, ctx)

        # P14 盲测：有 user_move 时运行（任意档位，受硬 deadline 限制）
        if ctx.user_move:
            um = ctx.user_move.replace("-", "").strip().lower()
            self._exec(
                "P14", lambda: P.p14_user_move(self.sess, ctx, dl),
                key_pos=ctx.pos,
                spec={"move": um, "depth": int(cfg.get("probe.quality_depth", 14))},
            )

        chain = build_chain(
            self.results, skipped=self.skipped,
            engine_version=self.sess.engine_id or "",
            budget_limit_ms=budget_ms, used_ms=self.used_ms,
            hash_mb=self.sess.hash_mb,
        )
        return RunResult(
            chain=chain, results=list(self.results), context=ctx, run_id=rid,
            log_dir=str(self.log_dir) if self.log_dir else None,
        )

    # ------------------------------------------------------------------ 阶段 1
    def _run_p1(self, dl: float) -> None:
        ctx = self.ctx
        assert ctx is not None
        cands: list[str] = []
        for ln in ctx.main.lines[:3]:
            pv = ln.get("pv") or []
            if pv and pv[0] not in cands:
                cands.append(pv[0])
        # P1 的深算侧来自主分析（多线程 movetime 可能抖动）→ 不做跨局缓存
        self._exec("P1", lambda: P.p1_shallow_deep(self.sess, ctx, dl))

    # ------------------------------------------------------------------ 阶段 2
    def _run_mid(self, dl: float, lvl: str, ctx: ProbeContext) -> None:
        cfg = self.cfg
        depth = int(cfg.get("probe.depth", 12))
        qdepth = int(cfg.get("probe.quality_depth", 14))
        p3_depth = int(cfg.get("probe.depth", 12))

        flipped = ctx.pos.copy()
        flipped.side = opposite(ctx.pos.side)
        can_flip = (not ctx.in_check) and not validate_position(flipped)

        # ---- P3 停一手威胁
        res_p3: ProbeResult | None = None
        r_p3 = self._exec(
            "P3", lambda: P.p3_stop_one(self.sess, ctx, dl),
            key_pos=flipped if can_flip else ctx.pos,
            spec={"depth": p3_depth, "multipv": 3},
        )
        res_p3 = r_p3[0] if r_p3 else None
        ctx.state["P3"] = res_p3
        if (res_p3 is not None and res_p3.status == "skipped"
                and res_p3.skipped_reason in ("in_check", "illegal_position")):
            self._exec("P3'", lambda: P.p3_check_alt(self.sess, ctx, dl))

        # ---- P7 对方上一手质量
        opp_iccs = (ctx.move_opp or {}).get("iccs") if isinstance(ctx.move_opp, dict) else None
        has_hist = bool(ctx.history_known and ctx.prev_pos is not None and opp_iccs)
        r_p7 = self._exec(
            "P7", lambda: P.p7_opp_move_quality(self.sess, ctx, dl),
            key_pos=ctx.prev_pos if has_hist else None,
            key_moves=[opp_iccs] if has_hist else None,
            spec={"depth": qdepth, "move": opp_iccs} if has_hist else None,
        )
        res_p7 = r_p7[0] if r_p7 else None
        ctx.state["P7"] = res_p7

        # ---- P2 候选普查（P9 触发 / deep 必跑）
        res_p9 = next((r for r in self.results if r.probe == "P9"), None)
        gap_flag = bool(
            res_p9 is not None and res_p9.status == "ok"
            and (res_p9.measurement.get("over_threshold") or res_p9.measurement.get("sign_conflict"))
        )
        if lvl == "deep" or gap_flag:
            if self._soft_ok(250, force=(lvl == "deep")):
                mains = [ln["pv"][0] for ln in ctx.main.lines[:3] if ln.get("pv")]
                hang_sq = [h["square"] for h in ((ctx.hanging or {}).get("mine") or [])]
                self._exec(
                    "P2", lambda: P.p2_census(self.sess, ctx, dl),
                    key_pos=ctx.pos,
                    spec={
                        "depth": int(cfg.get("probe.census_depth", 12)),
                        "max": int(cfg.get("probe.census_max_moves", 8)),
                        "main": mains, "hanging": hang_sq,
                    },
                )
            else:
                self.skipped.append({"probe": "P2", "reason": "budget_exhausted"})
        else:
            self.skipped.append({"probe": "P2", "reason": "not_triggered"})

        # ---- P6 强制杀验证
        top = ctx.main.lines[0] if ctx.main.lines else None
        p3m = res_p3.measurement if (res_p3 is not None and res_p3.status == "ok") else {}
        p3_mate = p3m.get("mate")
        if p3_mate is None:
            for lb in (p3m.get("lines") or []):
                if lb.get("mate") is not None:
                    p3_mate = lb.get("mate")
                    break
        p3_score = p3m.get("score_red") if p3m.get("score_type") == "cp" else None
        main_type = top.get("score_type") if top else None
        main_red = top.get("score_red") if top else None
        main_mate = main_type == "mate"
        main_cp = main_red if main_type == "cp" else None

        target: Position | None = None
        label = ""
        cf = False
        caption: str | None = None
        hyp: str | None = None
        if can_flip and (p3_mate is not None or (p3_score is not None and p3_score <= -500)):
            target = flipped
            label = "停一手的假设局面"
            cf = True
            caption = P.P3_CAPTION
            hyp = "假如我方停一手，对方是否能在限定回合内强制成杀？"
        elif lvl == "deep" or main_mate or (main_cp is not None and main_cp >= 500):
            target = ctx.pos
            label = "当前局面"
            cf = False
            caption = None
            hyp = None
        if target is not None:
            plies = int(cfg.get("probe.mate_search.plies", 5))
            mt = int(cfg.get("probe.mate_search.movetime_ms", 1200))
            if self._soft_ok(mt + 100, force=(lvl == "deep")):
                self._exec(
                    "P6",
                    lambda: P.p6_mate_verify(
                        self.sess, ctx, dl, target=target, target_label=label,
                        counterfactual=cf, caption=caption, hypothesis=hyp,
                    ),
                    key_pos=target,
                    spec={"plies": plies, "movetime_ms": mt, "target": label},
                )
            else:
                self.skipped.append({"probe": "P6", "reason": "budget_exhausted"})
        else:
            self.skipped.append({"probe": "P6", "reason": "not_triggered"})

        # ---- P8 换序反事实（P7 判失误/大漏时触发）
        if (res_p7 is not None and res_p7.status == "ok"
                and res_p7.measurement.get("quality") in ("mistake", "blunder")):
            if self._soft_ok(200):
                best_opp = res_p7.measurement.get("best_iccs")
                self._exec(
                    "P8", lambda: P.p8_swap_counterfactual(self.sess, ctx, dl),
                    key_pos=ctx.prev_pos,
                    key_moves=[best_opp] if best_opp else None,
                    spec={"depth": depth, "best": best_opp},
                )
            else:
                self.skipped.append({"probe": "P8", "reason": "budget_exhausted"})
        else:
            reason = "history_unknown"
            if res_p7 is not None and res_p7.status == "ok":
                reason = "not_triggered"
            elif res_p7 is not None and res_p7.status != "skipped":
                reason = "not_triggered"
            elif res_p7 is not None and res_p7.skipped_reason != "history_unknown":
                reason = "not_triggered"
            self.skipped.append({"probe": "P8", "reason": reason})

        # ---- P5 删子消融（我方有被捉子 + 开关打开）
        hanging_mine = (ctx.hanging or {}).get("mine") or []
        if hanging_mine and cfg.get("probe.enable_ablation", True):
            tgt = hanging_mine[0]
            self._exec(
                "P5", lambda: P.p5_ablation(self.sess, ctx, dl),
                key_pos=ctx.pos, spec={"remove": [tgt["square"], tgt["piece"]]},
            )
        else:
            self._exec("P5", lambda: P.p5_ablation(self.sess, ctx, dl))

        # ---- P4 应手后对照
        best = ctx.main.bestmove or ((top.get("pv") or [None])[0] if top else None)
        if not best:
            self.skipped.append({"probe": "P4", "reason": "no_target"})
        elif not self._soft_ok(180, force=(lvl == "deep")):
            self.skipped.append({"probe": "P4", "reason": "budget_exhausted"})
        else:
            self._exec(
                "P4", lambda: P.p4_reply_exact(self.sess, ctx, dl),
                key_pos=ctx.pos, key_moves=[best],
                spec={"depth": depth, "move": best},
            )

        # ---- P12 规则判例倾向（完整历史）
        if ctx.history_known and ctx.history_start is not None and ctx.history_moves:
            hmoves = list(ctx.history_moves)
            self._exec(
                "P12", lambda: P.p12_rule_probe(self.sess, ctx, dl),
                key_pos=ctx.history_start, key_moves=hmoves,
                spec={"depth": qdepth, "plies": len(hmoves)},
            )
        else:
            self._exec("P12", lambda: P.p12_rule_probe(self.sess, ctx, dl))

    # ------------------------------------------------------------------ 调度
    def _soft_ok(self, cost_ms: int, force: bool = False) -> bool:
        if time.monotonic() >= self.hard_deadline:
            return False
        if force:
            return True
        return self.used_ms + int(cost_ms) <= self.budget_limit_ms

    def _exec(
        self,
        probe: str,
        fn: Callable[[], ProbeResult | list[ProbeResult]],
        *,
        key_pos: Position | None = None,
        key_moves: list[str] | None = None,
        spec: dict[str, Any] | None = None,
    ) -> list[ProbeResult]:
        if self.cancel_event is not None and self.cancel_event.is_set():
            return self._skip_now(probe, "cancelled")
        if time.monotonic() >= self.hard_deadline:
            return self._skip_now(probe, "budget_exhausted")

        cache_key: str | None = None
        if key_pos is not None and self.cache is not None:
            try:
                ekey = self.sess.fen_key(key_pos, key_moves)
            except Exception:
                ekey = None
            if ekey:
                cache_key = self.cache.make_key(
                    ekey, probe, spec or {}, threads=1,
                    engine_version=self.sess.engine_id or "",
                )
                hit = self.cache.get(cache_key)
                if hit is not None:
                    items = []
                    for d in hit:
                        r = ProbeResult.from_dict(d)
                        r.from_cache = True
                        r.elapsed_ms = 0
                        items.append(r)
                    self._accept(items, log=False)
                    return items

        t0 = time.monotonic()
        try:
            raw = fn()
        except BudgetOut:
            elapsed = int((time.monotonic() - t0) * 1000)
            self.used_ms += elapsed
            return self._skip_now(probe, "budget_exhausted", elapsed=elapsed)
        except EngineError as exc:
            elapsed = int((time.monotonic() - t0) * 1000)
            self.used_ms += elapsed
            r = ProbeResult(
                probe=probe, status="error", error=exc.code,
                skipped_reason=f"engine_error:{exc.code}",
                conclusion=f"引擎错误 {exc.code}：{exc.message}",
                elapsed_ms=elapsed, inexact=True,
            )
            self._accept([r], log=True)
            return [r]
        elapsed = int((time.monotonic() - t0) * 1000)

        items = list(raw) if isinstance(raw, list) else [raw]
        if not items:
            items = [ProbeResult(probe=probe, status="skipped", skipped_reason="no_result")]
        for r in items:
            if r.status in ("ok", "aborted"):
                r.elapsed_ms = elapsed if len(items) == 1 else max(1, elapsed // len(items))
            else:
                r.elapsed_ms = r.elapsed_ms or elapsed
            self.used_ms += r.elapsed_ms
        if cache_key and all(r.status == "ok" for r in items):
            self.cache.put(cache_key, items)
        self._accept(items, log=True)
        return items

    def _skip_now(self, probe: str, reason: str, elapsed: int = 0) -> list[ProbeResult]:
        r = ProbeResult(
            probe=probe, status="skipped", verdict="inconclusive",
            skipped_reason=reason, elapsed_ms=elapsed, from_cache=False,
        )
        self._accept([r], log=False)
        return [r]

    def _accept(self, items: list[ProbeResult], log: bool = True) -> list[ProbeResult]:
        for r in items:
            if r.status in ("ok", "aborted"):
                r.step_id = f"S{len(self.results) + 1}"
                self.results.append(r)
                if log and self.log_dir is not None:
                    self._write_log(r)
                if self.on_step is not None:
                    try:
                        self.on_step(step_from_result(r, r.step_id))
                    except Exception:
                        pass
            else:
                if r.status == "error":
                    reason = f"engine_error:{r.error}" if r.error else "engine_error"
                else:
                    reason = r.skipped_reason or "skipped"
                self.skipped.append({"probe": r.probe, "reason": reason})
        return items

    def _write_log(self, r: ProbeResult) -> None:
        if self.log_dir is None:
            return
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            safe = re.sub(r"[^A-Za-z0-9_]+", "_", r.probe or "P") or "P"
            path = self.log_dir / f"{r.step_id}_{safe}.txt"
            lines = [
                f"# probe: {r.probe} -> {r.step_id}",
                f"# engine: {self.sess.engine_id}",
                f"# at: {time.strftime('%Y-%m-%dT%H:%M:%S')}",
                f"# probe_fen: {r.probe_fen or ''}",
                f"# verdict: {r.verdict}",
                f"# elapsed_ms: {r.elapsed_ms}",
                f"# counterfactual: {r.is_counterfactual} {r.counterfactual_caption or ''}",
                f"# conclusion: {r.conclusion}",
                f"# measurement: {json.dumps(r.measurement, ensure_ascii=False, default=str)}",
                "## commands (>>> = sent)",
            ]
            lines += [f">>> {c}" for c in r.commands]
            lines.append("## raw output (<<< = engine)")
            lines += [f"<<< {ln}" for ln in r.raw_lines]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass

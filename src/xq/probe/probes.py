"""白箱探针库 P0–P14（受控对照实验，不是“读引擎的心”）。

每支探针返回 ProbeResult：命令序列可重放（R5）、测量值可核对、结论只描述测量值本身
（caveats 标注诚实性边界，见 v3.0 §7.5）。所有搜索均走 ProbeSession（Threads=1 + 冷 TT）。
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any

from ..config import Config
from ..core.attacks import PIECE_VALUE, checkers_of, piece_name
from ..core.board import Position, opposite
from ..core.legal import apply_move, gives_check, is_legal_move, legal_moves
from ..core.notation import move_to_cn
from ..core.rules import validate_position
from ..engine import AnalysisResult, cap_supported
from .session import ProbeSession

SHALLOW_STABLE = 25


class BudgetOut(Exception):
    """探针级 deadline 已到（由编排器转成 skipped/budget_exhausted）。"""


@dataclass
class ProbeResult:
    probe: str
    status: str = "ok"  # ok | skipped | aborted | error
    verdict: str = "inconclusive"  # confirmed | refuted | inconclusive | aborted | unsupported
    title: str = ""
    hypothesis: str = ""
    conclusion: str = ""
    measurement: dict[str, Any] = field(default_factory=dict)
    commands: list[str] = field(default_factory=list)
    raw_lines: list[str] = field(default_factory=list)
    probe_fen: str | None = None
    elapsed_ms: int = 0
    is_counterfactual: bool = False
    counterfactual_caption: str | None = None
    caveats: list[str] = field(default_factory=list)
    skipped_reason: str | None = None
    inexact: bool = False
    step_id: str | None = None
    error: str | None = None
    from_cache: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "ProbeResult":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class ProbeContext:
    pos: Position
    main: AnalysisResult
    my_side: str
    cfg: Config
    caps: dict[str, Any] = field(default_factory=dict)
    level: str = "standard"
    prev_pos: Position | None = None
    move_opp: dict[str, Any] | None = None
    history_known: bool = False
    history_start: Position | None = None
    history_moves: list[str] = field(default_factory=list)
    user_move: str | None = None
    hanging: dict[str, Any] | None = None
    in_check: bool = False
    checkers: list[str] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)


# ----------------------------------------------------------------- 通用小工具
def _skipped(probe: str, reason: str, title: str = "", hypothesis: str = "") -> ProbeResult:
    return ProbeResult(
        probe=probe, status="skipped", verdict="inconclusive", skipped_reason=reason,
        title=title, hypothesis=hypothesis,
    )


def _aborted(
    probe: str, title: str, hypothesis: str, commands: list[str], raw_lines: list[str],
    measurement: dict[str, Any] | None = None, probe_fen: str | None = None,
    counterfactual: bool = False, caption: str | None = None,
) -> ProbeResult:
    return ProbeResult(
        probe=probe, status="aborted", verdict="aborted", title=title, hypothesis=hypothesis,
        commands=commands, raw_lines=raw_lines, measurement=measurement or {},
        probe_fen=probe_fen, is_counterfactual=counterfactual, counterfactual_caption=caption,
        inexact=True, error="E304",
        conclusion="该实验未在时限内完成或被取消，结论标为未证实（未完成数据不作为结论）。",
        caveats=["实验未完成（E304）：超时或被取消，未完成数据不作为结论"],
    )


def _timeout(deadline: float | None, max_s: float) -> float:
    if deadline is None:
        return max_s
    rem = deadline - time.monotonic()
    if rem <= 0.15:
        raise BudgetOut()
    return min(max_s, rem)


def _search(sess: ProbeSession, pos: Position, deadline: float | None, max_s: float, **kw: Any) -> AnalysisResult:
    return sess.search(pos, timeout_s=_timeout(deadline, max_s), **kw)


def _cn(pos: Position, iccs: str | None) -> str:
    if not iccs:
        return "—"
    try:
        return move_to_cn(pos, iccs)
    except Exception:
        return iccs


def score_text(score_type: str | None, score_red: int | None) -> str:
    if score_red is None:
        return "无分数"
    if score_type == "mate":
        side = "红方" if score_red > 0 else "黑方"
        return f"{side}可在 {abs(score_red)} 回合内成杀"
    return f"红方 {score_red:+d} 分" if score_red != 0 else "红方 0 分"


def _side_cn(side: str) -> str:
    return "红方" if side == "w" else "黑方"


# ----------------------------------------------------------------- P0 静态基线
P0_TITLE = "先看不算棋时的静态形势"
P0_HYP = "当前局面在不搜索的情况下，红方形势如何？"


def p0_static(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    if not cap_supported(ctx.caps, "static_eval"):
        return _skipped("P0", "unsupported", P0_TITLE, P0_HYP)
    if ctx.in_check:
        return _skipped("P0", "in_check", P0_TITLE, P0_HYP)
    _timeout(deadline, 5.0)
    ev, lines, sent, _ = sess.eval(ctx.pos)
    res = ProbeResult(
        probe="P0", title=P0_TITLE, hypothesis=P0_HYP, commands=sent,
        raw_lines=lines, probe_fen=ctx.pos.to_fen(),
    )
    if ev["in_check"] or not ev["available"]:
        res.status, res.skipped_reason = "skipped", "in_check"
        return res
    s, f, b = ev["static_red_cp"], ev["final_red_cp"], ev["used_bucket"]
    res.measurement = {
        "static_red_cp": s, "final_red_cp": f, "used_bucket": b, "raw_line": ev["final_line"],
    }
    res.verdict = "confirmed"
    res.conclusion = (
        f"不计搜索的静态评估为红方 {s:+d} 分（约 {s / 100:+.2f} 兵）；"
        f"网络缩放后的最终静态分为红方 {f:+d} 分（网络在第 {b} 个分桶上给出的评估）。"
    )
    return res


# ----------------------------------------------------------------- P9 战术含量
P9_TITLE = "表面形势与算下去的落差"
P9_HYP = "静态分与深度搜索分是否一致？不一致说明有战术。"


def p9_tactical_gap(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    p0 = ctx.state.get("P0")
    top = ctx.main.lines[0] if ctx.main.lines else None
    if p0 is None or p0.status != "ok" or "static_red_cp" not in p0.measurement or top is None:
        reason = "in_check" if ctx.in_check else "p0_unavailable"
        return _skipped("P9", reason, P9_TITLE, P9_HYP)
    static = int(p0.measurement["static_red_cp"])
    deep_type = top.get("score_type")
    deep = top.get("score_red")
    threshold = int(ctx.cfg.get("probe.tactical_gap_threshold", 120))
    res = ProbeResult(probe="P9", title=P9_TITLE, hypothesis=P9_HYP,
                      commands=["(由 P0 静态评估与主分析深度搜索计算，无额外命令)"],
                      probe_fen=ctx.pos.to_fen(), verdict="confirmed")
    sign_conflict = bool(
        deep_type == "cp" and deep is not None and deep != 0 and static != 0
        and (deep > 0) != (static > 0)
    )
    if deep_type == "mate":
        gap = None
        over = True
        mate_txt = score_text("mate", deep)
        conclusion = (
            f"静态评估只有红方 {static:+d} 分，而深算显示{mate_txt}：表面平静，算下去有直接战术。"
        )
    else:
        gap = int(deep) - static
        over = abs(gap) >= threshold
        if over:
            conclusion = (
                f"深算 {deep:+d} 分与静态 {static:+d} 分相差 {gap:+d} 分（绝对值达到阈值 {threshold}），"
                f"说明表面形势与算下去不一样，局面里有隐藏战术。"
            )
        else:
            conclusion = (
                f"深算 {deep:+d} 分与静态 {static:+d} 分相差 {gap:+d} 分（绝对值小于阈值 {threshold}），"
                f"静态形势与深算基本一致，没有明显隐藏战术。"
            )
    res.measurement = {
        "static_red_cp": static, "deep_red_cp": deep if deep_type == "cp" else None,
        "deep_score_type": deep_type, "deep_score_red": deep, "tactical_gap": gap,
        "threshold": threshold, "over_threshold": over, "sign_conflict": sign_conflict,
        "deep_depth": top.get("depth"),
    }
    if sign_conflict:
        res.caveats.append("表面与实算不一致：静态分与深算分符号相反")
        conclusion += " 注意：静态分与深算分符号相反（表面与实算不一致）。"
    res.conclusion = conclusion
    return res


# ----------------------------------------------------------------- P10 搜索轨迹
P10_TITLE = "引擎的思考轨迹"
P10_HYP = "引擎是从第几层开始锁定首选的？"


def p10_trajectory(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    traj = ctx.main.trajectory or []
    pts = [t for t in traj if int(t.get("multipv") or 1) == 1]
    measured = [t for t in pts if not t.get("reused") and t.get("bound") is None]
    if not measured:
        return _skipped("P10", "no_trajectory", P10_TITLE, P10_HYP)
    switches: list[dict[str, Any]] = []
    prev_pv0: str | None = None
    for t in measured:
        pv = t.get("pv") or []
        pv0 = pv[0] if pv else None
        if prev_pv0 is not None and pv0 is not None and pv0 != prev_pv0:
            switches.append({
                "depth": t["depth"], "from": prev_pv0, "to": pv0,
                "from_cn": _cn(ctx.pos, prev_pv0), "to_cn": _cn(ctx.pos, pv0),
            })
        if pv0 is not None:
            prev_pv0 = pv0
    final = measured[-1]
    final_pv0 = (final.get("pv") or [None])[0]
    final_cn = _cn(ctx.pos, final_pv0)
    final_depth = int(final["depth"])
    seldepth = int(final.get("seldepth") or final_depth)
    reused_n = sum(1 for t in pts if t.get("reused"))
    inexact_n = sum(1 for t in pts if t.get("inexact"))

    if not switches:
        conclusion = f"从第 1 层到第 {final_depth} 层，主变首着一直是 {final_cn}，没有改选，首选稳定。"
    elif len(switches) == 1:
        sw = switches[0]
        conclusion = (
            f"引擎在第 {sw['depth']} 层从 {sw['from_cn']} 改选 {sw['to_cn']}，"
            f"之后到第 {final_depth} 层未再改变，说明首选很稳定。"
        )
    else:
        chain_txt = "、".join(f"第 {s['depth']} 层从 {s['from_cn']} 改选 {s['to_cn']}" for s in switches)
        conclusion = f"引擎{chain_txt}，到第 {final_depth} 层最终锁定 {final_cn}。"
    caveats = ["主分析为多线程，分数可能有小幅抖动"]
    inexact = inexact_n > 0 or bool(ctx.main.aborted)
    if inexact:
        conclusion += "（主分析被中断或含未完成数据，轨迹不完整。）"
        caveats.append("含未完成数据，不能作为已证实依据")
    res = ProbeResult(
        probe="P10", title=P10_TITLE, hypothesis=P10_HYP, verdict="inconclusive" if inexact else "confirmed",
        conclusion=conclusion, caveats=caveats, probe_fen=ctx.pos.to_fen(),
        commands=["(从主分析 info 流挖掘，无额外命令)"], inexact=inexact,
        measurement={
            "switch_depths": switches, "final_depth": final_depth, "seldepth": seldepth,
            "seldepth_gap": seldepth - final_depth, "final_best_iccs": final_pv0,
            "final_best_cn": final_cn if final_pv0 else None, "points": len(measured),
            "reused_points": reused_n, "inexact_points": inexact_n,
            "final_score_type": final.get("score_type"), "final_score_red": final.get("score_red"),
        },
    )
    if reused_n:
        res.caveats.append("轨迹中含复用行（按 (depth,multipv) 去重后保留为参考，不作确认依据）")
    return res


# ----------------------------------------------------------------- P11 引擎预期应手
P11_TITLE = "引擎预期的对方应手"
P11_HYP = "引擎预计对方下一步最可能走什么？"


def p11_ponder(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    bm, pm = ctx.main.bestmove, ctx.main.ponder
    if bm is None and not ctx.main.lines:
        return _skipped("P11", "no_legal_moves", P11_TITLE, P11_HYP)
    res = ProbeResult(
        probe="P11", title=P11_TITLE, hypothesis=P11_HYP,
        commands=["(从主分析 bestmove 的 ponder 字段读取，无额外命令)"],
        probe_fen=ctx.pos.to_fen(),
    )
    if not pm:
        res.verdict = "inconclusive"
        res.measurement = {"bestmove": bm, "ponder": None, "ponder_cn": None}
        res.conclusion = "主分析没有给出引擎预期应手（ponder 为空），无法从这一项推断对方意图。"
        return res
    after = apply_move(ctx.pos, bm) if bm and is_legal_move(ctx.pos, bm) else None
    pm_cn = _cn(after, pm) if after is not None else pm
    pm_legal = bool(after is not None and is_legal_move(after, pm))
    pv1 = None
    if ctx.main.lines and len(ctx.main.lines[0].get("pv") or []) >= 2:
        pv1 = ctx.main.lines[0]["pv"][1]
    res.verdict = "confirmed"
    res.measurement = {
        "bestmove": bm, "ponder": pm, "ponder_cn": pm_cn, "ponder_legal": pm_legal,
        "matches_pv1": bool(pv1 == pm), "pv1": pv1,
    }
    res.conclusion = (
        f"引擎给出的对方预期应手是 {pm_cn}（主分析 bestmove 的 ponder 字段，"
        f"{'与主变第二手一致' if pv1 == pm else '与主变第二手不同'}；可能取自置换表，仅作意图线索）。"
    )
    res.caveats = ["ponder 可能来自置换表提取，仅作对方意图线索，不是对方必然走法"]
    return res


# ----------------------------------------------------------------- P13 将军事实
P13_TITLE = "当前是否被将军（引擎 d 与规则层双源核对）"
P13_HYP = "走子方是否正被将军？引擎 `d` 输出的将军子与规则层计算是否一致？"


def p13_checkers(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    rule_checkers = sorted(checkers_of(ctx.pos))
    d_supported = cap_supported(ctx.caps, "d_fields")
    res = ProbeResult(probe="P13", title=P13_TITLE, hypothesis=P13_HYP,
                      probe_fen=ctx.pos.to_fen())
    if d_supported:
        _timeout(deadline, 5.0)
        d, lines, sent, _ = sess.d(ctx.pos)
        engine_checkers = sorted(d.get("checkers") or [])
        res.commands = sent
        res.raw_lines = lines
        agree = engine_checkers == rule_checkers
    else:
        engine_checkers = None
        res.commands = ["(引擎 d 命令不可用，由规则层计算，无额外命令)"]
        agree = True
        res.caveats.append("能力探测不支持 d 字段，仅用规则层计算将军子")
    res.measurement = {
        "engine_checkers": engine_checkers, "rule_checkers": rule_checkers,
        "agree": agree, "in_check": bool(rule_checkers),
    }
    if not agree:
        res.verdict = "refuted"
        res.measurement["error"] = "E205"
        res.error = "E205"
        res.caveats.append("引擎与规则层的将军判定不一致（E205），识别可能有误，请核对棋盘")
        res.conclusion = (
            f"引擎 `d` 报告将军子为 {engine_checkers or '无'}，规则层计算为 {rule_checkers or '无'}，"
            f"两者不一致（E205）：识别可能有误，请核对棋盘。"
        )
    else:
        res.verdict = "confirmed"
        if rule_checkers:
            src = "引擎 `d` 与规则层一致" if d_supported else "规则层计算（引擎 d 不可用）"
            res.conclusion = (
                f"{src}：走子方（{_side_cn(ctx.pos.side)}）正被位于 {', '.join(rule_checkers)} 的棋子将军。"
            )
        else:
            src = "引擎 `d` 与规则层一致" if d_supported else "规则层计算（引擎 d 不可用）"
            res.conclusion = f"{src}：走子方（{_side_cn(ctx.pos.side)}）当前没有被将军。"
    return res


# ----------------------------------------------------------------- P3 停一手威胁
P3_TITLE = "假如我方停一手，对方会走什么"
P3_HYP = "如果我方把走子权让给对方，对方下一手的计划是什么？"
P3_CAPTION = "假如我方不走棋，把走子权让给对方"


def p3_stop_one(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    if ctx.in_check:
        return _skipped("P3", "in_check", P3_TITLE, P3_HYP)
    flipped = ctx.pos.copy()
    flipped.side = opposite(ctx.pos.side)
    problems = validate_position(flipped)
    if problems:
        r = _skipped("P3", "illegal_position", P3_TITLE, P3_HYP)
        r.error = "E306"
        return r
    depth = int(ctx.cfg.get("probe.depth", 12))
    res = _search(sess, flipped, deadline, 8.0, depth=depth, multipv=3)
    if res.aborted or not res.lines:
        return _aborted("P3", P3_TITLE, P3_HYP, res.commands, res.raw_lines,
                        probe_fen=flipped.to_fen(), counterfactual=True, caption=P3_CAPTION)
    top = res.lines[0]
    best = (top.get("pv") or [None])[0] or res.bestmove
    best_cn = _cn(flipped, best)
    line_briefs = []
    for i, ln in enumerate(res.lines[:3]):
        m = (ln.get("pv") or [None])[0]
        line_briefs.append({
            "rank": i + 1, "iccs": m, "cn": _cn(flipped, m) if m else None,
            "score_type": ln["score_type"], "score_red": ln["score_red"],
            "mate": ln["score_red"] if ln["score_type"] == "mate" else None,
            "depth": ln["depth"],
        })
    others = [
        f"{lb['cn']}（{score_text(lb['score_type'], lb['score_red'])}）"
        for lb in line_briefs[1:] if lb.get("cn")
    ]
    top_txt = score_text(top["score_type"], top["score_red"])
    conclusion = f"假如我方不走棋、把走子权让给对方，引擎给出的对方首选是 {best_cn}，此时{top_txt}"
    if others:
        conclusion += "；其他候选：" + "、".join(others)
    conclusion += "。"
    return ProbeResult(
        probe="P3", title=P3_TITLE, hypothesis=P3_HYP, verdict="confirmed",
        conclusion=conclusion,
        measurement={
            "best_iccs": best, "best_cn": best_cn, "score_type": top["score_type"],
            "score_red": top["score_red"],
            "mate": top["score_red"] if top["score_type"] == "mate" else None,
            "lines": line_briefs, "depth": top["depth"],
        },
        commands=res.commands, raw_lines=res.raw_lines, probe_fen=flipped.to_fen(),
        is_counterfactual=True, counterfactual_caption=P3_CAPTION,
        caveats=["反事实局面：真实对局中我方必须走棋"],
    )


# ----------------------------------------------------------------- P3' 被将军时的替代
P3A_TITLE = "我方正被将军：从主变看对方应手"
P3A_HYP = "我方正被将军时，主分析主变给出的对方应手是什么？"


def p3_check_alt(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    top = ctx.main.lines[0] if ctx.main.lines else None
    pv = (top or {}).get("pv") or []
    if top is None or len(pv) < 2:
        return _skipped("P3'", "no_target", P3A_TITLE, P3A_HYP)
    our, reply = pv[0], pv[1]
    our_cn = _cn(ctx.pos, our)
    after = apply_move(ctx.pos, our) if is_legal_move(ctx.pos, our) else None
    reply_cn = _cn(after, reply) if after is not None else reply
    return ProbeResult(
        probe="P3'", title=P3A_TITLE, hypothesis=P3A_HYP, verdict="confirmed",
        conclusion=(
            f"我方正被将军，停一手实验不合法；主分析主变显示我方走 {our_cn} 后，"
            f"对方应手是 {reply_cn}（当前{score_text(top['score_type'], top['score_red'])}）。"
        ),
        measurement={
            "best_iccs": reply, "best_cn": reply_cn, "our_iccs": our, "our_cn": our_cn,
            "score_type": top["score_type"], "score_red": top["score_red"], "source": "main.pv[1]",
        },
        commands=["(由主分析主变 pv[1] 推得，无额外命令)"],
        probe_fen=ctx.pos.to_fen(),
        caveats=["我方正被将军，停一手实验不合法，这里用主分析主变的第二手作为对方应手参考（免费近似）"],
    )


# ----------------------------------------------------------------- P1 深浅对照
def p1_shallow_deep(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> list[ProbeResult]:
    shallow_depth = int(ctx.cfg.get("probe.shallow_depth", 1))
    threshold = int(ctx.cfg.get("probe.trap_delta_threshold", 80))
    out: list[ProbeResult] = []
    top_lines = ctx.main.lines[:3]
    best_line = ctx.main.lines[0] if ctx.main.lines else None
    for idx, line in enumerate(top_lines):
        pv = line.get("pv") or []
        m = pv[0] if pv else None
        title = f"浅算与深算对照：{_cn(ctx.pos, m)}"
        hyp = f"{_cn(ctx.pos, m)} 这步看起来自然，浅算与深算给出的分数是否一致？"
        if not m or not is_legal_move(ctx.pos, m):
            continue
        res = _search(sess, ctx.pos, deadline, 8.0, depth=shallow_depth, searchmoves=[m], multipv=1)
        if res.aborted or not res.lines:
            out.append(_aborted("P1", title, hyp, res.commands, res.raw_lines, probe_fen=ctx.pos.to_fen()))
            continue
        sline = res.lines[0]
        s_type, s_red = sline["score_type"], sline["score_red"]
        d_type, d_red, d_depth = line["score_type"], line["score_red"], line["depth"]
        cn = _cn(ctx.pos, m)
        delta: int | None = None
        trap = False
        if s_type == "cp" and d_type == "cp" and s_red is not None and d_red is not None:
            delta = int(d_red) - int(s_red)
            trap = delta <= -threshold
            if trap:
                concl = (
                    f"浅算 {s_red:+d} 分、深算 {d_red:+d} 分，落差 {delta:+d} 分（≤ -{threshold}），"
                    f"说明这步有战术陷阱：浅看不错，算下去要吃亏。"
                )
            elif abs(delta) < SHALLOW_STABLE:
                concl = (
                    f"浅算 {s_red:+d} 分、深算 {d_red:+d} 分，落差 {delta:+d} 分，"
                    f"两者接近，这一步比较平稳。"
                )
            else:
                concl = (
                    f"浅算 {s_red:+d} 分、深算 {d_red:+d} 分，落差 {delta:+d} 分"
                    f"（未达陷阱阈值 {threshold}），属于正常搜索修正。"
                )
        else:
            concl = (
                f"浅算为{score_text(s_type, s_red)}，深算为{score_text(d_type, d_red)}；"
                f"含成杀分数，不做分差判定。"
            )
        if best_line is not None and idx > 0 and d_type == "cp" and best_line["score_type"] == "cp":
            deficit = int(best_line["score_red"]) - int(d_red)
            concl += f"；它比引擎首选低 {deficit} 分"
        out.append(ProbeResult(
            probe="P1", title=title, hypothesis=hyp, verdict="confirmed", conclusion=concl,
            measurement={
                "iccs": m, "cn": cn, "rank": idx + 1, "shallow_depth": shallow_depth,
                "shallow_score_type": s_type, "shallow_red": s_red,
                "deep_score_type": d_type, "deep_red": d_red, "deep_depth": d_depth,
                "delta": delta, "threshold": threshold, "trap": trap,
            },
            commands=res.commands, raw_lines=res.raw_lines, probe_fen=ctx.pos.to_fen(),
            caveats=["浅算只有 1 层，落差受搜索深度影响；|落差| 小于 25 分时视为平稳"],
        ))
    if not out:
        return [_skipped("P1", "no_target", "浅算与深算对照", "主分析没有可用的候选着法")]
    return out


# ----------------------------------------------------------------- P2 候选普查
P2_TITLE = "候选普查：把自然着法放在同一组里比较"
P2_HYP = "除了引擎首选，其他看起来自然的着法差多少？"


def _natural_candidates(ctx: ProbeContext, exclude: set[str], limit: int = 6) -> list[str]:
    pos = ctx.pos
    hanging_squares = {h["square"] for h in (ctx.hanging or {}).get("mine", [])}
    scored: list[tuple[int, str]] = []
    for m in legal_moves(pos):
        if m in exclude:
            continue
        src, dst = m[:2], m[2:]
        victim = pos.get(dst)
        score = 0
        if victim:
            score += max(40, PIECE_VALUE[victim.upper()])
        if gives_check(pos, m):
            score += 60
        if src in hanging_squares:
            score += 30
        if score > 0:
            scored.append((score, m))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [m for _, m in scored[:limit]]


def p2_census(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    depth = int(ctx.cfg.get("probe.census_depth", 12))
    max_moves = int(ctx.cfg.get("probe.census_max_moves", 8))
    moves: list[str] = []
    for ln in ctx.main.lines[:3]:
        pv = ln.get("pv") or []
        if pv and is_legal_move(ctx.pos, pv[0]) and pv[0] not in moves:
            moves.append(pv[0])
    k_cap = min(6, max_moves)
    for m in _natural_candidates(ctx, exclude=set(moves)):
        if len(moves) >= k_cap:
            break
        moves.append(m)
    if len(moves) < 2:
        return _skipped("P2", "no_target", P2_TITLE, P2_HYP)
    k = len(moves)
    res = _search(sess, ctx.pos, deadline, 12.0, depth=depth, multipv=k, searchmoves=moves)
    if res.aborted or not res.lines:
        return _aborted("P2", P2_TITLE, P2_HYP, res.commands, res.raw_lines, probe_fen=ctx.pos.to_fen())
    cands: list[dict[str, Any]] = []
    for ln in res.lines:
        m = (ln.get("pv") or [None])[0]
        if m not in moves:
            m = res.bestmove if res.bestmove in moves else m
        cands.append({
            "iccs": m, "cn": _cn(ctx.pos, m), "score_type": ln["score_type"],
            "score_red": ln["score_red"], "wdl_red": ln.get("wdl_red"), "depth": ln["depth"],
        })
    top = cands[0] if cands else None
    for c in cands:
        if top and c["score_type"] == "cp" and top["score_type"] == "cp":
            c["delta_vs_best"] = int(top["score_red"]) - int(c["score_red"])
        else:
            c["delta_vs_best"] = None
    if top:
        parts = [f"{top['cn']} 最高（{score_text(top['score_type'], top['score_red'])}）"]
        for c in cands[1:]:
            if c.get("delta_vs_best") is not None:
                parts.append(f"{c['cn']} 落后 {c['delta_vs_best']} 分" if c["delta_vs_best"] > 0
                             else f"{c['cn']} 与首选持平")
            else:
                parts.append(f"{c['cn']}（{score_text(c['score_type'], c['score_red'])}）")
        conclusion = f"同一组 {depth} 层对照搜索（共 {k} 个候选）：" + "，".join(parts) + "。"
    else:
        conclusion = "引擎没有返回候选分数。"
    return ProbeResult(
        probe="P2", title=P2_TITLE, hypothesis=P2_HYP, verdict="confirmed", conclusion=conclusion,
        measurement={"depth": depth, "k": k, "candidates": cands},
        commands=res.commands, raw_lines=res.raw_lines, probe_fen=ctx.pos.to_fen(),
        caveats=["MultiPV 会把搜索时间摊给多条线，分数与主分析深算可能有差异"],
    )


# ----------------------------------------------------------------- P4 应手后对照
P4_TITLE = "应手后对照：我方走完这一步，对方怎么应"
P4_HYP = "我方走引擎首选之后，对方的最佳应手是什么？"


def p4_reply_exact(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    top = ctx.main.lines[0] if ctx.main.lines else None
    if top is None:
        return _skipped("P4", "no_target", P4_TITLE, P4_HYP)
    best = ctx.main.bestmove or ((top.get("pv") or [None])[0])
    if not best or not is_legal_move(ctx.pos, best):
        return _skipped("P4", "no_target", P4_TITLE, P4_HYP)
    best_cn = _cn(ctx.pos, best)
    title = f"应手后对照：我方走 {best_cn} 之后，对方怎么应"
    depth = int(ctx.cfg.get("probe.depth", 12))
    res = _search(sess, ctx.pos, deadline, 10.0, depth=depth, moves=[best], multipv=1)
    after = apply_move(ctx.pos, best)
    if res.aborted or not res.lines:
        return _aborted("P4", title, P4_HYP, res.commands, res.raw_lines, probe_fen=after.to_fen())
    line = res.lines[0]
    opp_reply = (line.get("pv") or [None])[0]
    opp_cn = _cn(after, opp_reply)
    main_pv1 = top["pv"][1] if len(top.get("pv") or []) >= 2 else None
    agree = bool(opp_reply and opp_reply == main_pv1)
    return ProbeResult(
        probe="P4", title=title, hypothesis=P4_HYP, verdict="confirmed",
        conclusion=(
            f"我方走 {best_cn} 之后，单线程 {depth} 层搜索给出的对方最佳应手是 {opp_cn}，"
            f"此时{score_text(line['score_type'], line['score_red'])}"
            f"（与主分析主变第二手{'一致' if agree else '不同'}）。"
        ),
        measurement={
            "reply_iccs": best, "reply_cn": best_cn, "opp_best_iccs": opp_reply,
            "opp_best_cn": opp_cn, "score_type": line["score_type"],
            "score_red": line["score_red"], "depth": line["depth"],
            "pv": (line.get("pv") or [])[:6], "agrees_with_main_pv1": agree,
        },
        commands=res.commands, raw_lines=res.raw_lines, probe_fen=after.to_fen(),
        caveats=["主分析为多线程 movetime 搜索，与单线程固定深度搜索的分数可能有小幅差异"],
    )


# ----------------------------------------------------------------- P6 强制杀验证
P6_TITLE = "强制杀验证"
P6_HYP = "当前走子方是否能在限定回合内强制成杀？"


def p6_mate_verify(
    sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None, *,
    target: Position | None = None, target_label: str = "当前局面",
    counterfactual: bool = False, caption: str | None = None,
    hypothesis: str | None = None,
) -> ProbeResult:
    if not cap_supported(ctx.caps, "mate_semantics"):
        return _skipped("P6", "unsupported", P6_TITLE, P6_HYP)
    target = target or ctx.pos
    title = f"强制杀验证（{target_label}）"
    hyp = hypothesis or P6_HYP
    problems = validate_position(target)
    if problems:
        r = _skipped("P6", "illegal_position", title, hyp)
        r.error = "E306"
        return r
    plies = int(ctx.cfg.get("probe.mate_search.plies", 5))
    mt = int(ctx.cfg.get("probe.mate_search.movetime_ms", 1200))
    res = _search(sess, target, deadline, mt / 1000.0 + 1.5, mate=plies, movetime_ms=mt, multipv=1)
    if res.aborted or not res.lines:
        return _aborted("P6", title, hyp, res.commands, res.raw_lines,
                        measurement={"plies": plies, "movetime_ms": mt, "target_label": target_label},
                        probe_fen=target.to_fen(), counterfactual=counterfactual, caption=caption)
    top = res.lines[0]
    score_type, score_red = top["score_type"], top["score_red"]
    sign = 1 if target.side == "w" else -1
    mate_side = score_red * sign if score_type == "mate" and score_red is not None else None
    found = mate_side is not None
    mover_is_me = target.side == ctx.my_side
    res_measurement = {
        "target_label": target_label, "plies": plies, "movetime_ms": mt,
        "mate_found": found, "mate": mate_side,
        "mate_red": score_red if found else None,
        "score_type": score_type, "score_red": score_red, "depth": top["depth"],
        "pv": (top.get("pv") or [])[:6],
    }
    if not found:
        if counterfactual and not mover_is_me:
            concl = f"假如我方停一手，引擎在 {plies} 回合内没有找到对方的强制杀（不代表不存在）。"
        else:
            concl = f"引擎在 {plies} 回合内没有找到强制杀（不代表不存在更深的杀）。"
        return ProbeResult(
            probe="P6", title=title, hypothesis=hyp, verdict="inconclusive", conclusion=concl,
            measurement=res_measurement, commands=res.commands, raw_lines=res.raw_lines,
            probe_fen=target.to_fen(), is_counterfactual=counterfactual,
            counterfactual_caption=caption,
            caveats=[f"未证实 ≠ 不存在：未找到杀只说明引擎在 {plies} 回合内没找到"],
        )
    assert mate_side is not None
    if mate_side > 0:
        if counterfactual and not mover_is_me:
            concl = f"假如我方停一手，走子权交给对方后，对方可在 {mate_side} 回合内强制杀。"
        else:
            concl = f"引擎找到强制杀：当前走子方（{_side_cn(target.side)}）可在 {mate_side} 回合内成杀。"
    else:
        if mover_is_me:
            concl = f"引擎搜索显示当前走子方会被对方在 {abs(mate_side)} 回合内强制杀。"
        else:
            concl = f"假如我方停一手，对方走子后会反被其对手在 {abs(mate_side)} 回合内强制杀。"
    return ProbeResult(
        probe="P6", title=title, hypothesis=hyp, verdict="confirmed", conclusion=concl,
        measurement=res_measurement, commands=res.commands, raw_lines=res.raw_lines,
        probe_fen=target.to_fen(), is_counterfactual=counterfactual, counterfactual_caption=caption,
        caveats=[
            f"强制杀搜索上限 {plies} 回合、时限 {mt}ms",
            "固定时限搜索：观察到的 depth/普通分数可能随机器负载小幅波动，是否找到强制杀只取决于 mate_found",
        ],
    )


# ----------------------------------------------------------------- P7 对方上一手质量
P7_TITLE = "对方这一步的质量"
P7_HYP = "对方走的这步，与引擎在当时局面的第一选择相比差多少？"
QUALITY_TABLE = (
    (20, "best", "最优"), (60, "good", "好棋"), (150, "inaccuracy", "小失误"),
    (300, "mistake", "失误"), (10**9, "blunder", "大漏"),
)


def quality_of(loss: int) -> tuple[str, str]:
    for bound, key, cn in QUALITY_TABLE:
        if loss <= bound:
            return key, cn
    return "blunder", "大漏"


def p7_opp_move_quality(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    if not ctx.history_known or ctx.prev_pos is None or not ctx.move_opp or not ctx.move_opp.get("iccs"):
        return _skipped("P7", "history_unknown", P7_TITLE, P7_HYP)
    f_before = ctx.prev_pos
    opp_move = ctx.move_opp["iccs"]
    opp_side = f_before.side
    if not is_legal_move(f_before, opp_move):
        r = _skipped("P7", "illegal_move", P7_TITLE, P7_HYP)
        r.error = "E201"
        return r
    depth = int(ctx.cfg.get("probe.quality_depth", 14))
    res_best = _search(sess, f_before, deadline, 12.0, depth=depth, multipv=1)
    res_act = _search(sess, f_before, deadline, 12.0, depth=depth, multipv=1, searchmoves=[opp_move])
    cmds = list(res_best.commands) + list(res_act.commands)
    raw = list(res_best.raw_lines) + list(res_act.raw_lines)
    if res_best.aborted or res_act.aborted or not res_best.lines or not res_act.lines:
        return _aborted("P7", P7_TITLE, P7_HYP, cmds, raw, probe_fen=f_before.to_fen())
    bl, al = res_best.lines[0], res_act.lines[0]
    best_type, best_red = bl["score_type"], bl["score_red"]
    act_type, act_red = al["score_type"], al["score_red"]
    best_move = (bl.get("pv") or [None])[0] or res_best.bestmove
    best_cn = _cn(f_before, best_move)
    actual_cn = ctx.move_opp.get("cn") or _cn(f_before, opp_move)
    sign_opp = 1 if opp_side == "w" else -1
    if best_type == "cp" and act_type == "cp":
        loss = max(0, (int(best_red) - int(act_red)) * sign_opp)
    elif best_type == "mate" and best_red is not None and best_red * sign_opp > 0:
        if act_type == "mate" and act_red is not None and act_red * sign_opp > 0:
            loss = 0
        else:
            loss = 1000
    else:
        loss = 0
    q_key, q_cn = quality_of(loss)
    res = ProbeResult(
        probe="P7", title=P7_TITLE, hypothesis=P7_HYP, verdict="confirmed",
        conclusion=(
            f"在对方走子前的局面上，引擎 {depth} 层深算的第一选择是 {best_cn}"
            f"（{score_text(best_type, best_red)}），他实际走了 {actual_cn}"
            f"（{score_text(act_type, act_red)}）；换成对方视角少 {loss} 分，属于{q_cn}。"
        ),
        measurement={
            "best_iccs": best_move, "best_cn": best_cn, "best_score_type": best_type,
            "best_red": best_red, "actual_iccs": opp_move, "actual_cn": actual_cn,
            "actual_score_type": act_type, "actual_red": act_red, "cp_loss": loss,
            "quality": q_key, "quality_cn": q_cn, "depth": depth,
        },
        commands=cmds, raw_lines=raw, probe_fen=f_before.to_fen(),
        caveats=[f"固定 {depth} 层单线程搜索的分差，不等同于最终棋理评价"],
    )
    return res


# ----------------------------------------------------------------- P8 换序反事实
P8_TITLE = "换序反事实：假如对方当时改走引擎首选"


def p8_swap_counterfactual(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    p7 = ctx.state.get("P7")
    title = P8_TITLE
    if p7 is None or p7.status != "ok" or ctx.prev_pos is None:
        return _skipped("P8", "history_unknown", title, "如果对方当时走了引擎首选，局面会怎样？")
    m = p7.measurement
    f_before = ctx.prev_pos
    best_move = m.get("best_iccs")
    best_cn = m.get("best_cn")
    if not best_move or not is_legal_move(f_before, best_move):
        return _skipped("P8", "no_target", title, "如果对方当时走了引擎首选，局面会怎样？")
    title = f"换序反事实：假如对方改走 {best_cn}"
    hyp = f"如果对方当时走了引擎首选 {best_cn}，局面会怎样？"
    depth = int(ctx.cfg.get("probe.depth", 12))
    res = _search(sess, f_before, deadline, 10.0, depth=depth, moves=[best_move], multipv=1)
    cf_pos = apply_move(f_before, best_move)
    if res.aborted or not res.lines:
        return _aborted("P8", title, hyp, res.commands, res.raw_lines, probe_fen=cf_pos.to_fen(),
                        counterfactual=True, caption=f"假如对方当时改走引擎首选 {best_cn}")
    line = res.lines[0]
    top = ctx.main.lines[0] if ctx.main.lines else None
    actual_red = top["score_red"] if top else None
    actual_type = top["score_type"] if top else None
    conclusion = (
        f"假如对方当时改走引擎首选 {best_cn}，{depth} 层搜索给出的结果是"
        f"{score_text(line['score_type'], line['score_red'])}；实际走 {m.get('actual_cn')} 后，"
        f"主分析给出的结果是{score_text(actual_type, actual_red)}。"
    )
    return ProbeResult(
        probe="P8", title=title, hypothesis=hyp, verdict="confirmed", conclusion=conclusion,
        measurement={
            "engine_best_opp_iccs": best_move, "engine_best_opp_cn": best_cn,
            "actual_opp_iccs": m.get("actual_iccs"), "actual_opp_cn": m.get("actual_cn"),
            "score_type": line["score_type"], "score_red_if_best": line["score_red"],
            "actual_score_type": actual_type, "actual_score_red": actual_red,
            "depth": line["depth"], "pv": (line.get("pv") or [])[:6],
        },
        commands=res.commands, raw_lines=res.raw_lines, probe_fen=cf_pos.to_fen(),
        is_counterfactual=True, counterfactual_caption=f"假如对方当时改走引擎首选 {best_cn}",
        caveats=[f"反事实局面：对方实际走的是 {m.get('actual_cn')}"],
    )


# ----------------------------------------------------------------- P5 删子消融
P5_TITLE = "删子消融：这个子有多重要"


def p5_ablation(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    if not ctx.cfg.get("probe.enable_ablation", True):
        return _skipped("P5", "disabled", P5_TITLE, "假如把被捉的棋子拿掉，静态评估会差多少？")
    if not cap_supported(ctx.caps, "static_eval"):
        return _skipped("P5", "unsupported", P5_TITLE, "假如把被捉的棋子拿掉，静态评估会差多少？")
    p0 = ctx.state.get("P0")
    hanging = (ctx.hanging or {}).get("mine", [])
    if p0 is None or p0.status != "ok" or "static_red_cp" not in p0.measurement or not hanging:
        return _skipped("P5", "no_target", P5_TITLE, "假如把被捉的棋子拿掉，静态评估会差多少？")
    target = hanging[0]
    sq, piece = target["square"], target["piece"]
    if piece.upper() == "K":
        return _skipped("P5", "no_target", P5_TITLE, "假如把被捉的棋子拿掉，静态评估会差多少？")
    piece_cn = piece_name(piece)
    title = f"删子消融：假如拿掉我方的{piece_cn}"
    hyp = f"假如把我方的{piece_cn}（{sq}）从棋盘上拿掉，静态评估会差多少？"
    mod = ctx.pos.copy()
    mod.set(sq, None)
    problems = validate_position(mod)
    if problems:
        r = _skipped("P5", "illegal_position", title, hyp)
        r.error = "E306"
        return r
    _timeout(deadline, 5.0)
    ev, lines, sent, _ = sess.eval(mod)
    if ev["in_check"] or not ev["available"]:
        return _skipped("P5", "eval_unavailable", title, hyp)
    with_red = int(p0.measurement["static_red_cp"])
    without_red = int(ev["static_red_cp"])
    delta_red = with_red - without_red
    sign_my = 1 if ctx.my_side == "w" else -1
    delta_my = delta_red * sign_my
    attackers = "、".join(target.get("attackers") or []) or "对方棋子"
    conclusion = (
        f"我方的{piece_cn}在 {sq} 正被 {attackers} 攻击（{'有保护' if target.get('defended') else '无保护'}）。"
        f"假如把它拿掉，静态评估从红方 {with_red:+d} 分变为 {without_red:+d} 分："
        f"这个子在静态评估里约值 {abs(delta_my)} 分。"
    )
    return ProbeResult(
        probe="P5", title=title, hypothesis=hyp, verdict="confirmed", conclusion=conclusion,
        measurement={
            "removed_square": sq, "removed_piece": piece, "removed_piece_cn": piece_cn,
            "with_piece_red_cp": with_red, "without_piece_red_cp": without_red,
            "delta_red": delta_red, "delta_my_perspective": delta_my,
            "used_bucket": ev["used_bucket"], "attackers": target.get("attackers"),
            "defended": target.get("defended"),
        },
        commands=sent, raw_lines=lines, probe_fen=mod.to_fen(),
        is_counterfactual=True, counterfactual_caption=f"假如把我方的{piece_cn}（{sq}）从棋盘上拿掉",
        caveats=["假设性实验：真实对局中这个子仍在棋盘上", "静态评估对子力价值的估计会随局面缩放"],
    )


# ----------------------------------------------------------------- P12 规则判例倾向
P12_TITLE = "规则判例倾向（完整历史）"
P12_HYP = "带上完整对局历史后，引擎的分数是否已包含长将/长捉/60 回合等规则判断？"


def p12_rule_probe(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    if not ctx.cfg.get("probe.enable_rule_probe", True):
        return _skipped("P12", "disabled", P12_TITLE, P12_HYP)
    if not ctx.history_known or ctx.history_start is None or not ctx.history_moves:
        return _skipped("P12", "history_unknown", P12_TITLE, P12_HYP)
    walk = ctx.history_start.copy()
    for mv in ctx.history_moves:
        if not is_legal_move(walk, mv):
            return _skipped("P12", "illegal_history", P12_TITLE, P12_HYP)
        walk = apply_move(walk, mv)
    if walk.board_fen() != ctx.pos.board_fen() or walk.side != ctx.pos.side:
        return _skipped("P12", "history_mismatch", P12_TITLE, P12_HYP)
    depth = int(ctx.cfg.get("probe.quality_depth", 14))
    moves = list(ctx.history_moves)
    res = _search(sess, ctx.history_start, deadline, 12.0, depth=depth, moves=moves, multipv=1)
    if res.aborted or not res.lines:
        return _aborted("P12", P12_TITLE, P12_HYP, res.commands, res.raw_lines, probe_fen=ctx.pos.to_fen())
    _timeout(deadline, 5.0)
    d, d_lines, d_sent, _ = sess.d(ctx.history_start, moves=moves)
    top = res.lines[0]
    hm = walk.halfmove
    dfen = d.get("fen") or ""
    parts = dfen.split()
    if len(parts) > 4 and parts[4].isdigit():
        hm = int(parts[4])
    return ProbeResult(
        probe="P12", title=P12_TITLE, hypothesis=P12_HYP, verdict="confirmed",
        conclusion=(
            f"带上完整 {len(moves)} 手历史后，引擎 {depth} 层搜索给出"
            f"{score_text(top['score_type'], top['score_red'])}（半回合计数 {hm}）；"
            f"引擎给出的分数已包含长将/长捉/重复/60 回合等规则判断，这里不对具体判例下结论。"
        ),
        measurement={
            "history_plies": len(moves), "rule60_halfmove": hm,
            "score_type": top["score_type"], "score_red": top["score_red"],
            "depth": top["depth"], "pv": (top.get("pv") or [])[:8], "fen_after": dfen or None,
        },
        commands=list(res.commands) + list(d_sent), raw_lines=list(res.raw_lines) + list(d_lines),
        probe_fen=ctx.pos.to_fen(),
        caveats=["只表示引擎分数已包含规则判断，不对竞赛判例下结论"],
    )


# ----------------------------------------------------------------- P14 盲测
P14_TITLE = "盲测：你走的这步客观得几分"
P14_HYP = "你走的这步与引擎首选差多少？对方会怎么惩罚？"


def p14_user_move(sess: ProbeSession, ctx: ProbeContext, deadline: float | None = None) -> ProbeResult:
    um = (ctx.user_move or "").replace("-", "").strip().lower()
    if not um:
        return _skipped("P14", "no_target", P14_TITLE, P14_HYP)
    if not is_legal_move(ctx.pos, um):
        r = _skipped("P14", "illegal_move", P14_TITLE, P14_HYP)
        r.error = "E202"
        return r
    top = ctx.main.lines[0] if ctx.main.lines else None
    if top is None:
        return _skipped("P14", "no_target", P14_TITLE, P14_HYP)
    title = f"盲测：你走的 {_cn(ctx.pos, um)} 客观得几分"
    depth = int(ctx.cfg.get("probe.quality_depth", 14))
    res = _search(sess, ctx.pos, deadline, 12.0, depth=depth, searchmoves=[um], multipv=1)
    pun = _search(sess, ctx.pos, deadline, 10.0, depth=int(ctx.cfg.get("probe.depth", 12)),
                  moves=[um], multipv=1)
    cmds = list(res.commands) + list(pun.commands)
    raw = list(res.raw_lines) + list(pun.raw_lines)
    if res.aborted or pun.aborted or not res.lines or not pun.lines:
        return _aborted("P14", title, P14_HYP, cmds, raw, probe_fen=ctx.pos.to_fen())
    ul, pl = res.lines[0], pun.lines[0]
    u_type, u_red = ul["score_type"], ul["score_red"]
    b_type, b_red = top["score_type"], top["score_red"]
    user_cn = _cn(ctx.pos, um)
    best_move = ctx.main.bestmove or ((top.get("pv") or [None])[0])
    best_cn = _cn(ctx.pos, best_move)
    if u_type == "cp" and b_type == "cp":
        cp_loss: int | None = max(0, int(b_red) - int(u_red))
    elif b_type == "mate" and b_red is not None and b_red > 0 and not (u_type == "mate" and (u_red or 0) > 0):
        cp_loss = 1000
    else:
        cp_loss = None
    after = apply_move(ctx.pos, um)
    punish_move = (pl.get("pv") or [None])[0]
    punish_cn = _cn(after, punish_move)
    loss_txt = f"相差 {cp_loss} 分" if cp_loss is not None else "（含成杀分数，不计算分差）"
    return ProbeResult(
        probe="P14", title=title, hypothesis=P14_HYP, verdict="confirmed",
        conclusion=(
            f"你走的 {user_cn} 在 {depth} 层搜索下为{score_text(u_type, u_red)}；"
            f"引擎首选是 {best_cn}（{score_text(b_type, b_red)}），{loss_txt}。"
            f"对方的最佳应对是 {punish_cn}。只给客观差值，不评价对错。"
        ),
        measurement={
            "user_move": um, "user_cn": user_cn, "user_score_type": u_type, "user_score_red": u_red,
            "best_iccs": best_move, "best_cn": best_cn, "best_score_type": b_type,
            "best_score_red": b_red, "cp_loss": cp_loss, "punish_iccs": punish_move,
            "punish_cn": punish_cn, "punish_pv": (pl.get("pv") or [])[:6], "depth": depth,
        },
        commands=cmds, raw_lines=raw, probe_fen=ctx.pos.to_fen(),
        caveats=["只给客观分差，不评价对错"],
    )

"""逻辑链组装 + 5 类一致性检查（定稿前必跑，v3.0 §7.4）。

一致性规则：
1. P3_mate_vs_P6        P3 报 mate 但 P6 未证实 → P3 降级 inconclusive，改“可能有杀，未证实”
2. P0_sign_vs_deep      P0 静态分与深算分符号相反 → P9 标“表面与实算不一致”
3. P7_loss_vs_P8        P7 判失误/大漏但换序反事实显示对方首选同样不佳（红方仍 >150）→ 不下失误定论
4. P13_dual_source      P13 引擎 d 与规则层不一致 → E205，该步 refuted，提示识别可能有误
5. inexact_or_reused    任一步 inexact → 禁止 confirmed
"""
from __future__ import annotations

from typing import Any

from .probe.probes import ProbeResult
from .protocol import (
    Chain,
    ChainBudget,
    ChainConsistencyCheck,
    ChainProbeConfig,
    ChainSkipped,
    ChainStep,
)


def step_from_result(res: ProbeResult, sid: str) -> ChainStep:
    return ChainStep(
        id=sid, probe=res.probe, title=res.title, hypothesis=res.hypothesis,
        commands=list(res.commands), measurement=dict(res.measurement), verdict=res.verdict,
        conclusion=res.conclusion, is_counterfactual=res.is_counterfactual,
        counterfactual_caption=res.counterfactual_caption, probe_fen=res.probe_fen,
        elapsed_ms=res.elapsed_ms, caveats=list(res.caveats), inexact=res.inexact,
    )


_step = step_from_result


def _append_caveat(step: ChainStep, text: str) -> None:
    if text not in step.caveats:
        step.caveats.append(text)


def _by_probe(steps: list[ChainStep], probe: str) -> list[ChainStep]:
    return [s for s in steps if s.probe == probe]


def apply_consistency(chain: Chain) -> Chain:
    checks: list[ChainConsistencyCheck] = []
    errors: list[dict[str, str]] = list(chain.errors)
    steps = chain.steps

    # 1. P3 mate vs P6
    p3s, p6s = _by_probe(steps, "P3"), _by_probe(steps, "P6")
    p3 = p3s[0] if p3s else None
    p6 = p6s[0] if p6s else None
    p3_mate = None
    if p3 is not None:
        p3_mate = p3.measurement.get("mate")
        if p3_mate is None:
            mates = [ln.get("mate") for ln in (p3.measurement.get("lines") or []) if ln.get("mate") is not None]
            p3_mate = mates[0] if mates else None
    if p3 is None and p6 is None:
        checks.append(ChainConsistencyCheck(rule="P3_mate_vs_P6", result="pass", note="无 P3/P6 步骤"))
    elif p3 is None:
        checks.append(ChainConsistencyCheck(rule="P3_mate_vs_P6", result="pass", note="P3 被跳过，无 mate 声明"))
    elif p3_mate is None:
        note = ("P3 未报 mate，与 P6 未证实一致" if p6 is not None and p6.verdict != "confirmed"
                else ("P3 未报 mate，无需 P6 验证" if p6 is None else "P3 未报 mate，P6 已确认"))
        checks.append(ChainConsistencyCheck(rule="P3_mate_vs_P6", result="pass", note=note))
    elif p6 is not None and p6.verdict == "confirmed" and p6.measurement.get("mate_found"):
        checks.append(ChainConsistencyCheck(
            rule="P3_mate_vs_P6", result="pass",
            note=f"{p3.id} 报 mate，{p6.id} 已证实强制杀",
        ))
    else:
        if p3.verdict == "confirmed":
            p3.verdict = "inconclusive"
        plies = (p6.measurement.get("plies") if p6 is not None else None) or 5
        p3.conclusion = (
            f"可能有杀：假如我方停一手，引擎给出成杀倾向（mate {p3_mate} 回合），"
            f"但引擎在 {plies} 回合内未证实强制杀。"
        )
        _append_caveat(p3, f"P6 未证实（{plies} 回合内没找到强制杀），P3 的成杀倾向降级为未证实")
        checks.append(ChainConsistencyCheck(
            rule="P3_mate_vs_P6", result="adjusted",
            note=f"{p3.id} 报 mate {p3_mate}，但 P6 {'缺省' if p6 is None else '未证实'} → 降级为 inconclusive",
        ))

    # 2. P0 与深分反号
    p0s, p9s = _by_probe(steps, "P0"), _by_probe(steps, "P9")
    p0 = p0s[0] if p0s else None
    p9 = p9s[0] if p9s else None
    if p0 is None or p0.verdict != "confirmed":
        checks.append(ChainConsistencyCheck(rule="P0_sign_vs_deep", result="pass", note="P0 被跳过（如被将军）"))
    else:
        static = p0.measurement.get("static_red_cp")
        deep = p9.measurement.get("deep_score_red") if p9 is not None else None
        deep_type = p9.measurement.get("deep_score_type") if p9 is not None else None
        conflict = bool(
            static not in (None, 0) and deep not in (None, 0) and deep_type == "cp"
            and (static > 0) != (deep > 0)
        )
        if conflict:
            if p9 is None:
                checks.append(ChainConsistencyCheck(
                    rule="P0_sign_vs_deep", result="adjusted", note="P0 与深分反号，但 P9 缺失",
                ))
            else:
                p9.measurement["sign_conflict"] = True
                if "表面与实算不一致" not in p9.conclusion:
                    p9.conclusion += " 注意：静态分与深算分符号相反（表面与实算不一致）。"
                _append_caveat(p9, "表面与实算不一致：静态分与深算分符号相反")
                checks.append(ChainConsistencyCheck(
                    rule="P0_sign_vs_deep", result="adjusted",
                    note=f"静态 {static:+d} 与深算 {deep:+d} 符号相反 → {p9.id} 标“表面与实算不一致”",
                ))
        else:
            checks.append(ChainConsistencyCheck(rule="P0_sign_vs_deep", result="pass", note="静态分与深算分同号或未超阈值"))

    # 3. P7 大 loss vs P8 对方首选同样不佳
    p7s, p8s = _by_probe(steps, "P7"), _by_probe(steps, "P8")
    p7 = p7s[0] if p7s else None
    p8 = p8s[0] if p8s else None
    if p7 is None:
        checks.append(ChainConsistencyCheck(rule="P7_loss_vs_P8", result="pass", note="P7 被跳过（历史未知）"))
    else:
        quality = p7.measurement.get("quality")
        p8_score = p8.measurement.get("score_red_if_best") if p8 is not None else None
        if (p7.verdict == "confirmed" and quality in ("mistake", "blunder")
                and isinstance(p8_score, (int, float)) and p8_score > 150):
            p7.verdict = "inconclusive"
            p7.conclusion += (
                f"；但即使对方当时改走引擎首选，换序后红方仍有 {p8_score:+d} 分优势"
                f"（见 {p8.id}），双方都在复杂局面中，因此不下失误定论。"
            )
            _append_caveat(p7, "双方都在复杂局面中，分差不足以单独定论失误")
            checks.append(ChainConsistencyCheck(
                rule="P7_loss_vs_P8", result="adjusted",
                note=f"{p7.id} 判大分差但 {p8.id} 显示对方首选同样不佳（红方 {p8_score:+d}）→ 不下失误定论",
            ))
        else:
            checks.append(ChainConsistencyCheck(rule="P7_loss_vs_P8", result="pass", note="无冲突"))

    # 4. P13 双源不一致
    p13s = _by_probe(steps, "P13")
    if not p13s:
        checks.append(ChainConsistencyCheck(rule="P13_dual_source", result="pass", note="P13 被跳过"))
    else:
        bad = [s for s in p13s if s.measurement.get("agree") is False]
        if bad:
            for s in bad:
                s.verdict = "refuted"
                s.measurement["error"] = "E205"
                _append_caveat(s, "引擎与规则层的将军判定不一致（E205），识别可能有误，请核对棋盘")
                errors.append({"code": "E205", "step": s.id, "message": "将军事实双源不一致：识别可能有误，请核对棋盘"})
            checks.append(ChainConsistencyCheck(
                rule="P13_dual_source", result="adjusted",
                note=f"{', '.join(s.id for s in bad)} 双源不一致 → E205，标 refuted",
            ))
        else:
            checks.append(ChainConsistencyCheck(rule="P13_dual_source", result="pass", note="引擎 d 与规则层一致"))

    # 5. inexact / reused → 禁止 confirmed
    adjusted_ids: list[str] = []
    for s in steps:
        if s.inexact or (s.probe == "P10" and s.measurement.get("reused_points")):
            if s.verdict == "confirmed":
                s.verdict = "inconclusive"
                s.conclusion += "（含未完成/复用数据，降级为未证实）"
                adjusted_ids.append(s.id)
            _append_caveat(s, "含未完成/复用数据，不能作为已证实结论")
    if adjusted_ids:
        checks.append(ChainConsistencyCheck(
            rule="inexact_or_reused", result="adjusted",
            note=f"{', '.join(adjusted_ids)} 含未完成/复用数据 → 禁止 confirmed",
        ))
    else:
        checks.append(ChainConsistencyCheck(rule="inexact_or_reused", result="pass", note="全部实测点精确"))

    chain.consistency_checks = checks
    chain.errors = errors
    return chain


def build_chain(
    results: list[ProbeResult],
    *,
    skipped: list[dict[str, str]] | None = None,
    engine_version: str = "",
    budget_limit_ms: int = 2500,
    used_ms: int = 0,
    hash_mb: int = 256,
) -> Chain:
    """按结果顺序编号 S1.. → ChainStep，并跑 5 类一致性检查。"""
    steps: list[ChainStep] = []
    for i, res in enumerate(results, start=1):
        steps.append(step_from_result(res, f"S{i}"))
    chain = Chain(
        engine_version=engine_version,
        probe_config=ChainProbeConfig(threads=1, hash_mb=hash_mb, deterministic=True),
        budget=ChainBudget(limit_ms=budget_limit_ms, used_ms=used_ms),
        steps=steps,
        skipped=[ChainSkipped(probe=s["probe"], reason=s["reason"]) for s in (skipped or [])],
    )
    return apply_consistency(chain)

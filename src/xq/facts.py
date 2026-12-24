"""事实包（FactsPack）：把当前局面、主分析与逻辑链整理为 LLM/前端可用的结构化事实（v3.0 §10.1）。

原则：
- 一切字段来自局面静态规则、主分析 lines 或链上步骤的 measurement，不做任何主观推测；
- 意图候选（intent_candidates）只保留至少 2 条不同步骤交叉支撑的条目；
- move_whitelist / number_whitelist 汇总所有允许出现在解说中的着法与数字，供 guard.py 复核。
"""
from __future__ import annotations

from typing import Any

import yaml

from .config import Config, get_config
from .core.attacks import attackers_of, attacks_square, checkers_of, find_hanging, piece_name
from .core.board import Position, opposite, sq_to_ij
from .core.legal import apply_move, is_legal_move
from .core.notation import move_to_cn
from .guard import NUM
from .protocol import (
    Chain,
    ChainStep,
    FactsMeta,
    FactsPack,
    HangingFacts,
    HangingPiece,
    IntentCandidate,
    MoveWhitelist,
    OpponentLastMove,
    OurReply,
    PositionFacts,
    ReplyPV,
    ThreatProbe,
)

TRAIT_CN = {
    "capture": "吃子",
    "check": "带将军",
    "attack": "带有攻击",
    "develop": "出动大子",
    "defend": "避开攻击",
    "center": "抢占中路",
    "quiet": "调整位置",
    "mate": "成杀威胁",
}

INTENT_CN = {
    "attack": "进攻",
    "mate": "成杀",
    "develop": "出子",
    "trade": "换子",
    "defend": "防守",
    "control_center": "控制中路",
    "positional": "调整阵型",
}

_LEN4 = "abcdefghi"


def _cn(base: Position | None, iccs: str | None) -> str:
    if not iccs:
        return ""
    if base is None:
        return iccs
    try:
        return move_to_cn(base, iccs)
    except Exception:
        return iccs


def _valid_iccs(mv: Any) -> bool:
    return (
        isinstance(mv, str)
        and len(mv) == 4
        and mv[0] in _LEN4
        and mv[1].isdigit()
        and mv[2] in _LEN4
        and mv[3].isdigit()
    )


def _fen_pos(fen: str | None) -> Position | None:
    if not fen:
        return None
    try:
        return Position.from_fen(fen)
    except Exception:
        return None


def _first_step(by_probe: dict[str, list[ChainStep]], probe: str) -> ChainStep | None:
    lst = by_probe.get(probe) or []
    return lst[0] if lst else None


def _home_square(piece: str, sq: str) -> bool:
    try:
        rank = int(sq[1])
    except (ValueError, IndexError):
        return False
    return rank <= 1 if piece.isupper() else rank >= 8


def classify_move(base: Position | None, iccs: str | None) -> list[str]:
    """按纯规则给一步棋打标签：capture/check/attack/develop/defend/center/quiet（按优先级返回）。"""
    if base is None or not _valid_iccs(iccs):
        return []
    mv = iccs.replace("-", "").strip().lower()
    try:
        src, dst = mv[:2], mv[2:]
        piece = base.get(src)
        if piece is None:
            return []
        mover = "w" if piece.isupper() else "b"
        enemy = opposite(mover)
        tags: list[str] = []
        if base.get(dst) is not None:
            tags.append("capture")
        after = base.copy()
        after.apply_iccs(mv)
        if checkers_of(after):
            tags.append("check")
        di, dj = sq_to_ij(dst)
        for sq, _ in after.pieces(enemy):
            if sq == dst:
                continue
            ti, tj = sq_to_ij(sq)
            if attacks_square(after, di, dj, ti, tj):
                tags.append("attack")
                break
        if piece.upper() in ("N", "C", "R") and _home_square(piece, src):
            tags.append("develop")
        if attackers_of(base, src, enemy):
            tags.append("defend")
        if 3 <= di <= 5:
            tags.append("center")
        if not tags:
            tags.append("quiet")
        return tags
    except Exception:
        return []


def _intent_of(tags: list[str], *, mate: bool = False) -> str:
    if mate:
        return "mate"
    if any(t in tags for t in ("capture", "check", "attack")):
        return "attack"
    if "develop" in tags:
        return "develop"
    if "defend" in tags:
        return "defend"
    if "center" in tags:
        return "control_center"
    return "positional"


def _trait_desc(tags: list[str]) -> str:
    parts = [TRAIT_CN[t] for t in tags if t in TRAIT_CN and t != "quiet"]
    return "、".join(parts) if parts else TRAIT_CN["quiet"]


def _phase(pos: Position, ply: int) -> str:
    pieces = pos.pieces()
    heavy = sum(1 for _, c in pieces if c.upper() in ("R", "N", "C"))
    if len(pieces) <= 12 or heavy <= 3:
        return "endgame"
    if len(pieces) >= 28 and (ply <= 0 or ply <= 16):
        return "opening"
    return "middlegame"


def _board_ascii(pos: Position) -> str:
    return "\n".join(" ".join(c or "." for c in row) for row in pos.cells)


def _wdl_red_from_line(line: dict[str, Any]) -> dict[str, int] | None:
    wdl = line.get("wdl_red")
    if isinstance(wdl, dict) and {"win", "draw", "loss"} <= set(wdl.keys()):
        try:
            return {k: int(wdl[k]) for k in ("win", "draw", "loss")}
        except (TypeError, ValueError):
            return None
    return None


def _plan_pv(base: Position, pv: list[Any], limit: int = 6) -> list[ReplyPV]:
    out: list[ReplyPV] = []
    cur = base.copy()
    for mv in pv[:limit]:
        if not _valid_iccs(mv) or cur.get(mv[:2]) is None:
            break
        cn = _cn(cur, mv)
        out.append(ReplyPV(iccs=mv, cn=cn))
        try:
            cur = apply_move(cur, mv)
        except Exception:
            break
    return out


class _MoveBag:
    """着法白名单收集器（ICCS + 中文着法）。"""

    def __init__(self) -> None:
        self.iccs: set[str] = set()
        self.cn: set[str] = set()

    def add(self, iccs: Any, cn: Any = None, base: Position | None = None) -> None:
        if not isinstance(iccs, str):
            return
        mv = iccs.replace("-", "").strip().lower()
        if not _valid_iccs(mv):
            return
        self.iccs.add(mv)
        if isinstance(cn, str) and cn:
            self.cn.add(cn)
        elif base is not None:
            text = _cn(base, mv)
            if text and text != mv:
                self.cn.add(text)

    def add_pv(self, pv: Any, base: Position | None) -> None:
        if base is None or not isinstance(pv, list):
            return
        cur = base.copy()
        for mv in pv:
            if not _valid_iccs(mv) or cur.get(mv[:2]) is None:
                break
            text = _cn(cur, mv)
            self.add(mv, text)
            try:
                cur = apply_move(cur, mv)
            except Exception:
                break


_SKIP_WALK_KEYS = {"pv", "punish_pv", "switch_depths"}


def _walk_measurement(obj: Any, base: Position | None, bag: _MoveBag) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _SKIP_WALK_KEYS:
                continue
            if isinstance(v, str) and (k == "iccs" or k.endswith("iccs")):
                cn = obj.get(k[:-4] + "cn") if k.endswith("iccs") else obj.get("cn")
                bag.add(v, cn if isinstance(cn, str) else None, base)
            else:
                _walk_measurement(v, base, bag)
    elif isinstance(obj, list):
        for it in obj:
            _walk_measurement(it, base, bag)


def _is_trade_offer(pos: Position, base: Position | None, iccs: str, my_side: str) -> bool:
    if not _valid_iccs(iccs):
        return False
    dst = iccs[2:]
    if pos.get(dst) is None:
        return False
    captured = base.get(dst) if base is not None else None
    atk_me = attackers_of(pos, dst, my_side)
    atk_opp = attackers_of(pos, dst, opposite(my_side))
    return bool(atk_me) and (bool(atk_opp) or bool(captured))


def _build_opponent_last_move(
    pos: Position,
    my_side: str,
    chain: Chain,
    by_probe: dict[str, list[ChainStep]],
    *,
    history_known: bool,
    prev_pos: Position | None,
    move_opp: dict[str, Any] | None,
) -> OpponentLastMove | None:
    if not history_known or not move_opp:
        return None
    raw = move_opp.get("iccs")
    if not isinstance(raw, str) or not raw.strip():
        return None
    iccs = raw.replace("-", "").strip().lower()
    if not _valid_iccs(iccs):
        return None
    cn = move_opp.get("cn") or _cn(prev_pos, iccs)
    piece = ""
    captured: str | None = None
    gives = False
    resolves = False
    attacks: list[str] = []
    trade = False
    if prev_pos is not None:
        piece = prev_pos.get(iccs[:2]) or ""
        captured = prev_pos.get(iccs[2:])
        try:
            after_opp = apply_move(prev_pos, iccs)
            gives = bool(checkers_of(after_opp))
            resolves = bool(checkers_of(prev_pos))
        except Exception:
            pass
        trade = _is_trade_offer(pos, prev_pos, iccs, my_side)
        moved = pos.get(iccs[2:])
        if moved and moved.islower() == (my_side == "w"):
            mi, mj = sq_to_ij(iccs[2:])
            try:
                for sq, _ in pos.pieces(my_side):
                    ti, tj = sq_to_ij(sq)
                    if attacks_square(pos, mi, mj, ti, tj):
                        attacks.append(sq)
            except Exception:
                attacks = []
    best_info: dict[str, Any] | None = None
    cp_loss: int | None = None
    quality: str | None = None
    quality_step: str | None = None
    p7 = _first_step(by_probe, "P7")
    if p7 is not None and p7.verdict == "confirmed":
        m = p7.measurement or {}
        if m.get("best_iccs"):
            best_info = {"iccs": m.get("best_iccs"), "cn": m.get("best_cn")}
        cp_loss = m.get("cp_loss") if isinstance(m.get("cp_loss"), int) else None
        quality = m.get("quality")
        quality_step = p7.id
    return OpponentLastMove(
        iccs=iccs,
        cn=cn,
        piece=piece,
        from_sq=iccs[:2],
        to=iccs[2:],
        captured=captured,
        gives_check=gives,
        resolves_check=resolves,
        attacks_my_pieces=attacks,
        is_trade_offer=trade,
        engine_best_at_that_time=best_info,
        cp_loss=cp_loss,
        quality=quality,
        quality_step=quality_step,
    )


def _build_threat_probe(
    pos: Position, by_probe: dict[str, list[ChainStep]]
) -> ThreatProbe:
    p3 = _first_step(by_probe, "P3")
    if p3 is not None:
        m = p3.measurement or {}
        if p3.verdict == "confirmed":
            base = _fen_pos(p3.probe_fen)
            if base is None:
                base = pos.copy()
                base.side = opposite(pos.side)
            iccs = m.get("best_iccs")
            return ThreatProbe(
                status="ok",
                step=p3.id,
                iccs=iccs,
                cn=m.get("best_cn"),
                score_red=m.get("score_red") if isinstance(m.get("score_red"), int) else None,
                mate=m.get("mate") if isinstance(m.get("mate"), int) else None,
                pv=[],
                threat_labels=classify_move(base, iccs),
            )
        return ThreatProbe(status=p3.verdict, step=p3.id, pv=[])
    p3a = _first_step(by_probe, "P3'")
    if p3a is not None:
        m = p3a.measurement or {}
        if p3a.verdict == "confirmed":
            base = pos
            our = m.get("our_iccs")
            if _valid_iccs(our) and is_legal_move(pos, our):
                base = apply_move(pos, our)
            iccs = m.get("best_iccs")
            return ThreatProbe(
                status="ok",
                step=p3a.id,
                iccs=iccs,
                cn=m.get("best_cn"),
                score_red=m.get("score_red") if isinstance(m.get("score_red"), int) else None,
                mate=None,
                pv=[],
                threat_labels=classify_move(base, iccs),
            )
        return ThreatProbe(status=p3a.verdict, step=p3a.id, pv=[])
    return ThreatProbe(status="skipped", pv=[])


def _step_relates(s: ChainStep, iccs: str, is_top: bool) -> bool:
    m = s.measurement or {}
    if s.probe == "P1":
        return m.get("iccs") == iccs
    if s.probe == "P2":
        return any(isinstance(c, dict) and c.get("iccs") == iccs for c in (m.get("candidates") or []))
    if s.probe == "P10":
        return m.get("final_best_iccs") == iccs
    if s.probe == "P3'":
        return m.get("our_iccs") == iccs
    if s.probe == "P4":
        return m.get("reply_iccs") == iccs
    if s.probe == "P14":
        return m.get("user_move") == iccs
    if s.probe == "P5":
        return is_top
    if is_top and s.probe in ("P0", "P13", "P9", "P6", "P11"):
        return True
    return False


def _build_our_replies(
    pos: Position,
    main: Any,
    chain: Chain,
    by_probe: dict[str, list[ChainStep]],
    hanging_mine: list[dict[str, Any]],
) -> list[OurReply]:
    lines = list(getattr(main, "lines", None) or [])
    bestmove = getattr(main, "bestmove", None)
    p1_map: dict[str, ChainStep] = {}
    for s in by_probe.get("P1") or []:
        if s.verdict == "confirmed" and isinstance(s.measurement.get("iccs"), str):
            p1_map[s.measurement["iccs"]] = s
    hanging_squares = {h.get("square"): h for h in hanging_mine}
    replies: list[OurReply] = []
    for idx, line in enumerate(lines[:3]):
        if not isinstance(line, dict):
            continue
        pv = list(line.get("pv") or [])
        iccs = bestmove if (idx == 0 and _valid_iccs(bestmove)) else (pv[0] if pv else None)
        if not _valid_iccs(iccs):
            continue
        rank = int(line.get("multipv") or (idx + 1))
        cn = _cn(pos, iccs)
        score_type = line.get("score_type")
        score_red = line.get("score_red") if isinstance(line.get("score_red"), int) else None
        mate = score_red if score_type == "mate" else None
        p1 = p1_map.get(iccs)
        shallow_red = None
        shallow_deep_delta = None
        trap = False
        if p1 is not None:
            pm = p1.measurement or {}
            shallow_red = pm.get("shallow_red") if isinstance(pm.get("shallow_red"), int) else None
            shallow_deep_delta = pm.get("delta") if isinstance(pm.get("delta"), int) else None
            trap = bool(pm.get("trap"))
        tags = classify_move(pos, iccs)
        labels: list[str] = []
        ev: list[str] = []
        victim = pos.get(iccs[2:]) if _valid_iccs(iccs) else None
        if "capture" in tags and victim:
            labels.append("capture")
            ev.append(f"这一步吃掉对方{piece_name(victim)}")
        if "check" in tags:
            labels.append("check")
            ev.append("这一步带将军")
        if mate is not None and score_red is not None and score_red > 0:
            labels.append("mate")
            ev.append(f"引擎显示可在 {abs(score_red)} 回合内成杀")
        if trap:
            labels.append("trap")
            ev.append(f"浅算与深算落差 {shallow_deep_delta} 分，存在战术陷阱")
        if iccs[:2] in hanging_squares and iccs[:2] != iccs[2:]:
            h = hanging_squares[iccs[:2]]
            labels.append("save")
            ev.append(f"把正被攻击的{h.get('piece_cn') or '棋子'}移开")
        if not labels:
            if "develop" in tags:
                labels.append("develop")
                ev.append("把大子从底线开出来（出子）")
            elif "center" in tags:
                labels.append("center")
                ev.append("走向中路，争夺中线")
            else:
                labels.append("quiet")
                ev.append("调整棋子位置")
        if "capture" in labels:
            try:
                after = apply_move(pos, iccs)
                if attackers_of(after, iccs[2:], opposite(pos.side)):
                    labels.append("trade")
                    ev.append("吃子后能被对方回吃，属于换子")
            except Exception:
                pass
        chain_steps = [s.id for s in chain.steps if _step_relates(s, iccs, rank == 1)]
        replies.append(
            OurReply(
                rank=rank,
                iccs=iccs,
                cn=cn,
                score_red=score_red,
                wdl_red=_wdl_red_from_line(line),
                mate=mate,
                depth=int(line.get("depth") or 0),
                bound=line.get("bound") if isinstance(line.get("bound"), str) else None,
                inexact=bool(line.get("inexact")),
                shallow_red=shallow_red,
                shallow_deep_delta=shallow_deep_delta,
                pv=_plan_pv(pos, pv),
                labels=labels,
                label_evidence=ev,
                chain_steps=chain_steps,
            )
        )
    return replies


def _mate_for_mover(mate: int | None, score_type: str | None, mover_side: str) -> bool:
    if score_type != "mate" or not isinstance(mate, int):
        return False
    return mate * (1 if mover_side == "w" else -1) > 0


def _build_intents(
    pos: Position,
    chain: Chain,
    by_probe: dict[str, list[ChainStep]],
    opponent_last_move: OpponentLastMove | None,
    hanging_mine: list[dict[str, Any]],
) -> list[IntentCandidate]:
    order = {s.id: i for i, s in enumerate(chain.steps)}
    events: list[tuple[str, str, str]] = []  # (intent_id, evidence, step_id)

    def add(intent: str, evidence: str, step_id: str) -> None:
        if intent and evidence and step_id:
            events.append((intent, evidence, step_id))

    # P3 停一手：对方最想做什么
    p3 = _first_step(by_probe, "P3")
    if p3 is not None and p3.verdict == "confirmed":
        m = p3.measurement or {}
        base = _fen_pos(p3.probe_fen)
        if base is None:
            base = pos.copy()
            base.side = opposite(pos.side)
        best = m.get("best_iccs")
        if _valid_iccs(best):
            tags = classify_move(base, best)
            best_cn = m.get("best_cn") or _cn(base, best)
            mate_opp = _mate_for_mover(m.get("mate"), m.get("score_type"), base.side)
            if mate_opp:
                add("mate", f"停一手实验显示，假如我方不走棋，对方下一手是 {best_cn}，且对方可在 {abs(int(m['mate']))} 回合内成杀", p3.id)
            add(
                _intent_of(tags),
                f"停一手实验显示，假如我方不走棋，对方下一手是 {best_cn}（{_trait_desc(tags)}）",
                p3.id,
            )

    # P11 引擎预期应手
    p11 = _first_step(by_probe, "P11")
    if p11 is not None and p11.verdict == "confirmed":
        m = p11.measurement or {}
        bm, pm = m.get("bestmove"), m.get("ponder")
        if _valid_iccs(bm) and _valid_iccs(pm) and is_legal_move(pos, bm):
            after = apply_move(pos, bm)
            tags = classify_move(after, pm)
            pm_cn = m.get("ponder_cn") or _cn(after, pm)
            add(
                _intent_of(tags),
                f"引擎给出的对方预期应手是 {pm_cn}（{_trait_desc(tags)}）",
                p11.id,
            )

    # P7 对方上一手质量
    p7 = _first_step(by_probe, "P7")
    if p7 is not None and p7.verdict == "confirmed":
        m = p7.measurement or {}
        actual = m.get("actual_iccs")
        prev = _fen_pos(p7.probe_fen)
        if prev is not None and _valid_iccs(actual):
            tags = classify_move(prev, actual)
            actual_cn = m.get("actual_cn") or _cn(prev, actual)
            q_cn = m.get("quality_cn") or ""
            add(
                _intent_of(tags),
                f"对方上一手 {actual_cn} 属于{_trait_desc(tags)}，引擎评估为{q_cn}",
                p7.id,
            )

    # P8 换序反事实：仅在对方上一手属于换子时作为换子意图的第二证据
    p8 = _first_step(by_probe, "P8")
    if (
        p8 is not None
        and p8.verdict == "confirmed"
        and opponent_last_move is not None
        and opponent_last_move.is_trade_offer
    ):
        m = p8.measurement or {}
        add(
            "trade",
            f"对方上一手属于换子（吃子后能被回吃或双方互相攻击），换序反事实显示假如对方当时改走 {m.get('engine_best_opp_cn') or '引擎首选'} 结果会不同",
            p8.id,
        )

    # P5 删子消融 / 静态被捉：对方在进攻我方受攻棋子
    p5 = _first_step(by_probe, "P5")
    if p5 is not None and p5.verdict == "confirmed" and hanging_mine:
        top = hanging_mine[0]
        defended = "有保护" if top.get("defended") else "无保护"
        add(
            "attack",
            f"我方的{top.get('piece_cn') or '棋子'}正被对方攻击（{defended}），对方意图包含进攻",
            p5.id,
        )

    grouped: dict[str, dict[str, Any]] = {}
    for intent, evidence, sid in events:
        g = grouped.setdefault(intent, {"evidence": [], "steps": []})
        if evidence not in g["evidence"]:
            g["evidence"].append(evidence)
        if sid not in g["steps"]:
            g["steps"].append(sid)

    step_map = {s.id: s for s in chain.steps}
    out: list[IntentCandidate] = []
    for intent, g in grouped.items():
        steps = [sid for sid in g["steps"] if sid in step_map]
        if len(steps) < 2:
            continue
        steps.sort(key=lambda sid: order.get(sid, 10**6))
        all_confirmed = all(step_map[sid].verdict == "confirmed" for sid in steps)
        confidence = "high" if (len(steps) >= 3 or all_confirmed) else "medium"
        out.append(
            IntentCandidate(
                id=intent,
                confidence=confidence,
                evidence=g["evidence"],
                supporting_steps=steps,
            )
        )
    out.sort(key=lambda c: (-len(c.supporting_steps), order.get(c.supporting_steps[0], 10**6)))
    return out


def _build_move_whitelist(
    pos: Position,
    chain: Chain,
    by_probe: dict[str, list[ChainStep]],
    replies: list[OurReply],
    opponent_last_move: OpponentLastMove | None,
    threat: ThreatProbe | None,
    prev_pos: Position | None,
    user_move: str | None,
) -> MoveWhitelist:
    bag = _MoveBag()
    for r in replies:
        bag.add(r.iccs, r.cn)
        bag.add_pv([x.iccs for x in r.pv], pos)
    if opponent_last_move is not None:
        bag.add(opponent_last_move.iccs, opponent_last_move.cn, prev_pos)
    if threat is not None and threat.iccs:
        bag.add(threat.iccs, threat.cn)
    for s in chain.steps:
        m = s.measurement or {}
        base = _fen_pos(s.probe_fen) or pos
        _walk_measurement(m, base, bag)
        pv = m.get("pv")
        if isinstance(pv, list):
            bag.add_pv(pv, base)
        switches = m.get("switch_depths")
        if isinstance(switches, list):
            for sw in switches:
                if not isinstance(sw, dict):
                    continue
                bag.add(sw.get("from"), sw.get("from_cn"), base)
                bag.add(sw.get("to"), sw.get("to_cn"), base)
        if s.probe == "P11":
            bm, pm = m.get("bestmove"), m.get("ponder")
            if _valid_iccs(bm):
                bag.add(bm, _cn(pos, bm), pos)
                if _valid_iccs(pm) and is_legal_move(pos, bm):
                    after = apply_move(pos, bm)
                    bag.add(pm, m.get("ponder_cn") or _cn(after, pm), after)
            pv1 = m.get("pv1")
            if _valid_iccs(pv1) and _valid_iccs(bm) and is_legal_move(pos, bm):
                after = apply_move(pos, bm)
                bag.add(pv1, _cn(after, pv1), after)
        if s.probe == "P14":
            um = m.get("user_move")
            if _valid_iccs(um):
                bag.add(um, m.get("user_cn") or _cn(pos, um), pos)
                ppv = m.get("punish_pv")
                if isinstance(ppv, list) and is_legal_move(pos, um):
                    bag.add_pv(ppv, apply_move(pos, um))
                pv = m.get("pv")
                if isinstance(pv, list):
                    bag.add_pv(pv, base)
    if user_move:
        um = user_move.replace("-", "").strip().lower()
        if _valid_iccs(um):
            bag.add(um, _cn(pos, um), pos)
    return MoveWhitelist(iccs=sorted(bag.iccs), cn=sorted(bag.cn))


def _collect_numbers(obj: Any, out: set[float]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        out.add(float(obj))
        return
    if isinstance(obj, dict):
        if {"win", "draw", "loss"} <= set(obj.keys()):
            for k in ("win", "draw", "loss"):
                v = obj.get(k)
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    out.add(round(float(v) / 10.0, 1))
        for v in obj.values():
            _collect_numbers(v, out)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _collect_numbers(v, out)


def _numbers_from_text(text: str, out: set[float]) -> None:
    for tok in NUM.findall(text or ""):
        try:
            out.add(float(tok))
        except ValueError:
            continue


def _build_number_whitelist(
    facts_dump: dict[str, Any],
    chain: Chain,
    intents: list[IntentCandidate],
    replies: list[OurReply],
) -> list[int | float]:
    raw: set[float] = set()
    _collect_numbers(facts_dump, raw)
    _collect_numbers(chain.model_dump(), raw)
    for s in chain.steps:
        for txt in (s.title, s.hypothesis, s.conclusion, " ".join(s.caveats or [])):
            _numbers_from_text(txt, raw)
    for ic in intents:
        for ev in ic.evidence:
            _numbers_from_text(ev, raw)
    for r in replies:
        if r.label_evidence:
            for ev in r.label_evidence:
                _numbers_from_text(ev, raw)
    vals: list[int | float] = []
    for f in raw:
        if abs(f) > 1e9:
            continue
        if float(f).is_integer():
            vals.append(int(f))
        else:
            vals.append(round(float(f), 2))
    return sorted(set(vals), key=lambda v: float(v))


def _glossary_needed(
    cfg: Config,
    chain: Chain,
    intents: list[IntentCandidate],
    replies: list[OurReply],
) -> list[str]:
    try:
        path = cfg.resolve("glossary.yaml")
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return []
    terms = data.get("terms") or []
    chunks: list[str] = []
    for s in chain.steps:
        chunks.extend([s.title, s.hypothesis, s.conclusion, " ".join(s.caveats or [])])
    for ic in intents:
        chunks.extend(ic.evidence)
    for r in replies:
        chunks.extend(r.label_evidence)
    hay = "\n".join(x for x in chunks if x)
    out: list[str] = []
    for t in terms:
        if not isinstance(t, dict):
            continue
        name = t.get("term")
        aliases = t.get("aliases") or []
        keys = [name] + [a for a in aliases if isinstance(a, str)]
        if any(isinstance(k, str) and k and k in hay for k in keys):
            if name and name not in out:
                out.append(name)
        if len(out) >= 12:
            break
    return out


def build_facts(
    pos: Position,
    main: Any,
    chain: Chain,
    *,
    my_side: str | None = None,
    difficulty: str | None = None,
    history_known: bool = False,
    prev_pos: Position | None = None,
    move_opp: dict[str, Any] | None = None,
    ply: int = 0,
    engine_version: str = "",
    capabilities_version: str = "",
    movetime_ms: int | None = None,
    multipv: int | None = None,
    history_start: Position | None = None,
    history_moves: list[str] | None = None,
    user_move: str | None = None,
    cfg: Config | None = None,
) -> FactsPack:
    """构建 FactsPack（v3.0 §10.1）。"""
    cfg = cfg or get_config()
    my = my_side or pos.side
    diff = difficulty or str(cfg.get("llm.difficulty", "beginner"))
    lines = list(getattr(main, "lines", None) or [])
    top = lines[0] if lines else {}
    depth = int(top.get("depth") or 0) if isinstance(top, dict) else 0
    if ply <= 0 and history_known and history_moves:
        ply = len(history_moves)
    hang = find_hanging(pos, my)
    checkers = sorted(checkers_of(pos))
    position = PositionFacts(
        fen=pos.to_fen(),
        ascii=_board_ascii(pos),
        material=pos.material(),
        i_am_in_check=bool(checkers),
        checkers=checkers,
        hanging=HangingFacts(
            mine=[HangingPiece(**x) for x in hang.get("mine", [])],
            opponent=[HangingPiece(**x) for x in hang.get("opponent", [])],
        ),
    )
    meta = FactsMeta(
        engine=engine_version or chain.engine_version or "",
        depth=depth,
        movetime_ms=int(movetime_ms if movetime_ms is not None else 5000),
        multipv=int(multipv if multipv is not None else max(1, len(lines))),
        history_known=bool(history_known),
        difficulty=diff,
        my_side=my,
        side_to_move=pos.side,
        phase=_phase(pos, ply),
        ply=int(ply),
        probe_threads=1,
        capabilities_version=capabilities_version or "",
    )

    by_probe: dict[str, list[ChainStep]] = {}
    for s in chain.steps:
        by_probe.setdefault(s.probe, []).append(s)

    opponent_last_move = _build_opponent_last_move(
        pos, my, chain, by_probe,
        history_known=history_known, prev_pos=prev_pos, move_opp=move_opp,
    )
    threat = _build_threat_probe(pos, by_probe)
    replies = _build_our_replies(pos, main, chain, by_probe, hang.get("mine", []))
    intents = _build_intents(pos, chain, by_probe, opponent_last_move, hang.get("mine", []))
    move_wl = _build_move_whitelist(
        pos, chain, by_probe, replies, opponent_last_move, threat, prev_pos, user_move,
    )

    facts = FactsPack(
        schema_version="3.0",
        meta=meta,
        position=position,
        opponent_last_move=opponent_last_move,
        threat_probe=threat,
        our_replies=replies,
        intent_candidates=intents,
        move_whitelist=move_wl,
        number_whitelist=[],
        glossary_needed=[],
    )
    facts.number_whitelist = _build_number_whitelist(
        facts.model_dump(by_alias=True), chain, intents, replies
    )
    facts.glossary_needed = _glossary_needed(cfg, chain, intents, replies)
    return facts

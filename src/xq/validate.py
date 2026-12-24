"""M3 规则层编排：严格校验、相邻帧差分、走子方推断。"""
from __future__ import annotations

from typing import Any

from .core.board import START_FEN, Position, ij_to_sq
from .core.legal import apply_move, is_legal_move, legal_moves
from .core.notation import move_to_cn
from .core.rules import validate_position

_START = Position.from_fen(START_FEN)


def strict_validate(pos: Position) -> dict[str, Any]:
    """7 项严格校验（送引擎前必须全过）。"""
    problems = validate_position(pos)
    return {"ok": not problems, "problems": [p.dict() for p in problems], "fen": pos.to_fen()}


def diff_step(prev: Position, cur: Position) -> dict[str, Any]:
    """相邻帧差分：仅当“1 起点变空 + 1 终点变化 + 着法合法”成立时认定 1 步。"""
    changes: list[tuple[int, int, str | None, str | None]] = []
    for j in range(10):
        for i in range(9):
            a, b = prev.cells[j][i], cur.cells[j][i]
            if a != b:
                changes.append((i, j, a, b))
    if not changes:
        return {"status": "same", "move": None}
    if len(changes) == 2:
        src = [c for c in changes if c[2] is not None and c[3] is None]
        dst = [c for c in changes if c not in src]
        if len(src) == 1 and len(dst) == 1:
            si, sj, moved, _ = src[0]
            di, dj, old, new = dst[0]
            if new == moved:
                iccs = f"{ij_to_sq(si, sj)}{ij_to_sq(di, dj)}"
                if is_legal_move(prev, iccs):
                    return {
                        "status": "one",
                        "move": {
                            "iccs": iccs,
                            "cn": move_to_cn(prev, iccs),
                            "captured": old,
                            "side": prev.side,
                        },
                    }
    return {"status": "unknown", "move": None, "changes": len(changes)}


def infer_side_from_start(pos: Position) -> str | None:
    """局面是否能由初始局面 1 步到达（含初始本身）：返回接下来走子方；否则 None。"""
    if pos.board_fen() == _START.board_fen():
        return "w"
    for side in ("w", "b"):
        starter = _START.copy()
        starter.side = side
        for m in legal_moves(starter):
            if apply_move(starter, m).board_fen() == pos.board_fen():
                return "b" if side == "w" else "w"
    return None


def side_candidates_valid(pos: Position) -> list[str]:
    """哪些走子方取值下该局面合法（用于“走子方可吃对方将”反推）。"""
    out: list[str] = []
    for s in ("w", "b"):
        p = pos.copy()
        p.side = s
        if not validate_position(p):
            out.append(s)
    return out


def infer_side(pos: Position, prev_pos: Position | None = None, prev_side: str | None = None) -> dict[str, Any]:
    """走子方推断：首帧初始局面 → 红先；差分 1 步 → 换边；单边合法 → 取合法边；否则 unknown。"""
    from_start = infer_side_from_start(pos)
    if from_start is not None:
        return {"side": from_start, "side_known": True, "method": "start_reachability"}
    if prev_pos is not None and prev_side is not None:
        d = diff_step(prev_pos, pos)
        if d["status"] == "one":
            nxt = "b" if prev_side == "w" else "w"
            probe = pos.copy()
            probe.side = nxt
            if not validate_position(probe):
                return {"side": nxt, "side_known": True, "method": "diff_one_step", "move": d["move"]}
    cands = side_candidates_valid(pos)
    if len(cands) == 1:
        return {"side": cands[0], "side_known": True, "method": "single_legal_side"}
    return {"side": "w", "side_known": False, "method": "default_unknown"}

"""中文着法（ICCS ↔ 中文纵线记谱，G7）。

规则：
- 红方纵线 1–9 用汉字（号 = 9 - i），黑方纵线 1–9 用阿拉伯数字（号 = i + 1）。
- 红方“进”= rank 增大（j 减小）；黑方“进”= rank 减小（j 增大）。
- 车/炮/兵/帅/将 的 进/退 数字 = 步数；马/相/象/仕/士 的数字 = 目标纵线号；平 = 目标纵线号。
- 同纵线同兵种 ≥2 个：前/后（3 个：前/中/后；4+：前/二/三/…/后） + 兵种名，不带起始纵线号。
"""
from __future__ import annotations

from .board import Position, opposite, parse_iccs_move

RED_NAMES = {"R": "车", "N": "马", "B": "相", "A": "仕", "K": "帅", "C": "炮", "P": "兵"}
BLACK_NAMES = {"R": "车", "N": "马", "B": "象", "A": "士", "K": "将", "C": "炮", "P": "卒"}
CN_DIGITS = "一二三四五六七八九"
AR_DIGITS = "123456789"
STRAIGHT_KINDS = {"R", "C", "P", "K"}


def _file_no(side: str, i: int) -> int:
    return (9 - i) if side == "r" else (i + 1)


def _digits(side: str) -> str:
    return CN_DIGITS if side == "r" else AR_DIGITS


def _piece_kind(piece: str) -> tuple[str, str]:
    return ("r" if piece.isupper() else "b"), piece.upper()


def _name(side: str, kind: str) -> str:
    return (RED_NAMES if side == "r" else BLACK_NAMES)[kind]


def move_to_cn(pos: Position, iccs: str) -> str:
    """给定走子前的局面与 ICCS 着法，返回中文着法。"""
    iccs = iccs.replace("-", "").lower()
    (si, sj), (di, dj) = parse_iccs_move(iccs)
    piece = pos.cells[sj][si]
    if piece is None:
        raise ValueError(f"起点无子: {iccs}")
    side, kind = _piece_kind(piece)
    dg = _digits(side)
    name = _name(side, kind)
    src_rank, dst_rank = 9 - sj, 9 - dj

    # 同纵线同兵种棋子（按“前→后”排序：更靠近对方底线的为前）
    same_file = []
    target = piece
    for j in range(10):
        if pos.cells[j][si] == target:
            same_file.append((si, j))
    # 红方前进方向 j 减小 → 前 = j 小；黑方前进方向 j 增大 → 前 = j 大
    same_file.sort(key=lambda p: p[1], reverse=(side == "b"))
    prefix = ""
    if len(same_file) >= 2:
        idx = same_file.index((si, sj))
        if len(same_file) == 2:
            pos_word = ["前", "后"][idx]
        elif len(same_file) == 3:
            pos_word = ["前", "中", "后"][idx]
        else:
            pos_word = "前" if idx == 0 else ("后" if idx == len(same_file) - 1 else dg[idx])
        prefix = pos_word + name
    else:
        prefix = name + dg[_file_no(side, si) - 1]

    if src_rank == dst_rank:
        action = "平" + dg[_file_no(side, di) - 1]
    else:
        forward = (dst_rank > src_rank) if side == "r" else (dst_rank < src_rank)
        verb = "进" if forward else "退"
        if kind in STRAIGHT_KINDS:
            steps = abs(dst_rank - src_rank)
            action = verb + dg[steps - 1]
        else:
            action = verb + dg[_file_no(side, di) - 1]
    return prefix + action


def move_to_cn_after(pos: Position, iccs: str) -> str:
    """走子后的局面也能换算（不依赖走子前方），仅当无前/后歧义时可用。"""
    prev = pos.copy()
    prev.side = opposite(pos.side)
    (si, sj), (di, dj) = parse_iccs_move(iccs)
    moved = pos.cells[dj][di]
    prev.cells[sj][si] = moved
    return move_to_cn(prev, iccs)


def all_moves_cn(pos: Position) -> dict[str, str]:
    """枚举全部合法着法 → {iccs: 中文}。"""
    from .legal import legal_moves

    return {m: move_to_cn(pos, m) for m in legal_moves(pos)}


def cn_to_iccs(pos: Position, cn: str) -> str | None:
    cn = cn.strip()
    for m, t in all_moves_cn(pos).items():
        if t == cn:
            return m
    return None

"""静态攻击/防守/被捉计算（纯规则，不依赖引擎）。"""
from __future__ import annotations

from .board import Position, ij_to_sq, opposite, sq_to_ij

PIECE_VALUE = {"R": 900, "C": 450, "N": 400, "B": 200, "A": 200, "P": 100, "K": 10000}
RED_CN = {"R": "车", "N": "马", "B": "相", "A": "仕", "K": "帅", "C": "炮", "P": "兵"}
BLACK_CN = {"R": "车", "N": "马", "B": "象", "A": "士", "K": "将", "C": "炮", "P": "卒"}


def piece_name(piece: str) -> str:
    return (RED_CN if piece.isupper() else BLACK_CN)[piece.upper()]


def _between(si: int, sj: int, di: int, dj: int) -> list[tuple[int, int]] | None:
    """两点严格同线时返回中间格（不含端点）；不共线返回 None。"""
    if si == di:
        step = 1 if dj > sj else -1
        return [(si, j) for j in range(sj + step, dj, step)]
    if sj == dj:
        step = 1 if di > si else -1
        return [(i, sj) for i in range(si + step, di, step)]
    return None


def attacks_square(pos: Position, si: int, sj: int, di: int, dj: int) -> bool:
    """位于 (si,sj) 的棋子按走子规则能否攻击到 (di,dj)（不考虑己方被将/走后照面）。"""
    if si == di and sj == dj:
        return False
    piece = pos.cells[sj][si]
    if piece is None:
        return False
    is_red = piece.isupper()
    kind = piece.upper()
    d_i, d_j = di - si, dj - sj
    if kind == "R":
        path = _between(si, sj, di, dj)
        return path is not None and all(pos.cells[j][i] is None for i, j in path)
    if kind == "C":
        path = _between(si, sj, di, dj)
        return path is not None and sum(1 for i, j in path if pos.cells[j][i] is not None) == 1
    if kind == "N":
        if abs(d_i) == 2 and abs(d_j) == 1:
            leg = (si + d_i // 2, sj)
        elif abs(d_i) == 1 and abs(d_j) == 2:
            leg = (si, sj + d_j // 2)
        else:
            return False
        return pos.cells[leg[1]][leg[0]] is None
    if kind == "B":
        if abs(d_i) == 2 and abs(d_j) == 2:
            return pos.cells[sj + d_j // 2][si + d_i // 2] is None
        return False
    if kind == "A":
        return abs(d_i) == 1 and abs(d_j) == 1
    if kind == "P":
        if is_red:
            if d_i == 0 and d_j == -1:
                return True
            return sj <= 4 and d_j == 0 and abs(d_i) == 1
        if d_i == 0 and d_j == 1:
            return True
        return sj >= 5 and d_j == 0 and abs(d_i) == 1
    if kind == "K":
        if abs(d_i) + abs(d_j) == 1:
            return True
        if si == di:
            path = _between(si, sj, di, dj)
            target = pos.cells[dj][di]
            if path is not None and target is not None and target.upper() == "K":
                return all(pos.cells[j][i] is None for i, j in path)
        return False
    return False


def attackers_of(pos: Position, sq: str, by_side: str) -> list[tuple[str, str]]:
    di, dj = sq_to_ij(sq)
    out: list[tuple[str, str]] = []
    for s, c in pos.pieces(by_side):
        si, sj = sq_to_ij(s)
        if attacks_square(pos, si, sj, di, dj):
            out.append((s, c))
    return out


def checkers_of(pos: Position) -> list[str]:
    """走子方 pos.side 的帅/将正被哪些对方棋子将军（返回将军子 ICCS 格，升序）。"""
    k = pos.find_king(pos.side)
    if k is None:
        return []
    sq = ij_to_sq(*k)
    return sorted(s for s, _ in attackers_of(pos, sq, opposite(pos.side)))


def find_hanging(pos: Position, my_side: str) -> dict[str, list[dict]]:
    """双方被捉的无根/亏子（静态近似：被对方攻击且无保护或攻击子力价值更低；不含将帅）。"""

    def scan(side: str) -> list[dict]:
        enemy = opposite(side)
        out: list[dict] = []
        for sq, piece in pos.pieces(side):
            if piece.upper() == "K":
                continue
            atk = attackers_of(pos, sq, enemy)
            if not atk:
                continue
            dfd = attackers_of(pos, sq, side)
            victim = PIECE_VALUE[piece.upper()]
            cheapest = min(PIECE_VALUE[c.upper()] for _, c in atk)
            if not dfd or cheapest < victim:
                out.append({
                    "square": sq,
                    "piece": piece,
                    "piece_cn": piece_name(piece),
                    "value": victim,
                    "defended": bool(dfd),
                    "attackers": [s for s, _ in atk],
                })
        out.sort(key=lambda x: (-x["value"], x["square"]))
        return out

    return {"mine": scan(my_side), "opponent": scan(opposite(my_side))}

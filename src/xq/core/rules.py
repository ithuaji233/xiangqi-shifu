"""严格局面校验（送引擎前必须全过；Pikafish 遇非法局面会 exit(1)）。"""
from __future__ import annotations

from dataclasses import dataclass, asdict

from .board import ALL_PIECES, BLACK_PIECES, RED_PIECES, Position
from .legal import has_no_legal_moves, is_in_check, side_can_capture_enemy_king


@dataclass
class Problem:
    code: str
    message: str

    def dict(self) -> dict:
        return asdict(self)


RED_BISHOP_POINTS = {(2, 9), (6, 9), (0, 7), (4, 7), (8, 7), (2, 5), (6, 5)}
BLACK_BISHOP_POINTS = {(2, 0), (6, 0), (0, 2), (4, 2), (8, 2), (2, 4), (6, 4)}
RED_ADVISOR_POINTS = {(3, 9), (5, 9), (4, 8), (3, 7), (5, 7)}
BLACK_ADVISOR_POINTS = {(3, 0), (5, 0), (4, 1), (3, 2), (5, 2)}
MAX_COUNT = {"R": 2, "N": 2, "B": 2, "A": 2, "K": 1, "C": 2, "P": 5}


def _validate_structure(pos: Position, problems: list[Problem]) -> None:
    if len(pos.cells) != 10 or any(len(r) != 9 for r in pos.cells):
        problems.append(Problem("E202", "棋盘必须是 10 行 × 9 列"))
        return
    for j in range(10):
        for i in range(9):
            c = pos.cells[j][i]
            if c is not None and c not in ALL_PIECES:
                problems.append(Problem("E202", f"非法棋子字符 {c!r} @({i},{j})"))
    if pos.halfmove < 0 or pos.halfmove > 119:
        problems.append(Problem("E202", f"半回合计数越界: {pos.halfmove}（应 0–119）"))
    if pos.fullmove < 0 or pos.fullmove > 100000:
        problems.append(Problem("E202", f"回合数越界: {pos.fullmove}"))


def validate_position(pos: Position, check_side_capture: bool = True) -> list[Problem]:
    """返回问题列表，空列表 = 合法（可安全送入 Pikafish）。"""
    problems: list[Problem] = []
    _validate_structure(pos, problems)
    if problems:
        return problems

    total = len(pos.pieces())
    if total > 32:
        problems.append(Problem("E202", f"总子数 {total} 超过 32"))

    for side, charset, label in (("w", RED_PIECES, "红方"), ("b", BLACK_PIECES, "黑方")):
        counts: dict[str, int] = {}
        for _, c in pos.pieces(side):
            counts[c.upper()] = counts.get(c.upper(), 0) + 1
        if counts.get("K", 0) != 1:
            problems.append(Problem("E202", f"{label}帅/将数量必须恰好 1 个，当前 {counts.get('K', 0)} 个"))
        for kind, limit in MAX_COUNT.items():
            if counts.get(kind, 0) > limit:
                problems.append(Problem("E202", f"{label}{kind} 数量 {counts[kind]} 超过上限 {limit}"))

    # 棋子落点合法性
    for sq, c in pos.pieces():
        i, j = ord(sq[0]) - 97, 9 - int(sq[1])
        kind = c.upper()
        is_red = c in RED_PIECES
        if kind == "K":
            ok = (3 <= i <= 5) and ((7 <= j <= 9) if is_red else (0 <= j <= 2))
            if not ok:
                problems.append(Problem("E202", f"{'红帅' if is_red else '黑将'}在九宫外 ({i},{j}) 即 {sq}"))
        elif kind == "A":
            pts = RED_ADVISOR_POINTS if is_red else BLACK_ADVISOR_POINTS
            if (i, j) not in pts:
                problems.append(Problem("E202", f"仕/士在非法点 {sq}"))
        elif kind == "B":
            pts = RED_BISHOP_POINTS if is_red else BLACK_BISHOP_POINTS
            if (i, j) not in pts:
                problems.append(Problem("E202", f"相/象在非法点 {sq}"))
        elif kind == "P":
            if is_red:
                # 红兵：j>=5 未过河只能在偶数列；j<=4 已过河任意列
                if j >= 5 and i % 2 != 0:
                    problems.append(Problem("E202", f"红兵在非法点 {sq}"))
            else:
                if j <= 4 and i % 2 != 0:
                    problems.append(Problem("E202", f"黑卒在非法点 {sq}"))

    if problems:
        return problems

    if check_side_capture and side_can_capture_enemy_king(pos):
        problems.append(Problem("E202", "走子方可以直接吃对方将帅（含飞将），局面非法（King can be captured）"))
    return problems


def is_valid_position(pos: Position) -> bool:
    return not validate_position(pos)


def game_status(pos: Position) -> dict:
    """终局/将军状态（供事实包使用）。"""
    in_check = is_in_check(pos, pos.side)
    no_moves = has_no_legal_moves(pos)
    return {
        "in_check": in_check,
        "checkmate": in_check and no_moves,
        "stalemate_loss": (not in_check) and no_moves,  # 象棋困毙即负
        "terminal": no_moves,
    }

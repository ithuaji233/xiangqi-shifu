"""规则层：cchess 薄封装（合法性、将军、终局、着法枚举）。

坑：cchess 的 create_moves() 与 is_valid_iccs_move() 只做“伪合法”检查（不排除走后己方被将军/将帅照面），
必须叠加 is_checked_move()（走后己方被将）过滤，否则差分/合法着法会放进送将的着法。
"""
from __future__ import annotations

from cchess import ChessBoard
from cchess.common import iccs2pos, pos2iccs

from .board import Position, opposite


def to_board(pos: Position) -> ChessBoard:
    """full FEN 自带走子方，cchess 的 ChessBoard(fen) 会设置 move_player。"""
    return ChessBoard(pos.to_fen())


def legal_moves(pos: Position) -> list[str]:
    """真正合法的着法：伪合法候选里剔除走后己方被将军的着法。"""
    b = to_board(pos)
    out: list[str] = []
    for src, dst in b.create_moves():
        if b.is_checked_move(src, dst):
            continue
        out.append(pos2iccs(src, dst))
    return out


def is_legal_move(pos: Position, iccs: str) -> bool:
    iccs = iccs.replace("-", "").strip().lower()
    if len(iccs) != 4:
        return False
    b = to_board(pos)
    try:
        src, dst = iccs2pos(iccs)
    except Exception:
        return False
    if not b.is_valid_move(src, dst):
        return False
    try:
        return not b.is_checked_move(src, dst)
    except Exception:
        return False


def is_in_check(pos: Position, side: str) -> bool:
    """side 方是否正被将军（轮 side 走时表示“被将军”）。"""
    probe = pos.copy()
    probe.side = opposite(side)
    return to_board(probe).is_checking()


def gives_check(pos: Position, iccs: str) -> bool:
    probe = pos.copy()
    probe.apply_iccs(iccs)
    return is_in_check(probe, probe.side)


def has_no_legal_moves(pos: Position) -> bool:
    return len(legal_moves(pos)) == 0


def side_can_capture_enemy_king(pos: Position) -> bool:
    """走子方是否可以直接吃掉对方将帅（含飞将）——Pikafish 会判 King can be captured。"""
    b = to_board(pos)
    enemy_side = opposite(pos.side)
    k = pos.find_king(enemy_side)
    if k is None:
        return False
    target = (k[0], 9 - k[1])  # 本项目 j(0=黑底线) → cchess y(=ICCS rank)
    for piece in b.get_pieces(b.move_player):
        try:
            if piece.is_valid_move(target):
                return True
        except Exception:
            continue
    return False


def apply_move(pos: Position, iccs: str) -> Position:
    nxt = pos.copy()
    nxt.apply_iccs(iccs)
    nxt.fullmove += 1 if nxt.side == "w" else 0
    return nxt

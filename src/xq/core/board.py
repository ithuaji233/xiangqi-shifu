"""坐标、棋盘表示与 FEN 编解码（M3 基础）。

约定（全项目统一，见 DEVELOPMENT_PLAN §3）：
- ICCS / UCI：文件 a..i（i=0..8），rank 0..9；rank 0 = 红方底线，rank 9 = 黑方底线。
- 规范网格 cells[j][i]：j=0 → FEN 第 0 行（黑方底线，rank 9）；j=9 → FEN 第 9 行（红方底线，rank 0）。
  ICCS 坐标 = chr(97+i) + str(9-j)。
- 棋子码：FEN 字母，大写红（R N B A K C P），小写黑（r n b a k c p），没有 Q。
- 走子方 side：'w' = 红，'b' = 黑（Pikafish 约定）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

START_FEN = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1"

RED_PIECES = set("RNBAKCP")
BLACK_PIECES = set("rnbakcp")
ALL_PIECES = RED_PIECES | BLACK_PIECES
PIECE_KIND = {c.upper(): c.upper() for c in ALL_PIECES}


def sq_to_ij(sq: str) -> tuple[int, int]:
    """ICCS 坐标 → 网格 (i, j)。i=0..8 左→右，j=0..9（0=黑方底线）。"""
    return ord(sq[0]) - 97, 9 - int(sq[1])


def ij_to_sq(i: int, j: int) -> str:
    return f"{chr(97 + i)}{9 - j}"


def parse_iccs_move(iccs: str) -> tuple[tuple[int, int], tuple[int, int]]:
    s = iccs.replace("-", "").strip().lower()
    if len(s) != 4:
        raise ValueError(f"非法 ICCS 着法: {iccs!r}")
    return sq_to_ij(s[:2]), sq_to_ij(s[2:])


def move_to_iccs(src: tuple[int, int], dst: tuple[int, int]) -> str:
    return ij_to_sq(*src) + ij_to_sq(*dst)


def opposite(side: str) -> str:
    return "b" if side == "w" else "w"


@dataclass
class Position:
    cells: list[list[str | None]] = field(default_factory=lambda: [[None] * 9 for _ in range(10)])
    side: str = "w"
    halfmove: int = 0
    fullmove: int = 1

    # ---------- FEN ----------
    @classmethod
    def from_fen(cls, fen: str) -> "Position":
        parts = fen.strip().split()
        if not parts:
            raise ValueError("空 FEN")
        rows = parts[0].split("/")
        if len(rows) != 10:
            raise ValueError(f"FEN 行数必须为 10，得到 {len(rows)}")
        cells: list[list[str | None]] = []
        for row in rows:
            line: list[str | None] = []
            for ch in row:
                if ch.isdigit():
                    n = int(ch)
                    if n < 1 or n > 9:
                        raise ValueError(f"非法 FEN 数字: {ch}")
                    line.extend([None] * n)
                elif ch in ALL_PIECES:
                    line.append(ch)
                else:
                    raise ValueError(f"非法 FEN 字符: {ch}")
            if len(line) != 9:
                raise ValueError(f"FEN 行宽必须为 9，得到 {len(line)}: {row}")
            cells.append(line)
        side = parts[1] if len(parts) > 1 else "w"
        if side not in ("w", "b"):
            raise ValueError(f"非法走子方: {side}")
        hm = int(parts[4]) if len(parts) > 4 else 0
        fm = int(parts[5]) if len(parts) > 5 else 1
        return cls(cells=cells, side=side, halfmove=hm, fullmove=fm)

    def to_fen(self) -> str:
        rows = []
        for j in range(10):
            s = ""
            empty = 0
            for i in range(9):
                c = self.cells[j][i]
                if c is None:
                    empty += 1
                else:
                    if empty:
                        s += str(empty)
                        empty = 0
                    s += c
            if empty:
                s += str(empty)
            rows.append(s)
        return f"{'/'.join(rows)} {self.side} - - {self.halfmove} {self.fullmove}"

    def board_fen(self) -> str:
        return self.to_fen().split()[0]

    # ---------- 访问 ----------
    def get(self, sq: str) -> str | None:
        i, j = sq_to_ij(sq)
        return self.cells[j][i]

    def set(self, sq: str, piece: str | None) -> None:
        i, j = sq_to_ij(sq)
        self.cells[j][i] = piece

    def copy(self) -> "Position":
        return Position([row[:] for row in self.cells], self.side, self.halfmove, self.fullmove)

    def find_king(self, side: str) -> tuple[int, int] | None:
        target = "K" if side == "w" else "k"
        for j in range(10):
            for i in range(9):
                if self.cells[j][i] == target:
                    return i, j
        return None

    def pieces(self, side: str | None = None) -> list[tuple[str, str]]:
        """返回 [(square, piece_char), ...]；side='w' 只返回红方等。"""
        out = []
        for j in range(10):
            for i in range(9):
                c = self.cells[j][i]
                if c is None:
                    continue
                if side == "w" and c not in RED_PIECES:
                    continue
                if side == "b" and c not in BLACK_PIECES:
                    continue
                out.append((ij_to_sq(i, j), c))
        return out

    def material(self) -> dict[str, dict[str, int]]:
        """双方子力计数（不含帅/将），键为 FEN 大写兵种字母。"""
        out = {"red": {}, "black": {}}
        for _, c in self.pieces():
            key = c.upper()
            if key == "K":
                continue
            side_key = "red" if c.isupper() else "black"
            out[side_key][key] = out[side_key].get(key, 0) + 1
        return out

    def rotated180(self) -> "Position":
        """棋盘 180° 旋转并交换走子方（用于屏幕朝向纠正，不用于分析）。"""
        cells = [[self.cells[9 - j][8 - i] for i in range(9)] for j in range(10)]
        return Position(cells=cells, side=opposite(self.side), halfmove=self.halfmove, fullmove=self.fullmove)

    def apply_iccs(self, iccs: str) -> str | None:
        """在本地棋盘上执行一步（不做合法性校验，仅供展示/差分用），返回被吃子。"""
        src, dst = parse_iccs_move(iccs)
        captured = self.cells[dst[1]][dst[0]]
        self.cells[dst[1]][dst[0]] = self.cells[src[1]][src[0]]
        self.cells[src[1]][src[0]] = None
        self.side = opposite(self.side)
        return captured


def grid_from_screen(screen_grid: list[list[str | None]], flip: bool) -> list[list[str | None]]:
    """屏幕 10×9（行 0 在上）→ 规范网格 cells[j][i]。

    flip=True：截图里黑方在下方（红方在上方，即 180° 视角），屏幕 (r, k) → (i=8-k, j=9-r)。
    flip=False：截图里红方在下方（常规视角），屏幕 (r, k) → (i=k, j=r)。
    """
    cells: list[list[str | None]] = [[None] * 9 for _ in range(10)]
    for r in range(10):
        for k in range(9):
            if flip:
                cells[9 - r][8 - k] = screen_grid[r][k]
            else:
                cells[r][k] = screen_grid[r][k]
    return cells


def screen_cell_of(i: int, j: int, flip: bool) -> tuple[int, int]:
    """规范网格 (i, j) → 屏幕 (row, col)。"""
    if flip:
        return 9 - j, 8 - i
    return j, i


def fen_piece_to_xiangqiboard(code: str) -> str:
    """FEN 棋子码 → xiangqiboard.js 棋子码（红方前缀 r，黑方前缀 b）。"""
    return ("r" if code.isupper() else "b") + code.upper()

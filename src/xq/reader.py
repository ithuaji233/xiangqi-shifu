"""M2 识别层：标定 profile、模板自举、90 格分类、屏幕网格 → FEN。

约束（对应规划书 §6.2）：
- 切 0.92*dx 见方（PATCH=60）→ HSV 红/暗两张掩膜 → 2×2 开运算去细线 → 只留 r≤27 内圈（排除选中光环/高亮框）。
- 内圈笔画 <2% 判空（本实现用环带木色判据取代，已在 12 张样本上验证）。
- 快路径指纹哈希省略（样本量小），慢路径 ±2px 平移 IoU argmax。
- top1<0.55 或 top1-top2<0.10 → 低置信，必须被拦下（G1 零静默错误）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .core.board import Position, grid_from_screen

PATCH = 60
HALF = PATCH // 2
CORE_R = 27
RING_IN, RING_OUT = 24, 34
LOW_IOU = 0.55
LOW_MARGIN = 0.10

_yy, _xx = np.mgrid[-HALF:HALF, -HALF:HALF]
_RR = np.sqrt(_xx.astype(np.float32) ** 2 + _yy.astype(np.float32) ** 2)
_CORE = _RR <= CORE_R
_RING = (_RR >= RING_IN) & (_RR <= RING_OUT)
_CORE_U8 = _CORE.astype(np.uint8)
_KERNEL = np.ones((2, 2), np.uint8)

PIECE_CODES = ("rR", "rN", "rB", "rA", "rK", "rC", "rP", "bR", "bN", "bB", "bA", "bK", "bC", "bP")
CODE_TO_FEN = {
    "rR": "R", "rN": "N", "rB": "B", "rA": "A", "rK": "K", "rC": "C", "rP": "P",
    "bR": "r", "bN": "n", "bB": "b", "bA": "a", "bK": "k", "bC": "c", "bP": "p",
}


def load_image(path: str | Path) -> np.ndarray:
    """OpenCV 在 Windows 中文路径下 imread 会失败，统一走 imdecode。"""
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"无法解码图像: {path}")
    return img


@dataclass
class Profile:
    profile_id: str
    width: int
    height: int
    x0: float
    y0: float
    dx: float
    dy: float
    flip: bool = False
    skin_id: str = "default"
    device_model: str = "unknown"
    app_package: str = "unknown"
    orientation: str = "portrait"

    @classmethod
    def from_points(cls, p1: tuple[float, float], p2: tuple[float, float], width: int, height: int, **kw: Any) -> "Profile":
        """标定：点左上交叉点与右下交叉点 → 网格步长。"""
        return cls(
            width=width,
            height=height,
            x0=float(p1[0]),
            y0=float(p1[1]),
            dx=(float(p2[0]) - float(p1[0])) / 8.0,
            dy=(float(p2[1]) - float(p1[1])) / 9.0,
            **kw,
        )

    @classmethod
    def from_json(cls, path: str | Path) -> "Profile":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        fields = {k: data[k] for k in cls.__dataclass_fields__ if k in data}
        return cls(**fields)

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}

    def center(self, k: int, r: int) -> tuple[float, float]:
        """屏幕格 (列 k 左→右 0..8, 行 r 上→下 0..9) → 交叉点像素。"""
        return self.x0 + k * self.dx, self.y0 + r * self.dy

    def roi(self, margin: int = 46) -> tuple[int, int, int, int]:
        """棋盘 ROI (x, y, w, h)，供稳定性检查与裁剪。"""
        x = max(0, int(self.x0 - margin))
        y = max(0, int(self.y0 - margin))
        w = int(self.x0 + 8 * self.dx + margin) - x
        h = int(self.y0 + 9 * self.dy + margin) - y
        return x, y, w, h

    def patch(self, img: np.ndarray, k: int, r: int) -> np.ndarray:
        cx, cy = self.center(k, r)
        x, y = int(round(cx)), int(round(cy))
        if y - HALF < 0 or x - HALF < 0 or y + HALF > img.shape[0] or x + HALF > img.shape[1]:
            raise ValueError(f"格 ({k},{r}) 超出图像范围 {img.shape[1]}x{img.shape[0]}")
        return img[y - HALF:y + HALF, x - HALF:x + HALF]

    def check_image(self, img: np.ndarray) -> list[str]:
        problems: list[str] = []
        if img.shape[0] != self.height or img.shape[1] != self.width:
            problems.append(
                f"截图分辨率 {img.shape[1]}x{img.shape[0]} 与 profile {self.width}x{self.height} 不一致，需重新标定"
            )
        return problems


def canon_of_screen(k: int, r: int, flip: bool) -> tuple[int, int]:
    """屏幕格 (k, r) → 规范网格 (i, j)。flip=True：红上黑下（180° 视角）。"""
    if flip:
        return 8 - k, 9 - r
    return k, r


def detect_screen_flip(grid: list[list[str | None]], default: bool = False) -> bool:
    """按棋子分布判断屏幕视角：红方在上（flip=True）还是红方在下（flip=False）。"""
    king_r: list[int] = []
    king_b: list[int] = []
    red_rows: list[int] = []
    for r, row in enumerate(grid):
        for v in row:
            if not v:
                continue
            if v == "rK":
                king_r.append(r)
            elif v == "bK":
                king_b.append(r)
            if v[0] == "r":
                red_rows.append(r)
    if king_r:
        return (sum(king_r) / len(king_r)) < 4.5
    if king_b:
        return (sum(king_b) / len(king_b)) > 4.5
    if red_rows:
        return (sum(red_rows) / len(red_rows)) < 4.5
    return default


def screen_of_canon(i: int, j: int, flip: bool) -> tuple[int, int]:
    if flip:
        return 8 - i, 9 - j
    return i, j


def cell_features(p: np.ndarray) -> tuple[float, str, np.ndarray, int, int]:
    """单格特征：返回 (木色环带占比, 'r'|'b', 笔画掩膜, 红像素数, 暗像素数)。"""
    pi = p.astype(np.int16)
    wood = ((pi[..., 2] - pi[..., 0]) > 45) & (pi[..., 2] > 120)
    ws = float(wood[_RING].mean())
    hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    red = (((H <= 9) | (H >= 170)) & (S >= 95) & (V >= 55)).astype(np.uint8)
    dark = (V <= 105).astype(np.uint8)
    rn = int((red & _CORE_U8).sum())
    dn = int((dark & _CORE_U8).sum())
    side = "r" if rn > dn else "b"
    m = (red if rn > dn else dark) & _CORE_U8
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, _KERNEL)
    return ws, side, m.astype(bool), rn, dn


def center_mask(m: np.ndarray) -> np.ndarray:
    """按像素质心平移到 patch 中心，消除棋子绘制位置抖动导致的错位。"""
    ys, xs = np.nonzero(m)
    if len(xs) == 0:
        return m
    dx = int(round((m.shape[1] - 1) / 2.0 - float(xs.mean())))
    dy = int(round((m.shape[0] - 1) / 2.0 - float(ys.mean())))
    return np.roll(np.roll(m, dy, 0), dx, 1)


def iou_shift(a: np.ndarray, b: np.ndarray, radius: int = 2) -> tuple[float, tuple[int, int]]:
    """±radius 平移下 a 与 b 的最大 IoU 及对应位移。"""
    best, best_shift = 0.0, (0, 0)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            shifted = np.roll(np.roll(b, dy, 0), dx, 1)
            union = int((a | shifted).sum())
            if union:
                val = int((a & shifted).sum()) / union
                if val > best:
                    best, best_shift = val, (dx, dy)
    return best, best_shift


@dataclass
class TemplateSet:
    masks: dict[str, list[np.ndarray]] = field(default_factory=dict)

    @classmethod
    def bootstrap(cls, img: np.ndarray, profile: Profile, known_fen: str) -> "TemplateSet":
        """零标注自举：>=1 张已知 FEN 的截图即可切出全部出现过的棋子模板。"""
        pos = Position.from_fen(known_fen)
        ts = cls()
        for r in range(10):
            for k in range(9):
                i, j = canon_of_screen(k, r, profile.flip)
                ch = pos.cells[j][i]
                if ch is None:
                    continue
                ws, side, mask, _, _ = cell_features(profile.patch(img, k, r))
                if ws < 0.5:
                    continue
                code = ("r" if ch.isupper() else "b") + ch.upper()
                if code[0] != side:
                    continue
                ts.masks.setdefault(code, []).append(mask)
        return ts

    def missing_codes(self) -> list[str]:
        return [c for c in PIECE_CODES if not self.masks.get(c)]

    def add_from(self, img: np.ndarray, profile: Profile, rec: dict[str, Any], min_iou: float = 0.62) -> int:
        """从高置信识别结果累积新模板（缺失类/新姿态），返回新增数量。"""
        added = 0
        for r in range(10):
            for k in range(9):
                d = rec["detail"][r][k]
                if not d or d["iou"] < min_iou:
                    continue
                ws, side, mask, _, _ = cell_features(profile.patch(img, k, r))
                if ws < 0.5 or side != d["code"][0]:
                    continue
                cm = center_mask(mask)
                tlist = self.masks.setdefault(d["code"], [])
                best = max((iou_shift(cm, center_mask(t))[0] for t in tlist), default=0.0)
                if best < min_iou:
                    tlist.append(cm)
                    added += 1
        return added

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        arrays = {
            f"{code}__{idx}": m.astype(np.uint8)
            for code, tlist in self.masks.items()
            for idx, m in enumerate(tlist)
        }
        np.savez_compressed(str(path), **arrays)

    @classmethod
    def load(cls, path: str | Path) -> "TemplateSet":
        data = np.load(str(path))
        out: dict[str, list[np.ndarray]] = {}
        for key in data.files:
            code = key.split("__")[0]
            out.setdefault(code, []).append(data[key].astype(bool))
        return cls(masks=out)


def recognize(img: np.ndarray, profile: Profile, templates: TemplateSet) -> dict[str, Any]:
    """90 格识别 → 屏幕网格 + 明细 + 低置信清单。"""
    grid: list[list[str | None]] = []
    detail: list[list[dict[str, Any] | None]] = []
    low_conf: list[dict[str, Any]] = []
    ctpl = {code: [center_mask(t) for t in tlist] for code, tlist in templates.masks.items()}
    for r in range(10):
        grow: list[str | None] = []
        drow: list[dict[str, Any] | None] = []
        for k in range(9):
            p = profile.patch(img, k, r)
            ws, side, mask, _, _ = cell_features(p)
            if ws < 0.5:
                grow.append(None)
                drow.append(None)
                continue
            cm = center_mask(mask)
            scores: list[tuple[float, str]] = []
            for code, tlist in ctpl.items():
                if code[0] != side:
                    continue
                best = 0.0
                for t in tlist:
                    val, _ = iou_shift(cm, t)
                    if val > best:
                        best = val
                scores.append((best, code))
            if not scores:
                grow.append(None)
                drow.append({"code": None, "iou": 0.0, "margin": 0.0})
                low_conf.append({"r": r, "k": k, "code": None, "iou": 0.0, "margin": 0.0, "reason": "no_template"})
                continue
            scores.sort(reverse=True)
            s1, c1 = scores[0]
            s2 = scores[1][0] if len(scores) > 1 else 0.0
            margin = s1 - s2
            grow.append(c1)
            d = {"code": c1, "iou": round(float(s1), 3), "margin": round(float(margin), 3)}
            drow.append(d)
            if s1 < LOW_IOU or margin < LOW_MARGIN:
                low_conf.append({"r": r, "k": k, **d})
        grid.append(grow)
        detail.append(drow)
    ious = [d["iou"] for row in detail for d in row if d]
    margins = [d["margin"] for row in detail for d in row if d]
    return {
        "grid": grid,
        "detail": detail,
        "low_conf": low_conf,
        "min_iou": round(min(ious), 3) if ious else 0.0,
        "min_margin": round(min(margins), 3) if margins else 0.0,
        "pieces": sum(1 for row in grid for v in row if v),
    }


def grid_to_position(screen_grid: list[list[str | None]], flip: bool, side: str = "w") -> Position:
    """两位棋子码网格 → 规范 Position（FEN 单字符）。"""
    raw = grid_from_screen(screen_grid, flip)
    cells = [[CODE_TO_FEN.get(c, c) if c else None for c in row] for row in raw]
    return Position(cells=cells, side=side)


def recognition_to_position(rec: dict[str, Any], profile: Profile, side: str = "w") -> Position:
    return grid_to_position(rec["grid"], profile.flip, side)

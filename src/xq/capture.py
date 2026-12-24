"""M1 采集层：replay（离线样本回放）与 screencap（adb USB）。

- replay：按 manifest 倒计时（由大到小 = 时间先后）回放用户样本，不连设备即可调试全链路。
- screencap：`adb exec-out screencap -p` 取无损 PNG（不用 shell，避免 Windows CRLF 破坏 PNG），
  手动触发、并发度恒为 1；双帧一致性 180ms/最多 3 次；全黑 → E102。scrcpy 只给人看，不参与识别。
"""
from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


class CaptureError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class FrameRef:
    countdown: str
    file: str
    path: Path


class ReplaySource:
    def __init__(self, golden_dir: str | Path):
        self.dir = Path(golden_dir)
        manifest = json.loads((self.dir / "manifest.json").read_text(encoding="utf-8"))
        self.profile_id: str = manifest.get("profile_id", "")
        self.bootstrap: dict[str, str] = manifest.get("bootstrap", {})
        self._frames: list[FrameRef] = [
            FrameRef(f["countdown"], f["file"], self.dir / f["file"]) for f in manifest["frames"]
        ]
        self._bootstrap_path = self.dir / self.bootstrap.get("file", "")

    @classmethod
    def from_root(cls, root: Path, profile_id: str) -> "ReplaySource":
        return cls(root / "tests" / "golden" / profile_id)

    def frames(self) -> list[FrameRef]:
        return list(self._frames)

    def bootstrap_image(self) -> np.ndarray:
        return load_bgr(self._bootstrap_path)

    def load(self, ref: FrameRef) -> np.ndarray:
        return load_bgr(ref.path)


def load_bgr(path: str | Path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise CaptureError("E102", f"无法解码图像: {path}")
    return img


class AdbSource:
    """真机通道。未连接设备时会抛 E103，调用方应回退或提示。"""

    def __init__(self, serial: str | None = None, timeout_s: float = 5.0):
        self.serial = serial
        self.timeout_s = timeout_s

    def _base_cmd(self) -> list[str]:
        cmd = ["adb"]
        if self.serial:
            cmd += ["-s", self.serial]
        return cmd

    def capture_png(self) -> bytes:
        cmd = self._base_cmd() + ["exec-out", "screencap", "-p"]
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.timeout_s,
                creationflags=0x08000000,  # CREATE_NO_WINDOW
            )
        except FileNotFoundError as exc:
            raise CaptureError("E103", "未找到 adb，请安装 platform-tools") from exc
        except subprocess.TimeoutExpired as exc:
            raise CaptureError("E103", "adb screencap 超时") from exc
        if proc.returncode != 0 or not proc.stdout.startswith(b"\x89PNG"):
            raise CaptureError("E103", f"adb 无设备或截图失败: {proc.stderr.decode('utf-8', 'replace')[:200]}")
        return proc.stdout

    def capture(self, profile_problems: list[str] | None = None) -> np.ndarray:
        data = self.capture_png()
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise CaptureError("E102", "screencap 返回无法解码的 PNG")
        if float(img.mean()) < 3.0:
            raise CaptureError("E102", "截图全黑（可能应用启用了 FLAG_SECURE）")
        return img

    def capture_stable(self, roi: tuple[int, int, int, int], gap_ms: int = 180, tries: int = 3) -> np.ndarray:
        """双帧一致性：棋盘 ROI 平均绝对差 <1.0 才继续；最多 tries 次；仍不稳 → E101。"""
        x, y, w, h = roi
        prev: np.ndarray | None = None
        for _ in range(max(1, tries)):
            img = self.capture()
            crop = img[y:y + h, x:x + w].astype(np.int16)
            if prev is not None:
                diff = float(np.abs(crop - prev).mean())
                if diff < 1.0:
                    return img
            prev = crop
            time.sleep(gap_ms / 1000.0)
        raise CaptureError("E101", "画面仍在动画中（双帧差异过大），等落子动画结束再点分析")

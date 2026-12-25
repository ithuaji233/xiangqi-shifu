"""M1 采集层：replay（离线样本回放）、screencap（adb USB）与 http（ScreenStream 屏幕流）。

- replay：按 manifest 倒计时（由大到小 = 时间先后）回放用户样本，不连设备即可调试全链路。
- screencap：`adb exec-out screencap -p` 取无损 PNG（不用 shell，避免 Windows CRLF 破坏 PNG），
  手动触发、并发度恒为 1；双帧一致性 180ms/最多 3 次；全黑 → E102。scrcpy 只给人看，不参与识别。
- http：抓 ScreenStream（Android 共享屏幕 App）HTTP 快照 /jpeg，或从 /mjpeg 流截一帧；帧尺寸与
  profile 不一致时（如 App 50% 缩放 360x800）双三次放大到 profile 尺寸；双帧一致性与黑屏判据同上。
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
        return _capture_stable(self.capture, roi, gap_ms, tries)


def _capture_stable(get_frame, roi: tuple[int, int, int, int], gap_ms: int = 180, tries: int = 3) -> np.ndarray:
    """双帧一致性：棋盘 ROI 平均绝对差 <1.0 才继续；最多 tries 次；仍不稳 → E101。"""
    x, y, w, h = roi
    prev: np.ndarray | None = None
    for _ in range(max(1, tries)):
        img = get_frame()
        crop = img[y:y + h, x:x + w].astype(np.int16)
        if prev is not None:
            diff = float(np.abs(crop - prev).mean())
            if diff < 1.0:
                return img
        prev = crop
        time.sleep(gap_ms / 1000.0)
    raise CaptureError("E101", "画面仍在动画中（双帧差异过大），等落子动画结束再点分析")


class HttpSource:
    """无线真机通道：ScreenStream（Android 共享屏幕 App）HTTP 快照 /jpeg 或 MJPEG 流 /mjpeg。

    - 配置页面基地址（如 http://192.168.15.70:8080）时自动走快照接口 /jpeg；
    - 配置 /mjpeg 流地址时从 multipart 响应截取一帧 JPEG；
    - 帧尺寸与 profile 不一致时校验宽高比后双三次放大到 profile 尺寸（App 50% 缩放 360x800 → 720x1600）；
    - 不可达/HTTP 错误 → E103；解码失败/全黑/非 JPEG → E102；比例与 profile 不符 → E202。
    """

    def __init__(self, url: str, timeout_s: float = 5.0):
        raw = (url or "").strip().rstrip("/")
        if not raw:
            raise CaptureError("E103", "未配置 capture.stream_url")
        if "://" not in raw:
            raw = "http://" + raw
        self.url = raw
        self.timeout_s = timeout_s
        self._mode = "stream" if raw.lower().endswith("/mjpeg") else "snapshot"
        self._endpoint = raw if raw.lower().endswith(("/jpeg", "/mjpeg")) else raw + "/jpeg"

    def _open(self) -> Any:
        req = urllib.request.Request(self._endpoint, headers={"Cache-Control": "no-store"})
        try:
            return urllib.request.urlopen(req, timeout=self.timeout_s)
        except urllib.error.HTTPError as exc:
            raise CaptureError("E103", f"屏幕流返回 HTTP {exc.code}：{self._endpoint}"
                                        "（App 开启 PIN 时请先关闭锁定）") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise CaptureError("E103", f"屏幕流不可达：{self._endpoint}（{exc}）") from exc

    def _fetch_snapshot(self) -> bytes:
        with self._open() as resp:
            return resp.read()

    def _fetch_from_stream(self) -> bytes:
        resp = self._open()
        try:
            buf = bytearray()
            while len(buf) < 4 * 1024 * 1024:
                chunk = resp.read(4096)
                if not chunk:
                    break
                buf.extend(chunk)
                start = buf.find(b"\xff\xd8")
                if start >= 0:
                    end = buf.find(b"\xff\xd9", start + 2)
                    if end >= 0:
                        return bytes(buf[start:end + 2])
            raise CaptureError("E102", f"MJPEG 流未返回完整 JPEG 帧：{self._endpoint}")
        finally:
            resp.close()

    def capture(self, target_size: tuple[int, int] | None = None) -> np.ndarray:
        data = self._fetch_from_stream() if self._mode == "stream" else self._fetch_snapshot()
        if not data.startswith(b"\xff\xd8"):
            raise CaptureError("E103", f"屏幕流返回的不是 JPEG（手机上可能未开始共享屏幕）：{self._endpoint}")
        img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise CaptureError("E102", "屏幕流返回无法解码的 JPEG")
        if float(img.mean()) < 3.0:
            raise CaptureError("E102", "屏幕流画面全黑（手机息屏或 ScreenStream 未授权录屏）")
        if target_size is not None:
            tw, th = int(target_size[0]), int(target_size[1])
            h, w = img.shape[:2]
            if (w, h) != (tw, th):
                if abs(w / h - tw / th) > 0.02 * (tw / th):
                    raise CaptureError("E202", f"屏幕流分辨率 {w}x{h} 与 profile {tw}x{th} 比例不一致，"
                                               "请在 App 调整画面缩放/裁切")
                img = cv2.resize(img, (tw, th), interpolation=cv2.INTER_CUBIC)
        return img

    def capture_stable(self, roi: tuple[int, int, int, int], gap_ms: int = 180, tries: int = 3,
                       target_size: tuple[int, int] | None = None) -> np.ndarray:
        return _capture_stable(lambda: self.capture(target_size), roi, gap_ms, tries)

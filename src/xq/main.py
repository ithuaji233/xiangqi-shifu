"""命令行入口：--serve（默认）/ --window（pywebview 可选）/ --debug-replay（离线全链路）。"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn

from . import __version__
from .config import Config, get_config, replay_config
from .pipeline import LEVELS, Pipeline
from .server import create_app


def _cli_emit(typ: str, payload: dict[str, Any]) -> None:
    if typ == "state.status":
        print(f"[status] {payload.get('stage')} {payload.get('message') or ''} "
              f"err={payload.get('error_code')}")
    elif typ == "chain.step":
        print(f"[chain.step] {payload.get('id')} {payload.get('probe')} -> {payload.get('verdict')}")
    elif typ in ("engine.done", "facts.ready", "llm.done", "blind.result", "history.append"):
        print(f"[{typ}] ok")
    elif typ == "engine.health":
        print(f"[engine.health] {payload}")


class _ServerThread(threading.Thread):
    def __init__(self, app: Any, sock: socket.socket, debug: bool, host: str = "127.0.0.1"):
        super().__init__(daemon=True, name="xq-uvicorn")
        port = sock.getsockname()[1]
        self.config = uvicorn.Config(
            app, host=host, port=port,
            log_level="info" if debug else "warning", access_log=debug,
        )
        self.server = uvicorn.Server(self.config)
        self.sock = sock

    def run(self) -> None:
        self.server.run(sockets=[self.sock])

    def wait_started(self, timeout: float = 30.0) -> bool:
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.server.started:
                return True
            if not self.is_alive():
                return False
            time.sleep(0.05)
        return False


def _run_window(url: str, port: int, token: str, args: argparse.Namespace, cfg: Config) -> bool:
    try:
        import webview  # type: ignore
    except Exception:
        print("E501: 未安装 pywebview（或缺少 pythonnet / WebView2 Runtime）。")
        print("安装引导：pip install pywebview pythonnet；Windows 需安装 WebView2 Runtime："
              "https://developer.microsoft.com/microsoft-edge/webview2/")
        print(f"或直接用浏览器打开：{url}")
        return False
    dev = os.environ.get("XQ_DEV") == "1"
    target = (
        f"http://127.0.0.1:5173/?token={token}&api=http://127.0.0.1:{port}"
        if dev else url
    )
    w = cfg.get("ui.window", {}) or {}
    width = int(w.get("width", 1360))
    height = int(w.get("height", 900))
    min_w = int(w.get("min_width", 1180))
    min_h = int(w.get("min_height", 760))
    win = webview.create_window("象棋师父", target, width=width, height=height, min_size=(min_w, min_h))
    if not args.debug:
        lock_js = (
            "document.addEventListener('contextmenu', function(e){e.preventDefault();});"
            "window.open = function(){ return null; };"
            "document.addEventListener('click', function(e){"
            "var a=e.target&&e.target.closest?e.target.closest('a[href]'):null;"
            "if(a&&/^https?:/i.test(a.href)&&a.origin!==location.origin){e.preventDefault();}"
            "}, true);"
        )

        def _on_loaded() -> None:
            try:
                win.evaluate_js(lock_js)
            except Exception:
                pass

        win.events.loaded += _on_loaded
    webview.start(debug=bool(args.debug))
    return True


def _lan_ips() -> list[str]:
    """取本机局域网出口 IPv4（不发真实数据包，仅路由查找）。"""
    ips: list[str] = []
    for target in (("10.255.255.255", 1), ("8.8.8.8", 80)):
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.connect(target)
                ip = probe.getsockname()[0]
            finally:
                probe.close()
        except OSError:
            continue
        if ip and not ip.startswith("127.") and ip not in ips:
            ips.append(ip)
        if ips:
            break
    return ips


def _serve(args: argparse.Namespace) -> int:
    cfg = get_config()
    if getattr(args, "source", None):
        cfg.data.setdefault("capture", {})["channel"] = args.source
    host = str(cfg.get("ui.host", "0.0.0.0") or "0.0.0.0").strip() or "0.0.0.0"
    token = args.token or secrets.token_urlsafe(24)
    pipe = Pipeline(cfg, start_engines=False)
    app = create_app(cfg, pipeline=pipe, token=token, debug=args.debug, start_engines=True)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, int(args.port or 0)))
    sock.listen(16)
    port = int(sock.getsockname()[1])
    st = _ServerThread(app, sock, bool(args.debug), host=host)
    st.start()
    if not st.wait_started(30.0):
        print("服务启动失败：引擎或 lifespan 初始化超时", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{port}/?token={token}"
    print(f"象棋师父 v{__version__} 已启动：{url}（监听 {host}:{port}）")
    if host in ("0.0.0.0", "::"):
        for ip in _lan_ips():
            print(f"局域网访问：http://{ip}:{port}/?token={token}")
    if args.window:
        if _run_window(url, port, token, args, cfg):
            return 0
        print("回退为浏览器模式，按 Ctrl+C 退出。")
    try:
        while st.is_alive():
            st.join(0.5)
    except KeyboardInterrupt:
        print("\n正在退出…")
    return 0


def _debug_replay(args: argparse.Namespace) -> int:
    cfg = replay_config()
    pipe = Pipeline(cfg, emit=_cli_emit if args.verbose else None, start_engines=False)
    if args.no_llm:
        pipe._llm_disabled = True
    refs = pipe.replay.frames() if pipe.replay is not None else []
    out_root = Path(args.out)
    if args.frame is not None:
        if refs:
            arg = str(args.frame)
            sel = [r for r in refs if r.countdown == arg or r.file == arg]
            if not sel and arg.isdigit():
                idx = int(arg)
                sel = [refs[idx]] if 0 <= idx < len(refs) else []
            if not sel:
                print(f"找不到回放帧：{arg}", file=sys.stderr)
                return 2
            targets = sel
        else:
            targets = [args.frame]
    else:
        targets = list(refs) if refs else [None]
    try:
        for ref in targets:
            frame_arg = ref.countdown if ref is not None else None
            ok = pipe.run_sync(level=args.level, frame=frame_arg, confirm=True)
            if not ok:
                print("busy", file=sys.stderr)
                continue
            label = (ref.countdown.replace(":", "m") + "s") if ref is not None else "frame"
            dumped = pipe.dump_debug(out_root / label)
            n_steps = len(pipe.chain.steps) if pipe.chain is not None else 0
            rec = {
                "frame": frame_arg,
                "fen": pipe.pos.to_fen() if pipe.pos is not None else "",
                "steps": n_steps,
                "bestmove": pipe.bestmove,
                "stage": pipe.status.get("stage"),
                "error_code": pipe.status.get("error_code"),
                "message": pipe.status.get("message"),
                "degraded": bool((pipe.commentary or {}).get("degraded")),
                "out": dumped["dir"],
            }
            print(json.dumps(rec, ensure_ascii=False))
    finally:
        pipe.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="xq", description="象棋师父 v3.1")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--serve", action="store_true", help="启动本地服务（默认）")
    g.add_argument("--window", action="store_true", help="pywebview 桌面窗口（需可选依赖）")
    g.add_argument("--debug-replay", action="store_true", help="离线回放全链路调试")
    p.add_argument("--debug", action="store_true", help="调试模式：/docs + 开发者工具")
    p.add_argument("--frame", default=None, help="debug-replay 指定回放帧（倒计时、文件名或索引）")
    p.add_argument("--out", default="debug_out", help="debug-replay 输出目录")
    p.add_argument("--level", default=None, choices=list(LEVELS), help="探针链级别")
    p.add_argument("--no-llm", action="store_true", help="禁用 LLM（模板兜底）")
    p.add_argument("--verbose", "-v", action="store_true", help="打印流水线事件")
    p.add_argument("--port", type=int, default=0, help="监听端口（默认 OS 随机）")
    p.add_argument("--token", default=None, help="固定会话 token（默认每次随机）")
    p.add_argument("--source", default=None, choices=["replay", "screencap", "http"],
                   help="覆盖 capture.channel（serve 模式）：replay | screencap | http")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)  # type: ignore[attr-defined]
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    if args.debug_replay:
        return _debug_replay(args)
    return _serve(args)


if __name__ == "__main__":
    raise SystemExit(main())

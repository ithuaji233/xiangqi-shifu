"""FastAPI 服务层（M8）：REST + WebSocket + 安全中间件 + /calibrate 独立标定路由。

安全（§5.5）：
- 只接受本机连接；REST 全部校验 X-Session-Token；WS 首帧校验 token；
- CSP 固定、关闭 CORS、/docs 仅 debug；
- /api/* 与 WS payload 严禁图像字段（R4），唯一图像路由是 /calibrate/frame。
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import cv2
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .capture import AdbSource, CaptureError, HttpSource
from .config import ROOT, Config, get_config
from .export import EXPORT_FORMATS
from .pipeline import LEVELS, Pipeline
from .reader import Profile, TemplateSet

CSP = (
    "default-src 'self'; img-src 'self' data:; connect-src 'self' ws://127.0.0.1:*; "
    "script-src 'self'; style-src 'self' 'unsafe-inline'"
)
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient", "::ffff:127.0.0.1"}
PROTECTED_PATHS = {"/calibrate/frame", "/calibrate/save"}
DIST_DIR = ROOT / "web" / "dist"
PUBLIC_DIR = ROOT / "web" / "public"
PLACEHOLDER_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>象棋师父</title></head><body style="font-family:sans-serif;padding:32px;line-height:1.8">
<h1>象棋师父 v3.1</h1>
<p>前端尚未构建。请在 <code>web/</code> 目录执行 <code>npm i &amp;&amp; npm run build</code>，然后刷新本页；</p>
<p>开发模式可设置环境变量 <code>XQ_DEV=1</code> 并以 <code>--window</code> 启动（加载 Vite 5173）。</p>
</body></html>"""


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return obj.model_dump(by_alias=True)
    if hasattr(obj, "to_dict"):
        return obj.to_dict()
    return str(obj)


class Hub:
    """线程安全事件总线：pipeline 线程 publish → asyncio 队列 → 广播给所有已鉴权 WS。"""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(maxsize=4096)
        self.clients: set[WebSocket] = set()
        self.seq: int = 0
        self._task: asyncio.Task[Any] | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name="xq-hub")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except BaseException:
                pass
            self._task = None
        self.clients.clear()

    def publish(self, typ: str, payload: Any) -> None:
        loop = self.loop
        if loop is None or not self.clients:
            return
        try:
            loop.call_soon_threadsafe(self._put, typ, payload)
        except RuntimeError:
            pass

    def _put(self, typ: str, payload: Any) -> None:
        try:
            self.queue.put_nowait((typ, payload))
        except asyncio.QueueFull:
            pass

    def _envelope(self, typ: str, payload: Any) -> dict[str, Any]:
        self.seq += 1
        return {"type": typ, "seq": self.seq, "ts": time.time(), "payload": payload}

    @staticmethod
    def _dumps(ev: dict[str, Any]) -> str:
        return json.dumps(ev, ensure_ascii=False, default=_json_default)

    async def _send(self, ws: WebSocket, text: str) -> bool:
        try:
            await asyncio.wait_for(ws.send_text(text), timeout=2.0)
            return True
        except Exception:
            return False

    async def send_one(self, ws: WebSocket, typ: str, payload: Any) -> None:
        ev = self._envelope(typ, payload)
        await self._send(ws, self._dumps(ev))

    async def _run(self) -> None:
        while True:
            typ, payload = await self.queue.get()
            if not self.clients:
                continue
            text = self._dumps(self._envelope(typ, payload))
            dead: list[WebSocket] = []
            for ws in list(self.clients):
                if not await self._send(ws, text):
                    dead.append(ws)
            for ws in dead:
                self.clients.discard(ws)


def _host_allowed(host: str | None) -> bool:
    return (host or "") in LOCAL_HOSTS


def _token_ok(candidate: str | None, token: str) -> bool:
    if not isinstance(candidate, str):
        return False
    return secrets.compare_digest(candidate.encode("utf-8", "ignore"), token.encode("utf-8"))


def _safe_id(raw: str) -> str:
    return "".join(ch for ch in raw if ch.isalnum() or ch in "_.-")[:64]


def _png_response(img: Any) -> Response:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        return JSONResponse({"ok": False, "error": "E102", "message": "PNG 编码失败"}, status_code=500)
    return Response(content=buf.tobytes(), media_type="image/png", headers={"Cache-Control": "no-store"})


def create_app(
    cfg: Config | None = None,
    *,
    pipeline: Pipeline | None = None,
    token: str | None = None,
    debug: bool | None = None,
    start_engines: bool = True,
) -> FastAPI:
    cfg = cfg or get_config()
    session_token = token or secrets.token_urlsafe(24)
    if debug is None:
        debug = os.environ.get("XQ_DEBUG", "") == "1"
    hub = Hub()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        hub.bind(asyncio.get_running_loop())
        await hub.start()
        try:
            if start_engines and not pipe.engine_health.get("ok"):
                await asyncio.to_thread(pipe.start)
            yield
        finally:
            try:
                await asyncio.to_thread(pipe.close)
            except Exception:
                pass
            await hub.stop()

    app = FastAPI(
        title="象棋师父",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs" if debug else None,
        redoc_url=None,
        openapi_url="/openapi.json" if debug else None,
    )
    app.state.cfg = cfg
    app.state.token = session_token
    app.state.hub = hub
    app.state.debug = bool(debug)
    app.state.calib_frame = None
    pipe = pipeline if pipeline is not None else Pipeline(cfg, emit=hub.publish, start_engines=False)
    if pipeline is not None and pipeline._emit_cb is not None and getattr(pipeline, "_hub_bound", False) is not True:
        # 注入 hub 广播（保留原回调链式调用）
        prev_cb = pipeline._emit_cb

        def _emit_both(typ: str, payload: Any) -> None:
            prev_cb(typ, payload)
            hub.publish(typ, payload)

        pipeline._emit_cb = _emit_both
        pipeline._hub_bound = True
    app.state.pipeline = pipe

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        host = request.client.host if request.client else ""
        if not _host_allowed(host):
            return JSONResponse({"ok": False, "error": "forbidden_host"}, status_code=403)
        path = request.url.path
        if path.startswith("/api/") or path in PROTECTED_PATHS:
            cand = request.headers.get("x-session-token")
            if not _token_ok(cand, session_token) and path in PROTECTED_PATHS:
                cand = request.query_params.get("token")
            if not _token_ok(cand, session_token):
                return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if path.startswith("/api/") or path in PROTECTED_PATHS:
            response.headers["Cache-Control"] = "no-store"
        return response

    async def _body(request: Request) -> dict[str, Any]:
        try:
            data = await request.json()
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------ WebSocket
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        if not _host_allowed(ws.client.host if ws.client else ""):
            await ws.close(code=4403)
            return
        await ws.accept()
        try:
            raw = await asyncio.wait_for(ws.receive_text(), timeout=5.0)
        except Exception:
            try:
                await ws.close(code=4401)
            except Exception:
                pass
            return
        msg: Any = None
        try:
            msg = json.loads(raw)
        except Exception:
            msg = None
        ok = False
        if isinstance(msg, dict) and msg.get("type") in ("auth", "hello"):
            cand = msg.get("token")
            if cand is None and isinstance(msg.get("payload"), dict):
                cand = msg["payload"].get("token")
            ok = _token_ok(cand if isinstance(cand, str) else None, session_token)
        if not ok:
            await ws.close(code=4401)
            return
        hub.clients.add(ws)
        await hub.send_one(ws, "auth.ok", {"version": __version__, "token_ok": True})
        try:
            while True:
                raw = await ws.receive_text()
                try:
                    m = json.loads(raw)
                except Exception:
                    continue
                if isinstance(m, dict) and m.get("type") == "ping":
                    try:
                        await ws.send_text(json.dumps({"type": "pong", "ts": time.time()}))
                    except Exception:
                        break
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            hub.clients.discard(ws)

    # ------------------------------------------------------------------ REST
    @app.get("/api/state")
    async def api_state():
        return pipe.get_state()

    @app.post("/api/analyze")
    async def api_analyze(request: Request):
        body = await _body(request)
        level = body.get("chain_level")
        if level is not None and str(level) not in LEVELS:
            return JSONResponse({"ok": False, "error": "E202", "message": "chain_level 非法"}, status_code=400)
        frame = body.get("frame")
        confirm = bool(body.get("confirm", False))
        use_current = bool(body.get("use_current", False))
        if not use_current and confirm and frame is None and pipe.pos is not None:
            use_current = True
        ok, why = pipe.start_analyze(
            str(level) if level is not None else None,
            frame=frame, confirm=confirm, use_current=use_current,
            multipv=body.get("multipv"), movetime_ms=body.get("movetime_ms"),
        )
        if not ok:
            return JSONResponse({"ok": False, "error": why}, status_code=409)
        return {"ok": True, "started": True}

    @app.post("/api/stop")
    async def api_stop():
        return pipe.stop()

    @app.post("/api/board/correct")
    async def api_board_correct(request: Request):
        return pipe.correct_board(await _body(request))

    @app.post("/api/side")
    async def api_side(request: Request):
        body = await _body(request)
        return pipe.set_side(str(body.get("side") or ""))

    @app.post("/api/orientation")
    async def api_orientation(request: Request):
        body = await _body(request)
        return pipe.set_orientation(str(body.get("orientation") or ""))

    @app.post("/api/blind/start")
    async def api_blind_start(request: Request):
        body = await _body(request)
        level = body.get("chain_level")
        if level is not None and str(level) not in LEVELS:
            return JSONResponse({"ok": False, "error": "E202", "message": "chain_level 非法"}, status_code=400)
        use_current = bool(body.get("use_current", False)) and pipe.pos is not None
        frame = None if use_current else body.get("frame")
        ok, why = pipe.start_analyze(
            str(level) if level is not None else None,
            blind=True, frame=frame, confirm=bool(body.get("confirm", False)), use_current=use_current,
        )
        if not ok:
            return JSONResponse({"ok": False, "error": why}, status_code=409)
        return {"ok": True, "started": True}

    @app.post("/api/blind/submit")
    async def api_blind_submit(request: Request):
        body = await _body(request)
        return pipe.blind_submit(str(body.get("move") or ""), body.get("chain_level"))

    @app.post("/api/chain/replay")
    async def api_chain_replay(request: Request):
        body = await _body(request)
        step_id = str(body.get("step_id") or "")
        if not step_id:
            return JSONResponse({"ok": False, "error": "E202", "message": "缺少 step_id"}, status_code=400)
        return await asyncio.to_thread(pipe.replay_step, step_id)

    @app.get("/api/chain/{step_id}/commands")
    async def api_chain_commands(step_id: str):
        res = pipe.step_commands(step_id)
        if res is None:
            return JSONResponse({"ok": False, "error": "step_not_found", "step_id": step_id}, status_code=404)
        return {"ok": True, **res}

    @app.post("/api/chain/position")
    async def api_chain_position(request: Request):
        body = await _body(request)
        step_id = str(body.get("step_id") or "")
        if body.get("clear") or not step_id:
            pipe.probe_view = None
            pipe._emit("probe.position", None)
            return {"ok": True, "cleared": True}
        res = pipe.probe_position(step_id)
        if not res.get("ok"):
            return JSONResponse(res, status_code=404)
        return res

    @app.post("/api/session/new")
    async def api_session_new():
        return pipe.new_session()

    @app.post("/api/replay")
    async def api_replay(request: Request):
        body = await _body(request)
        aid = body.get("analysis_id")
        try:
            aid_i = int(aid) if aid is not None else None
        except (TypeError, ValueError):
            aid_i = None
        data = pipe.replay_analysis(aid_i)
        if data is None:
            return JSONResponse({"ok": False, "error": "analysis_not_found"}, status_code=404)
        return {"ok": True, "analysis_id": data.get("id")}

    @app.get("/api/history")
    async def api_history():
        return {"ok": True, "history": pipe.history_list()}

    @app.post("/api/history")
    async def api_history_post(request: Request):
        body = await _body(request)
        items = pipe.history_list()
        limit = body.get("limit")
        if isinstance(limit, int) and limit > 0:
            items = items[-limit:]
        return {"ok": True, "history": items}

    def _export(fmt: str, analysis_id: int | None):
        fmt = (fmt or "md").lower()
        if fmt not in EXPORT_FORMATS:
            return JSONResponse({"ok": False, "error": "E202", "message": f"不支持的格式：{fmt}"},
                                status_code=400)
        res = pipe.export(fmt, analysis_id)
        if res is None:
            return JSONResponse({"ok": False, "error": "no_analysis"}, status_code=404)
        return {"ok": True, **res}

    @app.get("/api/export")
    async def api_export_get(request: Request):
        fmt = request.query_params.get("format") or request.query_params.get("fmt") or "md"
        raw_aid = request.query_params.get("analysis_id")
        aid: int | None = None
        if raw_aid:
            try:
                aid = int(raw_aid)
            except ValueError:
                return JSONResponse({"ok": False, "error": "E202", "message": "analysis_id 非法"}, status_code=400)
        return _export(fmt, aid)

    @app.post("/api/export")
    async def api_export_post(request: Request):
        body = await _body(request)
        raw_aid = body.get("analysis_id")
        aid: int | None = None
        if raw_aid is not None:
            try:
                aid = int(raw_aid)
            except (TypeError, ValueError):
                return JSONResponse({"ok": False, "error": "E202", "message": "analysis_id 非法"}, status_code=400)
        return _export(str(body.get("format") or "md"), aid)

    @app.get("/api/settings")
    async def api_settings_get():
        return {"ok": True, "settings": dict(pipe.settings)}

    @app.put("/api/settings")
    @app.post("/api/settings")
    async def api_settings_put(request: Request):
        return pipe.update_settings(await _body(request))

    @app.get("/api/glossary")
    async def api_glossary():
        return {"ok": True, **pipe.glossary()}

    @app.get("/api/health")
    async def api_health():
        return pipe.health()

    @app.post("/api/llm/test")
    async def api_llm_test():
        return await asyncio.to_thread(pipe.test_llm)

    @app.post("/api/log")
    async def api_log(request: Request):
        body = await _body(request)
        try:
            path = cfg.resolve("data/frontend.log")
            path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps({"ts": time.time(), **body}, ensure_ascii=False, default=str)[:16000]
            with path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass
        return {"ok": True}

    @app.get("/api/frames")
    async def api_frames():
        frames: list[dict[str, Any]] = []
        if pipe.replay is not None:
            for i, ref in enumerate(pipe.replay.frames()):
                frames.append({"index": i, "countdown": ref.countdown, "file": ref.file})
        return {
            "ok": True,
            "channel": str(cfg.get("capture.channel", "replay")),
            "profile_id": pipe.profile.profile_id if pipe.profile is not None else "",
            "frames": frames,
        }

    # ------------------------------------------------------------------ 标定（唯一图像路由）
    def _grab_calib_frame(frame_arg: str | None):
        channel = str(cfg.get("capture.channel", "replay") or "replay")
        if channel == "replay" and pipe.replay is not None:
            if frame_arg:
                idx = next((i for i, f in enumerate(pipe.replay.frames())
                            if f.countdown == frame_arg or frame_arg in f.file), None)
                if idx is not None:
                    return pipe.replay.load(pipe.replay.frames()[idx])
            return pipe.replay.bootstrap_image()
        if channel == "http":
            return HttpSource(str(cfg.get("capture.stream_url", "") or "")).capture()
        adb = AdbSource(cfg.get("device.serial"))
        return adb.capture()

    @app.get("/calibrate")
    async def calibrate_page():
        for cand in (DIST_DIR / "calibrate.html", PUBLIC_DIR / "calibrate.html"):
            if cand.exists():
                return FileResponse(cand, media_type="text/html; charset=utf-8")
        return HTMLResponse("<h1>标定页缺失</h1><p>需要 web/dist/calibrate.html 或 web/public/calibrate.html</p>",
                            status_code=404)

    @app.get("/calibrate.js")
    async def calibrate_js():
        for cand in (DIST_DIR / "calibrate.js", PUBLIC_DIR / "calibrate.js"):
            if cand.exists():
                return FileResponse(cand, media_type="application/javascript; charset=utf-8")
        return Response(status_code=404)

    @app.get("/calibrate/frame")
    async def calibrate_frame(request: Request):
        frame_arg = request.query_params.get("frame")
        try:
            img = await asyncio.to_thread(_grab_calib_frame, frame_arg)
        except CaptureError as exc:
            return JSONResponse({"ok": False, "error": exc.code, "message": exc.message}, status_code=400)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": "E103", "message": f"{type(exc).__name__}: {exc}"},
                                status_code=400)
        app.state.calib_frame = img
        return _png_response(img)

    @app.post("/calibrate/save")
    async def calibrate_save(request: Request):
        body = await _body(request)
        try:
            x1, y1 = float(body["x1"]), float(body["y1"])
            x2, y2 = float(body["x2"]), float(body["y2"])
        except (KeyError, TypeError, ValueError):
            return JSONResponse({"ok": False, "error": "E202", "message": "缺少 x1/y1/x2/y2"}, status_code=400)
        if x2 - x1 < 40 or y2 - y1 < 40:
            return JSONResponse({"ok": False, "error": "E202", "message": "两个交叉点距离过小"}, status_code=400)
        img = app.state.calib_frame
        if img is None:
            try:
                img = await asyncio.to_thread(_grab_calib_frame, body.get("frame"))
            except Exception as exc:
                return JSONResponse({"ok": False, "error": "E103", "message": str(exc)}, status_code=400)
        height, width = int(img.shape[0]), int(img.shape[1])
        device_model = str(body.get("device_model") or "unknown")
        app_package = str(body.get("app_package") or "unknown")
        skin_id = str(body.get("skin_id") or "default")
        orientation = str(body.get("orientation") or "portrait")
        pid = _safe_id(str(body.get("profile_id") or ""))
        if not pid:
            pid = _safe_id(f"{app_package}_{width}x{height}")
            if skin_id and skin_id != "default":
                pid = _safe_id(f"{pid}_{skin_id}")
        try:
            profile = Profile.from_points(
                (x1, y1), (x2, y2), width, height,
                profile_id=pid, flip=bool(body.get("flip", False)),
                skin_id=skin_id, device_model=device_model,
                app_package=app_package, orientation=orientation,
            )
        except Exception as exc:
            return JSONResponse({"ok": False, "error": "E202", "message": f"标定失败：{exc}"}, status_code=400)
        profiles_dir = cfg.resolve("profiles")
        profiles_dir.mkdir(parents=True, exist_ok=True)
        (profiles_dir / f"{pid}.json").write_text(
            json.dumps(profile.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        templates_ok = False
        missing: list[str] = []
        known_fen = str(body.get("known_fen") or "").strip()
        tpl_path = profiles_dir / f"templates_{pid}.npz"
        try:
            if known_fen:
                ts = TemplateSet.bootstrap(img, profile, known_fen)
                ts.save(tpl_path)
                pipe.templates = ts
                missing = ts.missing_codes()
                templates_ok = True
            elif tpl_path.exists():
                pipe.templates = TemplateSet.load(tpl_path)
                templates_ok = True
        except Exception as exc:
            return JSONResponse({"ok": False, "error": "E202", "message": f"模板自举失败：{exc}",
                                 "profile": profile.to_dict()}, status_code=400)
        pipe.profile = profile
        return {"ok": True, "profile": profile.to_dict(), "templates": templates_ok,
                "missing_codes": missing, "width": width, "height": height}

    # ------------------------------------------------------------------ 静态前端
    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    if (DIST_DIR / "index.html").exists():
        @app.get("/")
        async def index():
            return FileResponse(DIST_DIR / "index.html", media_type="text/html; charset=utf-8")

        app.mount("/", StaticFiles(directory=str(DIST_DIR), html=True), name="web")
    else:
        @app.get("/")
        async def index_placeholder():
            return HTMLResponse(PLACEHOLDER_HTML)

    return app

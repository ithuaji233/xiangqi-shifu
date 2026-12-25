"""R4 静态/动态检查：API/WS payload 与前端源码严禁图像字段、二进制与截图渲染。

用法：
    python tools/check_r4.py            # 静态检查（协议模型 / 前端源码 / 服务图像路由）
    python tools/check_r4.py --live     # 额外跑一次离线流水线，扫描真实 WS 事件与接口返回值
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

FORBIDDEN_KEY_RE = re.compile(
    r"(?i)(image|img|screenshot|screen_shot|thumbnail|thumb|bitmap|pixel|photo|picture"
    r"|jpeg|jpg|png|webp|base64|b64|data[_-]?url|datauri|frame_img|capture_img|snapshot)"
)
FORBIDDEN_VALUE_RES = [
    re.compile(r"(?i)data:image/"),
    re.compile(r"iVBORw0KGgo"),          # PNG magic base64
    re.compile(r"UklGR[A-Za-z0-9+/=]{20,}"),  # WEBP magic base64
    re.compile(r"/9j/[A-Za-z0-9+/=]{40,}"),   # JPEG magic base64
    re.compile(r"R0lGOD[A-Za-z0-9+/=]{20,}"),  # GIF magic base64
]
_B64_CHARSET_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")

FRONTEND_SINKS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bv-html\s*="), "v-html"),
    (re.compile(r"\.innerHTML\s*="), "innerHTML="),
    (re.compile(r"insertAdjacentHTML\s*\("), "insertAdjacentHTML"),
    (re.compile(r"\.outerHTML\s*="), "outerHTML="),
    (re.compile(r"document\.write\s*\("), "document.write"),
    (re.compile(r"data:image/", re.I), "data:image/"),
    (re.compile(r"<img\b", re.I), "<img>"),
    (re.compile(r"new\s+Image\s*\("), "new Image()"),
]


def _looks_base64(s: str) -> bool:
    compact = re.sub(r"\s+", "", s)
    if len(compact) < 1024 or len(compact) % 4 != 0:
        return False
    return bool(_B64_CHARSET_RE.match(compact))


def scan_payload(obj: Any, path: str = "payload", *, max_depth: int = 12) -> list[str]:
    """递归扫描 payload：禁用图像类键名、二进制对象、内嵌 data URI / base64 大字符串。"""
    out: list[str] = []
    if max_depth <= 0 or obj is None or isinstance(obj, (bool, int, float)):
        return out
    if isinstance(obj, (bytes, bytearray, memoryview)):
        out.append(f"{path}: 禁止二进制数据 ({type(obj).__name__}, {len(obj)} bytes)")
        return out
    if isinstance(obj, str):
        for rx in FORBIDDEN_VALUE_RES:
            if rx.search(obj):
                out.append(f"{path}: 疑似内嵌图像数据/DataURI")
                break
        if _looks_base64(obj):
            out.append(f"{path}: 疑似 base64 大字符串 (len={len(obj)})")
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            if FORBIDDEN_KEY_RE.search(ks):
                out.append(f"{path}.{ks}: 禁用图像类字段名")
            out.extend(scan_payload(v, f"{path}.{ks}", max_depth=max_depth - 1))
        return out
    if isinstance(obj, (list, tuple, set)):
        for i, v in enumerate(obj):
            out.extend(scan_payload(v, f"{path}[{i}]", max_depth=max_depth - 1))
        return out
    if hasattr(obj, "model_dump"):
        try:
            return out + scan_payload(obj.model_dump(by_alias=True), path, max_depth=max_depth)
        except Exception:
            pass
    return out


def check_protocol() -> list[str]:
    """xq.protocol 全部 pydantic 模型的字段名检查。"""
    violations: list[str] = []
    try:
        from pydantic import BaseModel
        from xq import protocol
    except Exception as exc:
        return [f"protocol: 无法导入 xq.protocol: {exc}"]
    seen: set[type] = set()
    for name in dir(protocol):
        obj = getattr(protocol, name)
        if not (isinstance(obj, type) and issubclass(obj, BaseModel) and obj is not BaseModel):
            continue
        if obj in seen:
            continue
        seen.add(obj)
        for fname in (getattr(obj, "model_fields", None) or {}):
            if FORBIDDEN_KEY_RE.search(str(fname)):
                violations.append(f"protocol.{name}.{fname}: 禁用图像类字段名")
    return violations


def check_frontend() -> list[str]:
    """web/src 前端源码：禁用 v-html / innerHTML 等渲染 sink 与图像字段。"""
    src = ROOT / "web" / "src"
    violations: list[str] = []
    if not src.exists():
        return ["web/src: 目录不存在"]
    exts = {".ts", ".vue", ".js", ".css", ".html"}
    for p in sorted(src.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in exts:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = p.relative_to(ROOT).as_posix()
        for i, line in enumerate(text.splitlines(), 1):
            for rx, label in FRONTEND_SINKS:
                if rx.search(line):
                    violations.append(f"{rel}:{i}: 禁用渲染方式 {label}")
    ts = src / "types.ts"
    if ts.exists():
        for i, line in enumerate(ts.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\??\s*:", line)
            if m and FORBIDDEN_KEY_RE.search(m.group(1)):
                violations.append(f"web/src/types.ts:{i}: 禁用图像类字段名 {m.group(1)}")
    return violations


def check_server_image_routes() -> list[str]:
    """服务端只允许 /calibrate/frame（calibrate_frame）返回图像响应。"""
    path = ROOT / "src" / "xq" / "server.py"
    if not path.exists():
        return ["src/xq/server.py: 不存在"]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        return [f"src/xq/server.py: 解析失败 {exc}"]
    violations: list[str] = []

    def route_of(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
        for dec in fn.decorator_list:
            if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr in (
                "get", "post", "put", "delete", "websocket",
            ):
                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                    return dec.args[0].value
        return None

    def own_nodes(fn: ast.FunctionDef | ast.AsyncFunctionDef):
        """遍历函数自身节点，但不进入嵌套的函数定义（内部路由函数单独检查）。"""
        stack: list[ast.AST] = list(fn.body)
        while stack:
            cur = stack.pop()
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            yield cur
            stack.extend(ast.iter_child_nodes(cur))

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        route = route_of(node)
        uses_image = False
        for sub in own_nodes(node):
            if not isinstance(sub, ast.Call):
                continue
            f = sub.func
            name = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
            if name == "_png_response":
                uses_image = True
            for kw in sub.keywords:
                if (kw.arg == "media_type" and isinstance(kw.value, ast.Constant)
                        and isinstance(kw.value.value, str) and kw.value.value.startswith("image/")):
                    uses_image = True
        if uses_image and node.name not in ("_png_response", "calibrate_frame"):
            violations.append(f"server.{node.name}: 非标定路由返回图像（route={route}）")
        if route == "/calibrate/frame" and not uses_image:
            violations.append("server.calibrate_frame: 标定帧路由未返回图像（结构变化，请核对）")
    return violations


def run_static() -> dict[str, Any]:
    protocol_v = check_protocol()
    frontend_v = check_frontend()
    server_v = check_server_image_routes()
    return {
        "ok": not (protocol_v or frontend_v or server_v),
        "protocol": protocol_v,
        "frontend": frontend_v,
        "server": server_v,
    }


def live_scan(*, frame: str = "04:59", level: str = "fast") -> dict[str, Any]:
    """跑一次真实离线流水线（模板兜底、不调 LLM），扫描全部 WS 事件与接口返回值。"""
    from xq.config import replay_config
    from xq.pipeline import Pipeline

    violations: list[str] = []
    event_types: dict[str, int] = {}

    def emit(typ: str, payload: Any) -> None:
        event_types[typ] = event_types.get(typ, 0) + 1
        violations.extend(scan_payload(payload, f"ws:{typ}"))

    cfg = replay_config()
    pipe = Pipeline(cfg, emit=emit, start_engines=False)
    pipe._llm_disabled = True
    pipe.settings["movetime_ms"] = 1000
    scans = 0
    steps = 0
    try:
        health = pipe.start()
        violations.extend(scan_payload(health, "ws:engine.health"))
        if not health.get("ok"):
            return {
                "ok": False, "violations": violations + [f"引擎未就绪：{health}"],
                "events": sorted(event_types), "event_counts": event_types, "steps": 0, "scans": 0,
            }
        if not pipe.run_sync(level=level, frame=frame, confirm=True):
            violations.append("live: run_sync 返回 busy")
        checks: list[tuple[str, Any]] = [
            ("api:/api/state", pipe.get_state()),
            ("api:/api/health", pipe.health()),
            ("api:/api/glossary", {"ok": True, **pipe.glossary()}),
            ("api:/api/history", {"ok": True, "history": pipe.history_list()}),
            ("api:/api/settings", {"ok": True, "settings": dict(pipe.settings)}),
        ]
        if pipe.replay is not None:
            frames = [
                {"index": i, "countdown": r.countdown, "file": r.file}
                for i, r in enumerate(pipe.replay.frames())
            ]
            checks.append(("api:/api/frames", {
                "ok": True, "channel": cfg.get("capture.channel", "replay"),
                "profile_id": pipe.profile.profile_id if pipe.profile is not None else "",
                "frames": frames,
            }))
        for fmt in ("md", "iccs", "cn", "pgn", "chain_json"):
            res = pipe.export(fmt)
            if res is not None:
                checks.append((f"api:/api/export?format={fmt}", {"ok": True, **res}))
        step_ids: list[str] = []
        if pipe.chain is not None:
            steps = len(pipe.chain.steps)
            step_ids = [s.id for s in pipe.chain.steps]
        for sid in step_ids:
            sc = pipe.step_commands(sid)
            if sc is not None:
                checks.append((f"api:/api/chain/{sid}/commands", {"ok": True, **sc}))
        if step_ids:
            pos_res = pipe.probe_position(step_ids[0])
            checks.append((f"api:/api/chain/position[{step_ids[0]}]", pos_res))
            pipe.probe_view = None
        for path, obj in checks:
            scans += 1
            violations.extend(scan_payload(obj, path))
    finally:
        pipe.close()
    return {
        "ok": not violations,
        "violations": violations,
        "events": sorted(event_types),
        "event_counts": event_types,
        "steps": steps,
        "scans": scans,
        "frame": frame,
        "level": level,
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)  # type: ignore[attr-defined]
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="check_r4", description="R4 静态/动态检查")
    ap.add_argument("--live", action="store_true", help="额外跑一次离线流水线扫描真实事件/接口 payload")
    ap.add_argument("--frame", default="04:59", help="--live 使用的回放帧倒计时")
    ap.add_argument("--level", default="fast", choices=("off", "fast", "standard", "deep"))
    ap.add_argument("--json", dest="json_out", default=None, help="把报告写入指定 JSON 文件")
    args = ap.parse_args(argv)
    report = run_static()
    if args.live:
        report["live"] = live_scan(frame=args.frame, level=args.level)
        report["ok"] = bool(report["ok"] and report["live"]["ok"])
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.json_out:
        p = Path(args.json_out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

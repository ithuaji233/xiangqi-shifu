"""UCI 输出解析：info / bestmove / eval / d / 搜索轨迹去重（纯函数，无 IO）。

对 Pikafish 2026-09-06 的实测结论（详见 HANDOFF.md）：
- `eval` 两行同名按后缀区分：`(white side)` 单位兵（×100 对齐 cp），`(side to move, internal units)` 仅调试；
- 被将军时只有 `Final evaluation: none (in check)`；
- 分桶行 `| |  11  |  0.00  |  +0.24  |  +0.24  | <-- this bucket is used` 给出 used_bucket；
- `info ... wdl W D L` 为走子方视角 → 归红方视角时黑方视角要交换 win/loss；
- MultiPV 复用行（坑 7）：本轮尚未搜到的线报 `depth-1` 且不带 bound → 标 reused，不覆盖实测点。
"""
from __future__ import annotations

import re
from typing import Any

_RE_STATIC_WHITE = re.compile(r"NNUE evaluation\s+([-+]?\d+(?:\.\d+)?)\s+\(white side\)")
_RE_FINAL_WHITE = re.compile(r"Final evaluation\s+([-+]?\d+(?:\.\d+)?)\s+\(white side\)")
_RE_STATIC_SIDE = re.compile(r"NNUE evaluation\s+([-+]?\d+)\s+\(side to move, internal units\)")
_RE_IN_CHECK = re.compile(r"Final evaluation:\s*none\s*\(in check\)")
_RE_BUCKET = re.compile(r"\|\s*(\d+)\s*\|[^|]*\|[^|]*\|[^|]*\|\s*<--\s*this bucket is used")
_RE_FEN = re.compile(r"^\s*Fen:\s*(.+?)\s*$")
_RE_KEY = re.compile(r"^\s*Key:\s*([0-9A-Fa-f]+)\s*$")
_RE_CHECKERS = re.compile(r"^\s*Checkers:\s*(.*?)\s*$")


def parse_eval(lines: list[str]) -> dict[str, Any]:
    """解析 `eval` 输出。available=False 时（如被将军）不给出任何分数。"""
    static_white: int | None = None
    final_white: int | None = None
    static_side: int | None = None
    used_bucket: int | None = None
    in_check = False
    static_line = ""
    final_line = ""
    for raw in lines:
        line = raw.strip()
        if _RE_IN_CHECK.search(line):
            in_check = True
            final_line = line
            continue
        m = _RE_BUCKET.search(line)
        if m:
            used_bucket = int(m.group(1))
            continue
        m = _RE_STATIC_WHITE.search(line)
        if m:
            static_white = round(float(m.group(1)) * 100)
            static_line = line
            continue
        m = _RE_FINAL_WHITE.search(line)
        if m:
            final_white = round(float(m.group(1)) * 100)
            final_line = line
            continue
        m = _RE_STATIC_SIDE.search(line)
        if m:
            static_side = int(m.group(1))
            continue
    return {
        "available": (static_white is not None and final_white is not None) and not in_check,
        "in_check": in_check,
        "static_red_cp": static_white,
        "final_red_cp": final_white,
        "static_side_cp": static_side,
        "used_bucket": used_bucket,
        "static_line": static_line,
        "final_line": final_line,
    }


def parse_d(lines: list[str]) -> dict[str, Any]:
    """解析 `d` 输出：Fen / Key（局面身份，含走子方）/ Checkers（将军子所在格）。"""
    fen: str | None = None
    key: str | None = None
    checkers: list[str] = []
    has_checkers_line = False
    for raw in lines:
        m = _RE_FEN.match(raw)
        if m:
            fen = m.group(1)
            continue
        m = _RE_KEY.match(raw)
        if m:
            key = m.group(1).upper()
            continue
        m = _RE_CHECKERS.match(raw)
        if m:
            has_checkers_line = True
            checkers = [s for s in m.group(1).split() if s]
    return {"fen": fen, "key": key, "checkers": checkers, "has_checkers_line": has_checkers_line}


def parse_info(line: str) -> dict[str, Any] | None:
    """解析单行 `info ...`；非 info 行返回 None；`info string` 返回 {'type': 'string', ...}。"""
    if not line.startswith("info "):
        return None
    if line.startswith("info string"):
        return {"type": "string", "text": line[len("info string"):].strip()}
    toks = line.split()
    out: dict[str, Any] = {
        "type": "info",
        "depth": None,
        "seldepth": None,
        "multipv": None,
        "score_type": None,
        "score": None,
        "bound": None,
        "wdl": None,
        "nodes": None,
        "nps": None,
        "hashfull": None,
        "time_ms": None,
        "pv": [],
        "currmove": None,
        "currmovenumber": None,
    }
    i, n = 1, len(toks)
    while i < n:
        t = toks[i]
        try:
            if t == "depth":
                out["depth"] = int(toks[i + 1]); i += 2
            elif t == "seldepth":
                out["seldepth"] = int(toks[i + 1]); i += 2
            elif t == "multipv":
                out["multipv"] = int(toks[i + 1]); i += 2
            elif t == "score":
                out["score_type"] = toks[i + 1]
                out["score"] = int(toks[i + 2])
                i += 3
                if i < n and toks[i] in ("lowerbound", "upperbound"):
                    out["bound"] = toks[i]; i += 1
            elif t == "wdl":
                out["wdl"] = [int(toks[i + 1]), int(toks[i + 2]), int(toks[i + 3])]; i += 4
            elif t == "nodes":
                out["nodes"] = int(toks[i + 1]); i += 2
            elif t == "nps":
                out["nps"] = int(toks[i + 1]); i += 2
            elif t == "hashfull":
                out["hashfull"] = int(toks[i + 1]); i += 2
            elif t == "time":
                out["time_ms"] = int(toks[i + 1]); i += 2
            elif t == "currmove":
                out["currmove"] = toks[i + 1]; i += 2
            elif t == "currmovenumber":
                out["currmovenumber"] = int(toks[i + 1]); i += 2
            elif t == "pv":
                out["pv"] = toks[i + 1:]
                break
            else:
                i += 1
        except (IndexError, ValueError):
            break
    return out


def parse_bestmove(line: str) -> dict[str, Any] | None:
    """`bestmove X [ponder Y]`；X ∈ {(none), 0000} 归一为 None。"""
    if not line.startswith("bestmove"):
        return None
    toks = line.split()
    bm = toks[1] if len(toks) > 1 else None
    if bm in ("(none)", "0000"):
        bm = None
    pm = None
    if "ponder" in toks:
        idx = toks.index("ponder")
        if idx + 1 < len(toks):
            pm = toks[idx + 1]
            if pm in ("(none)", "0000"):
                pm = None
    return {"bestmove": bm, "ponder": pm}


def wdl_to_red(wdl: list[int] | tuple[int, int, int], side: str) -> dict[str, int]:
    """wdl 为走子方视角 [win, draw, loss] → 红方视角。"""
    w, d, l = int(wdl[0]), int(wdl[1]), int(wdl[2])
    if side == "w":
        return {"win": w, "draw": d, "loss": l}
    return {"win": l, "draw": d, "loss": w}


def normalize_info(info: dict[str, Any], side: str) -> dict[str, Any]:
    """走子方视角 info → 红方视角（cp/mate 乘 sign，wdl 黑方交换 win/loss）。"""
    sign = 1 if side == "w" else -1
    score = info.get("score")
    wdl = info.get("wdl")
    return {
        "multipv": int(info.get("multipv") or 1),
        "depth": int(info.get("depth") or 0),
        "seldepth": info.get("seldepth"),
        "score_type": info.get("score_type"),
        "score_red": None if score is None else int(score) * sign,
        "wdl_red": wdl_to_red(wdl, side) if wdl else None,
        "bound": info.get("bound"),
        "nodes": info.get("nodes"),
        "nps": info.get("nps"),
        "hashfull": info.get("hashfull"),
        "time_ms": info.get("time_ms"),
        "pv": list(info.get("pv") or []),
        "inexact": False,
        "reused": False,
    }


def collect_search(
    infos: list[dict[str, Any]], side: str, aborted: bool = False
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把 info 流整理成 (trajectory, finals)。

    - 按 `(depth, multipv)` 去重（同键后到的实测行覆盖先到的，例如 bound 行被精确行刷新）；
    - 复用行判定：当前行 depth < 本次搜索已出现的最大 depth 且无 bound → reused=True；
      reused 行不覆盖已有实测点，仅当该键不存在时以空心点收录；reused 永不进入 finals；
    - aborted=True（被 stop/超时打断）→ 所有点标 inexact（坑 8）。
    """
    entries: dict[tuple[int, int], dict[str, Any]] = {}
    max_depth = 0
    for d in infos:
        depth = d.get("depth")
        if depth is None or d.get("score_type") is None:
            continue
        mpv = int(d.get("multipv") or 1)
        reused = depth < max_depth and d.get("bound") is None
        if depth > max_depth:
            max_depth = depth
        key = (depth, mpv)
        if reused:
            if key not in entries:
                e = normalize_info(d, side)
                e["reused"] = True
                entries[key] = e
            continue
        entries[key] = normalize_info(d, side)
    if aborted:
        for e in entries.values():
            e["inexact"] = True
    trajectory = [entries[k] for k in sorted(entries)]
    finals: dict[int, dict[str, Any]] = {}
    for (depth, mpv), e in entries.items():
        if e["reused"]:
            continue
        cur = finals.get(mpv)
        if cur is None or depth >= cur["depth"]:
            finals[mpv] = e
    return trajectory, [finals[k] for k in sorted(finals)]

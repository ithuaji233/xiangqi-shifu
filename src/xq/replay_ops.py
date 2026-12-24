"""R5 链操作：探针局面查看 / 命令留档 / 一键重放验证 / 调试落盘（独立于 Pipeline 便于维护）。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .engine import EngineError


_VOLATILE_INFO_RE = re.compile(r"\s(?:nps|time|hashfull)\s+\d+")
_MATE_SCORE_RE = re.compile(r"\bscore\s+mate\s+(-?\d+)")


def output_signature(lines: list[str], *, time_limited: bool = False) -> dict[str, str | None]:
    """重放验证用的输出指纹：bestmove + 最后一条带 score/pv 的 info + d/eval 关键行。

    info 行去掉随机器负载波动的 nps/time/hashfull；`go ... movetime` 类固定时限搜索只比对
    bestmove 与 mate 结果（其 depth/普通分本身不受确定性约束，见 P6 caveats）。
    """
    bm: str | None = None
    info = ""
    key: str | None = None
    ev: str | None = None
    fen_line: str | None = None
    for raw in lines or []:
        line = str(raw).strip()
        if line.startswith("bestmove"):
            bm = line
        elif line.startswith("info ") and " score " in line and " pv " in line:
            info = line
        elif line.startswith("Key:"):
            key = line
        elif line.startswith("Fen:"):
            fen_line = line
        elif "Final evaluation" in line or "NNUE evaluation" in line:
            ev = line
    info_norm = ""
    if info:
        if time_limited:
            m = _MATE_SCORE_RE.search(info)
            info_norm = f"score mate {m.group(1)}" if m else ""
        else:
            info_norm = " ".join(_VOLATILE_INFO_RE.sub("", info).split())
    return {"bestmove": bm, "info": info_norm, "key": key, "eval": ev, "fen": fen_line}


def raw_from_logs(log_root: Path, step_id: str, probe: str) -> list[str]:
    """从 probe_logs 最近一次运行目录中读取该步的原始输出（store 无留档时的兜底）。"""
    if not log_root.exists():
        return []
    safe = re.sub(r"[^A-Za-z0-9_]+", "_", probe or "P") or "P"
    dirs = sorted((p for p in log_root.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True)
    for d in dirs[:50]:
        f = d / f"{step_id}_{safe}.txt"
        if not f.exists():
            continue
        raw: list[str] = []
        in_raw = False
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                if line.startswith("## raw output"):
                    in_raw = True
                    continue
                if in_raw and line.startswith("<<< "):
                    raw.append(line[4:])
        except OSError:
            continue
        if raw:
            return raw
    return []


def probe_position(pipeline: Any, step_id: str) -> dict[str, Any]:
    step = pipeline._find_step(step_id)
    if step is None:
        return {"ok": False, "error": "step_not_found", "step_id": step_id}
    fen = step.probe_fen
    if not fen and pipeline.pos is not None:
        fen = pipeline.pos.to_fen()
    payload = {
        "step_id": step.id,
        "fen": fen or "",
        "caption": step.counterfactual_caption if step.is_counterfactual else step.title,
        "is_counterfactual": bool(step.is_counterfactual),
        "hypothesis": step.hypothesis,
        "probe": step.probe,
    }
    pipeline.probe_view = payload
    pipeline._emit("probe.position", payload)
    return {"ok": True, **payload}


def step_commands(pipeline: Any, step_id: str) -> dict[str, Any] | None:
    step = pipeline._find_step(step_id)
    run = pipeline.store.get_probe_run(pipeline.last_analysis_id, step_id)
    if step is None and run is None:
        return None
    raw: list[str] = list((run or {}).get("raw_lines") or [])
    if not raw:
        raw = raw_from_logs(
            pipeline.cfg.resolve("probe_logs"), step_id,
            step.probe if step is not None else str((run or {}).get("probe") or ""),
        )
    return {
        "step_id": step_id,
        "probe": step.probe if step is not None else (run or {}).get("probe", ""),
        "title": step.title if step is not None else "",
        "commands": list(step.commands) if step is not None else list((run or {}).get("commands") or []),
        "raw_output": raw,
        "verdict": step.verdict if step is not None else (run or {}).get("verdict", ""),
        "conclusion": step.conclusion if step is not None else "",
        "measurement": dict(step.measurement) if step is not None else (run or {}).get("measurement", {}),
        "caveats": list(step.caveats) if step is not None else [],
    }


def replay_step(pipeline: Any, step_id: str) -> dict[str, Any]:
    step = pipeline._find_step(step_id)
    if step is None:
        return {"ok": False, "error": "step_not_found", "step_id": step_id}
    cmds = [c for c in step.commands if c and not str(c).startswith("(")]
    limited = any(re.search(r"\bgo\b.*\bmovetime\b", str(c)) for c in cmds)
    if not cmds:
        return {
            "ok": True, "step_id": step_id, "probe": step.probe, "commands": list(step.commands),
            "same": True, "note": "free 探针由主分析 info 流挖掘，无可重放命令", "old": {}, "new": {},
        }
    try:
        pipeline._ensure_engine()
    except EngineError as exc:
        return {"ok": False, "error": exc.code, "message": exc.message, "step_id": step_id}
    run = pipeline.store.get_probe_run(pipeline.last_analysis_id, step_id)
    old_raw: list[str] = list((run or {}).get("raw_lines") or [])
    try:
        new_raw = pipeline.probe_session.replay(list(step.commands), timeout=25.0)
    except Exception as exc:
        return {"ok": False, "error": "E304", "message": f"重放失败：{exc}", "step_id": step_id}
    old_sig = output_signature(old_raw, time_limited=limited)
    new_sig = output_signature(new_raw, time_limited=limited)
    same = bool(old_raw) and old_sig == new_sig
    return {
        "ok": True,
        "step_id": step_id,
        "probe": step.probe,
        "commands": list(step.commands),
        "same": same,
        "note": "" if old_raw else "缺少原始输出留档，仅返回新输出",
        "old": old_sig,
        "new": new_sig,
        "old_measurement": dict(step.measurement),
        "old_raw_tail": old_raw[-6:],
        "new_raw_tail": new_raw[-6:],
    }


def dump_debug(pipeline: Any, out_dir: str | Path) -> dict[str, Any]:
    """落盘 recognition.json / chain.json / facts.json / commentary.md / commands/*.txt（仅调试用）。"""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "recognition.json").write_text(
        json.dumps(pipeline.recognition, ensure_ascii=False, indent=2), encoding="utf-8")
    (d / "chain.json").write_text(
        json.dumps(pipeline.chain.model_dump() if pipeline.chain is not None else {},
                   ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    (d / "facts.json").write_text(
        json.dumps(pipeline.facts.model_dump(by_alias=True) if pipeline.facts is not None else {},
                   ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    (d / "commentary.md").write_text(str((pipeline.commentary or {}).get("text", "")), encoding="utf-8")
    cmds_dir = d / "commands"
    cmds_dir.mkdir(exist_ok=True)
    n_cmd = 0
    runs = pipeline.store.probe_runs(pipeline.last_analysis_id) if pipeline.last_analysis_id else []
    for pr in runs:
        safe = re.sub(r"[^A-Za-z0-9_]+", "_", str(pr.get("probe") or "P")) or "P"
        lines = [
            f"# probe: {pr.get('probe')} -> {pr.get('step_id')}",
            f"# verdict: {pr.get('verdict')}",
            f"# elapsed_ms: {pr.get('elapsed_ms')}",
            "## commands (>>> = sent)",
        ]
        lines += [f">>> {c}" for c in pr.get("commands") or []]
        lines.append("## raw output (<<< = engine)")
        lines += [f"<<< {ln}" for ln in pr.get("raw_lines") or []]
        (cmds_dir / f"{pr.get('step_id')}_{safe}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        n_cmd += 1
    return {"dir": str(d), "commands": n_cmd}

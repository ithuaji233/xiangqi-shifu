"""阶段 8 全链路调试：12 张样本逐帧跑通识别→校验→主分析→探针链→事实→真实 LLM→guard→落盘。

用法：
    python tools/debug_pipeline.py                 # 全量 12 帧（真实引擎 + 真实 LLM）
    python tools/debug_pipeline.py --only 02:01    # 单帧冒烟
    python tools/debug_pipeline.py --no-llm        # 模板兜底
    python tools/debug_pipeline.py --no-replay --no-aux

落盘：
    debug_out/<label>/{recognition.json, chain.json, facts.json, commentary.md, commands/*.txt}
    debug_out/pipeline_debug_summary.json
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import shutil
import sys
import time
import traceback
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "src", ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import check_r4  # noqa: E402
from xq.config import Config, api_key, replay_config  # noqa: E402
from xq.core.board import Position, ij_to_sq  # noqa: E402
from xq.engine import IN_CHECK_FEN, MATE_FEN  # noqa: E402
from xq.guard import SECTIONS, segment  # noqa: E402
from xq.llm import Commentator  # noqa: E402
from xq.pipeline import LEVELS, Pipeline  # noqa: E402
from xq.reader import canon_of_screen  # noqa: E402
from xq.validate import strict_validate  # noqa: E402

GOLDEN = ROOT / "tests" / "golden" / "jj_xiangqi_720x1600"
OUT_FILES = ("recognition.json", "chain.json", "facts.json", "commentary.md")
# 计划验收明确点名的 3 个低置信格（倒计时 → (棋子码, 发布舍入后的 IoU)）
LOW3 = {"02:01": ("bR", 0.51), "01:06": ("bN", 0.36), "00:36": ("bN", 0.39)}
EXPORT_FMTS = ("md", "iccs", "cn", "pgn", "chain_json")


def _eng_alive(eng: Any) -> bool:
    sess = getattr(eng, "session", None)
    return bool(sess is not None and sess.alive() and not getattr(eng, "dead", False))


def _sections_ok(text: str) -> dict[str, bool]:
    return {s: bool(segment(text, s)) for s in SECTIONS}


def _expected_low(exp: dict[str, Any], flip: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for lc in exp.get("low") or []:
        i, j = canon_of_screen(int(lc["k"]), int(lc["r"]), flip)
        out.append({
            "square": ij_to_sq(i, j), "r": lc.get("r"), "k": lc.get("k"),
            "code": lc.get("code"),
            "iou": float(lc.get("iou") or 0.0), "margin": float(lc.get("margin") or 0.0),
        })
    return out


def _compare_low(live: list[dict[str, Any]], exp_list: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    diffs: list[str] = []
    live_by = {str(c.get("square")): c for c in live}
    exp_by = {str(c["square"]): c for c in exp_list}
    if set(live_by) != set(exp_by):
        diffs.append(f"square 集合不一致 live={sorted(live_by)} expected={sorted(exp_by)}")
    for sq, e in exp_by.items():
        lv = live_by.get(sq)
        if lv is None:
            continue
        if str(lv.get("code")) != str(e.get("code")):
            diffs.append(f"{sq} code live={lv.get('code')} expected={e.get('code')}")
        for key in ("iou", "margin"):
            try:
                a, b = float(lv.get(key)), float(e.get(key))
            except (TypeError, ValueError):
                diffs.append(f"{sq} {key} 非法 live={lv.get(key)}")
                continue
            if abs(a - b) > 0.01:
                diffs.append(f"{sq} {key} 偏差 live={a} expected={b}")
    return (not diffs), diffs


def _replay_chain(pipe: Pipeline) -> dict[str, Any]:
    chain = pipe.chain
    results: list[dict[str, Any]] = []
    if chain is None:
        return {"ok": False, "replayed": 0, "free": 0, "results": [], "mismatches": []}
    for step in chain.steps:
        real = [c for c in step.commands if c and not str(c).startswith("(")]
        if not real:
            results.append({"step_id": step.id, "probe": step.probe, "free": True, "ok": True, "same": True})
            continue
        r = pipe.replay_step(step.id)
        item: dict[str, Any] = {
            "step_id": step.id, "probe": step.probe, "free": False,
            "ok": bool(r.get("ok")), "same": bool(r.get("same")), "commands": len(real),
        }
        if not (item["ok"] and item["same"]):
            item["error"] = r.get("error") or r.get("message")
            item["old"] = r.get("old")
            item["new"] = r.get("new")
            item["note"] = r.get("note")
        results.append(item)
    real_res = [x for x in results if not x["free"]]
    mismatches = [
        {"step_id": x["step_id"], "probe": x["probe"], "error": x.get("error"),
         "old": x.get("old"), "new": x.get("new"), "note": x.get("note")}
        for x in real_res if not (x["ok"] and x["same"])
    ]
    return {
        "ok": bool(real_res) and not mismatches,
        "replayed": len(real_res),
        "free": len(results) - len(real_res),
        "results": results,
        "mismatches": mismatches,
    }


def _process_frame(
    pipe: Pipeline, ref: dict[str, Any], exp: dict[str, Any],
    args: argparse.Namespace, out_root: Path, r4_live: list[str], key_configured: bool,
) -> dict[str, Any]:
    cd = str(ref["countdown"])
    label = cd.replace(":", "m") + "s"
    t0 = time.monotonic()
    ok = pipe.run_sync(level=args.level, frame=cd, confirm=True)
    if not ok:
        raise RuntimeError("run_sync 返回 busy")
    if pipe.status.get("stage") != "done" or pipe.status.get("error_code"):
        raise RuntimeError(
            f"流水线未完成：stage={pipe.status.get('stage')} error={pipe.status.get('error_code')} "
            f"{pipe.status.get('message')}"
        )

    frame_dir = out_root / label
    if frame_dir.exists():
        shutil.rmtree(frame_dir)
    dump = pipe.dump_debug(frame_dir)

    rec = dict(pipe.recognition or {})
    chain = pipe.chain
    facts = pipe.facts
    cm = dict(pipe.commentary or {})

    # ---- 识别 / 校验 / 低置信
    live_low = [
        {"square": c.get("square"), "code": c.get("code"), "iou": c.get("iou"),
         "margin": c.get("margin"), "reason": c.get("reason")}
        for c in (rec.get("low_conf_cells") or [])
    ]
    flip = bool(pipe.profile.flip) if pipe.profile is not None else True
    exp_low = _expected_low(exp, flip)
    strict = strict_validate(pipe.pos) if pipe.pos is not None else {"ok": False, "problems": [{"code": "no_pos"}]}
    strict_ok = bool(strict.get("ok")) and not strict.get("problems")
    rec_ok = bool(
        rec.get("board_fen") == exp.get("board_fen")
        and int(rec.get("pieces") or 0) == int(exp.get("pieces") or 0)
        and bool(rec.get("valid")) == bool(exp.get("valid"))
    )
    conf = rec.get("confidence")
    try:
        conf_ok = abs(float(conf) - float(exp.get("min_iou") or 0.0)) <= 0.005
    except (TypeError, ValueError):
        conf_ok = False
    low_conf_ok, low_diffs = _compare_low(live_low, exp_low)
    codes = [p.get("code") for p in (rec.get("problems") or [])]
    expect_codes = ["E203"] if live_low else []
    zero_silent_ok = codes == expect_codes
    low3_detail: dict[str, Any] | None = None
    if cd in LOW3:
        code_t, iou_t = LOW3[cd]
        hit = live_low[0] if len(live_low) == 1 else None
        try:
            iou_v = float(hit.get("iou")) if hit else None
        except (TypeError, ValueError):
            iou_v = None
        low3_ok = bool(
            hit is not None and hit.get("code") == code_t
            and iou_v is not None and abs(iou_v - iou_t) <= 0.006
        )
        low3_detail = {"expected_code": code_t, "expected_iou": iou_t, "actual": hit, "ok": low3_ok}

    # ---- 链 / 一致性 / 跳过 / P6
    steps = list(chain.steps) if chain is not None else []
    n_steps = len(steps)
    steps_ok = (n_steps >= 5) if args.level != "off" else True
    checks = [
        {"rule": c.rule, "result": c.result, "note": c.note}
        for c in (chain.consistency_checks if chain is not None else [])
    ]
    cons_ok = bool(checks) and all(c["result"] in ("pass", "adjusted") for c in checks)
    skipped = [
        {"probe": s.probe, "reason": s.reason}
        for s in (chain.skipped if chain is not None else [])
    ]
    step_rows = [
        {"id": s.id, "probe": s.probe, "verdict": s.verdict, "elapsed_ms": s.elapsed_ms}
        for s in steps
    ]
    p6_rows: list[dict[str, Any]] = []
    for s in steps:
        if s.probe != "P6":
            continue
        m = s.measurement or {}
        p6_rows.append({
            "id": s.id, "elapsed_ms": s.elapsed_ms, "verdict": s.verdict,
            "mate_found": m.get("mate_found"), "mate": m.get("mate"),
            "target_label": m.get("target_label"),
            "command_ok": any("go mate 5 movetime 1200" in str(c) for c in s.commands),
        })
    p6_ok = all(int(r["elapsed_ms"] or 0) <= 1400 for r in p6_rows)
    in_check_frame = bool(facts is not None and facts.position.i_am_in_check)
    in_check_ok = True
    if in_check_frame:
        sk_set = {(x["probe"], x["reason"]) for x in skipped}
        probes = {s.probe for s in steps}
        in_check_ok = ("P0", "in_check") in sk_set and ("P3", "in_check") in sk_set and "P3'" in probes

    # ---- 解说 / guard
    text = str(cm.get("text") or "")
    degraded = bool(cm.get("degraded"))
    reason = cm.get("degraded_reason")
    error_code = cm.get("error_code")
    attempts = int(cm.get("attempts") or 0)
    validation = cm.get("validation")
    val_ok = bool(validation.get("ok")) if isinstance(validation, dict) else None
    sec = _sections_ok(text)
    sections_ok = all(sec.values())
    if args.no_llm:
        llm_ok = bool(degraded and reason == "disabled" and sections_ok)
    elif not degraded:
        llm_ok = bool(val_ok and sections_ok and attempts >= 1)
    else:
        rsn = str(reason or "")
        valid_reason = (
            rsn in ("no_api_key", "daily_token_limit", "guard_failed", "template_error", "chain_off", "cancelled")
            or rsn.startswith("llm_error:")
        )
        err_ok = (error_code is not None) or rsn in ("template_error", "chain_off", "cancelled")
        llm_ok = bool(valid_reason and sections_ok and err_ok)
        if key_configured:
            llm_ok = bool(llm_ok and attempts >= 1 and rsn != "no_api_key")
    cm_summary = {
        "degraded": degraded, "reason": reason, "error_code": error_code,
        "attempts": attempts, "validation_ok": val_ok, "sections": sec,
        "sections_ok": sections_ok, "len": len(text), "model": cm.get("model"),
        "cached": bool(cm.get("cached")), "prompt_version": cm.get("prompt_version"),
    }

    # ---- 命令重放（R5）
    if args.no_replay:
        replay_sum = {"ok": True, "skipped": True, "replayed": 0, "free": 0, "results": [], "mismatches": []}
    else:
        replay_sum = _replay_chain(pipe)
    replay_ok = bool(replay_sum["ok"])

    # ---- 引擎零退出
    main_e = pipe.main_engine
    probe_e = pipe.probe_session.engine if pipe.probe_session is not None else None
    eng = {
        "main_alive": _eng_alive(main_e),
        "probe_alive": _eng_alive(probe_e),
        "main_restarts": int(getattr(main_e, "restarts", -1)),
        "probe_restarts": int(getattr(probe_e, "restarts", -1)),
        "main_dead": bool(getattr(main_e, "dead", True)),
        "probe_dead": bool(getattr(probe_e, "dead", True)),
    }
    engine_ok = bool(
        eng["main_alive"] and eng["probe_alive"]
        and eng["main_restarts"] == 0 and eng["probe_restarts"] == 0
        and not eng["main_dead"] and not eng["probe_dead"]
    )

    # ---- 落盘完整性
    files_ok = all(
        (frame_dir / f).exists() and (frame_dir / f).stat().st_size > 0
        for f in OUT_FILES
    )
    cmd_dir = frame_dir / "commands"
    cmd_files = sorted(p.name for p in cmd_dir.glob("*.txt")) if cmd_dir.exists() else []
    cmd_files_ok = bool(
        len(cmd_files) == n_steps
        and all(any(n.startswith(f"{s.id}_") for n in cmd_files) for s in steps)
    )
    dump_ok = bool(files_ok and cmd_files_ok and dump.get("commands") == n_steps)

    # ---- R4：接口/WS 动态扫描
    api_payloads: list[tuple[str, Any]] = [
        ("api:/api/state", pipe.get_state()),
        ("api:/api/health", pipe.health()),
        ("api:/api/glossary", {"ok": True, **pipe.glossary()}),
        ("api:/api/history", {"ok": True, "history": pipe.history_list()}),
        ("api:/api/settings", {"ok": True, "settings": dict(pipe.settings)}),
    ]
    if pipe.replay is not None:
        frames_payload = [
            {"index": i, "countdown": r.countdown, "file": r.file}
            for i, r in enumerate(pipe.replay.frames())
        ]
        api_payloads.append(("api:/api/frames", {
            "ok": True, "channel": str(pipe.cfg.get("capture.channel", "replay")),
            "profile_id": pipe.profile.profile_id if pipe.profile is not None else "",
            "frames": frames_payload,
        }))
    for fmt in EXPORT_FMTS:
        res = pipe.export(fmt)
        if res is not None:
            api_payloads.append((f"api:/api/export?format={fmt}", {"ok": True, **res}))
    for s in steps:
        sc = pipe.step_commands(s.id)
        if sc is not None:
            api_payloads.append((f"api:/api/chain/{s.id}/commands", {"ok": True, **sc}))
    if steps:
        pv = pipe.probe_position(steps[0].id)
        api_payloads.append((f"api:/api/chain/position[{steps[0].id}]", pv))
        pipe.probe_view = None
    for path, obj in api_payloads:
        for msg in check_r4.scan_payload(obj, f"[{label}] {path}"):
            r4_live.append(msg)

    frame_ok = bool(
        rec_ok and conf_ok and strict_ok and low_conf_ok and zero_silent_ok
        and (low3_detail is None or low3_detail["ok"])
        and steps_ok and cons_ok and in_check_ok and p6_ok
        and llm_ok and replay_ok and engine_ok and dump_ok
    )
    return {
        "countdown": cd, "label": label, "dir": str(frame_dir), "ok": frame_ok,
        "fen": rec.get("fen"), "board_fen": rec.get("board_fen"),
        "expected_board_fen": exp.get("board_fen"),
        "pieces": rec.get("pieces"), "expected_pieces": exp.get("pieces"),
        "valid": rec.get("valid"), "confidence": conf, "expected_min_iou": exp.get("min_iou"),
        "side": rec.get("side"), "side_known": rec.get("side_known"), "method": rec.get("method"),
        "rec_ok": rec_ok, "strict_ok": strict_ok, "conf_ok": conf_ok, "strict": strict,
        "low_conf_cells": live_low, "expected_low": exp_low,
        "low_conf_ok": low_conf_ok, "low_diffs": low_diffs, "low3": low3_detail,
        "zero_silent_ok": zero_silent_ok, "problems": rec.get("problems"),
        "steps": n_steps, "steps_ok": steps_ok, "step_list": step_rows,
        "consistency": checks, "cons_ok": cons_ok, "skipped": skipped,
        "in_check": in_check_frame, "in_check_ok": in_check_ok,
        "p6": p6_rows, "p6_ok": p6_ok,
        "replay": replay_sum,
        "commentary": cm_summary, "llm_ok": llm_ok,
        "engine": eng, "engine_ok": engine_ok,
        "commands_files": len(cmd_files), "cmd_files_ok": cmd_files_ok,
        "dump_ok": dump_ok, "dump": dump,
        "api_scans": len(api_payloads),
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
    }


def _frame_line(fs: dict[str, Any]) -> str:
    if "steps" not in fs:
        return f"[{fs.get('countdown')}] ERROR {fs.get('error')}"
    cm = fs.get("commentary") or {}
    rp = fs.get("replay") or {}
    lows = [
        f"{c.get('square')}:{c.get('code')}@{c.get('iou')}"
        for c in (fs.get("low_conf_cells") or [])
    ]
    p6s = ",".join(f"{r['elapsed_ms']}ms/{r['verdict']}" for r in (fs.get("p6") or [])) or "-"
    skips = ",".join(f"{x['probe']}:{x['reason']}" for x in (fs.get("skipped") or [])) or "-"
    llm_s = f"degraded:{cm.get('reason')}" if cm.get("degraded") else "ok"
    return (
        f"[{fs.get('countdown')}] ok={fs.get('ok')} fen={fs.get('board_fen') == fs.get('expected_board_fen')} "
        f"strict={fs.get('strict_ok')} low={lows or '-'} steps={fs.get('steps')} skip={skips} "
        f"p6={p6s} replay={rp.get('replayed', 0)}/{rp.get('free', 0)} "
        f"llm={llm_s} att={cm.get('attempts')} val={cm.get('validation_ok')} eng={fs.get('engine_ok')}"
    )


def _aux_determinism(pipe: Pipeline, pos: Position) -> dict[str, Any]:
    runs: list[dict[str, Any]] = []
    for _ in range(3):
        res = pipe.probe_session.search(pos, depth=12, multipv=1)
        top = res.lines[0] if res.lines else {}
        runs.append({
            "bestmove": res.bestmove,
            "score_type": top.get("score_type"),
            "score_red": top.get("score_red"),
            "depth": top.get("depth"),
            "pv": list(top.get("pv") or []),
            "elapsed_ms": res.elapsed_ms,
            "aborted": res.aborted,
        })
    sigs = [
        {"bestmove": r["bestmove"], "score_type": r["score_type"],
         "score_red": r["score_red"], "pv": r["pv"]}
        for r in runs
    ]
    same = all(s == sigs[0] for s in sigs[1:])
    ok = bool(same and sigs[0]["bestmove"] and all(not r["aborted"] for r in runs))
    return {"ok": ok, "same": same, "fen": pos.to_fen(), "runs": runs}


def _aux_in_check(pipe: Pipeline) -> dict[str, Any]:
    pos = Position.from_fen(IN_CHECK_FEN)
    main_restarts0 = pipe.main_engine.restarts
    probe_restarts0 = pipe.probe_session.engine.restarts
    main = pipe.main_engine.analyze(pos, multipv=3, movetime_ms=2000)
    run = pipe.orchestrator.run(pos=pos, main=main, my_side=pos.side, level="standard")
    chain = run.chain
    skipped = [{"probe": s.probe, "reason": s.reason} for s in chain.skipped]
    probes = [s.probe for s in chain.steps]
    p0_ok = {"probe": "P0", "reason": "in_check"} in skipped
    p3_ok = {"probe": "P3", "reason": "in_check"} in skipped
    p3a_ok = "P3'" in probes
    alive_ok = _eng_alive(pipe.main_engine) and _eng_alive(pipe.probe_session.engine)
    no_restart = (
        pipe.main_engine.restarts == main_restarts0
        and pipe.probe_session.engine.restarts == probe_restarts0
    )
    ok = bool(p0_ok and p3_ok and p3a_ok and alive_ok and no_restart)
    return {
        "ok": ok, "fen": pos.to_fen(), "main_bestmove": main.bestmove,
        "skipped": skipped,
        "steps": [{"id": s.id, "probe": s.probe, "verdict": s.verdict} for s in chain.steps],
        "p0_skipped": p0_ok, "p3_skipped": p3_ok, "p3_alt": p3a_ok,
        "engines_alive": alive_ok, "restarts_unchanged": no_restart,
        "main_restarts": pipe.main_engine.restarts,
        "probe_restarts": pipe.probe_session.engine.restarts,
    }


def _aux_mate(pipe: Pipeline) -> dict[str, Any]:
    pos = Position.from_fen(MATE_FEN)
    restarts = (pipe.main_engine.restarts, pipe.probe_session.engine.restarts)
    t0 = time.monotonic()
    res = pipe.probe_session.search(pos, mate=5, movetime_ms=1200, multipv=1)
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    top = res.lines[0] if res.lines else {}
    cmd_ok = "go mate 5 movetime 1200" in res.commands
    alive_ok = _eng_alive(pipe.probe_session.engine)
    no_restart = (pipe.main_engine.restarts, pipe.probe_session.engine.restarts) == restarts
    ok = bool(
        (not res.aborted) and res.bestmove and elapsed_ms <= 1400
        and cmd_ok and alive_ok and no_restart
    )
    return {
        "ok": ok, "fen": pos.to_fen(), "elapsed_ms": elapsed_ms, "limit_ms": 1400,
        "aborted": res.aborted, "bestmove": res.bestmove,
        "score_type": top.get("score_type"), "score_red": top.get("score_red"),
        "depth": top.get("depth"), "commands": list(res.commands),
        "command_ok": cmd_ok, "engines_alive": alive_ok, "restarts_unchanged": no_restart,
    }


def _aux_llm_offline(cfg: Config, facts: Any, chain: Any) -> dict[str, Any]:
    if facts is None or chain is None or not chain.steps:
        return {"ok": False, "error": "没有可用的 facts/chain（前置帧失败）"}
    diff = facts.meta.difficulty
    # 1) 无 Key
    data_no = copy.deepcopy(cfg.data)
    env_no = "XQ_DEBUG_MISSING_KEY"
    os.environ.pop(env_no, None)
    data_no.setdefault("llm", {})["api_key_env"] = env_no
    comm_no = Commentator(Config(data_no))
    res_no = comm_no.generate(facts, chain, difficulty=diff)
    sec_no = _sections_ok(res_no.text)
    no_ok = bool(
        res_no.degraded and res_no.degraded_reason == "no_api_key"
        and res_no.error_code == "E405" and res_no.attempts == 0 and all(sec_no.values())
    )
    # 2) 断网（指向本地未监听端口，网络层重试 1 次后模板兜底）
    data_net = copy.deepcopy(cfg.data)
    env_fake = "XQ_DEBUG_FAKE_KEY"
    os.environ[env_fake] = "dummy-key"
    data_net.setdefault("llm", {}).update({
        "api_key_env": env_fake,
        "base_url": "http://127.0.0.1:1/v1",
        "timeout_s": 1,
    })
    try:
        comm_net = Commentator(Config(data_net))
        res_net = comm_net.generate(facts, chain, difficulty=diff)
    finally:
        os.environ.pop(env_fake, None)
    sec_net = _sections_ok(res_net.text)
    reason_net = str(res_net.degraded_reason or "")
    net_ok = bool(
        res_net.degraded and reason_net.startswith("llm_error:")
        and res_net.error_code == "E405" and res_net.attempts == 1 and all(sec_net.values())
    )
    return {
        "ok": bool(no_ok and net_ok),
        "no_key": {
            "ok": no_ok, "degraded": res_no.degraded, "reason": res_no.degraded_reason,
            "error_code": res_no.error_code, "attempts": res_no.attempts,
            "sections_ok": all(sec_no.values()), "len": len(res_no.text),
        },
        "network_fail": {
            "ok": net_ok, "degraded": res_net.degraded, "reason": reason_net,
            "error_code": res_net.error_code, "attempts": res_net.attempts,
            "sections_ok": all(sec_net.values()), "len": len(res_net.text),
        },
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)  # type: ignore[attr-defined]
        except Exception:
            pass
    ap = argparse.ArgumentParser(prog="debug_pipeline", description="象棋师父 v3.1 全链路调试")
    ap.add_argument("--out", default="debug_out", help="落盘根目录（默认 debug_out）")
    ap.add_argument("--level", default="standard", choices=list(LEVELS), help="探针链档位（默认 standard）")
    ap.add_argument("--only", default=None, help="逗号分隔倒计时，如 02:01,01:06（快速冒烟）")
    ap.add_argument("--no-llm", action="store_true", help="禁用 LLM（模板兜底）")
    ap.add_argument("--no-replay", action="store_true", help="跳过 commands 重放验证")
    ap.add_argument("--no-aux", action="store_true", help="跳过确定性/受将/杀时限/LLM 离线兜底验收")
    ap.add_argument("--verbose", "-v", action="store_true", help="打印重放明细")
    args = ap.parse_args(argv)

    manifest = json.loads((GOLDEN / "manifest.json").read_text(encoding="utf-8"))
    expected = json.loads((GOLDEN / "expected_fen.json").read_text(encoding="utf-8"))
    refs = list(manifest.get("frames") or [])
    if args.only:
        wanted = [x.strip() for x in args.only.split(",") if x.strip()]
        refs = [r for r in refs if r["countdown"] in wanted]
        if not refs:
            print(f"找不到指定帧：{args.only}", file=sys.stderr)
            return 2
    subset = bool(args.only)
    out_root = Path(args.out)
    if not out_root.is_absolute():
        out_root = ROOT / out_root
    out_root.mkdir(parents=True, exist_ok=True)

    cfg = replay_config()
    key_configured = bool(api_key(cfg))
    r4_static = check_r4.run_static()
    r4_live: list[str] = []
    event_types: dict[str, int] = {}
    per_frame_events: dict[str, dict[str, int]] = {}
    ev_state: dict[str, Any] = {"label": "startup", "llm_tokens": 0}

    def emit(typ: str, payload: Any) -> None:
        lbl = ev_state["label"]
        event_types[typ] = event_types.get(typ, 0) + 1
        pf = per_frame_events.setdefault(lbl, {})
        pf[typ] = pf.get(typ, 0) + 1
        if typ == "llm.token":
            ev_state["llm_tokens"] = int(ev_state["llm_tokens"]) + 1
        for msg in check_r4.scan_payload(payload, f"ws:{typ}"):
            r4_live.append(f"[{lbl}] {msg}")

    pipe = Pipeline(cfg, emit=emit, golden_dir=GOLDEN, start_engines=False)
    if args.no_llm:
        pipe._llm_disabled = True
    frames_summary: list[dict[str, Any]] = []
    total_api_scans = 0
    first_pos: Position | None = None
    last_facts: Any = None
    last_chain: Any = None
    health: dict[str, Any] = {"ok": False, "message": "未启动"}
    try:
        health = pipe.start()
        if not health.get("ok"):
            print(f"[engine] 启动失败：{health}", file=sys.stderr)
        else:
            for ref in refs:
                cd = str(ref["countdown"])
                label = cd.replace(":", "m") + "s"
                ev_state["label"] = label
                try:
                    fs = _process_frame(pipe, ref, expected.get(cd, {}), args, out_root, r4_live, key_configured)
                except Exception as exc:
                    traceback.print_exc()
                    fs = {"countdown": cd, "label": label, "ok": False,
                          "error": f"{type(exc).__name__}: {exc}"}
                fs["events"] = dict(per_frame_events.get(label, {}))
                frames_summary.append(fs)
                total_api_scans += int(fs.get("api_scans") or 0)
                if first_pos is None and pipe.pos is not None:
                    try:
                        if strict_validate(pipe.pos).get("ok"):
                            first_pos = pipe.pos.copy()
                    except Exception:
                        pass
                if fs.get("steps"):
                    if pipe.facts is not None:
                        last_facts = pipe.facts.model_copy(deep=True)
                    if pipe.chain is not None:
                        last_chain = pipe.chain.model_copy(deep=True)
                print(_frame_line(fs))
                if args.verbose and fs.get("replay"):
                    for mm in fs["replay"].get("mismatches") or []:
                        print(f"    replay mismatch {mm['step_id']} {mm['probe']}: old={mm.get('old')} new={mm.get('new')}")

        # ---------------------------------------------------------------- 验收门槛
        gates: dict[str, dict[str, Any]] = {}
        rec_bad = [
            f.get("countdown") for f in frames_summary
            if not (f.get("rec_ok") and f.get("conf_ok") and f.get("strict_ok"))
        ]
        gates["fen_valid"] = {
            "ok": bool(frames_summary) and not rec_bad,
            "frames_checked": len(frames_summary), "frames_total": len(refs),
            "failed_frames": rec_bad,
        }
        low3_rows = {f.get("countdown"): f.get("low3") for f in frames_summary if f.get("low3") is not None}
        low3_missing = [cd for cd in LOW3 if cd not in low3_rows]
        low_bad = [
            f.get("countdown") for f in frames_summary
            if not (
                f.get("low_conf_ok") and f.get("zero_silent_ok")
                and (f.get("low3") is None or f.get("low3", {}).get("ok"))
            )
        ]
        low_ok = bool(frames_summary) and not low_bad and (subset or not low3_missing)
        gates["low_conf"] = {
            "ok": low_ok, "failed_frames": low_bad, "low3": low3_rows,
            "low3_missing": low3_missing if not subset else None,
        }
        steps_bad = [f.get("countdown") for f in frames_summary if not f.get("steps_ok")]
        steps_vals = [int(f.get("steps") or 0) for f in frames_summary]
        gates["chain_steps"] = {
            "ok": bool(frames_summary) and not steps_bad,
            "min_steps": min(steps_vals) if steps_vals else 0,
            "max_steps": max(steps_vals) if steps_vals else 0,
            "failed_frames": steps_bad,
        }
        cons_bad = [f.get("countdown") for f in frames_summary if not f.get("cons_ok")]
        gates["chain_consistency"] = {
            "ok": bool(frames_summary) and not cons_bad,
            "failed_frames": cons_bad,
            "rules": sorted({
                c["rule"] for f in frames_summary for c in (f.get("consistency") or [])
            }),
        }
        if args.no_replay:
            gates["chain_replay"] = {"ok": True, "skipped": True, "replayed": 0, "free": 0, "mismatches": []}
        else:
            rp_bad = [
                f.get("countdown") for f in frames_summary
                if not ((f.get("replay") or {}).get("ok"))
            ]
            total_replayed = sum(int((f.get("replay") or {}).get("replayed") or 0) for f in frames_summary)
            total_free = sum(int((f.get("replay") or {}).get("free") or 0) for f in frames_summary)
            mismatches = [
                {"frame": f.get("countdown"), **mm}
                for f in frames_summary for mm in ((f.get("replay") or {}).get("mismatches") or [])
            ]
            gates["chain_replay"] = {
                "ok": bool(frames_summary) and not rp_bad and total_replayed > 0,
                "replayed": total_replayed, "free": total_free,
                "failed_frames": rp_bad, "mismatches": mismatches[:30],
            }
        cmd_bad = [f.get("countdown") for f in frames_summary if not f.get("dump_ok")]
        gates["commands_archive"] = {
            "ok": bool(frames_summary) and not cmd_bad,
            "failed_frames": cmd_bad,
        }
        p6_bad = [f.get("countdown") for f in frames_summary if not f.get("p6_ok")]
        p6_rows = [
            {"frame": f.get("countdown"), **r}
            for f in frames_summary for r in (f.get("p6") or [])
        ]
        gates["p6_timing"] = {
            "ok": bool(frames_summary) and not p6_bad,
            "runs": p6_rows,
            "max_elapsed_ms": max((int(r["elapsed_ms"] or 0) for r in p6_rows), default=0),
            "failed_frames": p6_bad,
        }
        llm_bad = [f.get("countdown") for f in frames_summary if not f.get("llm_ok")]
        gates["llm_live"] = {
            "ok": bool(frames_summary) and not llm_bad,
            "key_configured": key_configured, "no_llm": bool(args.no_llm),
            "failed_frames": llm_bad,
            "degraded_frames": [
                {"frame": f.get("countdown"), "reason": (f.get("commentary") or {}).get("reason"),
                 "error_code": (f.get("commentary") or {}).get("error_code")}
                for f in frames_summary if (f.get("commentary") or {}).get("degraded")
            ],
            "passed_frames": [
                f.get("countdown") for f in frames_summary
                if not (f.get("commentary") or {}).get("degraded")
            ],
        }
        eng_bad = [f.get("countdown") for f in frames_summary if not f.get("engine_ok")]
        gates["engine_zero_exit"] = {
            "ok": bool(frames_summary) and not eng_bad,
            "failed_frames": eng_bad,
        }
        gates["r4"] = {
            "ok": bool(r4_static.get("ok") and not r4_live),
            "static": r4_static,
            "live_violation_count": len(r4_live),
            "live_violations": r4_live[:200],
            "event_types": event_types,
            "api_scans": total_api_scans,
        }

        if args.no_aux:
            for name in ("determinism", "in_check_p0_p3", "mate_timing", "llm_offline"):
                gates[name] = {"ok": True, "skipped": True}
        else:
            if first_pos is not None:
                gates["determinism"] = _aux_determinism(pipe, first_pos)
            else:
                gates["determinism"] = {"ok": False, "error": "没有成功识别的局面可供确定性验证"}
            gates["in_check_p0_p3"] = _aux_in_check(pipe)
            gates["mate_timing"] = _aux_mate(pipe)
            gates["llm_offline"] = _aux_llm_offline(cfg, last_facts, last_chain)

        all_ok = bool(gates) and all(bool(g.get("ok")) for g in gates.values())
        summary = {
            "version": "3.1.0",
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "level": args.level,
            "no_llm": bool(args.no_llm),
            "no_replay": bool(args.no_replay),
            "no_aux": bool(args.no_aux),
            "subset": args.only,
            "engine_health": health,
            "llm_key_configured": key_configured,
            "frames": frames_summary,
            "gates": gates,
            "all_ok": all_ok,
            "events": {
                "types": event_types,
                "llm_token_events": int(ev_state["llm_tokens"]),
                "per_frame": per_frame_events,
            },
        }
        summary_path = out_root / "pipeline_debug_summary.json"
        summary_path.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
        print("\n=== 验收门槛 ===")
        for name, g in gates.items():
            extra = ""
            if name == "r4":
                extra = f" static={g['static']['ok']} live_violations={g['live_violation_count']} api_scans={g.get('api_scans')}"
            elif name == "mate_timing" and not g.get("skipped"):
                extra = f" elapsed_ms={g.get('elapsed_ms')} bestmove={g.get('bestmove')} score={g.get('score_type')}:{g.get('score_red')}"
            elif name == "determinism" and not g.get("skipped"):
                extra = f" runs={[r['bestmove'] for r in g.get('runs', [])]} same={g.get('same')}"
            elif name == "in_check_p0_p3" and not g.get("skipped"):
                extra = (f" p0={g.get('p0_skipped')} p3={g.get('p3_skipped')} p3'={g.get('p3_alt')}"
                         f" alive={g.get('engines_alive')} restarts_unchanged={g.get('restarts_unchanged')}")
            elif name == "llm_offline" and not g.get("skipped"):
                extra = f" no_key={g.get('no_key', {}).get('ok')} net={g.get('network_fail', {}).get('ok')}"
            elif name == "chain_replay" and not g.get("skipped"):
                extra = f" replayed={g.get('replayed')} free={g.get('free')} mismatches={len(g.get('mismatches') or [])}"
            elif name == "low_conf":
                extra = f" low3={ {k: bool(v.get('ok')) for k, v in (g.get('low3') or {}).items()} }"
            elif name == "llm_live":
                extra = f" passed={len(g.get('passed_frames') or [])} degraded={len(g.get('degraded_frames') or [])}"
            print(f"  {'PASS' if g.get('ok') else 'FAIL'}  {name}{extra}")
        print(f"\n总体：{'PASS' if all_ok else 'FAIL'}  （汇总：{summary_path}）")
        return 0 if all_ok else 1
    finally:
        pipe.close()


if __name__ == "__main__":
    raise SystemExit(main())

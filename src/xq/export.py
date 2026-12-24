"""导出层：Markdown 学习笔记 / ICCS / 中文着法 / PGN / chain_json（纯函数）。"""
from __future__ import annotations

import json
import time
from typing import Any

from .core.board import START_FEN

VERDICT_CN = {
    "confirmed": "已证实",
    "refuted": "已排除",
    "inconclusive": "未证实",
    "aborted": "已中止",
    "unsupported": "引擎不支持",
}


def _fmt_ts(ts: float | None) -> str:
    if not ts:
        return ""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts)))


def _score_text(score_type: str | None, score_red: int | None, mate: int | None = None) -> str:
    if mate is not None:
        return f"成杀 {mate} 回合"
    if score_type == "mate" and score_red is not None:
        return f"成杀 {score_red} 回合"
    if score_red is None:
        return "-"
    return f"{int(score_red):+d}"


def _compact_moves(moves: list[dict[str, Any]], field: str) -> str:
    out: list[str] = []
    i = 0
    n = len(moves)
    move_no = 1
    start_side = moves[0].get("side", "w") if moves else "w"
    if start_side == "b":
        out.append(f"{move_no}... {moves[0].get(field) or moves[0].get('iccs', '')}")
        i = 1
        move_no = 2
    while i < n:
        m1 = moves[i]
        v1 = m1.get(field) or m1.get("iccs", "")
        out.append(f"{move_no}. {v1}")
        if i + 1 < n:
            m2 = moves[i + 1]
            v2 = m2.get(field) or m2.get("iccs", "")
            out.append(str(v2))
            i += 2
        else:
            i += 1
        move_no += 1
    return " ".join(out)


def export_iccs(moves: list[dict[str, Any]]) -> str:
    return _compact_moves(moves, "iccs")


def export_cn(moves: list[dict[str, Any]]) -> str:
    return _compact_moves(moves, "cn")


def export_pgn(moves: list[dict[str, Any]], *, start_fen: str = START_FEN, event: str = "象棋师父学习笔记") -> str:
    date = time.strftime("%Y.%m.%d")
    headers = [
        f'[Event "{event}"]',
        '[Site "Xiangqi Shifu"]',
        f'[Date "{date}"]',
        '[Round "-"]',
        '[Red "?"]',
        '[Black "?"]',
        '[Result "*"]',
        f'[FEN "{start_fen}"]',
        '[SetUp "1"]',
    ]
    body = _compact_moves(moves, "iccs")
    result = "*"
    return "\n".join(headers) + "\n\n" + " ".join([body, result]).strip() + "\n"


def export_chain_json(chain: dict[str, Any] | Any) -> str:
    if hasattr(chain, "model_dump"):
        chain = chain.model_dump()
    return json.dumps(chain or {}, ensure_ascii=False, indent=2, default=str)


def _cn_of(iccs: str | None, pos_cn: dict[str, str] | None = None) -> str:
    if not iccs:
        return ""
    if pos_cn and iccs in pos_cn:
        return pos_cn[iccs]
    return iccs


def export_markdown(data: dict[str, Any], *, moves: list[dict[str, Any]] | None = None,
                    glossary: dict[str, Any] | None = None) -> str:
    """一份完整的学习笔记：局面图 + 链摘要 + 五段解说 + 数据表 + 命令留档。"""
    facts = data.get("facts") or {}
    chain = data.get("chain") or {}
    meta = facts.get("meta") or {}
    position = facts.get("position") or {}
    replies = facts.get("our_replies") or []
    steps = chain.get("steps") or []
    commentary = data.get("commentary") or {}
    lines: list[str] = []

    lines.append("# 象棋师父 · 学习笔记")
    lines.append("")
    lines.append(f"- 时间：{_fmt_ts(data.get('created_at'))}")
    lines.append(f"- 局面 FEN：`{data.get('fen', '')}`")
    lines.append(f"- 走子方：{'红方' if data.get('side') == 'w' else '黑方'}　阶段：{meta.get('phase', '-')}　"
                 f"回合数：{meta.get('ply', 0)}")
    lines.append(f"- 引擎：{meta.get('engine') or chain.get('engine_version') or '-'}　"
                 f"主分析深度：{meta.get('depth', '-')}　链档位：{data.get('chain_level', '-')}")
    lines.append(f"- 历史确切：{'是' if meta.get('history_known') else '否'}　"
                 f"解说是否降级：{'是（' + str(commentary.get('degraded_reason') or '') + '）' if commentary.get('degraded') else '否'}")
    lines.append("")
    lines.append("> 解说由 AI 生成，所有着法与结论均来自 Pikafish 的可复现实验。")
    lines.append("")
    lines.append("## 局面")
    lines.append("")
    lines.append("```text")
    lines.append(position.get("ascii", "") or "")
    lines.append("```")
    lines.append("")

    opp = facts.get("opponent_last_move")
    if isinstance(opp, dict) and opp.get("cn"):
        lines.append(f"- 对方上一手：{opp.get('cn', '')}（{'吃子 ' + str(opp.get('captured')) if opp.get('captured') else '未吃子'}，"
                     f"{'将军' if opp.get('gives_check') else '未将军'}）")
    if moves:
        lines.append(f"- 本局着法（ICCS）：{export_iccs(moves)}")
        lines.append(f"- 本局着法（中文）：{export_cn(moves)}")
    lines.append("")

    lines.append("## 引擎建议（来源：Pikafish）")
    lines.append("")
    if replies:
        lines.append("| 排名 | 着法 | 评估（红方视角） | 深度 | 标签 |")
        lines.append("|---|---|---|---|---|")
        for r in replies:
            labels = "、".join(r.get("labels") or [])
            lines.append(
                f"| {r.get('rank')} | {r.get('cn')} | {_score_text(r.get('score_type'), r.get('score_red'), r.get('mate'))}"
                f" | {r.get('depth', '-')} | {labels} |"
            )
    else:
        lines.append("（引擎无候选输出）")
    lines.append("")

    lines.append("## 推理链摘要（来源：Pikafish 可复现实验）")
    lines.append("")
    if steps:
        lines.append("| 步骤 | 探针 | 假设 | 判定 | 结论 |")
        lines.append("|---|---|---|---|---|")
        for s in steps:
            verdict = VERDICT_CN.get(s.get("verdict", ""), s.get("verdict", ""))
            concl = str(s.get("conclusion", "")).replace("|", "｜").replace("\n", " ")
            hyp = str(s.get("hypothesis", "")).replace("|", "｜")
            lines.append(f"| {s.get('id')} | {s.get('probe')} | {hyp} | {verdict} | {concl} |")
    else:
        lines.append("（本次未生成逻辑链）")
    if chain.get("skipped"):
        skip_txt = "、".join(f"{k.get('probe')}({k.get('reason')})" for k in chain.get("skipped") or [])
        lines.append("")
        lines.append(f"- 跳过的探针：{skip_txt}")
    if chain.get("consistency_checks"):
        lines.append("")
        lines.append("### 一致性检查")
        lines.append("")
        for c in chain.get("consistency_checks") or []:
            lines.append(f"- {c.get('rule')}：{c.get('result')}（{c.get('note', '')}）")
    if chain.get("errors"):
        lines.append("")
        for e in chain.get("errors") or []:
            lines.append(f"- ⚠ {e.get('code')}（{e.get('step', '')}）：{e.get('message', '')}")
    lines.append("")

    lines.append("## 解说")
    lines.append("")
    text = data.get("commentary_text") or commentary.get("text") or "（暂无解说）"
    lines.append(text)
    lines.append("")

    if steps:
        lines.append("## 数据表（每步测量值）")
        lines.append("")
        for s in steps:
            lines.append(f"### {s.get('id')} · {s.get('probe')} · {s.get('title', '')}")
            lines.append("")
            if s.get("caveats"):
                lines.append(f"- 限定：{'；'.join(s.get('caveats') or [])}")
            if s.get("counterfactual_caption"):
                lines.append(f"- 反事实：{s.get('counterfactual_caption')}")
            lines.append("```json")
            lines.append(json.dumps(s.get("measurement") or {}, ensure_ascii=False, indent=1, default=str))
            lines.append("```")
            lines.append("")

    if steps:
        lines.append("## 命令留档（R5：可逐条粘贴重放）")
        lines.append("")
        for s in steps:
            cmds = s.get("commands") or []
            lines.append(f"### {s.get('id')} · {s.get('probe')}")
            lines.append("")
            lines.append("```text")
            lines.extend(str(c) for c in cmds)
            lines.append("```")
            lines.append("")

    if glossary:
        lines.append("## 术语表（本段用到）")
        lines.append("")
        used = facts.get("glossary_needed") or []
        for term in used:
            info = (glossary.get("terms") or {}).get(term) or glossary.get(term)
            if isinstance(info, dict):
                desc = info.get("desc") or info.get("definition") or ""
            else:
                desc = str(info or "")
            if desc:
                lines.append(f"- **{term}**：{desc}")
        lines.append("")

    lines.append("---")
    lines.append("本项目不自动落子、不读写目标应用内存；所有分析结果仅供学习参考。")
    lines.append("")
    return "\n".join(lines)


EXPORT_FORMATS: dict[str, tuple[str, str]] = {
    "md": (".md", "text/markdown; charset=utf-8"),
    "iccs": (".iccs", "text/plain; charset=utf-8"),
    "cn": (".cn.txt", "text/plain; charset=utf-8"),
    "pgn": (".pgn", "application/x-chess-pgn; charset=utf-8"),
    "chain_json": (".chain.json", "application/json; charset=utf-8"),
}


def export_format(
    fmt: str,
    data: dict[str, Any],
    *,
    moves: list[dict[str, Any]] | None = None,
    glossary: dict[str, Any] | None = None,
    start_fen: str = START_FEN,
) -> dict[str, Any]:
    """统一导出入口：返回 {format, filename, media_type, content}。"""
    fmt = (fmt or "md").strip().lower()
    if fmt not in EXPORT_FORMATS:
        fmt = "md"
    ext, media = EXPORT_FORMATS[fmt]
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(float(data.get("created_at") or time.time())))
    name = f"xiangqi_shifu_{data.get('id') or 'latest'}_{stamp}{ext}"
    if fmt == "md":
        content = export_markdown(data, moves=moves, glossary=glossary)
    elif fmt == "iccs":
        content = export_iccs(moves or []) + "\n"
    elif fmt == "cn":
        content = export_cn(moves or []) + "\n"
    elif fmt == "pgn":
        content = export_pgn(moves or [], start_fen=start_fen)
    else:
        content = export_chain_json(data.get("chain") or {})
    return {"format": fmt, "filename": name, "media_type": media, "content": content}

"""LLM 输出后置校验（R1/R3/R5 最后一道闸门，v3.0 §11.6）。

错误码：
- E401 白名单外着法
- E402 含机器坐标（ICCS 或 FEN）
- E403 未引用引擎首选
- E404 疑似自创建议
- E406 引用不存在的步骤
- E407 段落缺少引用 / 段落缺失
- E408 交叉证据不足（需 ≥2 步）
- E409 未证实写成确定
- E410 引用了未完成/不支持的步骤
- E411 反事实未标注假设
- E412 未体现 caveats 限定
- E413 数值不在白名单
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

CN_MOVE = re.compile(
    r"(?:前|中|后)?[车马炮相象仕士帅将兵卒][一二三四五六七八九1-9]"
    r"[进退平][一二三四五六七八九1-9]"
)
ICCS = re.compile(r"\b[a-i][0-9][a-i][0-9]\b")
CITE = re.compile(r"\[S(\d+)\]")
NUM = re.compile(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?![\w.])")

SECTIONS = ("对方这一步", "他在想什么", "如果你不管", "引擎建议", "学到一招")
CITED_SECTIONS = ("他在想什么", "如果你不管", "引擎建议")
SELF_ADVICE = ("我建议", "不如走", "我觉得应该", "可以考虑走", "建议你走")

HEDGES = (
    "可能", "也许", "或许", "似乎", "大概", "倾向", "推测", "暗示", "看起来",
    "没找到", "没有找到", "不能确定", "还不能确定", "不确定", "未证实", "未必",
    "不一定", "不排除", "也许还", "有待", "暂时不", "还需", "需要再", "目前看",
)
CF_HEDGES = ("假如", "如果", "假设", "倘若", "要是", "若是", "假想", "反事实", "假设性")


@dataclass
class Failure:
    code: str
    message: str
    detail: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message, "detail": self.detail}

    def __str__(self) -> str:
        return f"{self.code} {self.message}" + (f"（{self.detail}）" if self.detail else "")


@dataclass
class GuardResult:
    ok: bool
    failures: list[Failure] = field(default_factory=list)

    def codes(self) -> list[str]:
        return [f.code for f in self.failures]

    def summary(self) -> str:
        return "；".join(str(f) for f in self.failures[:8])

    def as_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "failures": [f.as_dict() for f in self.failures]}


def _fail(code: str, message: str, detail: str = "") -> Failure:
    return Failure(code=code, message=message, detail=detail)


def nearby(text: str, bad: str, target: str, window: int = 48) -> bool:
    """bad 的每一处出现，上下文 window 字内都必须出现 target（引擎首选）。"""
    if not bad or bad not in text:
        return True
    start = 0
    while True:
        i = text.find(bad, start)
        if i < 0:
            return True
        ctx = text[max(0, i - window): i + len(bad) + window]
        if target not in ctx:
            return False
        start = i + len(bad)


def segment(text: str, seg: str) -> str:
    """按固定标题切段：返回 seg 标题之后到下一个标题之前的正文（不含标题与冒号）。"""
    idx = text.find(seg)
    if idx < 0:
        return ""
    start = idx + len(seg)
    ends = []
    for h in SECTIONS:
        p = text.find(h, start)
        if p >= 0:
            ends.append(p)
    end = min(ends) if ends else len(text)
    body = text[start:end]
    return body.lstrip(" ：:\t\r\n").strip()


def _sentences(text: str) -> list[str]:
    parts = re.split(r"[。！？!?；;\n]+", text)
    return [p.strip() for p in parts if p.strip()]


def sentence_of(text: str, sid: str) -> str:
    token = f"[{sid}]"
    hits = [s for s in _sentences(text) if token in s]
    return " ".join(hits)


def has_hedge(sentence: str) -> bool:
    return any(k in sentence for k in HEDGES)


def has_counterfactual_hedge(sentence: str) -> bool:
    return any(k in sentence for k in CF_HEDGES)


# caveat 触发词 → 文本中可接受的限定表述
_CAVEAT_RULES: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("未证实", "未找到", "不存在"), ("未证实", "不代表", "不一定", "不存在", "没找到", "没有找到", "不能确定", "未必")),
    (("反事实", "真实对局", "实际走"), ("假如", "如果", "假设", "倘若", "真实对局", "实际走", "反事实", "假设性")),
    (("假设性实验", "拿掉"), ("假设", "假如", "如果", "真实对局", "实际", "拿掉")),
    (("静态评估", "缩放"), ("静态", "假设", "假如", "缩放", "估计", "随局面")),
    (("多线程", "抖动"), ("多线程", "抖动", "小幅", "略有", "波动", "可能有差异", "近似")),
    (("复用", "去重"), ("复用", "去重", "参考", "不作", "不能作为", "未完成", "不完整")),
    (("未完成", "中断"), ("未完成", "不完整", "降级", "不能作为", "不作", "未证实")),
    (("ponder", "置换表"), ("置换表", "线索", "不一定", "不是必然", "可能", "不必然")),
    (("d 字段",), ("规则层", "能力", "不支持", "仅用", "没有输出")),
    (("浅算",), ("浅算", "浅层", "1 层", "一层", "搜索深度", "深度影响", "落差", "平稳")),
    (("MultiPV", "摊"), ("多条", "摊给", "摊薄", "候选", "可能有差异", "平分")),
    (("固定", "棋理"), ("固定", "不等同", "棋理", "单线程", "评价", "分差")),
    (("时限", "负载"), ("时限", "固定", "上限", "波动", "负载", "1200")),
    (("规则判断", "判例"), ("规则", "判例", "不下结论", "不对", "不判", "不做判断")),
    (("客观分差", "不评价"), ("客观", "不评价", "分差", "不判断", "不下结论")),
    (("双方都在复杂局面",), ("复杂", "不足以", "不下", "不一定", "双方")),
    (("E205", "双源", "核对棋盘"), ("核对", "识别", "可能有误", "不一致")),
    (("表面与实算", "符号相反"), ("表面", "实算", "不一致", "符号相反")),
    (("停一手实验不合法", "免费近似"), ("停一手", "不合法", "近似", "主变", "被将军")),
]


def caveats_reflected(text: str, step: Any) -> bool:
    """被引用步的 caveats 非空时，文本中必须体现该限定（v3.0 §11.6 E412）。"""
    caveats = list(getattr(step, "caveats", None) or [])
    for cav in caveats:
        matched = [rule for rule in _CAVEAT_RULES if any(k in cav for k in rule[0])]
        if not matched:
            continue
        if not any(any(k in text for k in rule[1]) for rule in matched):
            return False
    return True


def validate(text: str, facts: Any, chain: Any) -> GuardResult:
    """v3.0 §11.6 后置校验：返回 GuardResult(ok, failures)。"""
    failures: list[Failure] = []
    text = (text or "").strip()
    steps = list(getattr(chain, "steps", None) or [])
    ids = {s.id for s in steps}

    wl_cn = set(getattr(facts.move_whitelist, "cn", None) or [])
    wl_iccs = set(getattr(facts.move_whitelist, "iccs", None) or [])
    wl = wl_cn | wl_iccs
    top_cn = ""
    replies = list(getattr(facts, "our_replies", None) or [])
    if replies:
        top_cn = replies[0].cn

    # ---- R1 着法
    for m in CN_MOVE.findall(text) + ICCS.findall(text):
        if m not in wl and m.replace("-", "") not in wl_iccs:
            failures.append(_fail("E401", "白名单外着法", m))
    if ICCS.search(text) or "FEN" in text:
        failures.append(_fail("E402", "含机器坐标"))
    if not top_cn or top_cn not in text:
        failures.append(_fail("E403", "未引用引擎首选", top_cn or "缺少我们的首选着法"))
    for bad in SELF_ADVICE:
        if bad in text and not nearby(text, bad, top_cn):
            failures.append(_fail("E404", "疑似自创建议", bad))

    # ---- R5 引用
    cited = {f"S{n}" for n in CITE.findall(text)}
    missing = cited - ids
    if missing:
        failures.append(_fail("E406", "引用不存在的步骤", ", ".join(sorted(missing))))
    for seg in SECTIONS:
        body = segment(text, seg)
        if not body:
            failures.append(_fail("E407", "缺少段落或段落为空", seg))
            continue
        if seg in CITED_SECTIONS and not CITE.search(body):
            failures.append(_fail("E407", "段落缺少引用", seg))
    valid_cited = cited & ids
    if len(valid_cited) < 2:
        failures.append(_fail("E408", "交叉证据不足（需≥2步）", f"实际 {len(valid_cited)} 步"))

    # ---- R3 判定措辞 / 反事实 / caveats
    for s in steps:
        if s.id not in valid_cited:
            continue
        sent = sentence_of(text, s.id)
        if s.verdict == "inconclusive":
            if not has_hedge(sent):
                failures.append(_fail("E409", "未证实写成确定", s.id))
        if s.verdict in ("aborted", "unsupported"):
            failures.append(_fail("E410", "引用了未完成/不支持的步骤", s.id))
        if s.is_counterfactual:
            if not has_counterfactual_hedge(sent):
                failures.append(_fail("E411", "反事实未标注假设", s.id))
        if s.caveats:
            if not caveats_reflected(text, s):
                failures.append(_fail("E412", "未体现限定", s.id))

    # ---- R3 数值
    allowed = set()
    for x in (getattr(facts, "number_whitelist", None) or []):
        try:
            allowed.add(float(x))
        except (TypeError, ValueError):
            continue
    for n in NUM.findall(text):
        try:
            val = float(n)
        except ValueError:
            continue
        if val not in allowed:
            failures.append(_fail("E413", "数值不在白名单", n))

    return GuardResult(ok=not failures, failures=failures)

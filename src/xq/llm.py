"""解说生成（v3.0 §11）：LLM 流式调用 + guard 复核 + 降温重试 + 模板兜底 + 缓存/日 token 计数。

返回 CommentaryResult：
- degraded=False：LLM 输出通过 guard.validate；
- degraded=True：chain 为空/未配置（chain_off）、无 Key/daily 上限/网络错误（E405）、
  取消（cancelled）或两次 guard 校验仍失败（guard_failed，error_code 为首个失败码）。
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from typing import Any, Callable

from jinja2 import Template
from pydantic import BaseModel

from . import guard
from .config import Config, api_key, get_config, load_dotenv
from .core.attacks import piece_name
from .protocol import Chain, FactsPack

logger = logging.getLogger(__name__)

# difficulty → (中文难度标签, 字数上限, max_tokens)
DIFFICULTY: dict[str, tuple[str, int, int]] = {
    "beginner": ("零基础", 220, 450),
    "intermediate": ("有一定基础", 340, 700),
    "research": ("研究级", 550, 1100),
}

INTENT_CN = {
    "attack": "进攻",
    "mate": "成杀",
    "develop": "出子",
    "trade": "换子",
    "defend": "防守",
    "control_center": "控制中路",
    "positional": "调整阵型",
}


class CommentaryResult(BaseModel):
    text: str = ""
    degraded: bool = False
    degraded_reason: str | None = None
    error_code: str | None = None
    validation: dict[str, Any] | None = None
    attempts: int = 0
    model: str = ""
    cached: bool = False
    prompt_version: str = ""
    tokens_today: int = 0


class _Cancelled(Exception):
    pass


def _caveat_phrase(step: Any) -> str:
    """按探针类型给出覆盖该步全部 caveats 的中文限定语（E412 兜底模板用）。"""
    p = getattr(step, "probe", "")
    table = {
        "P0": "",
        "P1": "（浅算只有一层，落差受搜索深度影响，落差小视为平稳）",
        "P2": "（候选多条线摊薄搜索时间，与主分析深算可能有差异）",
        "P3": "（假如我方不走棋的假设实验，真实对局中我方必须走棋）",
        "P3'": "（我方正被将军，停一手实验不合法，这里用主变第二手作近似参考）",
        "P4": "（主分析多线程，与单线程固定深度搜索的分数可能有小幅差异）",
        "P5": "（这是假设性实验：把棋子拿掉后的静态评估，真实对局中该子仍在棋盘上）",
        "P6": "（固定时限搜索，在搜索上限内看是否找到强制杀；未证实不代表不存在）",
        "P7": "（固定深度单线程的分差，不等同于最终棋理评价）",
        "P8": "（这是假设对方当时改走的反事实局面，对方实际走的是另一手）",
        "P9": "（静态与实算的落差，表面与实算可能不一致）",
        "P10": "（主分析多线程，分数可能有小幅抖动；去重行只作参考；未完成数据不能作为依据）",
        "P11": "（可能来自置换表的线索，不是必然走法）",
        "P12": "（只表示引擎分数已包含规则判断，不对竞赛判例下结论）",
        "P13": "（规则层与引擎双源核对）",
        "P14": "（只给客观分差，不评价对错）",
    }
    return table.get(p, "")


def fallback_template(facts: FactsPack, chain: Chain) -> str:
    """确定性五段模板（LLM 不可用或两次校验失败时的兜底，遵守引用/白名单/限定语）。"""
    steps = list(getattr(chain, "steps", None) or [])
    by_probe: dict[str, list[Any]] = {}
    for s in steps:
        by_probe.setdefault(s.probe, []).append(s)
    step_map = {s.id: s for s in steps}
    used: set[str] = set()

    def pick(*probes: str) -> Any | None:
        for p in probes:
            for s in by_probe.get(p) or []:
                if s.id not in used and s.verdict == "confirmed":
                    used.add(s.id)
                    return s
        for p in probes:
            for s in by_probe.get(p) or []:
                if s.id not in used and s.verdict not in ("aborted", "unsupported"):
                    used.add(s.id)
                    return s
        return None

    replies = list(facts.our_replies or [])
    top = replies[0] if replies else None
    olm = facts.opponent_last_move
    tp = facts.threat_probe

    # ① 对方这一步
    if olm is not None and olm.cn:
        extras: list[str] = []
        if olm.captured:
            extras.append(f"吃掉了我们的{piece_name(olm.captured)}")
        if olm.gives_check:
            extras.append("这一步带将军")
        if not extras:
            extras.append("没有吃子也没有将军")
        s1 = f"对方走了 {olm.cn}，{'，'.join(extras)}。"
    else:
        s1 = "当前画面缺少上一手记录，这里只按当前局面说明。"

    # ② 他在想什么
    intents = list(facts.intent_candidates or [])
    s2 = ""
    if intents:
        ic = intents[0]
        safe = [
            sid for sid in ic.supporting_steps
            if sid in step_map and step_map[sid].verdict == "confirmed"
        ]
        if safe:
            ic_cn = INTENT_CN.get(ic.id, "调整阵型")
            sents = []
            for i, sid in enumerate(safe[:2]):
                st = step_map[sid]
                ev = ic.evidence[i] if i < len(ic.evidence) else (ic.evidence[0] if ic.evidence else "")
                sents.append(
                    f"从引擎给出的变化看，对方的意图可能是{ic_cn}：{ev} [{sid}]{_caveat_phrase(st)}"
                )
                used.add(sid)
            s2 = " ".join(sents) + "。"
    if not s2:
        st = pick("P3", "P11", "P1", "P0", "P9", "P10", "P13", "P6", "P4")
        if st is not None:
            s2 = f"从引擎给出的分数看，对方的意图可能还不明显，需要再看一两步 [{st.id}]{_caveat_phrase(st)}。"
        else:
            s2 = "这一步意图还不明显，需要再看一两步。"

    # ③ 如果你不管
    s3 = ""
    if tp is not None and tp.status == "ok" and tp.iccs and tp.cn:
        st_id = tp.step if tp.step in step_map else None
        st = step_map.get(st_id) if st_id else None
        if st_id:
            used.add(st_id)
        sent = f"假如我方不走棋，把走子权让给对方，引擎给出的变化显示对方下一手可能是 {tp.cn}"
        if st_id:
            sent += f" [{st_id}]{_caveat_phrase(st)}"
        s3 = sent + "。"
    if not s3:
        p11 = None
        for s in by_probe.get("P11") or []:
            if s.id not in used and s.verdict == "confirmed" and s.measurement.get("ponder_cn"):
                p11 = s
                break
        if p11 is not None and top is not None:
            used.add(p11.id)
            pm_cn = p11.measurement.get("ponder_cn")
            s3 = (
                f"引擎给出的主变显示，我方走 {top.cn} 后对方可能应 {pm_cn} "
                f"[{p11.id}]{_caveat_phrase(p11)}。"
            )
    if not s3:
        st = pick("P3'", "P4", "P6", "P0", "P9", "P10", "P13", "P1")
        if st is not None:
            s3 = f"目前看没有明显的直接威胁，需要再看一两步 [{st.id}]{_caveat_phrase(st)}。"
        else:
            s3 = "没有跑停一手实验，暂时看不出明显威胁。"

    # ④ 引擎建议
    s4 = ""
    if top is not None:
        if top.mate is not None and top.mate > 0:
            core = f"引擎给出的首选是 {top.cn}，引擎显示可在 {abs(top.mate)} 回合内成杀"
        else:
            core = f"引擎给出的首选是 {top.cn}"
            if top.score_red is not None:
                core += f"（当前红方 {top.score_red:+d} 分）"
        st = pick("P1", "P2", "P0", "P9", "P10", "P13", "P4", "P6")
        if st is not None:
            s4 = f"{core} [{st.id}]{_caveat_phrase(st)}。"
        else:
            s4 = f"{core}。"
        if len(replies) > 1 and replies[1].cn:
            s4 += f"引擎次选是 {replies[1].cn}。"
    if not s4:
        s4 = "引擎还没有给出建议。"

    # ⑤ 学到一招
    g = list(facts.glossary_needed or [])
    if g:
        s5 = (
            "看棋时先分清对方想干什么和引擎给出的建议，再用证据一步步核对。"
            f"本局可以记住这些术语：{'、'.join(g[:3])}。"
        )
    else:
        s5 = "看棋时先分清对方想干什么和引擎给出的建议，每一步都用证据核对。"

    return (
        f"对方这一步：{s1}\n\n"
        f"他在想什么：{s2}\n\n"
        f"如果你不管：{s3}\n\n"
        f"引擎建议：{s4}\n\n"
        f"学到一招：{s5}"
    )


class Commentator:
    """解说器：Chat Completions 流式调用（OpenAI 兼容），失败/违规时降级为模板。"""

    def __init__(self, cfg: Config | None = None):
        load_dotenv()
        self.cfg = cfg or get_config()
        self.base_url = str(self.cfg.get("llm.base_url", "") or "")
        self.model = str(self.cfg.get("llm.model", "") or "")
        self.enable_thinking = bool(self.cfg.get("llm.enable_thinking", False))
        self.temperature = float(self.cfg.get("llm.temperature", 0.3))
        self.top_p = float(self.cfg.get("llm.top_p", 0.9))
        self.timeout_s = float(self.cfg.get("llm.timeout_s", 20))
        self.difficulty_default = str(self.cfg.get("llm.difficulty", "beginner") or "beginner")
        self.daily_token_limit = int(self.cfg.get("llm.daily_token_limit", 200000))
        self.prompt_dir = self.cfg.resolve("prompts")
        self.system_prompt = (self.prompt_dir / "system.txt").read_text(encoding="utf-8").strip()
        self.user_template = (self.prompt_dir / "user.j2").read_text(encoding="utf-8")
        self.prompt_version = self._compute_prompt_version()
        self._cache: dict[str, CommentaryResult] = {}
        self._lock = threading.Lock()
        self._usage_date = time.strftime("%Y-%m-%d")
        self._usage_tokens = 0

    # ---------- 版本 / 缓存 / 用量 ----------
    def _compute_prompt_version(self) -> str:
        base = "0.0.0"
        try:
            vp = self.prompt_dir / "version.txt"
            if vp.exists():
                base = vp.read_text(encoding="utf-8").strip() or base
        except OSError:
            pass
        raw = (self.system_prompt + "\n" + self.user_template).encode("utf-8")
        return f"{base}+{hashlib.sha1(raw).hexdigest()[:8]}"

    def _cache_key(self, facts: FactsPack, chain: Chain, difficulty: str) -> str:
        payload = {
            "facts": facts.model_dump(by_alias=True),
            "chain": chain.model_dump(),
            "model": self.model,
            "difficulty": difficulty,
            "prompt_version": self.prompt_version,
        }
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def usage_today(self) -> int:
        with self._lock:
            today = time.strftime("%Y-%m-%d")
            if today != self._usage_date:
                self._usage_date = today
                self._usage_tokens = 0
            return int(self._usage_tokens)

    def _add_tokens(self, n: int) -> None:
        if n <= 0:
            return
        with self._lock:
            today = time.strftime("%Y-%m-%d")
            if today != self._usage_date:
                self._usage_date = today
                self._usage_tokens = 0
            self._usage_tokens += int(n)

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    # ---------- 单次流式调用（含网络层重试 1 次） ----------
    def _stream_once(
        self,
        key: str,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        max_tokens: int,
        cancel_event: threading.Event | None,
        on_token: Callable[[str], None] | None,
        usage_acc: dict[str, int],
    ) -> str:
        from openai import OpenAI

        client = OpenAI(
            api_key=key, base_url=self.base_url or None,
            timeout=self.timeout_s, max_retries=0,
        )
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": self.top_p,
            "max_tokens": max_tokens,
            "stream": True,
            "timeout": self.timeout_s,
        }
        kwargs["extra_body"] = {"enable_thinking": bool(self.enable_thinking)}
        stream = client.chat.completions.create(**kwargs)
        parts: list[str] = []
        try:
            for chunk in stream:
                if cancel_event is not None and cancel_event.is_set():
                    raise _Cancelled()
                choices = getattr(chunk, "choices", None) or []
                if choices:
                    delta = getattr(choices[0], "delta", None)
                    content = getattr(delta, "content", None) if delta is not None else None
                    if content:
                        parts.append(content)
                        if on_token is not None:
                            try:
                                on_token(content)
                            except Exception:
                                pass
                u = getattr(chunk, "usage", None)
                if u is not None:
                    try:
                        total = int(getattr(u, "total_tokens", 0) or 0)
                        if total > 0:
                            usage_acc["total"] = total
                    except (TypeError, ValueError):
                        pass
        finally:
            try:
                stream.close()
            except Exception:
                pass
        text = "".join(parts).strip()
        if not text:
            raise RuntimeError("empty response")
        return text

    def _attempt(
        self,
        key: str,
        messages: list[dict[str, str]],
        *,
        temperature: float,
        max_tokens: int,
        cancel_event: threading.Event | None,
        on_token: Callable[[str], None] | None,
    ) -> tuple[str | None, str | None]:
        """调用一次（网络/超时错误重试 1 次）；返回 (text, error)。"""
        last_err: str | None = None
        for i in range(2):
            if cancel_event is not None and cancel_event.is_set():
                raise _Cancelled()
            usage_acc: dict[str, int] = {}
            try:
                text = self._stream_once(
                    key, messages, temperature=temperature, max_tokens=max_tokens,
                    cancel_event=cancel_event, on_token=on_token, usage_acc=usage_acc,
                )
                est_chars = sum(len(str(m.get("content") or "")) for m in messages) + len(text)
                tokens = usage_acc.get("total") or (int(est_chars / 2.0) + 16)
                self._add_tokens(tokens)
                return text, None
            except _Cancelled:
                raise
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"[:200]
                logger.warning("llm call failed (attempt %d): %s", i + 1, last_err)
                if i == 0:
                    time.sleep(0.3)
        return None, last_err

    # ---------- 连通性测试（最小请求，不计入缓存/日额度） ----------
    def test_connection(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "ok": False,
            "error": None,
            "message": "",
            "model": self.model,
            "base_url": self.base_url,
            "configured": False,
            "latency_ms": 0,
            "reply": "",
        }
        key = api_key(self.cfg)
        if not key:
            out["error"] = "E405"
            out["message"] = "未配置 API Key（环境变量 XQ_API_KEY）"
            return out
        out["configured"] = True
        t0 = time.monotonic()
        try:
            from openai import OpenAI

            client = OpenAI(
                api_key=key, base_url=self.base_url or None,
                timeout=min(self.timeout_s, 15.0), max_retries=0,
            )
            resp = client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": "请只回复：OK"}],
                temperature=0,
                max_tokens=16,
                stream=False,
                extra_body={"enable_thinking": False},
            )
            choices = getattr(resp, "choices", None) or []
            msg = getattr(choices[0], "message", None) if choices else None
            reply = str(getattr(msg, "content", "") or "").strip() if msg is not None else ""
            latency = int((time.monotonic() - t0) * 1000)
            out.update({
                "ok": True,
                "latency_ms": latency,
                "reply": reply[:120],
                "message": f"模型可用（{self.model}，{latency} ms）" + (f"，回复：{reply[:40]}" if reply else ""),
            })
            return out
        except Exception as exc:
            latency = int((time.monotonic() - t0) * 1000)
            out.update({
                "error": "E405",
                "latency_ms": latency,
                "message": f"{type(exc).__name__}: {exc}"[:300],
            })
            return out

    # ---------- 生成 ----------
    def _fallback(
        self,
        facts: FactsPack,
        chain: Chain,
        reason: str,
        error_code: str | None,
        validation: dict[str, Any] | None,
        attempts: int,
    ) -> CommentaryResult:
        return CommentaryResult(
            text=fallback_template(facts, chain),
            degraded=True,
            degraded_reason=reason,
            error_code=error_code,
            validation=validation,
            attempts=attempts,
            model=self.model,
            prompt_version=self.prompt_version,
            tokens_today=self.usage_today(),
        )

    def generate(
        self,
        facts: FactsPack,
        chain: Chain,
        *,
        difficulty: str | None = None,
        cancel_event: threading.Event | None = None,
        on_token: Callable[[str], None] | None = None,
    ) -> CommentaryResult:
        diff = difficulty or facts.meta.difficulty or self.difficulty_default
        if diff not in DIFFICULTY:
            diff = self.difficulty_default if self.difficulty_default in DIFFICULTY else "beginner"
        label, char_limit, max_tokens = DIFFICULTY[diff]

        steps = list(getattr(chain, "steps", None) or [])
        replies = list(getattr(facts, "our_replies", None) or [])
        if not steps or not replies:
            return CommentaryResult(
                text=fallback_template(facts, chain),
                degraded=True,
                degraded_reason="chain_off",
                error_code=None,
                attempts=0,
                model=self.model,
                prompt_version=self.prompt_version,
                tokens_today=self.usage_today(),
            )

        cache_key = self._cache_key(facts, chain, diff)
        with self._lock:
            cached = self._cache.get(cache_key)
        if cached is not None:
            return cached.model_copy(update={"cached": True, "tokens_today": self.usage_today()})

        key = api_key(self.cfg)
        if not key:
            return self._fallback(facts, chain, "no_api_key", "E405", None, 0)
        if self.usage_today() >= self.daily_token_limit:
            logger.warning("daily token limit reached: %s", self.daily_token_limit)
            return self._fallback(facts, chain, "daily_token_limit", "E405", None, 0)

        try:
            user = Template(self.user_template).render(
                facts_json=json.dumps(facts.model_dump(by_alias=True), ensure_ascii=False, indent=1),
                chain_json=json.dumps(chain.model_dump(), ensure_ascii=False, indent=1),
                difficulty_label=label,
                char_limit=char_limit,
            )
        except Exception as exc:
            logger.warning("render prompt failed: %s", exc)
            return self._fallback(facts, chain, "template_error", None, None, 0)

        messages = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": user},
        ]
        temperature = self.temperature
        attempts = 0
        try:
            text, err = self._attempt(
                key, messages, temperature=temperature, max_tokens=max_tokens,
                cancel_event=cancel_event, on_token=on_token,
            )
            attempts = 1
            if text is None:
                return self._fallback(facts, chain, f"llm_error:{err or 'unknown'}", "E405", None, attempts)
            g = guard.validate(text, facts, chain)
            if not g.ok:
                logger.warning("llm guard failed (attempt 1): %s", g.summary())
                feedback = (
                    f"上一次输出未通过校验：{g.summary()}。"
                    "请严格按 system 规则修正并重新输出完整五段，不要解释。"
                )
                messages2 = messages + [
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": feedback},
                ]
                text2, err2 = self._attempt(
                    key, messages2, temperature=max(0.0, temperature - 0.1), max_tokens=max_tokens,
                    cancel_event=cancel_event, on_token=on_token,
                )
                attempts = 2
                if text2 is None:
                    return self._fallback(
                        facts, chain, f"llm_error:{err2 or 'unknown'}", "E405", g.as_dict(), attempts
                    )
                g = guard.validate(text2, facts, chain)
                if not g.ok:
                    code = g.codes()[0] if g.codes() else None
                    logger.warning("llm guard failed (attempt 2), fallback: %s", g.summary())
                    return self._fallback(facts, chain, "guard_failed", code, g.as_dict(), attempts)
                text = text2
        except _Cancelled:
            return self._fallback(facts, chain, "cancelled", None, None, attempts)

        result = CommentaryResult(
            text=text,
            degraded=False,
            degraded_reason=None,
            error_code=None,
            validation=g.as_dict(),
            attempts=attempts,
            model=self.model,
            cached=False,
            prompt_version=self.prompt_version,
            tokens_today=self.usage_today(),
        )
        with self._lock:
            if len(self._cache) >= 64:
                self._cache.clear()
            self._cache[cache_key] = result
        return result

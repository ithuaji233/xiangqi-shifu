<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import { cpLossLabel, formatScore, intentLabel, myWdl, pct } from '../format';
import { errorHint } from '../errors';
import { state, testLlm } from '../store';
import type { BlindResult, GlossaryTerm } from '../types';

interface Props {
  text: string;
  streaming: boolean;
  degraded: boolean;
  degradedReason: string | null;
  errorCode: string | null;
  attempts: number;
  model: string;
  cached: boolean;
  depth: number;
  stepsCount: number;
  glossary: Record<string, GlossaryTerm>;
  focusStep: string | null;
  blindResult?: BlindResult | null;
}

const props = withDefaults(defineProps<Props>(), { blindResult: null });
const emit = defineEmits<{ (e: 'focus-step', id: string): void }>();

const rootRef = ref<HTMLElement | null>(null);

const SECTION_TITLES = ['对方这一步', '他在想什么', '如果你不管', '引擎建议', '学到一招'];

interface Section {
  title: string;
  body: string;
}

const sections = computed<Section[]>(() => {
  const text = props.text || '';
  const re = new RegExp(`(?:^|\\n)\\s*(${SECTION_TITLES.join('|')})\\s*[：:]\\s*`, 'g');
  const matches: { title: string; start: number; end: number }[] = [];
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    matches.push({ title: m[1], start: m.index, end: m.index + m[0].length });
  }
  if (!matches.length) {
    const t = text.trim();
    return t ? [{ title: '解说', body: t }] : [];
  }
  const out: Section[] = [];
  for (let i = 0; i < matches.length; i++) {
    const cur = matches[i];
    const nextStart = i + 1 < matches.length ? matches[i + 1].start : text.length;
    out.push({ title: cur.title, body: text.slice(cur.end, nextStart).trim() });
  }
  return out;
});

interface Matcher {
  re: RegExp;
  map: Map<string, GlossaryTerm>;
}

const matcher = computed<Matcher>(() => {
  const entries: { needle: string; term: GlossaryTerm }[] = [];
  for (const key of Object.keys(props.glossary || {})) {
    const t = props.glossary[key];
    if (!t || !t.term) continue;
    const needles = [t.term, ...(t.aliases || [])].filter(Boolean);
    for (const n of needles) entries.push({ needle: n, term: t });
  }
  entries.sort((a, b) => b.needle.length - a.needle.length);
  const map = new Map<string, GlossaryTerm>();
  for (const e of entries) if (!map.has(e.needle)) map.set(e.needle, e.term);
  const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const alts = entries.map((e) => esc(e.needle));
  const pattern = alts.length ? `(${alts.join('|')}|\\[S\\d+\\])` : '(\\[S\\d+\\])';
  try {
    return { re: new RegExp(pattern, 'g'), map };
  } catch {
    return { re: /(\[S\d+\])/g, map: new Map() };
  }
});

interface Token {
  kind: 'text' | 'term' | 'cite';
  text: string;
  title?: string;
  step?: string;
}

interface RenderSent {
  tokens: Token[];
  cites: string[];
  hl: boolean;
}

interface RenderSection {
  title: string;
  sents: RenderSent[];
}

function tokenize(text: string): Token[] {
  const mt = matcher.value;
  const re = mt.re;
  const map = mt.map;
  const out: Token[] = [];
  let last = 0;
  re.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push({ kind: 'text', text: text.slice(last, m.index) });
    const hit = m[1];
    const cm = /^\[(S\d+)\]$/.exec(hit);
    if (cm) {
      out.push({ kind: 'cite', text: hit, step: cm[1] });
    } else {
      const term = map.get(hit);
      if (term) out.push({ kind: 'term', text: hit, title: `${term.term}：${term.explanation}` });
      else out.push({ kind: 'text', text: hit });
    }
    last = m.index + hit.length;
    if (hit.length === 0) re.lastIndex = m.index + 1;
  }
  if (last < text.length) out.push({ kind: 'text', text: text.slice(last) });
  return out;
}

const rendered = computed<RenderSection[]>(() => {
  const focus = props.focusStep;
  return sections.value.map((sec) => {
    const rawSents = sec.body
      .split(/(?<=[。！？；\n])/)
      .map((s) => s.trim())
      .filter(Boolean);
    const sents: RenderSent[] = rawSents.map((s) => {
      const tokens = tokenize(s);
      const cites = tokens.filter((t) => t.kind === 'cite' && t.step).map((t) => t.step as string);
      return { tokens, cites, hl: !!focus && cites.includes(focus) };
    });
    return { title: sec.title, sents };
  });
});

interface SumToken {
  kind: 'text' | 'strong' | 'cite';
  text: string;
  step?: string;
}

const summary = computed<SumToken[] | null>(() => {
  if (!props.text) return null;
  const facts = state.facts;
  const side = state.board.my_side;
  const lines = [...state.engine.lines].sort((a, b) => a.multipv - b.multipv);
  const top = lines.find((l) => l.score_red !== null && l.score_red !== undefined) || lines[0] || null;
  const stepIds = new Set((state.chain?.steps || []).map((s) => s.id));
  const out: SumToken[] = [];
  const pushText = (s: string) => out.push({ kind: 'text', text: s });
  const pushStrong = (s: string) => out.push({ kind: 'strong', text: s });
  const pushCite = (id?: string | null) => {
    if (id && stepIds.has(id)) out.push({ kind: 'cite', text: `[${id}]`, step: id });
  };

  const rawScore = top?.score_red;
  const myScore = rawScore === null || rawScore === undefined ? null : side === 'w' ? rawScore : -rawScore;
  const mate = top?.score_type === 'mate';
  let mood: 'good' | 'mid' | 'bad' = 'mid';
  let stateText = '';
  if (myScore !== null) {
    if (mate) {
      if (myScore > 0) {
        mood = 'good';
        stateText = '你这边已经有杀棋了';
      } else {
        mood = 'bad';
        stateText = '对方马上就能将死你，非常危险';
      }
    } else if (myScore >= 350) {
      mood = 'good';
      stateText = '你现在优势很大';
    } else if (myScore >= 150) {
      mood = 'good';
      stateText = '你现在占着上风';
    } else if (myScore >= 50) {
      mood = 'good';
      stateText = '你现在略占上风';
    } else if (myScore > -50) {
      stateText = '现在双方差不多';
    } else if (myScore > -150) {
      mood = 'bad';
      stateText = '你现在有点吃紧';
    } else if (myScore > -350) {
      mood = 'bad';
      stateText = '你现在比较被动';
    } else {
      mood = 'bad';
      stateText = '你现在劣势很大';
    }
  }

  const olm = facts?.opponent_last_move;
  if (olm?.cn) {
    pushText('对方刚走了');
    pushStrong(olm.cn);
    const tags: string[] = [];
    if (olm.captured) tags.push('还吃了你一个子');
    if (olm.gives_check) tags.push('顺便带着将军');
    if (tags.length) pushText(`，${tags.join('，')}`);
    pushText('。');
  }
  if (stateText) {
    pushStrong(stateText);
    pushText('。');
  }

  const reply = facts?.our_replies?.[0];
  const bestCn = reply?.cn || top?.best_cn || '';
  const tp = facts?.threat_probe;
  const tpOk = !!(tp && tp.status === 'ok' && tp.cn);
  const ic = !tpOk && facts?.intent_candidates?.length ? facts.intent_candidates[0] : null;
  const icLabel = ic ? intentLabel(ic.id) : '';

  if (bestCn) {
    pushText(mood === 'bad' ? '现在最好赶紧走' : '现在最好走');
    pushStrong(bestCn);
    pushCite(reply?.chain_steps?.[0]);
    pushText('。');
  }
  if (tpOk) {
    pushText('要是放着不管，对方下一步很可能会走');
    pushStrong(tp!.cn as string);
    pushCite(tp!.step);
    pushText('。');
  } else if (icLabel) {
    pushText('看对方的架势，是想');
    pushStrong(icLabel);
    pushCite(ic!.supporting_steps?.[0]);
    pushText('。');
  }

  const mw = top ? myWdl(top.wdl_red, side) : null;
  if (mw) {
    pushText(`你现在执${side === 'w' ? '红' : '黑'}，胜率大概 `);
    pushStrong(pct(mw.win));
    if (mw.win >= 0.65) pushText('，稳住就行。');
    else if (mw.win >= 0.45) pushText('，还有得下。');
    else if (mw.win >= 0.25) pushText('，得认真应对。');
    else pushText('，要特别小心。');
  }

  return out.length ? out : null;
});

function hasFocus(sec: RenderSection): boolean {
  return sec.sents.some((s) => s.hl);
}

watch(
  () => props.focusStep,
  (id) => {
    if (!id) return;
    void nextTick(() => {
      const el = rootRef.value?.querySelector('.comm-card.highlight');
      (el as HTMLElement | null)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });
  },
);

function clickCite(step?: string): void {
  if (step) emit('focus-step', step);
}
</script>

<template>
  <section ref="rootRef" class="card">
    <div class="card-head">
      <span title="解说由 AI 生成，着法与结论均来自 Pikafish 可复现实验；点击 [S#] 可联动高亮对应逻辑链实验">解说</span>
      <span class="badge blue">来源 Pikafish · 深度 {{ depth }} · 链 {{ stepsCount }} 步</span>
      <span v-if="model" class="badge" title="解说模型">{{ model }}</span>
      <span v-if="cached" class="badge" title="命中本地缓存">缓存</span>
      <span v-if="attempts > 1" class="badge warn" title="校验失败后重试次数">重试 {{ attempts - 1 }} 次</span>
      <span class="spacer"></span>
      <button
        class="btn small"
        :disabled="state.ui.llmTest.busy"
        title="向 AI 模型发送一次最小请求，验证配置与连通性是否正常"
        @click="testLlm()"
      >
        <span v-if="state.ui.llmTest.busy" class="spinner"></span>
        {{ state.ui.llmTest.busy ? '测试中…' : '测试模型' }}
      </button>
      <span v-if="streaming" class="small muted">生成中…</span>
      <span v-else-if="state.ui.commentaryPending" class="small muted">等待新解说…</span>
    </div>

    <div
      v-if="state.ui.llmTest.busy || state.ui.llmTest.done"
      class="llm-test-note"
      :class="{ ok: !state.ui.llmTest.busy && state.ui.llmTest.ok, bad: !state.ui.llmTest.busy && !state.ui.llmTest.ok }"
    >
      <template v-if="state.ui.llmTest.busy"><span class="spinner"></span> AI 模型测试中…</template>
      <template v-else>AI 模型测试：{{ state.ui.llmTest.message }}</template>
    </div>

    <div v-if="blindResult" class="blind-result">
      <div style="font-weight: 600; margin-bottom: 4px">盲测结果：先想后看</div>
      <div class="row">
        <span>
          你的走法：<b>{{ blindResult.user_cn || blindResult.user_move }}</b>（{{ formatScore(blindResult.user_score_type, blindResult.user_score_red) }}）
        </span>
        <span>
          引擎推荐：<b>{{ blindResult.best_cn || blindResult.best_move || '—' }}</b>（{{ formatScore(blindResult.best_score_type, blindResult.best_score_red) }}）
        </span>
      </div>
      <div class="row" style="margin-top: 4px">
        <span>损失：<b>{{ blindResult.cp_loss != null ? blindResult.cp_loss + ' cp' : '—' }}</b>（{{ cpLossLabel(blindResult.cp_loss) }}）</span>
        <span v-if="blindResult.punish_move">对方惩罚：<b>{{ blindResult.punish_cn || blindResult.punish_move }}</b></span>
      </div>
      <div v-if="blindResult.punish_pv && blindResult.punish_pv.length" class="small muted" style="margin-top: 4px">
        惩罚变例：{{ blindResult.punish_pv.join(' ') }}
      </div>
      <div v-if="blindResult.best_move && blindResult.user_move === blindResult.best_move" class="small" style="color: var(--accent-dark); margin-top: 4px">
        你与引擎首选一致，很好！
      </div>
    </div>

    <div v-if="degraded" class="degraded-note">
      解说已降级为简版<template v-if="errorCode"> · {{ errorCode }}：{{ errorHint(errorCode) }}</template><template v-if="degradedReason">（{{ degradedReason }}）</template>
    </div>

    <div v-if="streaming && !text" class="muted small comm-typing">正在生成解说…</div>
    <div
      v-else-if="state.ui.commentaryPending && !text"
      class="muted small"
      style="display: flex; gap: 6px; align-items: center"
    >
      <span class="spinner"></span> 等待本轮解说生成（棋盘抓取、引擎推算与逻辑链完成后自动开始）…
    </div>
    <div v-else-if="!streaming && !text && !sections.length" class="muted small">尚无解说。完成一次分析后这里会生成五段讲解。</div>

    <div v-if="rendered.length" class="comm-grid">
      <div v-if="summary" class="comm-card comm-summary">
        <h4>总结</h4>
        <p class="sum-line">
          <template v-for="(t, j) in summary" :key="j">
            <strong v-if="t.kind === 'strong'" class="sum-key">{{ t.text }}</strong>
            <button
              v-else-if="t.kind === 'cite'"
              class="cite"
              :class="{ active: focusStep === t.step }"
              :title="`联动逻辑链实验 ${t.step}`"
              @click="clickCite(t.step)"
            >
              {{ t.text }}
            </button>
            <template v-else>{{ t.text }}</template>
          </template>
        </p>
      </div>
      <template v-for="sec in rendered" :key="sec.title">
        <div class="comm-card" :class="{ highlight: hasFocus(sec) }">
          <h4>{{ sec.title }}</h4>
          <template v-if="sec.sents.length">
            <p v-for="(s, i) in sec.sents" :key="i" class="sent-seg" :class="{ hl: s.hl }">
              <template v-for="(t, j) in s.tokens" :key="j">
                <span v-if="t.kind === 'term'" class="term" :title="t.title">{{ t.text }}</span>
                <button
                  v-else-if="t.kind === 'cite'"
                  class="cite"
                  :class="{ active: focusStep === t.step }"
                  :title="`联动逻辑链实验 ${t.step}`"
                  @click="clickCite(t.step)"
                >
                  {{ t.text }}
                </button>
                <template v-else>{{ t.text }}</template>
              </template>
            </p>
          </template>
          <p v-else-if="streaming" class="muted small comm-typing">…</p>
        </div>
      </template>
    </div>

    <div v-if="streaming && text" class="small muted comm-typing">正在生成…</div>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import {
  clearProbe,
  focusStep,
  isBusy,
  replayStep,
  showProbe,
  state,
  toast,
  toggleCommands,
} from '../store';
import { formatScore } from '../format';
import type { ChainStep } from '../types';

const props = defineProps<{ step: ChainStep; live?: boolean }>();

const VERDICT: Record<string, { label: string; cls: string }> = {
  confirmed: { label: '已证实', cls: 'ok' },
  refuted: { label: '已排除', cls: 'danger' },
  inconclusive: { label: '未证实', cls: 'warn' },
  aborted: { label: '预算未做', cls: '' },
  unsupported: { label: '引擎不支持', cls: '' },
};

const MEASURE_LABEL: Record<string, string> = {
  switch_depths: '改选层', final_depth: '最终深度', seldepth: '选择深度', seldepth_gap: '选择深度差',
  final_best_iccs: '最终首选', final_best_cn: '最终首选', reused_points: '复用点', inexact_points: '不精确点',
  final_score_type: '分数类型', final_score_red: '最终红分', bestmove: '首选', ponder: '预判应手',
  ponder_cn: '预判应手', ponder_legal: '合法应手', matches_pv1: '与主变一致',
  engine_checkers: '引擎判定', rule_checkers: '规则判定', agree: '两者一致', in_check: '被将军',
  static_red_cp: '静态红分', final_red_cp: '终局红分', used_bucket: '命中档位',
  deep_red_cp: '深层红分', deep_score_type: '深层类型', deep_score_red: '深层红分',
  tactical_gap: '战术差', threshold: '阈值', over_threshold: '超阈值', sign_conflict: '符号冲突',
  deep_depth: '深层深度', iccs: '着法', cn: '中文', rank: '排名',
  shallow_depth: '浅层深度', shallow_score_type: '浅层类型', shallow_red: '浅层红分',
  deep_red: '深层红分', delta: '差值', trap: '陷阱', best_iccs: '首选', best_cn: '首选',
  score_type: '分数类型', score_red: '红方分数', mate: '杀棋', target_label: '目标', plies: '步数',
  movetime_ms: '限时', mate_found: '找到杀', mate_red: '红方可杀', removed_square: '移除格',
  removed_piece: '移除棋子', removed_piece_cn: '移除棋子', with_piece_red_cp: '有子红分',
  without_piece_red_cp: '无子红分', delta_red: '差值', delta_my_perspective: '我方视角差',
  attackers: '攻击者', defended: '被保护', reply_iccs: '应手', reply_cn: '应手',
  opp_best_iccs: '对方最佳', opp_best_cn: '对方最佳', agrees_with_main_pv1: '与主变一致',
  label: '标签', cp_loss: '损失分', user_move: '你的走法', user_cn: '你的走法',
  punish_iccs: '惩罚着法', punish_cn: '惩罚着法', quality: '质量', eval_cp: '评估',
};

const HIDDEN_KEYS = new Set(['raw_line', 'points', 'pv', 'pv1', 'lines', 'candidates', 'census']);

const cardRef = ref<HTMLElement | null>(null);

const verdict = computed(() => VERDICT[props.step.verdict] || { label: props.step.verdict, cls: '' });
const focused = computed(() => state.ui.focusStep === props.step.id);
const busy = computed(() => isBusy());
const viewing = computed(() => state.probeView?.step_id === props.step.id);

const experimentLine = computed(() => {
  const cmds = props.step.commands || [];
  const go = cmds.find((c) => /^go\b/i.test(String(c).trim()));
  if (go) return `${props.step.probe} · ${go.trim()}（共 ${cmds.length} 条命令）`;
  if (cmds.length) return `${props.step.probe} · ${cmds[0].trim()}（共 ${cmds.length} 条命令）`;
  return `${props.step.probe} · 由主分析 info 流挖掘，无需额外命令`;
});

interface Compare {
  la: string;
  lb: string;
  a: number;
  b: number;
  delta: number;
}

const compare = computed<Compare | null>(() => {
  const m = props.step.measurement || {};
  const pairs: [string, string, string, string][] = [
    ['浅层', '深层', 'shallow_red', 'deep_red'],
    ['静态', '深层', 'static_red_cp', 'deep_red_cp'],
  ];
  for (const [la, lb, ka, kb] of pairs) {
    const a = m[ka];
    const b = m[kb];
    if (typeof a === 'number' && typeof b === 'number') {
      const delta = typeof m.delta === 'number' ? m.delta : b - a;
      return { la, lb, a, b, delta };
    }
  }
  return null;
});

interface Chip {
  key: string;
  label: string;
  value: string;
  full: string;
}

const chips = computed<{ list: Chip[]; extra: number }>(() => {
  const m = props.step.measurement || {};
  const list: Chip[] = [];
  for (const [k, v] of Object.entries(m)) {
    if (HIDDEN_KEYS.has(k)) continue;
    if (v === null || v === undefined) continue;
    if (typeof v === 'object') {
      if (Array.isArray(v) && v.length <= 4 && v.every((x) => typeof x !== 'object')) {
        const full = v.join('、') || '无';
        list.push({ key: k, label: MEASURE_LABEL[k] || k, value: full.length > 26 ? full.slice(0, 26) + '…' : full, full });
      }
      continue;
    }
    let full = String(v);
    if (typeof v === 'boolean') full = v ? '是' : '否';
    if (typeof v === 'number' && /_red|_cp|delta|gap/.test(k) && v > 0) full = `+${v}`;
    list.push({ key: k, label: MEASURE_LABEL[k] || k, value: full.length > 26 ? full.slice(0, 26) + '…' : full, full });
  }
  const max = 9;
  return { list: list.slice(0, max), extra: Math.max(0, list.length - max) };
});

const comparePct = (v: number): number => {
  const p = 1 / (1 + Math.pow(10, -v / 400));
  return Math.max(2, Math.min(98, p * 100));
};

function barWidth(v: number): string {
  return `${comparePct(v)}%`;
}

const entry = computed(() => state.ui.commands[props.step.id] || null);
const showCmds = computed(() => !props.live && (state.settings.show_probe_commands || !!entry.value?.open));

watch(
  () => state.settings.show_probe_commands,
  (on) => {
    if (!on || props.live) return;
    const e = state.ui.commands[props.step.id];
    if (!e || !e.data) void toggleCommands(props.step.id);
  },
  { immediate: true },
);

watch(
  () => [state.ui.focusStep, state.ui.focusOrigin] as const,
  ([id, origin]) => {
    if (id !== props.step.id || origin !== 'commentary') return;
    void nextTick(() => {
      cardRef.value?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });
  },
);

function onCardClick(): void {
  if (props.live) return;
  focusStep(props.step.id, 'chain');
}

function onProbeClick(): void {
  if (props.live || busy.value) return;
  if (viewing.value) void clearProbe();
  else void showProbe(props.step.id);
}

function onCommandsClick(): void {
  if (props.live) return;
  void toggleCommands(props.step.id);
}

async function copyCmds(): Promise<void> {
  const d = entry.value?.data;
  if (!d) return;
  try {
    await navigator.clipboard.writeText((d.commands || []).join('\n'));
    toast('已复制命令', 'ok');
  } catch {
    toast('复制失败，请手动选择命令文本复制', 'error');
  }
}

function onReplayClick(): void {
  void replayStep(props.step.id);
}
</script>

<template>
  <article
    ref="cardRef"
    class="chain-card"
    :class="{ focused, cf: step.is_counterfactual, live }"
    :title="live ? '实验进行中…' : '点击高亮解说中的对应引用'"
    @click="onCardClick"
  >
    <div class="chain-top">
      <span class="chain-id">{{ step.id }}</span>
      <span class="badge">{{ step.probe }}</span>
      <span class="badge" :class="verdict.cls">{{ verdict.label }}</span>
      <span v-if="step.is_counterfactual" class="badge warn" title="该实验基于假设局面（反事实）">反事实</span>
      <span v-if="step.inexact" class="badge warn" title="结果可能不精确">不精确</span>
      <span v-if="live" class="badge blue">进行中</span>
      <span style="flex: 1"></span>
      <span class="small muted">{{ step.elapsed_ms }} ms</span>
    </div>
    <div style="font-weight: 600; margin-bottom: 4px">{{ step.title }}</div>

    <dl class="chain-lines">
      <dt>假设</dt>
      <dd>{{ step.hypothesis }}</dd>
      <dt>实验</dt>
      <dd>{{ experimentLine }}</dd>
      <dt>数据</dt>
      <dd>
        <div v-if="compare" class="cmp">
          <div class="cmp-row">
            <span class="cmp-label">{{ compare.la }}</span>
            <span class="mono cmp-val">{{ formatScore('cp', compare.a) }}</span>
            <div class="cmp-bar"><div :style="{ width: barWidth(compare.a) }"></div></div>
          </div>
          <div class="cmp-row">
            <span class="cmp-label">{{ compare.lb }}</span>
            <span class="mono cmp-val">{{ formatScore('cp', compare.b) }}</span>
            <div class="cmp-bar"><div :style="{ width: barWidth(compare.b) }"></div></div>
          </div>
          <span class="small muted">差值 Δ {{ compare.delta > 0 ? '+' : '' }}{{ Math.round(compare.delta) }}（红方视角，条越靠右越偏红优）</span>
        </div>
        <div class="chain-measure">
          <span v-for="c in chips.list" :key="c.key" class="measure-chip" :title="`${c.key} = ${c.full}`">
            {{ c.label }} <b>{{ c.value }}</b>
          </span>
          <span v-if="chips.extra > 0" class="measure-chip" title="其余字段见「查看命令」中的测量数据">+{{ chips.extra }} 项</span>
          <span v-if="!chips.list.length && !compare" class="small muted">无测量字段</span>
        </div>
      </dd>
      <dt>结论</dt>
      <dd>{{ step.conclusion }}</dd>
    </dl>

    <ul v-if="step.caveats && step.caveats.length" class="chain-caveats">
      <li v-for="(cv, i) in step.caveats" :key="i">{{ cv }}</li>
    </ul>

    <div v-if="!live" class="chain-actions">
      <button
        class="btn small"
        :class="{ active: viewing }"
        :disabled="busy"
        :title="step.probe_fen ? '在棋盘上查看该实验使用的局面' : '该实验未构造新棋局，将显示当前局面'"
        @click.stop="onProbeClick()"
      >
        {{ viewing ? '正在棋盘上看' : '在棋盘上看' }}
      </button>
      <button class="btn small" :class="{ active: showCmds }" title="查看留档的 UCI 命令与原始输出" @click.stop="onCommandsClick()">
        {{ showCmds ? '收起命令' : '查看命令' }}
      </button>
      <span v-if="step.counterfactual_caption" class="small muted">{{ step.counterfactual_caption }}</span>
      <span v-if="step.is_counterfactual && step.probe_fen" class="small muted mono" :title="step.probe_fen">假设局面</span>
    </div>

    <div v-if="showCmds" class="cmd-panel" @click.stop>
      <template v-if="!entry || (entry.loading && !entry.data)">
        <span class="small muted">正在加载命令留档…</span>
      </template>
      <template v-else-if="entry.error">
        <span class="small" style="color: var(--danger)">{{ entry.error }}</span>
      </template>
      <template v-else-if="entry.data">
        <div class="cmd-block">
          <div v-for="(c, i) in entry.data.commands" :key="'c' + i" class="sent">&gt;&gt;&gt; {{ c }}</div>
          <div v-if="!entry.data.commands?.length" class="small">（该实验由主分析 info 流挖掘，无发送命令）</div>
          <details v-if="entry.data.raw_output?.length">
            <summary>引擎原始输出（{{ entry.data.raw_output.length }} 行）</summary>
            <div v-for="(ln, i) in entry.data.raw_output" :key="'r' + i" class="recv">&lt;&lt;&lt; {{ ln }}</div>
          </details>
        </div>
        <div class="chain-actions" style="margin-top: 4px">
          <button class="btn small" @click="copyCmds()">复制命令</button>
          <button class="btn small" :disabled="entry.replaying || busy" @click="onReplayClick()">
            {{ entry.replaying ? '重放中…' : '重放验证' }}
          </button>
          <span class="small muted">R5：命令与输出已留档，可手工复现</span>
        </div>
        <div v-if="entry.replay" class="small" style="margin-top: 6px">
          <template v-if="entry.replay.ok">
            <span v-if="entry.replay.same" class="replay-ok">重放一致 ✓：关键输出指纹与留档完全相同</span>
            <span v-else class="replay-bad">重放不一致 ✗ {{ entry.replay.note || '' }}</span>
            <details v-if="!entry.replay.same" style="margin-top: 4px">
              <summary>查看新旧输出指纹</summary>
              <pre class="cmd-block">旧：{{ JSON.stringify(entry.replay.old, null, 1) }}
新：{{ JSON.stringify(entry.replay.new, null, 1) }}</pre>
            </details>
          </template>
          <span v-else class="replay-bad">重放失败：{{ entry.replay.error }} {{ entry.replay.message || '' }}</span>
        </div>
      </template>
    </div>
  </article>
</template>

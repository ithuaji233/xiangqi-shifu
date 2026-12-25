<script setup lang="ts">
import { computed } from 'vue';
import { state } from '../store';
import { formatScore, myWdl, pct, redWinProb, scoreLabel } from '../format';
import type { EngineLine } from '../types';

const topLine = computed<EngineLine | null>(() => {
  const lines = state.engine.lines;
  if (!lines.length) return null;
  return [...lines].sort((a, b) => a.multipv - b.multipv)[0];
});

const pRed = computed(() => redWinProb(topLine.value?.score_type, topLine.value?.score_red, topLine.value?.wdl_red) ?? 0.5);
const redPct = computed(() => Math.max(0, Math.min(100, pRed.value * 100)));
const mw = computed(() => myWdl(topLine.value?.wdl_red, state.board.my_side));
const advance = computed(() => {
  const r = state.facts?.our_replies?.[0];
  if (!r || r.shallow_red === null || r.shallow_red === undefined) return null;
  if (r.score_red === null || r.score_red === undefined) return null;
  return { shallow: r.shallow_red, deep: r.score_red, delta: r.score_red - r.shallow_red };
});
const npsText = computed(() => {
  const v = topLine.value?.nps;
  if (!v) return '';
  return v >= 1000000 ? `${(v / 1000000).toFixed(2)}M` : `${Math.round(v / 1000)}k`;
});
const statTip = computed(() => {
  const parts = ['评估、候选着法与箭头全部由本地 Pikafish 引擎计算'];
  const l = topLine.value;
  if (l) {
    let s = `深度 ${l.depth}`;
    if (l.seldepth) s += ` / 选择 ${l.seldepth}`;
    if (npsText.value) s += ` · 速度 ${npsText.value} 节点/秒`;
    if (l.nodes) s += ` · 节点 ${l.nodes}`;
    parts.push(s);
  }
  parts.push(`走子方：${state.board.side === 'w' ? '红方' : '黑方'}`);
  return parts.join(' · ');
});
</script>

<template>
  <div class="tb-eval" :title="statTip">
    <span class="tb-label">评估</span>

    <template v-if="!topLine">
      <span v-if="state.ui.enginePending" class="small muted"><span class="spinner"></span> 分析中…</span>
      <span v-else class="small muted">尚无结果</span>
    </template>

    <template v-else>
      <span class="eval-score" :style="{ color: (topLine.score_red ?? 0) >= 0 ? '#a93128' : '#23272c' }">
        {{ formatScore(topLine.score_type, topLine.score_red) }}
      </span>
      <span class="tb-eval-label">{{ scoreLabel(topLine.score_type, topLine.score_red) }}</span>
      <span v-if="topLine.score_type === 'mate'" class="badge">成杀</span>

      <div class="eval-bar" :title="`红方胜率 ${pct(pRed)} · 黑方胜率 ${pct(1 - pRed)}`">
        <div class="red" :style="{ width: redPct + '%' }"></div>
        <div class="black" :style="{ flex: 1 }"></div>
      </div>
      <span class="small muted">红 {{ pct(pRed) }} · 黑 {{ pct(1 - pRed) }}</span>

      <template v-if="mw">
        <div class="wdl-meter" :title="`我方视角：我 ${pct(mw.win)} · 和 ${pct(mw.draw)} · 对方 ${pct(mw.loss)}`">
          <div class="w" :style="{ width: pct(mw.win) }"></div>
          <div class="d" :style="{ width: pct(mw.draw) }"></div>
          <div class="l" :style="{ width: pct(mw.loss) }"></div>
        </div>
        <span class="small muted">我 {{ pct(mw.win) }}</span>
      </template>

      <span class="badge">深度 {{ topLine.depth }}</span>
      <span v-if="topLine.inexact" class="badge warn" title="该结果来自复用或未完全收敛的层">不精确</span>
      <span v-if="topLine.bound" class="badge warn">{{ topLine.bound }}</span>
      <span
        v-if="advance"
        class="badge gold"
        :title="`浅层 ${formatScore('cp', advance.shallow)} → 深度 ${formatScore('cp', advance.deep)}（Δ ${advance.delta > 0 ? '+' : ''}${advance.delta}）`"
      >
        浅→深 Δ {{ advance.delta > 0 ? '+' : '' }}{{ advance.delta }}
      </span>
    </template>

    <span v-if="state.ui.enginePending" class="badge warn" title="新一轮引擎推算中，暂显示上一轮结果"><span class="spinner"></span> 更新中</span>
    <span v-if="state.probeView" class="badge warn" title="正在查看假设局面，导航栏评估仍为真实局面">假设局面查看中</span>
  </div>
</template>

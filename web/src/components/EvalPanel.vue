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
</script>

<template>
  <section class="card">
    <div class="card-head">
      <span>局面评估</span>
      <span class="badge blue" title="评估、候选着法与箭头全部由本地 Pikafish 引擎计算">来源 Pikafish</span>
      <span v-if="state.probeView" class="badge warn">假设局面查看中（下方仍为真实局面评估）</span>
      <span class="spacer"></span>
      <span v-if="topLine" class="badge">深度 {{ topLine.depth }}</span>
      <span v-if="topLine?.inexact" class="badge warn" title="该结果来自复用或未完全收敛的层">不精确</span>
      <span v-if="topLine?.bound" class="badge warn">{{ topLine.bound }}</span>
    </div>

    <div v-if="!topLine" class="muted small">尚无引擎分析结果。点击「分析」或按 F8 开始。</div>

    <template v-else>
      <div class="eval-bar" :title="`红方 ${pct(pRed)} · 黑方 ${pct(1 - pRed)}`">
        <div class="red" :style="{ width: redPct + '%' }"></div>
        <div class="black" :style="{ flex: 1 }"></div>
      </div>
      <div class="wdl-row" style="margin-top: 4px">
        <span>红方 {{ pct(pRed) }}</span>
        <span style="flex: 1"></span>
        <span>黑方 {{ pct(1 - pRed) }}</span>
      </div>

      <div style="display: flex; align-items: baseline; gap: 10px; margin-top: 6px; flex-wrap: wrap">
        <span class="eval-score" :style="{ color: (topLine.score_red ?? 0) >= 0 ? '#a93128' : '#23272c' }">
          {{ formatScore(topLine.score_type, topLine.score_red) }}
        </span>
        <span style="font-weight: 600">{{ scoreLabel(topLine.score_type, topLine.score_red) }}</span>
        <span class="badge" v-if="topLine.score_type === 'mate'">成杀</span>
        <span class="badge gold" v-if="advance">
          浅 {{ formatScore('cp', advance.shallow) }} → 深 {{ formatScore('cp', advance.deep) }}（Δ {{ advance.delta > 0 ? '+' : '' }}{{ advance.delta }}）
        </span>
      </div>

      <div v-if="mw" class="wdl-row" style="margin-top: 6px">
        <span class="small">我方视角</span>
        <div class="wdl-meter" :title="`我 ${pct(mw.win)} · 和 ${pct(mw.draw)} · 对方 ${pct(mw.loss)}`">
          <div class="w" :style="{ width: pct(mw.win) }"></div>
          <div class="d" :style="{ width: pct(mw.draw) }"></div>
          <div class="l" :style="{ width: pct(mw.loss) }"></div>
        </div>
        <span>我 {{ pct(mw.win) }} · 和 {{ pct(mw.draw) }} · 对方 {{ pct(mw.loss) }}</span>
      </div>

      <div class="small muted" style="margin-top: 6px; display: flex; gap: 10px; flex-wrap: wrap">
        <span>深度 {{ topLine.depth }}<template v-if="topLine.seldepth"> / 选择 {{ topLine.seldepth }}</template></span>
        <span v-if="npsText">速度 {{ npsText }} 节点/秒</span>
        <span v-if="topLine.nodes">节点 {{ topLine.nodes }}</span>
        <span>走子方：{{ state.board.side === 'w' ? '红方' : '黑方' }}</span>
      </div>
    </template>
  </section>
</template>

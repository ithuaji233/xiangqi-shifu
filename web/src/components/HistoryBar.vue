<script setup lang="ts">
import { computed } from 'vue';
import { replayAnalysis, state } from '../store';
import { formatScore, intentLabel } from '../format';
import type { HistoryItem } from '../types';

const items = computed(() => state.history);

const scores = computed<number[]>(() => items.value.map((it) => scoreCp(it)));

function scoreCp(it: HistoryItem): number {
  if (it.score_red === null || it.score_red === undefined) return 0;
  if (it.score_type === 'mate') return it.score_red > 0 ? 600 : -600;
  return Math.max(-600, Math.min(600, Number(it.score_red)));
}

const INTENT_CLS: Record<string, string> = {
  attack: 'danger',
  mate: 'danger',
  trade: 'warn',
  defend: 'blue',
  develop: 'ok',
  control_center: 'blue',
  positional: '',
};

function intentCls(id?: string | null): string {
  return (id && INTENT_CLS[id]) || '';
}

function spark(vals: number[]): string {
  const n = vals.length;
  if (n < 2) return '';
  const W = 64;
  const H = 20;
  const padX = 2;
  const mid = H / 2;
  const amp = H / 2 - 2;
  const step = (W - padX * 2) / (n - 1);
  return vals
    .map((v, i) => {
      const x = padX + i * step;
      const y = mid - (Math.max(-600, Math.min(600, v)) / 600) * amp;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
}

function sparkColor(it: HistoryItem): string {
  if (it.score_red === null || it.score_red === undefined) return '#7a7263';
  return it.score_red >= 0 ? '#c0392b' : '#3a3730';
}

function titleOf(it: HistoryItem): string {
  const parts: string[] = [];
  if (it.countdown) parts.push(`倒计时 ${it.countdown}`);
  parts.push(`对方 ${it.opponent_move_cn || '—'} → 建议 ${it.bestmove_cn || '—'}`);
  if (it.commentary_head) parts.push(it.commentary_head);
  return parts.join(' · ');
}

function onClick(id: number): void {
  void replayAnalysis(id);
}
</script>

<template>
  <div class="history-bar">
    <span class="history-title">历史</span>
    <span v-if="!items.length" class="small muted">尚无历史分析。每次分析后会记录在这里，点击可回看。</span>
    <button
      v-for="(item, idx) in items"
      :key="item.id"
      type="button"
      class="history-item"
      :class="{ active: state.session.analysis_id === item.id }"
      :title="titleOf(item)"
      @click="onClick(item.id)"
    >
      <span class="ply">#{{ idx + 1 }}</span>
      <span class="mv">{{ item.opponent_move_cn || '—' }}</span>
      <span v-if="item.intent" class="badge" :class="intentCls(item.intent)">{{ intentLabel(item.intent) }}</span>
      <span class="muted">→</span>
      <span class="mv">{{ item.bestmove_cn || '—' }}</span>
      <span
        v-if="item.score_red !== null && item.score_red !== undefined"
        class="mono small"
        :style="{ color: item.score_red >= 0 ? 'var(--danger)' : 'var(--ink)' }"
      >
        {{ formatScore(item.score_type, item.score_red) }}
      </span>
      <svg v-if="idx >= 1" class="spark" width="64" height="20" viewBox="0 0 64 20" aria-hidden="true">
        <line x1="2" y1="10" x2="62" y2="10" stroke="#ddd3be" stroke-width="1" />
        <polyline
          :points="spark(scores.slice(0, idx + 1))"
          fill="none"
          :stroke="sparkColor(item)"
          stroke-width="1.5"
          stroke-linejoin="round"
          stroke-linecap="round"
        />
      </svg>
      <span v-if="item.degraded" class="badge warn" title="解说降级为简版">简版</span>
      <span v-if="item.chain_steps > 0" class="badge blue" title="逻辑链步数">{{ item.chain_steps }} 步链</span>
    </button>
  </div>
</template>

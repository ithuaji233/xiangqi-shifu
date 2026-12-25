<script setup lang="ts">
import { computed } from 'vue';
import { isBusy, state } from '../store';

interface StageItem {
  key: string;
  label: string;
  tip: string;
}

const STAGES: StageItem[] = [
  { key: 'capturing', label: '抓取画面', tip: '从屏幕流抓取当前棋盘画面' },
  { key: 'recognizing', label: '识别棋盘', tip: '识别完成后立即刷新左侧棋盘' },
  { key: 'thinking', label: '引擎推算', tip: 'Pikafish 主引擎深算推荐着法' },
  { key: 'probing', label: '逻辑链实验', tip: '确定性探针逐步验证假设' },
  { key: 'narrating', label: 'AI 解说', tip: 'AI 模型基于逻辑链生成五段解说' },
];

const visible = computed(() => isBusy());
const cur = computed(() => STAGES.findIndex((s) => s.key === state.status.stage));
const progress = computed(() => state.status.probe_progress || { done: 0, total: 0 });

function cls(i: number): Record<string, boolean> {
  return { done: i < cur.value, active: i === cur.value, pending: i > cur.value };
}
</script>

<template>
  <div v-if="visible" class="progress-strip">
    <div class="progress-steps">
      <template v-for="(s, i) in STAGES" :key="s.key">
        <span v-if="i > 0" class="progress-arrow" :class="{ passed: i <= cur }">→</span>
        <span class="progress-step" :class="cls(i)" :title="s.tip">
          <span v-if="i === cur" class="spinner"></span>
          <span v-else-if="i < cur" class="progress-check">✓</span>
          {{ s.label }}<template v-if="s.key === 'probing' && i === cur && progress.done">（已完成 {{ progress.done }} 步）</template>
        </span>
      </template>
    </div>
    <span class="progress-msg small muted">{{ state.status.message }}</span>
  </div>
</template>

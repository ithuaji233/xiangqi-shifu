<script setup lang="ts">
import { computed } from 'vue';
import { state } from '../store';
import { errorLine } from '../errors';

const STAGE_CN: Record<string, string> = {
  idle: '就绪',
  capturing: '抓取画面中',
  recognizing: '识别棋盘',
  confirming: '等待确认',
  thinking: '主引擎分析中',
  probing: '逻辑链实验进行中',
  narrating: '生成解说中',
  done: '分析完成',
  blind_waiting: '盲测等待走子',
};

const stageText = computed(() => {
  const s = state.status;
  if (s.stage === 'probing') {
    const p = s.probe_progress;
    if (p && p.done > 0) return `${STAGE_CN.probing} · 已完成 ${p.done} 步`;
    return STAGE_CN.probing;
  }
  return STAGE_CN[s.stage] || s.stage;
});

const wsText = computed(() => {
  if (state.ui.wsState === 'open') return '已连接';
  if (state.ui.wsState === 'connecting') return state.ui.wsAttempt > 0 ? `重连中（第 ${state.ui.wsAttempt} 次）` : '连接中';
  return `已断开，重连中（第 ${state.ui.wsAttempt} 次）`;
});

const wsDot = computed(() => (state.ui.wsState === 'open' ? 'ok' : state.ui.wsState === 'connecting' ? 'warn' : 'bad'));

const engineOk = computed(() => !!state.engine.health?.ok);
const errText = computed(() => (state.status.error_code ? errorLine(state.status.error_code, state.status.message) : ''));
</script>

<template>
  <footer class="statusbar">
    <span><i class="dot" :class="wsDot"></i>连接：{{ wsText }}</span>
    <span>
      <i class="dot" :class="engineOk ? 'ok' : 'bad'"></i>
      引擎：{{ engineOk ? '主引擎 / 探针引擎就绪' : '引擎未就绪' }}
    </span>
    <span v-if="state.busy" class="spinner" title="处理中"></span>
    <span>阶段：{{ stageText }}</span>
    <span v-if="state.board.profile_id">标定：{{ state.board.profile_id }}</span>
    <span v-if="state.board.countdown">倒计时：{{ state.board.countdown }}</span>
    <span v-if="errText" style="color: var(--danger)">{{ errText }}</span>
    <span v-else-if="state.ui.lastError" style="color: var(--danger)">{{ state.ui.lastError }}</span>
  </footer>
</template>

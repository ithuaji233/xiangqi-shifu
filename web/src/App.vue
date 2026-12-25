<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted } from 'vue';
import {
  analyze,
  boot,
  closeToast,
  focusStep,
  isBlindWaiting,
  startBlind,
  state,
  stopAnalysis,
  toggleSide,
} from './store';
import Toolbar from './components/Toolbar.vue';
import AnalysisProgress from './components/AnalysisProgress.vue';
import BoardPanel from './components/BoardPanel.vue';
import CandidateTable from './components/CandidateTable.vue';
import ChainPanel from './components/ChainPanel.vue';
import TrajectoryChart from './components/TrajectoryChart.vue';
import Commentary from './components/Commentary.vue';
import HistoryBar from './components/HistoryBar.vue';
import StatusBar from './components/StatusBar.vue';
import SettingsModal from './components/SettingsModal.vue';
import AboutModal from './components/AboutModal.vue';

const token = new URLSearchParams(window.location.search).get('token') || '';

const commText = computed(() => (state.ui.streaming ? state.ui.liveCommentary : state.commentary?.text || ''));
const commStreaming = computed(() => state.ui.streaming || state.status.stage === 'narrating');
const depth = computed(() => state.facts?.meta.depth ?? state.engine.lines[0]?.depth ?? 0);
const stepsCount = computed(() => state.chain?.steps.length ?? 0);

function onKey(e: KeyboardEvent): void {
  if (e.altKey || e.ctrlKey || e.metaKey) return;
  switch (e.key) {
    case 'F8':
      e.preventDefault();
      void analyze();
      break;
    case 'F9':
      e.preventDefault();
      void stopAnalysis();
      break;
    case 'F10':
      e.preventDefault();
      void toggleSide();
      break;
    case 'F11':
      e.preventDefault();
      void analyze({ chain_level: 'off', multipv: 1, movetime_ms: 12000 });
      break;
    case 'F12':
      e.preventDefault();
      void startBlind();
      break;
    case 'Escape':
      if (state.ui.showSettings) state.ui.showSettings = false;
      if (state.ui.showAbout) state.ui.showAbout = false;
      break;
    default:
      break;
  }
}

onMounted(() => {
  if (!token) {
    state.ui.bootState = 'error';
    state.ui.bootError = '缺少会话令牌，请从启动器打开（地址需带 ?token=…）。';
    return;
  }
  window.addEventListener('keydown', onKey);
  void boot(token);
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey);
});
</script>

<template>
  <div v-if="state.ui.bootState === 'loading'" class="screen-error">
    <span class="spinner"></span>
    <div>正在连接象棋师父服务…</div>
  </div>

  <div v-else-if="state.ui.bootState === 'error'" class="screen-error">
    <strong>无法打开象棋师父</strong>
    <div class="muted">{{ state.ui.bootError }}</div>
  </div>

  <div v-else class="app">
    <div v-if="state.ui.wsState !== 'open'" class="ws-banner">
      E503 连接中断，正在重连…（第 {{ state.ui.wsAttempt }} 次）
    </div>

    <Toolbar />
    <AnalysisProgress />

    <div class="app-main">
      <div class="left-col">
        <BoardPanel />
        <CandidateTable />
        <TrajectoryChart />
      </div>

      <div class="right-wrap">
        <div class="right-col">
          <Commentary
            v-show="!isBlindWaiting()"
            :text="commText"
            :streaming="commStreaming"
            :degraded="state.commentary?.degraded ?? false"
            :degraded-reason="state.commentary?.degraded_reason ?? null"
            :error-code="state.commentary?.error_code ?? null"
            :attempts="state.commentary?.attempts ?? 0"
            :model="state.commentary?.model ?? ''"
            :cached="state.commentary?.cached ?? false"
            :depth="depth"
            :steps-count="stepsCount"
            :glossary="state.glossary"
            :focus-step="state.ui.focusStep"
            :blind-result="state.blind.result"
            @focus-step="(id: string) => focusStep(id, 'commentary')"
          />
          <ChainPanel />
        </div>

        <div v-if="isBlindWaiting()" class="blind-mask">
          <div class="big">盲测中：先想后看</div>
          <div>请在左侧棋盘上拖一步你认为是正确的走法，提交后才显示引擎结论。</div>
          <div class="small muted">当前走子方：{{ state.board.side === 'w' ? '红方' : '黑方' }}</div>
        </div>
      </div>
    </div>

    <HistoryBar />
    <StatusBar />

    <div
      v-if="state.ui.toast"
      class="toast"
      :class="{ error: state.ui.toast.kind === 'error', ok: state.ui.toast.kind === 'ok' }"
      title="点击关闭"
      @click="closeToast()"
    >
      {{ state.ui.toast.text }}
    </div>

    <SettingsModal v-if="state.ui.showSettings" />
    <AboutModal v-if="state.ui.showAbout" />
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  analyze,
  exportAs,
  isBlindWaiting,
  isBusy,
  newSession,
  setSide,
  startBlind,
  state,
  stopAnalysis,
  toggleEditMode,
  updateSetting,
} from '../store';
import type { ChainLevel, Side } from '../types';
import { SETTING_HINTS } from '../settingHints';
import EvalPanel from './EvalPanel.vue';

const exportOpen = ref(false);

const busy = computed(() => isBusy());
const probingBlock = computed(() => busy.value || !!state.probeView);
const blindWaiting = computed(() => isBlindWaiting());
const side = computed<Side>(() => state.board.my_side || state.board.side);

const EXPORTS: { fmt: string; label: string }[] = [
  { fmt: 'md', label: 'Markdown 学习笔记' },
  { fmt: 'iccs', label: 'ICCS 着法' },
  { fmt: 'cn', label: '中文着法' },
  { fmt: 'pgn', label: 'PGN' },
  { fmt: 'chain_json', label: '逻辑链 JSON' },
];

function onDifficulty(ev: Event): void {
  void updateSetting({ difficulty: (ev.target as HTMLSelectElement).value });
}

function onMovetime(ev: Event): void {
  void updateSetting({ movetime_ms: Number((ev.target as HTMLSelectElement).value) });
}

function onChainLevel(ev: Event): void {
  void updateSetting({ chain_level: (ev.target as HTMLSelectElement).value as ChainLevel });
}

function deepSingle(): void {
  exportOpen.value = false;
  void analyze({ chain_level: 'off', multipv: 1, movetime_ms: 12000 });
}

function doExport(fmt: string): void {
  exportOpen.value = false;
  void exportAs(fmt);
}

function showSettings(): void {
  state.ui.showSettings = true;
}

function showAbout(): void {
  state.ui.showAbout = true;
}
</script>

<template>
  <header class="toolbar">
    <div class="toolbar-row">
      <span class="tb-brand">象棋师父 <span class="muted small">v3.1</span></span>
      <button class="btn primary" :disabled="probingBlock" title="抓取并识别当前棋盘，运行引擎与逻辑链（F8）" @click="analyze()">
        <template v-if="busy"><span class="spinner"></span> 分析中…</template>
        <template v-else>分析 <span class="kbd">F8</span></template>
      </button>
      <button class="btn danger" :disabled="!busy" title="停止当前分析（F9）" @click="stopAnalysis()">
        停止 <span class="kbd">F9</span>
      </button>
      <button class="btn" :disabled="probingBlock" title="先自己想一步，提交后才显示引擎结论（F12）" @click="startBlind()">
        先想后看 <span class="kbd">F12</span>
      </button>

      <span class="tb-sep"></span>
      <span class="tb-label">我方</span>
      <button
        class="btn small"
        :class="{ active: side === 'w' }"
        :disabled="probingBlock || blindWaiting"
        title="我执红方（走子方永远是我方，红方在下；F10 切换）"
        @click="setSide('w')"
      >
        红方
      </button>
      <button
        class="btn small"
        :class="{ active: side === 'b' }"
        :disabled="probingBlock || blindWaiting"
        title="我执黑方（走子方永远是我方，黑方在下；F10 切换）"
        @click="setSide('b')"
      >
        黑方
      </button>
      <span class="badge ok" title="走子方默认视为我方，红/黑手动确认">
        走子方=我方
      </span>

      <EvalPanel />
    </div>

    <div class="toolbar-row">
      <span class="tb-label">引擎思考</span>
      <select class="select" :value="String(state.settings.movetime_ms ?? 5000)" :title="SETTING_HINTS.movetime.detail" @change="onMovetime">
        <option value="3000">3 秒</option>
        <option value="5000">5 秒</option>
        <option value="8000">8 秒</option>
        <option value="12000">12 秒</option>
        <option value="20000">20 秒</option>
      </select>

      <span class="tb-label">引擎逻辑链</span>
      <select class="select" :value="state.settings.chain_level" :title="SETTING_HINTS.chain_level.detail" @change="onChainLevel">
        <option value="off">关闭</option>
        <option value="fast">快速</option>
        <option value="standard">标准</option>
        <option value="deep">深度</option>
      </select>

      <span class="tb-label">解说难度</span>
      <select class="select" :value="state.settings.difficulty" :title="SETTING_HINTS.difficulty.detail" @change="onDifficulty">
        <option value="beginner">入门</option>
        <option value="intermediate">进阶</option>
        <option value="research">研究</option>
      </select>

      <button class="btn" :disabled="probingBlock" title="关闭逻辑链，仅用主引擎深算 12 秒（F11）" @click="deepSingle()">
        单线深算 <span class="kbd">F11</span>
      </button>

      <span class="tb-sep"></span>
      <button class="btn" title="开始新对局并清空当前会话" @click="newSession()">新局</button>
      <button
        class="btn"
        :class="{ active: state.ui.editMode === 'correct' }"
        :disabled="busy || !!state.probeView || blindWaiting"
        title="手动修正识别结果：拖动棋子或拖出棋盘删除"
        @click="toggleEditMode()"
      >
        {{ state.ui.editMode === 'correct' ? '完成修正' : '修正棋盘' }}
      </button>

      <span class="menu-wrap">
        <button class="btn" :disabled="state.ui.exportBusy" title="导出当前分析" @click="exportOpen = !exportOpen">
          导出 ▾
        </button>
        <div v-if="exportOpen" class="menu-backdrop" @click="exportOpen = false"></div>
        <div v-if="exportOpen" class="menu">
          <button v-for="it in EXPORTS" :key="it.fmt" :disabled="state.ui.exportBusy" @click="doExport(it.fmt)">
            {{ it.label }}
          </button>
        </div>
      </span>

      <button class="btn ghost" title="设置" @click="showSettings()">设置</button>
      <button class="btn ghost" title="关于与第三方许可" @click="showAbout()">关于</button>
    </div>
  </header>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import {
  analyze,
  exportAs,
  isBlindWaiting,
  isBusy,
  newSession,
  startBlind,
  state,
  stopAnalysis,
  toggleEditMode,
  toggleSide,
  updateSetting,
} from '../store';
import type { ChainLevel } from '../types';

const exportOpen = ref(false);

const busy = computed(() => isBusy());
const probingBlock = computed(() => busy.value || !!state.probeView);
const blindWaiting = computed(() => isBlindWaiting());
const side = computed(() => state.board.side);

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
        分析 <span class="kbd">F8</span>
      </button>
      <button class="btn danger" :disabled="!busy" title="停止当前分析（F9）" @click="stopAnalysis()">
        停止 <span class="kbd">F9</span>
      </button>
      <button class="btn" :disabled="probingBlock" title="先自己想一步，提交后才显示引擎结论（F12）" @click="startBlind()">
        先想后看 <span class="kbd">F12</span>
      </button>

      <span class="tb-sep"></span>
      <span class="tb-label">走子方</span>
      <button
        class="btn small"
        :class="{ active: side === 'w' }"
        :disabled="probingBlock || blindWaiting"
        title="由红方走（F10 切换）"
        @click="toggleSide()"
      >
        红方
      </button>
      <button
        class="btn small"
        :class="{ active: side === 'b' }"
        :disabled="probingBlock || blindWaiting"
        title="由黑方走（F10 切换）"
        @click="toggleSide()"
      >
        黑方
      </button>
      <span class="badge" :class="state.board.side_known ? 'ok' : 'gold'" title="走子方是否来自可靠识别">
        {{ state.board.side_known ? '已识别' : '待核对' }}
      </span>
    </div>

    <div class="toolbar-row">
      <span class="tb-label">难度</span>
      <select class="select" :value="state.settings.difficulty" title="解说深度" @change="onDifficulty">
        <option value="beginner">入门</option>
        <option value="intermediate">进阶</option>
        <option value="research">研究</option>
      </select>

      <span class="tb-label">思考</span>
      <select class="select" :value="String(state.settings.movetime_ms ?? 5000)" title="主引擎思考时间" @change="onMovetime">
        <option value="3000">3 秒</option>
        <option value="5000">5 秒</option>
        <option value="8000">8 秒</option>
        <option value="12000">12 秒</option>
        <option value="20000">20 秒</option>
      </select>

      <span class="tb-label">逻辑链</span>
      <select class="select" :value="state.settings.chain_level" title="探针链深度档位" @change="onChainLevel">
        <option value="off">关闭</option>
        <option value="fast">快速</option>
        <option value="standard">标准</option>
        <option value="deep">深度</option>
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

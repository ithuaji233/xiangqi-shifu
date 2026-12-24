<script setup lang="ts">
import { computed } from 'vue';
import { state, updateSetting } from '../store';
import { getToken } from '../api/client';
import type { ChainLevel, Orientation, Settings } from '../types';

type BoolKey =
  | 'show_secondary_arrows'
  | 'show_threat_arrow'
  | 'auto_confirm_when_confident'
  | 'chain_panel_expanded'
  | 'show_probe_commands';

const s = computed(() => state.settings);
const calibrateUrl = computed(() => `/calibrate?token=${encodeURIComponent(getToken())}`);

function close(): void {
  state.ui.showSettings = false;
}

function toggle(key: BoolKey): void {
  const patch: Partial<Settings> = {};
  patch[key] = !s.value[key];
  void updateSetting(patch);
}

function onDifficulty(ev: Event): void {
  void updateSetting({ difficulty: (ev.target as HTMLSelectElement).value });
}

function onChainLevel(ev: Event): void {
  void updateSetting({ chain_level: (ev.target as HTMLSelectElement).value as ChainLevel });
}

function onOrientation(ev: Event): void {
  void updateSetting({ orientation: (ev.target as HTMLSelectElement).value as Orientation });
}

function onTheme(ev: Event): void {
  void updateSetting({ board_theme: (ev.target as HTMLSelectElement).value });
}

function onMovetime(ev: Event): void {
  void updateSetting({ movetime_ms: Number((ev.target as HTMLSelectElement).value) });
}
</script>

<template>
  <div class="modal-backdrop" @click.self="close()">
    <div class="modal" role="dialog" aria-modal="true" aria-label="设置">
      <div class="modal-head">
        <h3>设置</h3>
        <span style="flex: 1"></span>
        <button type="button" class="btn small ghost" @click="close()">关闭</button>
      </div>

      <div class="form-row">
        <div class="label">
          解说难度
          <small>影响解说用词深度，不改动引擎计算</small>
        </div>
        <select class="select" :value="s.difficulty" @change="onDifficulty">
          <option value="beginner">入门</option>
          <option value="intermediate">进阶</option>
          <option value="research">研究</option>
        </select>
      </div>

      <div class="form-row">
        <div class="label">
          逻辑链档位
          <small>探针实验中假设 → 实验 → 数据 → 结论的深度</small>
        </div>
        <select class="select" :value="s.chain_level" @change="onChainLevel">
          <option value="off">关闭</option>
          <option value="fast">快速</option>
          <option value="standard">标准</option>
          <option value="deep">深度</option>
        </select>
      </div>

      <div class="form-row">
        <div class="label">
          棋盘方向
          <small>红方在下或黑方在下</small>
        </div>
        <select class="select" :value="s.orientation" @change="onOrientation">
          <option value="red">红方在下</option>
          <option value="black">黑方在下</option>
        </select>
      </div>

      <div class="form-row">
        <div class="label">
          棋盘主题
          <small>当前内置木纹棋盘</small>
        </div>
        <select class="select" :value="s.board_theme" @change="onTheme">
          <option value="gmchess_wood">木纹（gmchess）</option>
        </select>
      </div>

      <div class="form-row">
        <div class="label">
          主引擎思考时间
          <small>每次分析时主引擎的限时</small>
        </div>
        <select class="select" :value="String(s.movetime_ms ?? 5000)" @change="onMovetime">
          <option value="3000">3 秒</option>
          <option value="5000">5 秒</option>
          <option value="8000">8 秒</option>
          <option value="12000">12 秒</option>
          <option value="20000">20 秒</option>
        </select>
      </div>

      <div class="form-row">
        <div class="label">
          显示次选箭头
          <small>在棋盘上额外画出第 2、3 候选箭线</small>
        </div>
        <button
          type="button"
          class="switch"
          :class="{ on: s.show_secondary_arrows }"
          role="switch"
          :aria-checked="s.show_secondary_arrows"
          @click="toggle('show_secondary_arrows')"
        ></button>
      </div>

      <div class="form-row">
        <div class="label">
          显示对方威胁箭头
          <small>标出对方如果继续走的最强反击</small>
        </div>
        <button
          type="button"
          class="switch"
          :class="{ on: s.show_threat_arrow }"
          role="switch"
          :aria-checked="s.show_threat_arrow"
          @click="toggle('show_threat_arrow')"
        ></button>
      </div>

      <div class="form-row">
        <div class="label">
          高置信度自动确认
          <small>识别足够可信时跳过手动确认步骤</small>
        </div>
        <button
          type="button"
          class="switch"
          :class="{ on: s.auto_confirm_when_confident }"
          role="switch"
          :aria-checked="s.auto_confirm_when_confident"
          @click="toggle('auto_confirm_when_confident')"
        ></button>
      </div>

      <div class="form-row">
        <div class="label">
          默认展开逻辑链面板
          <small>收起后仍可点击卡头重新展开</small>
        </div>
        <button
          type="button"
          class="switch"
          :class="{ on: s.chain_panel_expanded }"
          role="switch"
          :aria-checked="s.chain_panel_expanded"
          @click="toggle('chain_panel_expanded')"
        ></button>
      </div>

      <div class="form-row">
        <div class="label">
          开发者模式：自动展开每步命令留档
          <small>R5 可复现：每步实验的 UCI 命令与原始输出自动可见</small>
        </div>
        <button
          type="button"
          class="switch"
          :class="{ on: s.show_probe_commands }"
          role="switch"
          :aria-checked="s.show_probe_commands"
          @click="toggle('show_probe_commands')"
        ></button>
      </div>

      <div class="form-row">
        <div class="label">
          棋盘标定
          <small>当前 profile：{{ state.board.profile_id || '未标定' }}</small>
        </div>
        <a class="btn small" :href="calibrateUrl" target="_blank" rel="noopener" title="在新标签页打开标定工具">
          重新标定
        </a>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { setSide, state, updateSetting } from '../store';
import { getToken } from '../api/client';
import { SETTING_HINTS } from '../settingHints';
import type { ChainLevel, Settings } from '../types';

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

function onTheme(ev: Event): void {
  void updateSetting({ board_theme: (ev.target as HTMLSelectElement).value });
}

function onMySide(ev: Event): void {
  void setSide((ev.target as HTMLSelectElement).value === 'b' ? 'b' : 'w');
}

function onMovetime(ev: Event): void {
  void updateSetting({ movetime_ms: Number((ev.target as HTMLSelectElement).value) });
}

function onCaptureChannel(ev: Event): void {
  void updateSetting({ capture_channel: (ev.target as HTMLSelectElement).value });
}

function onStreamUrl(ev: Event): void {
  const el = ev.target as HTMLInputElement;
  const v = el.value.trim();
  void updateSetting({ stream_url: v }).then(() => {
    el.value = state.settings.stream_url || '';
  });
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
          引擎思考
          <small :title="SETTING_HINTS.movetime.detail">{{ SETTING_HINTS.movetime.short }}</small>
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
          引擎逻辑链
          <small :title="SETTING_HINTS.chain_level.detail">{{ SETTING_HINTS.chain_level.short }}</small>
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
          解说难度
          <small :title="SETTING_HINTS.difficulty.detail">{{ SETTING_HINTS.difficulty.short }}</small>
        </div>
        <select class="select" :value="s.difficulty" @change="onDifficulty">
          <option value="beginner">入门</option>
          <option value="intermediate">进阶</option>
          <option value="research">研究</option>
        </select>
      </div>

      <div class="form-row">
        <div class="label">
          视频来源
          <small>USB ADB 走 adb screencap 抓图；推流走 ScreenStream HTTP 画面</small>
        </div>
        <select class="select" :value="s.capture_channel" @change="onCaptureChannel">
          <option value="http">推流（HTTP）</option>
          <option value="screencap">USB ADB（screencap）</option>
          <option v-if="s.capture_channel === 'replay'" value="replay">离线回放（replay）</option>
        </select>
      </div>

      <div class="form-row">
        <div class="label">
          推流地址
          <small>ScreenStream 页面基地址（自动取 /jpeg）或 /mjpeg 流地址，仅推流来源使用</small>
        </div>
        <input
          class="text-input"
          type="text"
          :value="s.stream_url || ''"
          placeholder="http://192.168.15.70:8080"
          spellcheck="false"
          @change="onStreamUrl"
        />
      </div>

      <div class="form-row">
        <div class="label">
          我方阵营
          <small>我执红方或黑方；走子方永远视为我方，所选阵营显示在下方</small>
        </div>
        <select class="select" :value="state.board.my_side || state.board.side" @change="onMySide">
          <option value="w">我执红方</option>
          <option value="b">我执黑方</option>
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
          <small>标出对方如果继续走的最强反击（最多 3 手，红/橙/黄）</small>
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

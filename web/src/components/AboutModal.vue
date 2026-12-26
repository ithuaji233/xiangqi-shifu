<script setup lang="ts">
import { computed } from 'vue';
import { state } from '../store';

const h = computed(() => state.health);

function close(): void {
  state.ui.showAbout = false;
}

const SUMMARY = computed(() => {
  const x = h.value;
  if (!x) return null;
  return {
    version: state.version,
    profile: x.profile_id || state.board.profile_id || '—',
    engineOk: x.engine?.ok ? '就绪' : `未就绪${x.engine?.code ? `（${x.engine.code}）` : ''}`,
    engineId: x.engine?.engine_id || '—',
    engineVersion: x.capabilities?.engine_version || '—',
    capabilitiesVersion: x.capabilities?.capabilities_version || '—',
    unsupported: x.capabilities?.unsupported?.length ? x.capabilities.unsupported.join('、') : '无',
    llm: x.llm?.configured ? `${x.llm.model}（${x.llm.difficulty}）` : '未配置（解说降级为简版）',
    capture: `${x.capture?.channel || '—'}（回放帧 ${x.capture?.replay_frames ?? 0}）`,
    store: x.store || '—',
  };
});
</script>

<template>
  <div class="modal-backdrop" @click.self="close()">
    <div class="modal" role="dialog" aria-modal="true" aria-label="关于">
      <div class="modal-head">
        <h3>关于象棋师父</h3>
        <span class="badge blue">v{{ state.version }}</span>
        <span style="flex: 1"></span>
        <button type="button" class="btn small ghost" @click="close()">关闭</button>
      </div>

      <div class="about-text">
        <p>
          <b>象棋师父</b>是面向象棋爱好者的局面分析与教学助手：手动抓取手机画面并识别为 FEN，由确定性引擎 <b>Pikafish</b> 给出评估、候选着法与主变，再用<b>白箱探针链</b>（P0–P14）把「为什么」做成一组可核验的实验——每一步都写明假设、精确 UCI 命令、测量值与判定，命令与原始输出全部留档、可一键重放，并由 5 类一致性检查兜底。
        </p>
        <p>
          它的核心创新是<b>白盒逻辑链</b>：不让大模型算棋，只让它把已核验的事实翻译成初学者听得懂的解说；每句结论都必须带 [S#] 引用指向链上步骤，并经 E401–E413 后置校验——校验不过就降温重试，仍不过就降级为固定模板，宁可不说话，绝不编着法。
        </p>

        <p><b>五条红线</b></p>
        <ul>
          <li>R1 建议只来自 Pikafish：评估、候选、箭头、逻辑链与历史轨迹全部由引擎计算；AI 仅负责把事实翻译成解说文字。</li>
          <li>R2 手动触发不代下：任何分析都必须由用户主动触发，程序不会替用户落子或操作游戏。</li>
          <li>R3 事实与推测分离：事实来自引擎与规则校验，推测明确标注为推测。</li>
          <li>R4 识别归识别、显示归显示：接口只传棋盘数据，不传输也不保存对局截图。</li>
          <li>R5 逻辑链可复现可验证：每一步实验的 UCI 命令与原始输出都留档，可一键重放比对。</li>
        </ul>

        <p><b>运行状态</b></p>
        <table v-if="SUMMARY" class="kv-table">
          <tbody>
            <tr>
              <td>版本</td>
              <td>{{ SUMMARY.version }}</td>
            </tr>
            <tr>
              <td>标定 profile</td>
              <td class="mono">{{ SUMMARY.profile }}</td>
            </tr>
            <tr>
              <td>主引擎</td>
              <td>{{ SUMMARY.engineOk }} · {{ SUMMARY.engineId }}</td>
            </tr>
            <tr>
              <td>引擎版本</td>
              <td>{{ SUMMARY.engineVersion }}</td>
            </tr>
            <tr>
              <td>能力版本</td>
              <td>{{ SUMMARY.capabilitiesVersion }}</td>
            </tr>
            <tr>
              <td>不支持的能力</td>
              <td>{{ SUMMARY.unsupported }}</td>
            </tr>
            <tr>
              <td>解说模型</td>
              <td>{{ SUMMARY.llm }}</td>
            </tr>
            <tr>
              <td>抓帧通道</td>
              <td>{{ SUMMARY.capture }}</td>
            </tr>
            <tr>
              <td>会话存储</td>
              <td>{{ SUMMARY.store }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="small muted">健康信息加载中…</p>

        <p><b>第三方组件与许可</b></p>
        <ul class="small">
          <li>Pikafish（中国象棋引擎）— GPL-3.0，以独立进程调用</li>
          <li>xiangqiboard.js — MIT</li>
          <li>jQuery — MIT</li>
          <li>
            gmchess 棋子与棋盘 SVG — 作者 Kadagaden（github.com/Kadagaden/chess-pieces），素材
            “gmchess style wood piece set and board”，许可 CC-BY-4.0（creativecommons.org/licenses/by/4.0/）；
            棋子与棋盘 SVG 经 svgo 压缩修改
          </li>
          <li>cchess（python-chinese-chess）— LGPL-3.0-or-later，中文着法记谱</li>
          <li>FastAPI / uvicorn / pydantic — MIT / BSD</li>
          <li>OpenCV — Apache-2.0</li>
          <li>Vue 3 / Vite — MIT</li>
          <li>openai-python — Apache-2.0</li>
        </ul>
        <p class="small muted">本项目自身代码以 MIT + No Capture License（MITNC-1.1）许可发布；完整版权与来源说明见仓库 LICENSE、NOTICE 与 THIRD_PARTY.md。</p>
      </div>
    </div>
  </div>
</template>

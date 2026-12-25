<script setup lang="ts">
import { computed } from 'vue';
import { previewLine, state } from '../store';
import { formatScore, myWdl, pct } from '../format';
import type { EngineLine, OurReply } from '../types';

const lines = computed<EngineLine[]>(() => [...state.engine.lines].sort((a, b) => a.multipv - b.multipv));

function replyFor(line: EngineLine): OurReply | null {
  const replies = state.facts?.our_replies || [];
  return replies.find((r) => r.iccs === line.best_iccs) || (line.multipv === 1 ? replies[0] || null : null);
}

function moveCn(line: EngineLine): string {
  if (line.best_cn) return line.best_cn;
  const r = replyFor(line);
  return r?.cn || line.best_iccs || '—';
}

function winPct(line: EngineLine): string {
  const w = myWdl(line.wdl_red, state.board.my_side);
  if (w) return pct(w.win + w.draw / 2);
  if (line.score_type === 'cp' && typeof line.score_red === 'number') {
    const p = 1 / (1 + Math.pow(10, -line.score_red / 400));
    const mine = state.board.my_side === 'w' ? p : 1 - p;
    return pct(mine);
  }
  if (line.score_type === 'mate' && typeof line.score_red === 'number') {
    const redWin = line.score_red > 0;
    return redWin === (state.board.my_side === 'w') ? '100%' : '0%';
  }
  return '—';
}

function deltaText(line: EngineLine): string {
  const r = replyFor(line);
  if (!r || r.shallow_deep_delta === null || r.shallow_deep_delta === undefined) return '—';
  const d = Math.round(r.shallow_deep_delta);
  return d > 0 ? `+${d}` : String(d);
}

function pvCn(line: EngineLine): string {
  const r = replyFor(line);
  if (r && r.pv && r.pv.length) return r.pv.slice(0, 3).map((m) => m.cn || m.iccs).join(' ');
  return (line.pv || []).slice(0, 3).join(' ');
}

function rowClass(line: EngineLine): Record<string, boolean> {
  return {
    best: line.multipv === 1,
    preview: !!line.best_iccs && state.ui.previewMove === line.best_iccs,
  };
}
</script>

<template>
  <section class="card">
    <div class="card-head">
      <span>候选着法</span>
      <span class="badge blue" title="候选着法与主变全部来自本地 Pikafish（Multipv）">来源 Pikafish</span>
      <span v-if="state.ui.enginePending" class="badge warn" title="新一轮引擎推算中，暂显示上一轮候选"><span class="spinner"></span> 更新中</span>
      <span class="spacer"></span>
      <span class="small muted">点击一行可在棋盘上预览首着</span>
    </div>

    <div v-if="!lines.length" class="muted small">
      <template v-if="state.ui.enginePending"><span class="spinner"></span> 主引擎分析中…</template>
      <template v-else>等待主引擎结果…</template>
    </div>

    <table v-else class="cand-table">
      <thead>
        <tr>
          <th>#</th>
          <th>中文着法</th>
          <th>胜率</th>
          <th>分数</th>
          <th title="浅层（1 层）与最终深度的分数变化">浅→深 Δ</th>
          <th>深度</th>
          <th>主变前 3 步</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="line in lines"
          :key="line.multipv"
          class="cand-row"
          :class="rowClass(line)"
          :title="`点击预览 ${moveCn(line)}（${line.best_iccs || ''}）`"
          @click="previewLine(line.best_iccs)"
        >
          <td>{{ line.multipv }}</td>
          <td>
            <strong>{{ moveCn(line) }}</strong>
            <span v-if="line.inexact" class="badge warn" style="margin-left: 4px" title="复用或未完全收敛的层">不精确</span>
          </td>
          <td>{{ winPct(line) }}</td>
          <td class="mono">{{ formatScore(line.score_type, line.score_red) }}</td>
          <td class="mono">{{ deltaText(line) }}</td>
          <td>{{ line.depth }}</td>
          <td class="pv-cn">{{ pvCn(line) }}</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

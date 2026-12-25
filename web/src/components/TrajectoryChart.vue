<script setup lang="ts">
import { computed } from 'vue';
import { state } from '../store';
import type { TrajectoryPoint } from '../types';

const W = 580;
const H = 190;
const ML = 46;
const MR = 14;
const MT = 22;
const MB = 26;
const PLOT_W = W - ML - MR;
const PLOT_H = H - MT - MB;
const MID_Y = MT + PLOT_H / 2;
const HALF = PLOT_H / 2;
const MATE_PAD = 2;

const COLORS = ['#17934a', '#2f6cb0', '#d97706', '#8a7fd0', '#8a8a8a'];

function colorOf(mp: number): string {
  return COLORS[Math.min(mp - 1, COLORS.length - 1)] || COLORS[COLORS.length - 1];
}

const raw = computed<TrajectoryPoint[]>(() => (state.engine.trajectory || []).filter((p) => p && p.depth > 0));

const mySide = computed<'w' | 'b'>(() => (state.board.my_side === 'b' ? 'b' : 'w'));
const mySideLabel = computed(() => (mySide.value === 'b' ? '执黑' : '执红'));
function toMyScore(scoreRed: number): number {
  return mySide.value === 'b' ? -scoreRed : scoreRed;
}

const depths = computed<number[]>(() => Array.from(new Set(raw.value.map((p) => p.depth))).sort((a, b) => a - b));

const maxAbs = computed(() => {
  let m = 60;
  for (const p of raw.value) {
    if (p.score_type === 'cp' && typeof p.score_red === 'number') m = Math.max(m, Math.abs(p.score_red));
  }
  const hasMate = raw.value.some((p) => p.score_type === 'mate');
  if (hasMate) m = Math.max(m, 200);
  return Math.ceil(m / 50) * 50;
});

const multipvs = computed<number[]>(() => Array.from(new Set(raw.value.map((p) => p.multipv || 1))).sort((a, b) => a - b));

function xOf(depth: number): number {
  const ds = depths.value;
  if (!ds.length) return ML;
  if (ds.length === 1) return ML + PLOT_W / 2;
  const min = ds[0];
  const max = ds[ds.length - 1];
  return ML + ((depth - min) / (max - min)) * PLOT_W;
}

function yOf(score: number): number {
  const t = Math.max(-1, Math.min(1, score / maxAbs.value));
  return MID_Y - t * HALF;
}

interface SeriesPt {
  x: number;
  y: number;
  hollow: boolean;
  mate: boolean;
  title: string;
}

interface Series {
  mp: number;
  color: string;
  pts: SeriesPt[];
}

const series = computed<Series[]>(() => {
  const out: Series[] = [];
  for (const mp of multipvs.value) {
    const items = raw.value
      .filter((p) => (p.multipv || 1) === mp && typeof p.score_red === 'number' && (p.score_type === 'cp' || p.score_type === 'mate'))
      .sort((a, b) => a.depth - b.depth);
    const pts = items.map((p) => {
      const sr = p.score_red as number;
      const s = toMyScore(sr);
      const note = `${p.reused ? '（复用）' : ''}${p.inexact ? '（不精确）' : ''}`;
      if (p.score_type === 'mate') {
        const top = s > 0;
        return {
          x: xOf(p.depth),
          y: top ? MT + MATE_PAD : MT + PLOT_H - MATE_PAD,
          hollow: false,
          mate: true,
          title: `第 ${p.depth} 层 · 候选 #${mp} · ${top ? '我方' : '对方'}可在 ${Math.abs(sr)} 步内成杀${note} · 首着 ${p.pv0 || '—'}`,
        };
      }
      return {
        x: xOf(p.depth),
        y: yOf(s),
        hollow: !!(p.reused || p.inexact),
        mate: false,
        title: `第 ${p.depth} 层 · 候选 #${mp} · 我方分数 ${s > 0 ? '+' : ''}${s}${note} · 首着 ${p.pv0 || '—'}`,
      };
    });
    out.push({ mp, color: colorOf(mp), pts });
  }
  return out;
});

interface MatePt {
  x: number;
  y: number;
  top: boolean;
  color: string;
  title: string;
}

const mates = computed<MatePt[]>(() => {
  const out: MatePt[] = [];
  const mps = multipvs.value;
  const n = mps.length;
  mps.forEach((mp, idx) => {
    const first = raw.value
      .filter((p) => (p.multipv || 1) === mp && p.score_type === 'mate' && typeof p.score_red === 'number')
      .sort((a, b) => a.depth - b.depth)[0];
    if (!first) return;
    const sr = first.score_red as number;
    const top = toMyScore(sr) > 0;
    const base = xOf(first.depth);
    let x = base + (idx - (n - 1) / 2) * 11;
    if (base < ML + 44) x = ML + 8 + idx * 11;
    else if (base > ML + PLOT_W - 44) x = ML + PLOT_W - 8 - (n - 1 - idx) * 11;
    out.push({
      x,
      y: top ? MT - 7 : MT + PLOT_H + 7,
      top,
      color: colorOf(mp),
      title: `第 ${first.depth} 层起 · 候选 #${mp} · ${top ? '我方' : '对方'}可在 ${Math.abs(sr)} 步内成杀（此后折线贴${top ? '顶' : '底'}）`,
    });
  });
  return out;
});

function cnOf(iccs: string): string {
  const replies = state.facts?.our_replies || [];
  const r = replies.find((x) => x.iccs === iccs);
  if (r?.cn) return r.cn;
  const topPv = replies[0]?.pv || [];
  const hit = topPv.find((m) => m.iccs === iccs);
  return hit?.cn || iccs;
}

interface SwitchMark {
  x: number;
  label: string;
  anchor: 'start' | 'middle' | 'end';
}

const switches = computed<SwitchMark[]>(() => {
  const pts = raw.value
    .filter((p) => (p.multipv || 1) === 1 && p.pv0 && !p.reused)
    .sort((a, b) => a.depth - b.depth);
  const marks: SwitchMark[] = [];
  let prev: string | null = null;
  for (const p of pts) {
    if (prev && p.pv0 && p.pv0 !== prev) {
      const x = xOf(p.depth);
      const anchor: SwitchMark['anchor'] = x > W - 120 ? 'end' : x < 100 ? 'start' : 'middle';
      marks.push({ x, label: `第 ${p.depth} 层改选 ${cnOf(p.pv0)}`, anchor });
    }
    if (p.pv0) prev = p.pv0;
  }
  return marks.slice(-3);
});

const ticks = computed(() => {
  const ds = depths.value;
  if (!ds.length) return [];
  if (ds.length <= 5) return ds;
  const out: number[] = [];
  for (let i = 0; i < 5; i++) {
    const d = ds[Math.round((i * (ds.length - 1)) / 4)];
    if (!out.includes(d)) out.push(d);
  }
  return out;
});

function yLabel(y: number): string {
  return String(Math.round(((MID_Y - y) / HALF) * maxAbs.value));
}

const hasData = computed(() => raw.value.length > 0);
</script>

<template>
  <section class="card">
    <div class="card-head">
      <span>思考轨迹</span>
      <span class="badge blue" title="随搜索深度变化的主选与分数轨迹（我方视角），来自 Pikafish 逐层 info">来源 Pikafish</span>
      <span class="spacer"></span>
      <span class="small muted">纵轴：我方（{{ mySideLabel }}）视角分数；横轴：搜索深度</span>
    </div>

    <div v-if="!hasData" class="muted small">暂无思考轨迹。分析开始后会按深度逐层记录。</div>

    <template v-else>
      <div class="traj-wrap">
        <svg class="traj-svg" :viewBox="`0 0 ${W} ${H}`" role="img" aria-label="思考轨迹图">
          <!-- 背景与零线 -->
          <rect :x="ML" :y="MT" :width="PLOT_W" :height="PLOT_H" fill="#fbf7ee" stroke="#e2d8c2" rx="6" />
          <line :x1="ML" :x2="ML + PLOT_W" :y1="MID_Y" :y2="MID_Y" stroke="#c9bda3" stroke-dasharray="4 4" />
          <line :x1="ML" :x2="ML + PLOT_W" :y1="MT" :y2="MT" stroke="#eee6d5" />
          <line :x1="ML" :x2="ML + PLOT_W" :y1="MT + PLOT_H" :y2="MT + PLOT_H" stroke="#eee6d5" />

          <!-- Y 轴标签 -->
          <text :x="ML - 6" :y="MT + 4" text-anchor="end" font-size="10" fill="#7a7263">{{ yLabel(MT) }}</text>
          <text :x="ML - 6" :y="MID_Y + 3" text-anchor="end" font-size="10" fill="#7a7263">0</text>
          <text :x="ML - 6" :y="MT + PLOT_H + 3" text-anchor="end" font-size="10" fill="#7a7263">{{ yLabel(MT + PLOT_H) }}</text>

          <!-- X 轴刻度 -->
          <text
            v-for="d in ticks"
            :key="'tick-' + d"
            :x="xOf(d)"
            :y="H - 8"
            text-anchor="middle"
            font-size="10"
            fill="#7a7263"
          >
            第 {{ d }} 层
          </text>

          <!-- 主变改选标记 -->
          <g v-for="(sw, i) in switches" :key="'sw-' + i">
            <line :x1="sw.x" :x2="sw.x" :y1="MT" :y2="MT + PLOT_H" stroke="#b38b1a" stroke-dasharray="3 3" />
            <text :x="sw.x" :y="12 + (i % 2) * 10" :text-anchor="sw.anchor" font-size="10" fill="#8a6a12">
              {{ sw.label }}
            </text>
          </g>

          <!-- 折线 -->
          <polyline
            v-for="s in series"
            :key="'line-' + s.mp"
            :points="s.pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')"
            fill="none"
            :stroke="s.color"
            :stroke-width="s.mp === 1 ? 2.2 : 1.4"
            :stroke-opacity="s.mp === 1 ? 0.95 : 0.7"
            stroke-linejoin="round"
            stroke-linecap="round"
          />

          <!-- 数据点 -->
          <g v-for="s in series" :key="'pts-' + s.mp">
            <template v-for="(p, i) in s.pts" :key="'pt-' + s.mp + '-' + i">
              <circle
                v-if="!p.mate"
                :cx="p.x"
                :cy="p.y"
                :r="s.mp === 1 ? 3.4 : 2.6"
                :fill="p.hollow ? '#fffcf5' : s.color"
                :stroke="s.color"
                stroke-width="1.4"
              >
                <title>{{ p.title }}</title>
              </circle>
            </template>
          </g>

          <!-- 成杀标记 -->
          <g v-for="(m, i) in mates" :key="'mate-' + i">
            <polygon
              :points="m.top ? `${m.x},${m.y - 5} ${m.x - 4},${m.y + 3} ${m.x + 4},${m.y + 3}` : `${m.x},${m.y + 5} ${m.x - 4},${m.y - 3} ${m.x + 4},${m.y - 3}`"
              :fill="m.color"
            >
              <title>{{ m.title }}</title>
            </polygon>
          </g>
        </svg>
      </div>
      <div class="traj-legend">
        <span v-for="mp in multipvs.slice(0, 4)" :key="'lg-' + mp"><i :style="{ background: colorOf(mp) }"></i>候选 #{{ mp }}</span>
        <span><i style="background: transparent; border: 1.5px solid #7a7263"></i>空心点：复用/不精确</span>
        <span>▲▼：首次成杀（成杀后折线贴顶/底：我方/对方必胜）</span>
      </div>
    </template>
  </section>
</template>

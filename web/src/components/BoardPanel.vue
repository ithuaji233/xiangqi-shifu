<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import {
  confirmContinue,
  correctBoard,
  displayBoardFen,
  isBlindWaiting,
  isBusy,
  selectSquare,
  state,
  submitBlindMove,
  toast,
  toggleEditMode,
} from '../store';
import { errorLine } from '../errors';
import { XiangqiBoardAdapter, type EditableMode } from '../board/adapter';
import { ARROW_STYLE, clearOverlay, renderOverlay, type ArrowKind, type OverlayArrow, type OverlayData } from '../board/overlay';
import { parseBoardFen, validSquare } from '../board/fen';
import { pieceNameFromFenChar } from '../board/pieceMap';
import CounterfactualBanner from './CounterfactualBanner.vue';

const wrapRef = ref<HTMLElement | null>(null);
const hostRef = ref<HTMLElement | null>(null);
const overlayRef = ref<SVGSVGElement | null>(null);
const hintSquares = ref<string[]>([]);
const boardSq = ref(40);

let adapter: XiangqiBoardAdapter | null = null;
let ro: ResizeObserver | null = null;
let ovRaf = 0;

const hasBoard = computed(() => !!displayBoardFen());
const frameW = computed(() => boardSq.value * 9 + 4);
const frameH = computed(() => boardSq.value * 10 + 4);

const busy = computed(() => isBusy());
const blindWaiting = computed(() => isBlindWaiting());
const isCounterfactual = computed(() => !!state.probeView && state.probeView.is_counterfactual);

const editableMode = computed<EditableMode>(() => {
  if (blindWaiting.value) return 'blind';
  if (state.ui.editMode === 'correct' && !state.probeView) return 'correct';
  return 'none';
});

const orientation = computed<'red' | 'black'>(() => (state.board.side === 'b' ? 'black' : 'red'));

const confirmMessage = computed(() => state.status.message || '识别结果存在不确定格或问题，请核对后继续。');

const problemsText = computed(() =>
  state.ui.editProblems
    .map((p) => `${p.code || ''} ${p.message || ''}`.trim())
    .filter(Boolean)
    .join('；'),
);

const selectedInfo = computed(() => {
  const sq = state.ui.selectedSquare;
  if (!sq || editableMode.value !== 'none' || state.probeView) return null;
  const map = parseBoardFen(displayBoardFen());
  const ch = map[sq] || null;
  const side = ch ? (ch === ch.toUpperCase() ? '红方' : '黑方') : '';
  return { sq, name: pieceNameFromFenChar(ch), side };
});

function parseMove(iccs?: string | null): { from: string; to: string } | null {
  if (!iccs) return null;
  const m = iccs.toLowerCase().replace(/[^a-i0-9]/g, '');
  if (m.length < 4) return null;
  const from = m.slice(0, 2);
  const to = m.slice(2, 4);
  if (!validSquare(from) || !validSquare(to)) return null;
  return { from, to };
}

const overlayData = computed<OverlayData>(() => {
  const arrows: OverlayArrow[] = [];
  const lowConf: string[] = [];
  const pv = state.probeView;
  const blind = blindWaiting.value;
  const editing = editableMode.value === 'correct';
  const quiet = !!pv || blind || editing || state.ui.enginePending;

  if (!quiet && state.status.stage === 'confirming') {
    for (const c of state.board.low_conf_cells || []) {
      if (c.square) lowConf.push(c.square);
    }
  }

  let lastMoveFrom: string | null = null;
  let lastMoveTo: string | null = null;
  if (!quiet) {
    const om = state.facts?.opponent_last_move;
    if (om?.from && om?.to) {
      lastMoveFrom = om.from;
      lastMoveTo = om.to;
    }
    const best = parseMove(state.engine.bestmove);
    if (best) {
      const top = state.facts?.our_replies?.[0];
      arrows.push({
        from: best.from,
        to: best.to,
        kind: 'best',
        title: `首选 ${top?.cn || state.engine.bestmove || ''}`,
      });
    }
    if (state.settings.show_secondary_arrows) {
      const rest = [...state.engine.lines].sort((a, b) => a.multipv - b.multipv).slice(1, 3);
      rest.forEach((ln, idx) => {
        const mv = parseMove(ln.best_iccs);
        if (!mv) return;
        const label = idx === 0 ? '次选' : '第三候选';
        arrows.push({
          from: mv.from,
          to: mv.to,
          kind: (idx === 0 ? 'second' : 'third') as ArrowKind,
          title: `${label} #${ln.multipv} ${ln.best_cn || ln.best_iccs || ''}`,
        });
      });
    }
    if (state.settings.show_threat_arrow) {
      const tp = state.facts?.threat_probe;
      if (tp && tp.status === 'ok' && tp.iccs) {
        const steps = state.chain?.steps || [];
        const p3 = steps.find((s) => s.id === tp.step && s.probe === 'P3') || steps.find((s) => s.probe === 'P3');
        const raw = p3 && Array.isArray(p3.measurement?.lines) ? (p3.measurement.lines as Record<string, unknown>[]) : [];
        const items: { iccs: string; cn: string }[] = [];
        for (const l of [...raw].sort((a, b) => Number(a.rank || 99) - Number(b.rank || 99))) {
          if (!l || typeof l.iccs !== 'string' || !l.iccs) continue;
          if (items.some((it) => it.iccs === l.iccs)) continue;
          items.push({ iccs: l.iccs, cn: typeof l.cn === 'string' && l.cn ? l.cn : l.iccs });
        }
        if (!items.length) items.push({ iccs: tp.iccs, cn: tp.cn || tp.iccs });
        const kinds: ArrowKind[] = ['threat', 'threat2', 'threat3'];
        const marks = ['①', '②', '③'];
        items.slice(0, 3).forEach((it, idx) => {
          const mv = parseMove(it.iccs);
          if (!mv) return;
          arrows.push({
            from: mv.from,
            to: mv.to,
            kind: kinds[idx],
            title: `对方威胁${marks[idx]}${idx === 0 ? '（最大）' : ''} ${it.cn}`,
          });
        });
      }
    }
    if (state.ui.previewMove) {
      const mv = parseMove(state.ui.previewMove);
      const bestNorm = (state.engine.bestmove || '').replace(/[^a-i0-9]/g, '').toLowerCase();
      if (mv && state.ui.previewMove.replace(/[^a-i0-9]/g, '').toLowerCase() !== bestNorm) {
        arrows.push({
          from: mv.from,
          to: mv.to,
          kind: 'preview',
          title: `预览候选 ${state.ui.previewMove}`,
        });
      }
    }
  }

  return {
    arrows,
    lastMoveFrom,
    lastMoveTo,
    lowConf,
    hints: blind ? hintSquares.value : [],
  };
});

function layout(): void {
  const el = wrapRef.value;
  const availW = el ? el.clientWidth : 460;
  const availH = Math.max(320, window.innerHeight - 250);
  const s = Math.max(26, Math.min(66, Math.floor((availW - 4) / 9), Math.floor((availH - 4) / 10)));
  if (s !== boardSq.value) boardSq.value = s;
}

function scheduleOverlay(animate = true, force = false): void {
  if (ovRaf) cancelAnimationFrame(ovRaf);
  ovRaf = requestAnimationFrame(() => {
    ovRaf = 0;
    const svg = overlayRef.value;
    if (!svg) return;
    if (force) clearOverlay(svg);
    const data = overlayData.value;
    const empty =
      !hasBoard.value ||
      (!data.arrows.length && !data.lowConf.length && !data.hints.length && !data.lastMoveFrom && !data.lastMoveTo);
    if (empty) {
      clearOverlay(svg);
      return;
    }
    renderOverlay(svg, data, animate);
  });
}

watch(
  () => displayBoardFen(),
  (fen) => {
    if (!adapter) return;
    adapter.setPosition(fen, false);
    scheduleOverlay(true);
  },
);

watch(
  () => state.ui.boardResetTick,
  () => {
    if (!adapter) return;
    adapter.setPosition(displayBoardFen(), false);
    scheduleOverlay(true);
  },
);

watch(editableMode, (mode) => {
  hintSquares.value = [];
  if (!adapter) return;
  adapter.setEditable(mode);
  nextTick(() => {
    adapter?.setPosition(displayBoardFen(), false);
    adapter?.setOrientation(orientation.value);
    adapter?.setBlindSide(state.board.side);
    scheduleOverlay(false, true);
  });
});

watch(orientation, (o) => {
  adapter?.setOrientation(o);
  window.setTimeout(() => scheduleOverlay(false, true), 30);
});

watch(
  () => state.board.side,
  (s) => {
    adapter?.setBlindSide(s);
  },
);

watch(
  [frameW, frameH],
  () => {
    adapter?.resize();
    window.setTimeout(() => scheduleOverlay(false, true), 30);
  },
  { flush: 'post' },
);

watch(overlayData, () => scheduleOverlay(true), { deep: true });

onMounted(() => {
  layout();
  ro = new ResizeObserver(() => layout());
  if (wrapRef.value) ro.observe(wrapRef.value);
  window.addEventListener('resize', layout);
  nextTick(() => {
    const host = hostRef.value;
    if (!host) return;
    adapter = new XiangqiBoardAdapter({
      onBlindMove: (from, to) => {
        hintSquares.value = [];
        void submitBlindMove(from, to);
      },
      onDragStart: (_sq, hints) => {
        hintSquares.value = hints;
      },
      onInvalid: (msg) => toast(msg, 'error'),
      onError: (code, detail) => {
        toast(errorLine(code, detail), 'error', 6000);
        window.__XQ_ERROR__?.(code, detail);
      },
    });
    adapter.onSquareClick((sq) => selectSquare(sq));
    adapter.onEdit((fen) => {
      void correctBoard(fen);
    });
    adapter.mount(host);
    adapter.setOrientation(orientation.value);
    adapter.setBlindSide(state.board.side);
    adapter.setEditable(editableMode.value);
    adapter.setPosition(displayBoardFen(), false);
    nextTick(() => scheduleOverlay(false, true));
  });
});

onBeforeUnmount(() => {
  if (ovRaf) cancelAnimationFrame(ovRaf);
  ro?.disconnect();
  ro = null;
  window.removeEventListener('resize', layout);
  adapter?.destroy();
  adapter = null;
});

const meta = computed(() => ({
  profile: state.board.profile_id,
  conf: Math.round((state.board.confidence || 0) * 100),
  ply: state.board.ply,
  countdown: state.board.countdown,
  pieces: state.board.pieces,
  lowCount: (state.board.low_conf_cells || []).length,
}));

const editMode = computed(() => state.ui.editMode);

const legendItems = computed(() => {
  const present = new Set(overlayData.value.arrows.map((a) => a.kind));
  return (['best', 'second', 'third', 'preview', 'threat', 'threat2', 'threat3'] as ArrowKind[])
    .filter((k) => present.has(k))
    .map((k) => ({ kind: k, label: ARROW_STYLE[k].label, color: ARROW_STYLE[k].color }));
});
</script>

<template>
  <section class="board-panel">
    <div class="board-banners">
      <CounterfactualBanner />

      <div v-if="state.busy && (state.status.stage === 'capturing' || state.status.stage === 'recognizing')" class="banner blue">
        <span class="spinner"></span>
        <strong>{{ state.status.stage === 'capturing' ? '正在抓取画面…' : '正在识别棋盘…' }}</strong>
        <span v-if="hasBoard" class="small muted">当前暂显示上一轮棋盘，识别完成后立即刷新</span>
        <span v-else class="small muted">识别完成后自动在空棋盘上摆出棋子</span>
      </div>

      <div v-if="blindWaiting" class="banner blue">
        <strong>盲测模式</strong>
        <span>
          请先在棋盘上拖一步你认为是正确的走法（只允许走{{ state.board.side === 'w' ? '红方' : '黑方' }}），提交后才显示引擎结论。
        </span>
      </div>

      <div v-if="state.status.stage === 'confirming' && !state.probeView" class="banner warn">
        <strong>请确认棋盘</strong>
        <span>{{ confirmMessage }}</span>
        <span style="flex: 1"></span>
        <button class="btn small primary" :disabled="busy" @click="confirmContinue()">确认并继续</button>
        <button class="btn small" :class="{ active: editMode === 'correct' }" @click="toggleEditMode()">
          {{ editMode === 'correct' ? '完成修正' : '修正棋盘' }}
        </button>
      </div>

      <div v-if="editMode === 'correct' && !state.probeView" class="banner">
        <strong>修正棋盘</strong>
        <span>拖动棋子改位置，拖出棋盘删除，从右侧备选棋子拖入空位；每次改动立即校验。</span>
        <span v-if="problemsText" style="color: var(--danger)">{{ problemsText }}</span>
        <span style="flex: 1"></span>
        <button class="btn small primary" @click="toggleEditMode()">完成修正</button>
      </div>
    </div>

    <div ref="wrapRef" class="board-wrap">
      <div
        class="board-frame"
        :class="{ cf: isCounterfactual }"
        :style="{ width: frameW + 'px', height: frameH + 'px' }"
      >
        <div id="board" ref="hostRef" class="board-host" :style="{ width: frameW + 'px' }"></div>
        <svg ref="overlayRef" class="overlay-svg" aria-hidden="true"></svg>
      </div>
      <div v-if="!hasBoard" class="board-empty-hint muted small">
        尚未识别局面 · 点击「分析」或按 F8 抓取画面并识别棋盘
      </div>
    </div>

    <div v-if="selectedInfo" class="square-info">
      <span>选中 <b class="mono">{{ selectedInfo.sq }}</b>：{{ selectedInfo.side }}{{ selectedInfo.name }}</span>
      <button class="btn small ghost" @click="selectSquare(null)">取消</button>
    </div>

    <div class="board-meta">
      <span v-if="state.probeView">正在显示探针局面，分析/修正已暂停</span>
      <span v-else-if="state.ui.editMode === 'correct'">修正模式：改动会即时提交校验</span>
      <span v-if="meta.profile">标定 {{ meta.profile }}</span>
      <span v-if="hasBoard">置信 {{ meta.conf }}%</span>
      <span v-if="hasBoard">棋子 {{ meta.pieces }}</span>
      <span v-if="meta.countdown">倒计时 {{ meta.countdown }}</span>
      <span v-if="state.board.valid === false" class="badge danger">局面非法</span>
      <span v-if="meta.lowCount" class="badge warn">待确认格 {{ meta.lowCount }}</span>
    </div>
    <div v-if="legendItems.length" class="ov-legend">
      <span v-for="it in legendItems" :key="it.kind" class="ov-legend-item">
        <i :style="{ background: it.color }"></i>{{ it.label }}
      </span>
    </div>
  </section>
</template>

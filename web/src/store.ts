import { reactive } from 'vue';
import { api, ApiError, setToken } from './api/client';
import { XqSocket, type WsConnState, type WsEnvelope } from './api/ws';
import { errorLine } from './errors';
import type {
  AppSnapshot,
  BlindResult,
  BoardPayload,
  ChainData,
  ChainLevel,
  ChainStep,
  CommandsData,
  CommentaryData,
  EngineHealth,
  EngineInfo,
  EngineLine,
  EngineState,
  FactsPack,
  GlossaryTerm,
  HealthData,
  HistoryItem,
  LlmTestResult,
  Orientation,
  ProbeView,
  ReplayResult,
  Settings,
  Side,
  StatusPayload,
} from './types';

export interface ToastMsg {
  id: number;
  text: string;
  kind: 'info' | 'ok' | 'error';
}

export interface CommandEntry {
  open: boolean;
  loading: boolean;
  data: CommandsData | null;
  error: string;
  replay: ReplayResult | null;
  replaying: boolean;
}

export interface UiState {
  editMode: 'none' | 'correct';
  focusStep: string | null;
  focusOrigin: 'chain' | 'commentary' | null;
  selectedSquare: string | null;
  previewMove: string | null;
  commands: Record<string, CommandEntry>;
  showSettings: boolean;
  showAbout: boolean;
  toast: ToastMsg | null;
  boardResetTick: number;
  editProblems: { code?: string; message?: string }[];
  blindPending: boolean;
  wsState: WsConnState;
  wsAttempt: number;
  exportBusy: boolean;
  lastError: string;
  bootState: 'loading' | 'ready' | 'error';
  bootError: string;
  liveCommentary: string;
  streaming: boolean;
  enginePending: boolean;
  chainPending: boolean;
  commentaryPending: boolean;
  llmTest: { busy: boolean; done: boolean; ok: boolean; message: string };
}

export interface AppState {
  version: string;
  board: BoardPayload;
  status: StatusPayload;
  engine: EngineState;
  chain: ChainData | null;
  facts: FactsPack | null;
  commentary: CommentaryData | null;
  history: HistoryItem[];
  settings: Settings;
  blind: { active: boolean; result: BlindResult | null };
  probeView: ProbeView | null;
  session: { id: number; analysis_id: number | null; moves: { iccs: string; cn: string; side: Side }[] };
  busy: boolean;
  health: HealthData | null;
  glossary: Record<string, GlossaryTerm>;
  liveSteps: ChainStep[];
  ui: UiState;
}

const ACTIVE_STAGES = new Set(['capturing', 'recognizing', 'thinking', 'probing', 'narrating']);

function defaultBoard(): BoardPayload {
  return {
    fen: '', board_fen: '', side: 'w', my_side: 'w', orientation: 'red', ply: 0, confidence: 0,
    low_conf_cells: [], problems: [], profile_id: '', valid: true, side_known: false,
    countdown: null, pieces: 0, blind: false,
  };
}

function defaultEngine(): EngineState {
  return { bestmove: null, ponder: null, lines: [], trajectory: [], info: null, health: { ok: false } };
}

function defaultStatus(): StatusPayload {
  return { stage: 'idle', message: '', error_code: null, probe_progress: { done: 0, total: 0 } };
}

function defaultSettings(): Settings {
  return {
    chain_level: 'standard',
    difficulty: 'beginner',
    my_side: 'w',
    orientation: 'red',
    board_theme: 'gmchess_wood',
    movetime_ms: 5000,
    show_secondary_arrows: true,
    show_threat_arrow: true,
    chain_panel_expanded: true,
    show_probe_commands: false,
    auto_confirm_when_confident: true,
    capture_channel: 'http',
    stream_url: '',
  };
}

export const state = reactive<AppState>({
  version: '3.1.0',
  board: defaultBoard(),
  status: defaultStatus(),
  engine: defaultEngine(),
  chain: null,
  facts: null,
  commentary: null,
  history: [],
  settings: defaultSettings(),
  blind: { active: false, result: null },
  probeView: null,
  session: { id: 0, analysis_id: null, moves: [] },
  busy: false,
  health: null,
  glossary: {},
  liveSteps: [],
  ui: {
    editMode: 'none',
    focusStep: null,
    focusOrigin: null,
    selectedSquare: null,
    previewMove: null,
    commands: {},
    showSettings: false,
    showAbout: false,
    toast: null,
    boardResetTick: 0,
    editProblems: [],
    blindPending: false,
    wsState: 'connecting',
    wsAttempt: 0,
    exportBusy: false,
    lastError: '',
    bootState: 'loading',
    bootError: '',
    liveCommentary: '',
    streaming: false,
    enginePending: false,
    chainPending: false,
    commentaryPending: false,
    llmTest: { busy: false, done: false, ok: true, message: '' },
  },
});

export function isBusy(): boolean {
  return ACTIVE_STAGES.has(state.status.stage);
}

export function isBlindWaiting(): boolean {
  return state.status.stage === 'blind_waiting';
}

/** 当前应显示的棋盘 FEN（优先探针局面）。 */
export function displayBoardFen(): string {
  if (state.probeView && state.probeView.fen) return state.probeView.fen;
  return state.board.board_fen || state.board.fen || '';
}

// ---------------------------------------------------------------- 提示

let toastSeq = 0;
let toastTimer = 0;

export function toast(text: string, kind: ToastMsg['kind'] = 'info', ms = 4000): void {
  const id = ++toastSeq;
  state.ui.toast = { id, text, kind };
  if (toastTimer) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    if (state.ui.toast && state.ui.toast.id === id) state.ui.toast = null;
  }, ms);
}

export function closeToast(): void {
  state.ui.toast = null;
}

export function reportError(err: unknown): void {
  if (err instanceof ApiError) {
    const line = errorLine(err.code, err.message);
    state.ui.lastError = line;
    toast(line, 'error', 5000);
  } else {
    const line = String(err);
    state.ui.lastError = line;
    toast(line, 'error', 5000);
  }
}

// ---------------------------------------------------------------- WS / 快照

let socket: XqSocket | null = null;
let booted = false;
let tokenBuf = '';
let rafId = 0;
let llmTestTimer = 0;

function flushTokens(): void {
  if (rafId) {
    cancelAnimationFrame(rafId);
    rafId = 0;
  }
  if (tokenBuf) {
    state.ui.liveCommentary += tokenBuf;
    tokenBuf = '';
  }
}

function pushToken(t: string): void {
  if (!t) return;
  tokenBuf += t;
  state.ui.streaming = true;
  if (!rafId) {
    rafId = requestAnimationFrame(() => {
      rafId = 0;
      if (tokenBuf) {
        state.ui.liveCommentary += tokenBuf;
        tokenBuf = '';
      }
    });
  }
}

export function resetLocal(): void {
  state.chain = null;
  state.facts = null;
  state.commentary = null;
  state.liveSteps = [];
  state.blind = { active: false, result: null };
  state.probeView = null;
  state.engine.bestmove = null;
  state.engine.ponder = null;
  state.engine.lines = [];
  state.engine.trajectory = [];
  state.engine.info = null;
  state.history = [];
  state.ui.liveCommentary = '';
  state.ui.streaming = false;
  state.ui.enginePending = false;
  state.ui.chainPending = false;
  state.ui.commentaryPending = false;
  state.ui.editMode = 'none';
  state.ui.focusStep = null;
  state.ui.focusOrigin = null;
  state.ui.previewMove = null;
  state.ui.selectedSquare = null;
  state.ui.commands = {};
  state.ui.editProblems = [];
  state.ui.blindPending = false;
  state.ui.lastError = '';
  tokenBuf = '';
}

function pendingForStage(stage: string): { engine: boolean; chain: boolean; commentary: boolean } {
  const idx = ['capturing', 'recognizing', 'thinking', 'probing', 'narrating'].indexOf(stage);
  if (idx < 0) return { engine: false, chain: false, commentary: false };
  return { engine: idx <= 2, chain: idx <= 3, commentary: true };
}

function applyStatus(st: StatusPayload): void {
  const prev = state.status.stage;
  state.status = {
    stage: st.stage || 'idle',
    message: st.message || '',
    error_code: st.error_code ?? null,
    probe_progress: st.probe_progress || { done: 0, total: 0 },
  };
  state.busy = ACTIVE_STAGES.has(state.status.stage);
  const next = state.status.stage;
  // 新一轮分析开始：不整体清空旧结果，旧棋盘/评估/逻辑链/解说保留到新结果逐段到达
  if (next === 'capturing' && !ACTIVE_STAGES.has(prev)) {
    state.liveSteps = [];
    state.probeView = null;
    state.blind.result = null;
    state.ui.liveCommentary = '';
    state.ui.streaming = false;
    state.ui.previewMove = null;
    state.ui.focusStep = null;
    state.ui.focusOrigin = null;
    state.ui.commands = {};
    state.ui.enginePending = true;
    state.ui.chainPending = true;
    state.ui.commentaryPending = true;
    state.ui.llmTest = { busy: false, done: false, ok: true, message: '' };
    if (llmTestTimer) {
      window.clearTimeout(llmTestTimer);
      llmTestTimer = 0;
    }
    tokenBuf = '';
  }
  if (next === 'probing' && prev !== 'probing') {
    state.liveSteps = [];
    state.ui.chainPending = true;
  }
  if (next === 'narrating') {
    state.ui.streaming = false;
    state.ui.liveCommentary = '';
    tokenBuf = '';
  }
  if (next === 'blind_waiting') {
    state.ui.blindPending = false;
    state.blind.result = null;
    state.ui.enginePending = false;
    state.ui.chainPending = false;
    state.ui.commentaryPending = false;
    state.ui.streaming = false;
  }
  if (next === 'confirming' || next === 'idle' || next === 'done') {
    state.ui.enginePending = false;
    state.ui.chainPending = false;
    state.ui.commentaryPending = false;
    state.ui.streaming = false;
  }
  if (next === 'done') {
    state.ui.blindPending = false;
  }
  if (next === 'idle' && state.status.error_code) {
    toast(errorLine(state.status.error_code, state.status.message), 'error', 6000);
  }
  if (next !== 'idle' && next !== 'done') {
    state.ui.lastError = '';
  }
}

function applySnapshot(snap: AppSnapshot): void {
  state.version = snap.version || state.version;
  state.board = snap.board || defaultBoard();
  state.settings = { ...defaultSettings(), ...(snap.settings || {}) };
  state.engine = { ...defaultEngine(), ...(snap.engine || {}), health: snap.engine?.health || { ok: false } };
  state.chain = snap.chain || null;
  state.facts = snap.facts || null;
  state.commentary = snap.commentary || null;
  state.history = Array.isArray(snap.history) ? snap.history : [];
  state.blind = snap.blind || { active: false, result: null };
  state.probeView = snap.probe_view || null;
  state.session = snap.session || { id: 0, analysis_id: null, moves: [] };
  state.liveSteps = [];
  state.ui.liveCommentary = '';
  state.ui.streaming = false;
  state.ui.editProblems = [];
  state.ui.blindPending = false;
  tokenBuf = '';
  state.status = {
    stage: snap.status?.stage || 'idle',
    message: snap.status?.message || '',
    error_code: snap.status?.error_code ?? null,
    probe_progress: snap.status?.probe_progress || { done: 0, total: 0 },
  };
  state.busy = !!snap.busy || ACTIVE_STAGES.has(state.status.stage);
  const p = pendingForStage(state.status.stage);
  state.ui.enginePending = p.engine;
  state.ui.chainPending = p.chain;
  state.ui.commentaryPending = p.commentary;
}

function upsertLine(info: EngineInfo): void {
  const mp = Number(info.multipv || 1);
  const pv = Array.isArray(info.pv) ? info.pv : [];
  const best = pv[0] || null;
  const existing = state.engine.lines.find((l) => l.multipv === mp);
  const scoreType = info.score_type === 'mate' ? 'mate' : info.score_type === 'cp' ? 'cp' : null;
  const line: EngineLine = {
    multipv: mp,
    depth: Number(info.depth || 0),
    seldepth: info.seldepth ?? null,
    score_type: scoreType,
    score_red: typeof info.score_red === 'number' ? info.score_red : null,
    wdl_red: info.wdl_red || null,
    bound: info.bound ?? null,
    inexact: !!info.inexact,
    reused: false,
    pv,
    best_iccs: best,
    best_cn: existing && existing.best_iccs === best ? existing.best_cn : '',
    nps: info.nps ?? null,
    nodes: info.nodes ?? null,
  };
  if (existing) Object.assign(existing, line);
  else state.engine.lines.push(line);
  state.engine.lines.sort((a, b) => a.multipv - b.multipv);
}

function handleEvent(ev: WsEnvelope): void {
  const p = ev.payload;
  switch (ev.type) {
    case 'state.board':
      state.board = p as BoardPayload;
      break;
    case 'state.status':
      applyStatus(p as StatusPayload);
      break;
    case 'engine.info': {
      const info = p as EngineInfo;
      if (state.ui.enginePending) {
        const health = state.engine.health;
        state.engine = { ...defaultEngine(), health };
        state.facts = null;
        state.ui.enginePending = false;
      }
      state.engine.info = info;
      upsertLine(info);
      break;
    }
    case 'engine.trajectory':
      state.engine.trajectory = Array.isArray(p?.points) ? p.points : [];
      break;
    case 'engine.done': {
      if (state.ui.enginePending) {
        const health = state.engine.health;
        state.engine = { ...defaultEngine(), health };
        state.facts = null;
        state.ui.enginePending = false;
      }
      state.engine.bestmove = p?.bestmove ?? null;
      state.engine.ponder = p?.ponder ?? null;
      state.engine.lines = Array.isArray(p?.lines) ? p.lines : [];
      break;
    }
    case 'chain.step': {
      const step = p as ChainStep;
      const i = state.liveSteps.findIndex((s) => s.id === step.id);
      if (i >= 0) state.liveSteps.splice(i, 1, step);
      else state.liveSteps.push(step);
      break;
    }
    case 'chain.done': {
      state.liveSteps = [];
      state.ui.chainPending = false;
      state.chain = {
        chain_version: '1.0',
        engine_version: String(p?.engine_version || ''),
        probe_config: { threads: 1, hash_mb: 256, deterministic: true },
        budget: { limit_ms: 0, used_ms: Number(p?.budget_used_ms || 0) },
        steps: Array.isArray(p?.steps) ? p.steps : [],
        skipped: Array.isArray(p?.skipped) ? p.skipped : [],
        consistency_checks: Array.isArray(p?.consistency_checks) ? p.consistency_checks : [],
        errors: Array.isArray(p?.errors) ? p.errors : [],
      };
      break;
    }
    case 'facts.ready':
      state.facts = p as FactsPack;
      break;
    case 'probe.position':
      state.probeView = p ? (p as ProbeView) : null;
      if (p) state.ui.editMode = 'none';
      break;
    case 'llm.token':
      pushToken(String(p?.text || ''));
      break;
    case 'llm.done':
      flushTokens();
      state.ui.streaming = false;
      state.ui.liveCommentary = '';
      state.ui.commentaryPending = false;
      state.commentary = p as CommentaryData;
      break;
    case 'blind.result':
      state.blind.result = p as BlindResult;
      state.blind.active = false;
      break;
    case 'history.append': {
      const item = p?.analysis as HistoryItem | undefined;
      if (item && typeof item.id === 'number' && !state.history.some((h) => h.id === item.id)) {
        state.history.push(item);
      }
      break;
    }
    case 'session.reset':
      resetLocal();
      state.session = { id: Number(p?.session_id || 0), analysis_id: null, moves: [] };
      break;
    case 'engine.health': {
      state.engine.health = p as EngineHealth;
      if (state.health) {
        state.health = { ...state.health, engine: p as EngineHealth, ok: !!p?.ok };
      }
      break;
    }
    default:
      break;
  }
}

async function refreshHealth(): Promise<void> {
  try {
    const h = await api.health();
    state.health = h;
    state.engine.health = h.engine;
  } catch {
    /* 健康检查失败不阻塞界面 */
  }
}

export async function resync(): Promise<void> {
  try {
    const snap = await api.state();
    applySnapshot(snap);
  } catch {
    /* 断线期间静默，重连后再同步 */
  }
}

function connect(token: string): void {
  if (socket) socket.stop();
  socket = new XqSocket(token, {
    onEvent: handleEvent,
    onAuth: () => {
      void resync();
    },
    onGap: () => {
      void resync();
      void refreshHealth();
    },
    onStatus: (s) => {
      state.ui.wsState = s.state;
      state.ui.wsAttempt = s.attempt;
    },
  });
  socket.start();
}

export async function boot(token: string): Promise<void> {
  if (booted) return;
  booted = true;
  setToken(token);
  state.ui.bootState = 'loading';
  state.ui.bootError = '';
  try {
    const snap = await api.state();
    applySnapshot(snap);
    try {
      const g = await api.glossary();
      state.glossary = g.terms || {};
    } catch {
      state.glossary = {};
    }
    await refreshHealth();
    connect(token);
    state.ui.bootState = 'ready';
  } catch (err) {
    state.ui.bootState = 'error';
    state.ui.bootError = err instanceof ApiError ? errorLine(err.code, err.message) : String(err);
  }
}

// ---------------------------------------------------------------- 动作

export async function analyze(opts: {
  chain_level?: ChainLevel;
  multipv?: number;
  movetime_ms?: number;
  confirm?: boolean;
  use_current?: boolean;
  frame?: string;
} = {}): Promise<void> {
  if (isBusy()) {
    toast('正在分析中，请等待或先停止', 'info');
    return;
  }
  if (state.probeView) {
    toast('正在查看假设局面，请先返回真实局面', 'info');
    return;
  }
  const body: Parameters<typeof api.analyze>[0] = {
    chain_level: opts.chain_level ?? state.settings.chain_level,
  };
  if (opts.multipv) body.multipv = opts.multipv;
  if (opts.movetime_ms) body.movetime_ms = opts.movetime_ms;
  if (opts.confirm) body.confirm = true;
  if (opts.use_current) body.use_current = true;
  if (opts.frame !== undefined) body.frame = opts.frame;
  try {
    const res = await api.analyze(body);
    if (!res.ok) toast(res.error || '无法开始分析', 'error');
  } catch (err) {
    reportError(err);
  }
}

export async function testLlm(): Promise<void> {
  if (state.ui.llmTest.busy) return;
  state.ui.llmTest = { busy: true, done: false, ok: true, message: '正在测试 AI 模型…' };
  try {
    const res: LlmTestResult = await api.testLlm();
    const ok = !!res.ok;
    const msg = res.message || (ok ? '模型可用' : '模型不可用');
    state.ui.llmTest = { busy: false, done: true, ok, message: msg };
    toast(ok ? `AI 模型测试通过：${msg}` : `AI 模型测试失败：${msg}`, ok ? 'ok' : 'error', ok ? 4000 : 7000);
  } catch (err) {
    const msg = err instanceof ApiError ? errorLine(err.code, err.message) : String(err);
    state.ui.llmTest = { busy: false, done: true, ok: false, message: msg };
    toast(`AI 模型测试失败：${msg}`, 'error', 7000);
  }
  if (llmTestTimer) window.clearTimeout(llmTestTimer);
  llmTestTimer = window.setTimeout(() => {
    llmTestTimer = 0;
    if (!state.ui.llmTest.busy) state.ui.llmTest = { busy: false, done: false, ok: true, message: '' };
  }, 8000);
}

export async function stopAnalysis(): Promise<void> {
  if (!isBusy()) return;
  try {
    const res = await api.stop();
    if (res.stopping) toast('已请求停止，当前步骤结束后中止', 'info');
  } catch (err) {
    reportError(err);
  }
}

export async function startBlind(): Promise<void> {
  if (isBusy()) {
    toast('正在分析中，请等待或先停止', 'info');
    return;
  }
  if (state.probeView) {
    toast('正在查看假设局面，请先返回真实局面', 'info');
    return;
  }
  state.ui.blindPending = true;
  state.ui.editMode = 'none';
  try {
    await api.blindStart({
      chain_level: state.settings.chain_level,
      use_current: true,
      confirm: state.status.stage === 'confirming',
    });
  } catch (err) {
    state.ui.blindPending = false;
    reportError(err);
  }
}

export async function confirmContinue(): Promise<void> {
  if (isBusy()) return;
  const blind = state.ui.blindPending || state.blind.active;
  const level = state.settings.chain_level;
  try {
    if (blind) {
      await api.blindStart({ chain_level: level, use_current: true, confirm: true });
    } else {
      await api.analyze({ chain_level: level, confirm: true, use_current: true });
    }
  } catch (err) {
    reportError(err);
  }
}

export async function submitBlindMove(from: string, to: string): Promise<void> {
  if (state.status.stage !== 'blind_waiting' || isBusy()) return;
  try {
    const res = await api.blindSubmit(`${from}${to}`, state.settings.chain_level);
    if (!res.ok) {
      toast(errorLine(res.error, res.message || '盲测走法提交失败'), 'error');
    }
  } catch (err) {
    reportError(err);
  }
}

export async function correctBoard(boardFen: string): Promise<void> {
  if (state.probeView) return;
  try {
    const res = await api.correct({ board_fen: boardFen, side: state.board.side });
    if (!res.ok) {
      state.ui.editProblems = Array.isArray(res.problems) && res.problems.length
        ? res.problems
        : [{ code: res.error || 'E202', message: res.message || '局面非法' }];
      state.ui.boardResetTick += 1;
      toast(errorLine(res.error, res.message || '局面非法'), 'error');
      return;
    }
    state.ui.editProblems = [];
    if (res.board) state.board = res.board as BoardPayload;
  } catch (err) {
    state.ui.boardResetTick += 1;
    state.ui.editProblems = [{ code: err instanceof ApiError ? err.code : 'E202', message: err instanceof Error ? err.message : String(err) }];
    reportError(err);
  }
}

export async function setSide(side: Side): Promise<void> {
  if (isBusy() || state.probeView || isBlindWaiting()) return;
  try {
    const res = await api.side(side);
    if (res.ok && res.board) state.board = res.board as BoardPayload;
    if (res.ok) {
      const o: Orientation = side === 'b' ? 'black' : 'red';
      state.settings.my_side = side;
      state.settings.orientation = o;
      state.board.my_side = side;
      state.board.orientation = o;
      state.board.side = side;
    }
  } catch (err) {
    reportError(err);
  }
}

export async function toggleSide(): Promise<void> {
  if (isBusy() || state.probeView || isBlindWaiting()) return;
  await setSide(state.board.side === 'w' ? 'b' : 'w');
}

export async function setOrientation(o: Orientation): Promise<void> {
  try {
    const res = await api.orientation(o);
    if (res.ok) {
      state.settings.orientation = o;
      state.board.orientation = o;
    }
  } catch (err) {
    reportError(err);
  }
}

export async function updateSetting(patch: Partial<Settings>): Promise<void> {
  try {
    const res = await api.saveSettings(patch);
    if (res.settings) state.settings = { ...state.settings, ...res.settings };
    if (patch.orientation) {
      state.settings.orientation = patch.orientation;
      state.board.orientation = patch.orientation;
    }
  } catch (err) {
    reportError(err);
  }
}

export async function newSession(): Promise<void> {
  try {
    if (isBusy()) await api.stop().catch(() => null);
    await api.sessionNew();
    resetLocal();
    await resync();
    toast('已开始新对局', 'ok');
  } catch (err) {
    reportError(err);
  }
}

export async function replayAnalysis(id: number): Promise<void> {
  if (isBusy()) {
    toast('正在分析中，请等待或先停止', 'info');
    return;
  }
  try {
    const res = await api.replay(id);
    if (!res.ok) {
      toast('找不到这条历史分析', 'error');
      return;
    }
    state.ui.editMode = 'none';
    state.ui.focusStep = null;
    state.ui.focusOrigin = null;
    state.ui.previewMove = null;
    state.ui.commands = {};
    state.ui.editProblems = [];
    state.session.analysis_id = res.analysis_id ?? id;
    await resync();
  } catch (err) {
    reportError(err);
  }
}

export async function showProbe(stepId: string): Promise<void> {
  if (isBusy()) {
    toast('分析进行中，稍后再看探针局面', 'info');
    return;
  }
  try {
    const res = await api.chainPosition(stepId);
    state.ui.editMode = 'none';
    state.ui.previewMove = null;
    state.probeView = {
      step_id: res.step_id,
      fen: res.fen,
      caption: res.caption,
      is_counterfactual: res.is_counterfactual,
      hypothesis: res.hypothesis,
      probe: res.probe,
    };
  } catch (err) {
    reportError(err);
  }
}

export async function clearProbe(): Promise<void> {
  if (!state.probeView) return;
  try {
    await api.chainClear();
    state.probeView = null;
  } catch (err) {
    reportError(err);
  }
}

function entryOf(stepId: string): CommandEntry {
  if (!state.ui.commands[stepId]) {
    state.ui.commands[stepId] = { open: false, loading: false, data: null, error: '', replay: null, replaying: false };
  }
  return state.ui.commands[stepId];
}

export async function toggleCommands(stepId: string): Promise<void> {
  const e = entryOf(stepId);
  if (e.open) {
    e.open = false;
    return;
  }
  e.open = true;
  if (e.data || e.loading) return;
  e.loading = true;
  e.error = '';
  try {
    e.data = await api.chainCommands(stepId);
  } catch (err) {
    e.error = err instanceof ApiError ? errorLine(err.code, err.message) : String(err);
  } finally {
    e.loading = false;
  }
}

export async function replayStep(stepId: string): Promise<void> {
  const e = entryOf(stepId);
  if (e.replaying) return;
  e.replaying = true;
  try {
    e.replay = await api.chainReplay(stepId);
  } catch (err) {
    e.replay = {
      ok: false,
      error: err instanceof ApiError ? err.code : 'E500',
      message: err instanceof ApiError ? err.message : String(err),
    };
  } finally {
    e.replaying = false;
  }
}

export async function exportAs(format: string): Promise<void> {
  if (state.ui.exportBusy) return;
  state.ui.exportBusy = true;
  try {
    const res = await api.exportData(format);
    const blob = new Blob([res.content], { type: res.media_type || 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = res.filename || `xiangqi_shifu.${format}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast(`已导出 ${res.filename}`, 'ok');
  } catch (err) {
    reportError(err);
  } finally {
    state.ui.exportBusy = false;
  }
}

export function previewLine(iccs: string | null): void {
  if (!iccs) {
    state.ui.previewMove = null;
    return;
  }
  state.ui.previewMove = state.ui.previewMove === iccs ? null : iccs;
}

export function focusStep(id: string | null, origin: 'chain' | 'commentary'): void {
  if (!id) {
    state.ui.focusStep = null;
    state.ui.focusOrigin = null;
    return;
  }
  if (state.ui.focusStep === id && state.ui.focusOrigin === origin) {
    state.ui.focusStep = null;
    state.ui.focusOrigin = null;
    return;
  }
  state.ui.focusStep = id;
  state.ui.focusOrigin = origin;
}

export function selectSquare(sq: string | null): void {
  if (state.ui.editMode === 'correct' || isBlindWaiting()) {
    state.ui.selectedSquare = null;
    return;
  }
  state.ui.selectedSquare = sq && state.ui.selectedSquare !== sq ? sq : null;
}

export function toggleEditMode(): void {
  if (isBlindWaiting() || isBusy()) return;
  if (state.probeView) {
    toast('正在查看假设局面，请先返回真实局面', 'info');
    return;
  }
  state.ui.editMode = state.ui.editMode === 'correct' ? 'none' : 'correct';
  state.ui.editProblems = [];
  state.ui.selectedSquare = null;
  state.ui.previewMove = null;
}

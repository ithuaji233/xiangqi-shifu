export type Side = 'w' | 'b';
export type Orientation = 'red' | 'black';
export type ChainLevel = 'off' | 'fast' | 'standard' | 'deep';
export type Verdict = 'confirmed' | 'refuted' | 'inconclusive' | 'aborted' | 'unsupported';

export interface LowConfCell {
  square: string;
  r?: number;
  k?: number;
  code?: string;
  iou?: number;
  margin?: number;
  reason?: string;
}

export interface Problem {
  code: string;
  message: string;
  [k: string]: unknown;
}

export interface BoardPayload {
  fen: string;
  board_fen: string;
  side: Side;
  my_side: Side;
  orientation: Orientation;
  ply: number;
  confidence: number;
  low_conf_cells: LowConfCell[];
  problems: Problem[];
  profile_id: string;
  valid: boolean;
  side_known: boolean;
  countdown: string | null;
  pieces: number;
  blind: boolean;
}

export interface ProbeProgress {
  done: number;
  total: number;
}

export interface StatusPayload {
  stage: string;
  message: string;
  error_code: string | null;
  probe_progress: ProbeProgress;
}

export interface Wdl {
  win: number;
  draw: number;
  loss: number;
}

export interface EngineLine {
  multipv: number;
  depth: number;
  seldepth: number | null;
  score_type: 'cp' | 'mate' | null;
  score_red: number | null;
  wdl_red: Wdl | null;
  bound: string | null;
  inexact: boolean;
  reused: boolean;
  pv: string[];
  best_iccs: string | null;
  best_cn: string;
  nps?: number | null;
  nodes?: number | null;
  time_ms?: number | null;
}

export interface EngineInfo {
  multipv: number;
  depth: number;
  seldepth?: number | null;
  score_type?: string | null;
  score_red?: number | null;
  wdl_red?: Wdl | null;
  bound?: string | null;
  inexact?: boolean;
  pv?: string[];
  nps?: number | null;
  nodes?: number | null;
}

export interface TrajectoryPoint {
  depth: number;
  multipv: number;
  score_type: 'cp' | 'mate' | null;
  score_red: number | null;
  pv0: string | null;
  seldepth?: number | null;
  bound?: string | null;
  reused: boolean;
  inexact: boolean;
}

export interface EngineHealth {
  ok: boolean;
  code?: string | null;
  message?: string;
  engine_id?: string;
  probe_engine_id?: string;
  capabilities_version?: string;
}

export interface EngineState {
  bestmove: string | null;
  ponder: string | null;
  lines: EngineLine[];
  trajectory: TrajectoryPoint[];
  info: EngineInfo | null;
  health: EngineHealth;
}

export interface ChainStep {
  id: string;
  probe: string;
  title: string;
  hypothesis: string;
  commands: string[];
  measurement: Record<string, unknown>;
  verdict: Verdict;
  conclusion: string;
  is_counterfactual: boolean;
  counterfactual_caption: string | null;
  probe_fen: string | null;
  elapsed_ms: number;
  caveats: string[];
  inexact: boolean;
}

export interface ChainSkipped {
  probe: string;
  reason: string;
}

export interface ConsistencyCheck {
  rule: string;
  result: string;
  note: string;
}

export interface ChainData {
  chain_version: string;
  engine_version: string;
  probe_config: { threads: number; hash_mb: number; deterministic: boolean };
  budget: { limit_ms: number; used_ms: number };
  steps: ChainStep[];
  skipped: ChainSkipped[];
  consistency_checks: ConsistencyCheck[];
  errors: { code?: string; message?: string }[];
}

export interface ReplyPV {
  iccs: string;
  cn: string;
}

export interface OurReply {
  rank: number;
  iccs: string;
  cn: string;
  score_red: number | null;
  wdl_red: Wdl | null;
  mate: number | null;
  depth: number;
  bound: string | null;
  inexact: boolean;
  shallow_red: number | null;
  shallow_deep_delta: number | null;
  pv: ReplyPV[];
  labels: string[];
  label_evidence: string[];
  chain_steps: string[];
}

export interface IntentCandidate {
  id: string;
  confidence: string;
  evidence: string[];
  supporting_steps: string[];
}

export interface OpponentLastMove {
  iccs: string;
  cn: string;
  piece: string;
  from: string;
  to: string;
  captured: string | null;
  gives_check: boolean;
  resolves_check: boolean;
  attacks_my_pieces: string[];
  is_trade_offer: boolean;
  engine_best_at_that_time: { iccs?: string; cn?: string } | null;
  cp_loss: number | null;
  quality: string | null;
  quality_step: string | null;
}

export interface ThreatProbe {
  status: string;
  step: string | null;
  iccs: string | null;
  cn: string | null;
  score_red: number | null;
  mate: number | null;
  pv: string[];
  threat_labels: string[];
}

export interface FactsPack {
  schema_version: string;
  meta: {
    engine: string;
    depth: number;
    movetime_ms: number;
    multipv: number;
    history_known: boolean;
    difficulty: string;
    my_side: Side;
    side_to_move: Side;
    phase: string;
    ply: number;
    probe_threads: number;
    capabilities_version: string;
  };
  position: {
    fen: string;
    ascii: string;
    material: Record<string, Record<string, number>>;
    i_am_in_check: boolean;
    checkers: string[];
    hanging: { mine: Record<string, unknown>[]; opponent: Record<string, unknown>[] };
  };
  opponent_last_move: OpponentLastMove | null;
  threat_probe: ThreatProbe | null;
  our_replies: OurReply[];
  intent_candidates: IntentCandidate[];
  move_whitelist: { iccs: string[]; cn: string[] };
  number_whitelist: number[];
  glossary_needed: string[];
}

export interface CommentaryData {
  text: string;
  degraded: boolean;
  degraded_reason: string | null;
  error_code: string | null;
  validation: unknown;
  attempts: number;
  model: string;
  cached: boolean;
  prompt_version: string;
  tokens_today: number;
}

export interface HistoryItem {
  id: number;
  created_at: number;
  fen: string;
  side: Side;
  bestmove: string | null;
  bestmove_cn: string;
  opponent_move_cn: string;
  intent?: string;
  score_red?: number | null;
  score_type?: string | null;
  degraded: boolean;
  commentary_head: string;
  countdown: string | null;
  chain_steps: number;
}

export interface Settings {
  chain_level: ChainLevel;
  difficulty: string;
  my_side?: Side;
  orientation: Orientation;
  board_theme: string;
  movetime_ms?: number;
  show_secondary_arrows: boolean;
  show_threat_arrow: boolean;
  chain_panel_expanded: boolean;
  show_probe_commands: boolean;
  auto_confirm_when_confident: boolean;
  capture_channel?: string;
  stream_url?: string;
}

export interface BlindResult {
  user_move: string;
  user_cn?: string | null;
  user_score_type?: string | null;
  user_score_red?: number | null;
  best_move?: string | null;
  best_cn?: string | null;
  best_score_type?: string | null;
  best_score_red?: number | null;
  cp_loss?: number | null;
  punish_move?: string | null;
  punish_cn?: string | null;
  punish_pv?: string[];
}

export interface ProbeView {
  step_id: string;
  fen: string;
  caption: string;
  is_counterfactual: boolean;
  hypothesis: string;
  probe: string;
}

export interface MoveRecord {
  iccs: string;
  cn: string;
  side: Side;
}

export interface SessionState {
  id: number;
  analysis_id: number | null;
  moves: MoveRecord[];
}

export interface HealthData {
  ok: boolean;
  version: string;
  engine: EngineHealth;
  capabilities: { engine_version: string; capabilities_version: string; ok_list: string[]; unsupported: string[] };
  llm: { configured: boolean; model: string; base_url: string; difficulty: string };
  capture: { channel: string; stream_url?: string; replay_frames: number };
  profile_id: string;
  busy: boolean;
  store: string;
}

export interface GlossaryTerm {
  term: string;
  aliases?: string[];
  explanation: string;
}

export interface AppSnapshot {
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
  probe_view: ProbeView | null;
  session: SessionState;
  busy: boolean;
}

export interface CommandsData {
  ok: boolean;
  step_id: string;
  probe: string;
  title: string;
  commands: string[];
  raw_output: string[];
  verdict: string;
  conclusion: string;
  measurement: Record<string, unknown>;
  caveats: string[];
}

export interface ReplayResult {
  ok: boolean;
  step_id?: string;
  probe?: string;
  commands?: string[];
  same?: boolean;
  note?: string;
  old?: Record<string, string | null>;
  new?: Record<string, string | null>;
  error?: string;
  message?: string;
}

export interface LlmTestResult {
  ok: boolean;
  error: string | null;
  message: string;
  model: string;
  base_url: string;
  configured: boolean;
  latency_ms: number;
  reply: string;
}

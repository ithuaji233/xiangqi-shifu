import type { AppSnapshot, ChainLevel, CommandsData, GlossaryTerm, HealthData, LlmTestResult, ReplayResult, Settings } from '../types';

let sessionToken = '';

export function setToken(token: string): void {
  sessionToken = token;
}

export function getToken(): string {
  return sessionToken;
}

export class ApiError extends Error {
  code: string;
  status: number;
  payload: unknown;

  constructor(message: string, code: string, status: number, payload: unknown) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.payload = payload;
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { 'X-Session-Token': sessionToken };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    throw new ApiError(`网络错误：${String(err)}`, 'E503', 0, null);
  }
  let data: any = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    const code = String(data?.error || '');
    const message = String(data?.message || data?.error || `HTTP ${res.status}`);
    throw new ApiError(message, code, res.status, data);
  }
  return data as T;
}

export interface ExportResponse {
  ok: boolean;
  format: string;
  filename: string;
  media_type: string;
  content: string;
}

export const api = {
  state: () => request<AppSnapshot>('GET', '/api/state'),
  analyze: (body: { chain_level?: ChainLevel; use_current?: boolean; confirm?: boolean; frame?: string; multipv?: number; movetime_ms?: number }) =>
    request<{ ok: boolean; started?: boolean; error?: string; message?: string }>('POST', '/api/analyze', body),
  stop: () => request<{ ok: boolean; stopping?: boolean }>('POST', '/api/stop'),
  correct: (body: { board_fen: string; side?: string }) =>
    request<{ ok: boolean; error?: string; message?: string; problems?: { code?: string; message?: string }[]; board?: unknown }>('POST', '/api/board/correct', body),
  side: (side: 'w' | 'b') => request<{ ok: boolean; side: string; board?: unknown }>('POST', '/api/side', { side }),
  orientation: (orientation: 'red' | 'black') =>
    request<{ ok: boolean; orientation: string }>('POST', '/api/orientation', { orientation }),
  blindStart: (body: { chain_level?: ChainLevel; use_current?: boolean; confirm?: boolean; frame?: string }) =>
    request<{ ok: boolean; started?: boolean }>('POST', '/api/blind/start', body),
  blindSubmit: (move: string, chain_level?: ChainLevel) =>
    request<{ ok: boolean; move?: string; cn?: string; error?: string; message?: string }>('POST', '/api/blind/submit', { move, chain_level }),
  chainPosition: (step_id: string) =>
    request<{ ok: boolean; step_id: string; fen: string; caption: string; is_counterfactual: boolean; hypothesis: string; probe: string }>('POST', '/api/chain/position', { step_id }),
  chainClear: () => request<{ ok: boolean; cleared?: boolean }>('POST', '/api/chain/position', { clear: true }),
  chainReplay: (step_id: string) => request<ReplayResult>('POST', '/api/chain/replay', { step_id }),
  chainCommands: (step_id: string) => request<CommandsData>('GET', `/api/chain/${encodeURIComponent(step_id)}/commands`),
  sessionNew: () => request<{ ok: boolean; session_id: number }>('POST', '/api/session/new'),
  replay: (analysis_id: number) => request<{ ok: boolean; analysis_id?: number }>('POST', '/api/replay', { analysis_id }),
  history: () => request<{ ok: boolean; history: unknown[] }>('GET', '/api/history'),
  exportData: (format: string) => request<ExportResponse>('POST', '/api/export', { format }),
  saveSettings: (patch: Partial<Settings>) =>
    request<{ ok: boolean; settings: Settings; changed: string[] }>('PUT', '/api/settings', patch),
  glossary: () => request<{ ok: boolean; terms: Record<string, GlossaryTerm> }>('GET', '/api/glossary'),
  health: () => request<HealthData>('GET', '/api/health'),
  testLlm: () => request<LlmTestResult>('POST', '/api/llm/test'),
  log: (payload: Record<string, unknown>) => request<{ ok: boolean }>('POST', '/api/log', payload),
};

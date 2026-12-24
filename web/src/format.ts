import type { Wdl } from './types';

export const INTENT_CN: Record<string, string> = {
  attack: '进攻',
  mate: '成杀',
  develop: '出子',
  trade: '换子',
  defend: '防守',
  control_center: '控制中路',
  positional: '调整阵型',
};

export function intentLabel(id?: string | null): string {
  if (!id) return '';
  return INTENT_CN[id] || id;
}

/** 红方视角分数文本：cp → 有符号整数；mate → 「红杀 N」/「黑杀 N」。 */
export function formatScore(scoreType?: string | null, scoreRed?: number | null): string {
  if (scoreRed === null || scoreRed === undefined) return '—';
  if (scoreType === 'mate') {
    const n = Math.abs(Math.round(scoreRed));
    return scoreRed > 0 ? `红杀 ${n}` : `黑杀 ${n}`;
  }
  const v = Math.round(scoreRed);
  return v > 0 ? `+${v}` : String(v);
}

/** 面向零基础的一句话评估（红方视角）。 */
export function scoreLabel(scoreType?: string | null, scoreRed?: number | null): string {
  if (scoreRed === null || scoreRed === undefined) return '暂无评估';
  if (scoreType === 'mate') return scoreRed > 0 ? '红方成杀' : '黑方成杀';
  const v = Math.abs(scoreRed);
  const who = scoreRed > 0 ? '红方' : '黑方';
  if (scoreRed === 0) return '均势';
  if (v < 50) return '基本均势';
  if (v < 150) return `${who}稍优`;
  if (v < 350) return `${who}占优`;
  return `${who}大优`;
}

/** 红方胜率估计（0..1）：优先用 wdl，缺省用 cp 的 sigmoid。 */
export function redWinProb(scoreType?: string | null, scoreRed?: number | null, wdlRed?: Wdl | null): number | null {
  const w = normalizeWdl(wdlRed);
  if (w) return w.win + w.draw / 2;
  if (scoreRed === null || scoreRed === undefined) return null;
  if (scoreType === 'mate') return scoreRed > 0 ? 1 : 0;
  return 1 / (1 + Math.pow(10, -scoreRed / 400));
}

/** UCI wdl 为千分比；统一转成 0..1 的 {win,draw,loss}（红方视角）。 */
export function normalizeWdl(wdl?: Wdl | null): Wdl | null {
  if (!wdl) return null;
  const sum = Number(wdl.win || 0) + Number(wdl.draw || 0) + Number(wdl.loss || 0);
  if (!(sum > 0)) return null;
  const scale = sum > 1.5 ? sum : 1;
  return { win: wdl.win / scale, draw: wdl.draw / scale, loss: wdl.loss / scale };
}

/** 从「我」的视角看胜/和/负（mySide 为走子方）。 */
export function myWdl(wdlRed?: Wdl | null, mySide: 'w' | 'b' = 'w'): Wdl | null {
  const w = normalizeWdl(wdlRed);
  if (!w) return null;
  return mySide === 'w' ? w : { win: w.loss, draw: w.draw, loss: w.win };
}

export function pct(v: number): string {
  return `${Math.round(v * 100)}%`;
}

export function cpLossLabel(cpLoss?: number | null): string {
  if (cpLoss === null || cpLoss === undefined) return '—';
  const v = Math.abs(cpLoss);
  if (v <= 30) return '与引擎同档';
  if (v <= 80) return '小失误';
  if (v <= 200) return '失误';
  return '严重失误';
}

export function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

export function formatTime(ts?: number | null): string {
  if (!ts) return '';
  const d = new Date(ts * 1000);
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}

/** 轻量中国象棋走法生成：仅用于盲测模式的落点提示与本地预校验（最终以服务端 legal.py 为准）。 */
const FILES = 'abcdefghi';
export type SqMap = Record<string, string>;
type Color = 'r' | 'b';

export function colorOf(ch: string): Color {
  return ch === ch.toUpperCase() ? 'r' : 'b';
}

function sqOf(file: number, rank: number): string | null {
  if (file < 0 || file > 8 || rank < 0 || rank > 9) return null;
  return FILES[file] + rank;
}

function parseSq(s: string): [number, number] {
  return [FILES.indexOf(s[0]), Number(s[1])];
}

function inPalace(file: number, rank: number, color: Color): boolean {
  if (file < 3 || file > 5) return false;
  return color === 'r' ? rank >= 0 && rank <= 2 : rank >= 7 && rank <= 9;
}

export function pseudoMoves(map: SqMap, from: string): string[] {
  const ch = map[from];
  if (!ch) return [];
  const color = colorOf(ch);
  const type = ch.toUpperCase();
  const [f, r] = parseSq(from);
  const out: string[] = [];
  const push = (nf: number, nr: number) => {
    const to = sqOf(nf, nr);
    if (!to) return;
    const dst = map[to];
    if (dst && colorOf(dst) === color) return;
    out.push(to);
  };
  if (type === 'K') {
    for (const [df, dr] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const nf = f + df;
      const nr = r + dr;
      if (inPalace(nf, nr, color)) push(nf, nr);
    }
  } else if (type === 'A') {
    for (const [df, dr] of [[1, 1], [1, -1], [-1, 1], [-1, -1]]) {
      const nf = f + df;
      const nr = r + dr;
      if (inPalace(nf, nr, color)) push(nf, nr);
    }
  } else if (type === 'B') {
    for (const [df, dr] of [[2, 2], [2, -2], [-2, 2], [-2, -2]]) {
      const nf = f + df;
      const nr = r + dr;
      if (nf < 0 || nf > 8 || nr < 0 || nr > 9) continue;
      if (color === 'r' ? nr > 4 : nr < 5) continue;
      const eye = sqOf(f + df / 2, r + dr / 2)!;
      if (map[eye]) continue;
      push(nf, nr);
    }
  } else if (type === 'N') {
    for (const [df, dr] of [[2, 1], [2, -1], [-2, 1], [-2, -1], [1, 2], [1, -2], [-1, 2], [-1, -2]]) {
      const nf = f + df;
      const nr = r + dr;
      if (nf < 0 || nf > 8 || nr < 0 || nr > 9) continue;
      const leg = Math.abs(df) === 2 ? sqOf(f + df / 2, r)! : sqOf(f, r + dr / 2)!;
      if (map[leg]) continue;
      push(nf, nr);
    }
  } else if (type === 'R') {
    for (const [df, dr] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      let nf = f + df;
      let nr = r + dr;
      while (nf >= 0 && nf <= 8 && nr >= 0 && nr <= 9) {
        const to = sqOf(nf, nr)!;
        const dst = map[to];
        if (!dst) out.push(to);
        else {
          if (colorOf(dst) !== color) out.push(to);
          break;
        }
        nf += df;
        nr += dr;
      }
    }
  } else if (type === 'C') {
    for (const [df, dr] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
      let nf = f + df;
      let nr = r + dr;
      let jumped = false;
      while (nf >= 0 && nf <= 8 && nr >= 0 && nr <= 9) {
        const to = sqOf(nf, nr)!;
        const dst = map[to];
        if (!jumped) {
          if (!dst) out.push(to);
          else jumped = true;
        } else if (dst) {
          if (colorOf(dst) !== color) out.push(to);
          break;
        }
        nf += df;
        nr += dr;
      }
    }
  } else if (type === 'P') {
    const forward = color === 'r' ? 1 : -1;
    push(f, r + forward);
    const crossed = color === 'r' ? r >= 5 : r <= 4;
    if (crossed) {
      push(f + 1, r);
      push(f - 1, r);
    }
  }
  return out;
}

export function findKing(map: SqMap, color: Color): string | null {
  for (const [s, ch] of Object.entries(map)) {
    if (colorOf(ch) === color && ch.toUpperCase() === 'K') return s;
  }
  return null;
}

function kingsFacing(map: SqMap): boolean {
  const rk = findKing(map, 'r');
  const bk = findKing(map, 'b');
  if (!rk || !bk || rk[0] !== bk[0]) return false;
  const f = rk[0];
  const r1 = Number(rk[1]);
  const r2 = Number(bk[1]);
  for (let r = Math.min(r1, r2) + 1; r < Math.max(r1, r2); r++) {
    if (map[f + r]) return false;
  }
  return true;
}

export function isAttacked(map: SqMap, target: string, by: Color): boolean {
  for (const [s, ch] of Object.entries(map)) {
    if (colorOf(ch) !== by) continue;
    if (ch.toUpperCase() === 'K') continue;
    if (pseudoMoves(map, s).includes(target)) return true;
  }
  return false;
}

export function legalMoves(map: SqMap, from: string): string[] {
  const ch = map[from];
  if (!ch) return [];
  const color = colorOf(ch);
  const res: string[] = [];
  for (const to of pseudoMoves(map, from)) {
    const next: SqMap = { ...map };
    delete next[from];
    next[to] = ch;
    if (kingsFacing(next)) continue;
    const king = findKing(next, color);
    if (!king) continue;
    if (isAttacked(next, king, color === 'r' ? 'b' : 'r')) continue;
    res.push(to);
  }
  return res;
}

export function isLegalMove(map: SqMap, from: string, to: string): boolean {
  return legalMoves(map, from).includes(to);
}

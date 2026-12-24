const FILES = 'abcdefghi';

/** 棋盘 FEN（仅第一段）→ 90 格 map：square(e2) → FEN 字符（大写红/小写黑）。 */
export function parseBoardFen(fen: string): Record<string, string> {
  const map: Record<string, string> = {};
  const head = (fen || '').trim().split(/\s+/)[0] || '';
  if (!head) return map;
  const rows = head.split('/');
  for (let r = 0; r < Math.min(10, rows.length); r++) {
    const rank = 9 - r;
    let file = 0;
    for (const ch of rows[r]) {
      if (ch >= '1' && ch <= '9') {
        file += Number(ch);
        continue;
      }
      if (file < 9) map[FILES[file] + rank] = ch;
      file += 1;
    }
  }
  return map;
}

/** 90 格 map → 棋盘 FEN（不含走子方）。 */
export function toBoardFen(map: Record<string, string>): string {
  const rows: string[] = [];
  for (let rank = 9; rank >= 0; rank--) {
    let row = '';
    let empty = 0;
    for (let f = 0; f < 9; f++) {
      const ch = map[FILES[f] + rank];
      if (ch) {
        if (empty) row += String(empty);
        empty = 0;
        row += ch;
      } else {
        empty += 1;
      }
    }
    if (empty) row += String(empty);
    rows.push(row);
  }
  return rows.join('/');
}

export function validSquare(sq: string): boolean {
  return /^[a-i][0-9]$/.test(sq);
}

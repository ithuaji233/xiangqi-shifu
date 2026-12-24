/** xiangqiboard 组件码 → 素材文件名（红=r 不是 w）。对应规格 §8.2 映射表。 */
export const PIECE_FILE: Record<string, string> = {
  rR: 'red_rook.svg',
  rN: 'red_knight.svg',
  rB: 'red_bishop.svg',
  rA: 'red_advisor.svg',
  rK: 'red_king.svg',
  rC: 'red_cannon.svg',
  rP: 'red_pawn.svg',
  bR: 'black_rook.svg',
  bN: 'black_knight.svg',
  bB: 'black_bishop.svg',
  bA: 'black_advisor.svg',
  bK: 'black_king.svg',
  bC: 'black_cannon.svg',
  bP: 'black_pawn.svg',
};

export const PIECE_BASE = '/assets/pieces/gmchess_wood/';
export const BOARD_THEME = '/assets/boards/xiangqi_gmchess_wood.svg';

export function pieceTheme(piece: string): string {
  return PIECE_BASE + (PIECE_FILE[piece] || 'red_pawn.svg');
}

/** FEN 字符（大写红、小写黑）→ 中文棋子名。 */
export const FEN_PIECE_CN: Record<string, string> = {
  K: '帅', A: '仕', B: '相', N: '马', R: '车', C: '炮', P: '兵',
  k: '将', a: '士', b: '象', n: '马', r: '车', c: '炮', p: '卒',
};

export function pieceNameFromFenChar(ch: string | null | undefined): string {
  if (!ch) return '空';
  const name = FEN_PIECE_CN[ch] || ch;
  return (ch === ch.toUpperCase() ? '红' : '黑') + name;
}

export function pieceColorFromFenChar(ch: string): 'r' | 'b' {
  return ch === ch.toUpperCase() ? 'r' : 'b';
}

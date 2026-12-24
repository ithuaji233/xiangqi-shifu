import { BOARD_THEME, pieceTheme } from './pieceMap';
import { parseBoardFen } from './fen';
import { legalMoves } from './rules';

export type EditableMode = 'none' | 'correct' | 'blind';

export interface BoardAdapterOptions {
  onBlindMove?: (from: string, to: string) => void;
  onDragStart?: (sq: string, hints: string[]) => void;
  onInvalid?: (message: string) => void;
  onError?: (code: string, detail: string) => void;
}

export interface BoardAdapter {
  mount(el: HTMLElement): void;
  setPosition(fen: string, animate?: boolean): void;
  setOrientation(side: 'red' | 'black'): void;
  playMove(iccs: string): void;
  setEditable(mode: EditableMode): void;
  onSquareClick(cb: (sq: string) => void): void;
  onEdit(cb: (newFen: string) => void): void;
  squareRect(sq: string): DOMRect;
  resize(): void;
  destroy(): void;
  getFen(): string;
  setBlindSide(side: 'w' | 'b'): void;
}

/** xiangqiboard.js 封装：jQuery 只在 adapter 内部使用；切换可编辑模式需重建组件（sparePieces 仅构造期可配）。 */
export class XiangqiBoardAdapter implements BoardAdapter {
  private el: HTMLElement | null = null;
  private widget: any = null;
  private fen = '';
  private orientation: 'red' | 'black' = 'red';
  private mode: EditableMode = 'none';
  private blindSide: 'w' | 'b' = 'w';
  private clickCb: ((sq: string) => void) | null = null;
  private editCb: ((newFen: string) => void) | null = null;
  private pendingDelete = false;

  constructor(private opts: BoardAdapterOptions = {}) {}

  mount(el: HTMLElement): void {
    this.el = el;
    el.addEventListener('click', this.handleClick);
    this.create();
  }

  private create(): void {
    if (!this.el) return;
    if (!window.jQuery || !window.Xiangqiboard) {
      this.opts.onError?.('E502', '棋盘组件未加载（jQuery / xiangqiboard.js 缺失）');
      return;
    }
    const config: Record<string, unknown> = {
      position: this.fen || {},
      orientation: this.orientation,
      draggable: this.mode !== 'none',
      sparePieces: this.mode === 'correct',
      dropOffBoard: 'snapback',
      showNotation: true,
      pieceTheme,
      boardTheme: BOARD_THEME,
      appearSpeed: 120,
      moveSpeed: 160,
      snapSpeed: 40,
      snapbackSpeed: 30,
      trashSpeed: 60,
      onDragStart: (source: string, piece: string) => this.handleDragStart(source, piece),
      onDrop: (source: string, target: string, piece: string) => this.handleDrop(source, target, piece),
      onSnapEnd: () => this.handleSnapEnd(),
      onSnapbackEnd: () => this.handleSnapbackEnd(),
      showErrors: (code: number, msg: string) => this.opts.onError?.('E502', `${msg} (${code})`),
    };
    try {
      this.widget = window.Xiangqiboard(this.el, config);
    } catch (err) {
      this.widget = null;
      this.opts.onError?.('E502', `棋盘初始化失败：${String(err)}`);
    }
  }

  private rebuild(): void {
    if (this.widget) {
      try {
        this.widget.destroy();
      } catch {
        /* 忽略 */
      }
      this.widget = null;
    }
    if (this.el) this.create();
  }

  setPosition(fen: string, animate = false): void {
    const head = (fen || '').trim().split(/\s+/)[0] || '';
    this.fen = head;
    if (!this.widget) return;
    try {
      if (!head) {
        this.widget.position({}, !!animate);
      } else {
        this.widget.position(head, !!animate);
      }
    } catch {
      this.opts.onError?.('E502', `局面无法渲染：${head}`);
    }
  }

  setOrientation(side: 'red' | 'black'): void {
    this.orientation = side === 'black' ? 'black' : 'red';
    if (!this.widget) return;
    try {
      if (this.widget.orientation() !== this.orientation) this.widget.orientation(this.orientation);
    } catch {
      /* 忽略 */
    }
  }

  playMove(iccs: string): void {
    if (!this.widget) return;
    const m = (iccs || '').toLowerCase().replace(/-/g, '');
    if (!/^[a-i][0-9][a-i][0-9]$/.test(m)) return;
    try {
      this.widget.move(`${m.slice(0, 2)}-${m.slice(2)}`);
      this.fen = this.widget.fen();
    } catch {
      /* 忽略非法着法动画 */
    }
  }

  setEditable(mode: EditableMode): void {
    if (mode !== 'none' && mode !== 'correct' && mode !== 'blind') mode = 'none';
    if (this.mode === mode && this.widget) return;
    this.mode = mode;
    this.pendingDelete = false;
    this.rebuild();
  }

  onSquareClick(cb: (sq: string) => void): void {
    this.clickCb = cb;
  }

  onEdit(cb: (newFen: string) => void): void {
    this.editCb = cb;
  }

  setBlindSide(side: 'w' | 'b'): void {
    this.blindSide = side === 'b' ? 'b' : 'w';
  }

  squareRect(sq: string): DOMRect {
    const node = this.el?.querySelector(`[data-square="${sq}"]`) as HTMLElement | null;
    if (!node) return new DOMRect(0, 0, 0, 0);
    return node.getBoundingClientRect();
  }

  resize(): void {
    try {
      this.widget?.resize();
    } catch {
      /* 忽略 */
    }
  }

  getFen(): string {
    try {
      if (this.widget) return String(this.widget.fen() || '');
    } catch {
      /* 忽略 */
    }
    return this.fen;
  }

  destroy(): void {
    if (this.el) this.el.removeEventListener('click', this.handleClick);
    if (this.widget) {
      try {
        this.widget.destroy();
      } catch {
        /* 忽略 */
      }
      this.widget = null;
    }
    this.el = null;
  }

  private handleClick = (ev: MouseEvent): void => {
    const target = ev.target as HTMLElement | null;
    const sqEl = target?.closest('[data-square]') as HTMLElement | null;
    if (!sqEl || !this.el?.contains(sqEl)) return;
    const sq = sqEl.getAttribute('data-square');
    if (sq) this.clickCb?.(sq);
  };

  private handleDragStart(source: string, piece: string): boolean {
    if (this.mode === 'blind') {
      if (source === 'spare' || !piece) return false;
      const want = this.blindSide === 'w' ? 'r' : 'b';
      if (piece[0] !== want) {
        this.opts.onInvalid?.(`盲测只能移动走子方（${this.blindSide === 'w' ? '红方' : '黑方'}）的棋子`);
        return false;
      }
      const map = parseBoardFen(this.widget.fen());
      this.opts.onDragStart?.(source, legalMoves(map, source));
      return true;
    }
    return true;
  }

  private handleDrop(source: string, target: string, piece: string): string | undefined {
    if (!this.widget) return 'snapback';
    if (this.mode === 'blind') {
      this.opts.onDragStart?.('', []);
      if (source === 'spare' || target === 'offboard') return 'snapback';
      const want = this.blindSide === 'w' ? 'r' : 'b';
      if (!piece || piece[0] !== want) return 'snapback';
      const map = parseBoardFen(this.widget.fen());
      if (!legalMoves(map, source).includes(target)) {
        this.opts.onInvalid?.('这一步不符合中国象棋走子规则');
        return 'snapback';
      }
      this.opts.onBlindMove?.(source, target);
      return 'snapback';
    }
    if (this.mode === 'correct') {
      if (target === 'offboard') {
        if (source === 'spare') return 'trash';
        // trash 不触发任何回调：这里直接改局面并在 onSnapbackEnd 提交
        const pos = this.widget.position();
        delete pos[source];
        this.widget.position(pos, false);
        this.pendingDelete = true;
        return 'snapback';
      }
      return undefined;
    }
    return 'snapback';
  }

  private handleSnapEnd(): void {
    if (this.mode !== 'correct' || !this.widget) return;
    this.fen = this.widget.fen();
    this.editCb?.(this.fen);
  }

  private handleSnapbackEnd(): void {
    if (this.mode !== 'correct' || !this.widget) return;
    if (!this.pendingDelete) return;
    this.pendingDelete = false;
    this.fen = this.widget.fen();
    this.editCb?.(this.fen);
  }
}

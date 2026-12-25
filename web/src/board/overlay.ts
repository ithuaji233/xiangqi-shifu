/** 自研 SVG 覆盖层：坐标全部来自 xiangqiboard 渲染的 [data-square] 的 getBoundingClientRect 相对偏移。 */
const NS = 'http://www.w3.org/2000/svg';

export type ArrowKind = 'best' | 'second' | 'third' | 'preview' | 'threat' | 'threat2' | 'threat3';

export interface OverlayArrow {
  from: string;
  to: string;
  kind: ArrowKind;
  title: string;
}

export interface OverlayData {
  arrows: OverlayArrow[];
  lastMoveFrom?: string | null;
  lastMoveTo?: string | null;
  lowConf: string[];
  hints: string[];
}

/** 推荐等级配色：首选绿、次选蓝、第三候选紫、预览青、威胁按大小红→橙→黄（虚线箭头 + 点线框）。 */
export const ARROW_STYLE: Record<ArrowKind, { color: string; label: string; width: number; dash?: boolean; opacity: number }> = {
  best: { color: '#16a34a', label: '首选', width: 0.15, opacity: 0.9 },
  second: { color: '#2563eb', label: '次选', width: 0.10, opacity: 0.84 },
  third: { color: '#9333ea', label: '第三候选', width: 0.085, opacity: 0.78 },
  preview: { color: '#0891b2', label: '预览', width: 0.12, opacity: 0.88 },
  threat: { color: '#dc2626', label: '对方威胁①（最大）', width: 0.10, dash: true, opacity: 0.92 },
  threat2: { color: '#f97316', label: '对方威胁②', width: 0.10, dash: true, opacity: 0.92 },
  threat3: { color: '#eab308', label: '对方威胁③', width: 0.10, dash: true, opacity: 0.92 },
};

const KIND_RANK: Record<ArrowKind, number> = { best: 5, preview: 4, second: 3, third: 2, threat: 1.3, threat2: 1.2, threat3: 1.1 };
const DRAW_ORDER: ArrowKind[] = ['threat3', 'threat2', 'threat', 'third', 'second', 'preview', 'best'];

const sigMap = new WeakMap<SVGSVGElement, string>();

function el<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number> = {}): SVGElementTagNameMap[K] {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  return node;
}

interface Center {
  x: number;
  y: number;
  size: number;
}

function squareCenter(container: HTMLElement, svg: SVGSVGElement, sq: string): Center | null {
  const node = container.querySelector(`[data-square="${sq}"]`) as HTMLElement | null;
  if (!node) return null;
  const r = node.getBoundingClientRect();
  const s = svg.getBoundingClientRect();
  if (r.width <= 0) return null;
  return { x: r.left + r.width / 2 - s.left, y: r.top + r.height / 2 - s.top, size: r.width };
}

function fadeOutOld(svg: SVGSVGElement, animate: boolean): void {
  const olds = Array.from(svg.childNodes);
  for (const n of olds) {
    const node = n as Element;
    if (animate && node instanceof SVGElement) {
      try {
        const anim = node.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 100, easing: 'linear' });
        anim.onfinish = () => node.remove();
        continue;
      } catch {
        /* 不支持 WAAPI 时直接移除 */
      }
    }
    node.remove();
  }
}

function drawArrow(g: SVGGElement, svg: SVGSVGElement, container: HTMLElement, a: OverlayArrow, animate: boolean): void {
  const from = squareCenter(container, svg, a.from);
  const to = squareCenter(container, svg, a.to);
  if (!from || !to) return;
  const size = from.size;
  const st = ARROW_STYLE[a.kind];
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const dist = Math.hypot(dx, dy);
  if (dist < 1) return;
  const ux = dx / dist;
  const uy = dy / dist;
  const startPad = Math.min(size * 0.26, dist * 0.22);
  const endPad = Math.min(size * 0.42, dist * 0.36);
  const x1 = from.x + ux * startPad;
  const y1 = from.y + uy * startPad;
  const x2 = to.x - ux * endPad;
  const y2 = to.y - uy * endPad;
  const headLen = size * (a.kind === 'best' ? 0.34 : a.kind === 'preview' ? 0.3 : 0.27);
  const headHalf = headLen * 0.52;
  const bx = x2 - ux * headLen;
  const by = y2 - uy * headLen;
  const px = -uy;
  const py = ux;
  const strokeW = Math.max(2, size * st.width);

  const group = el('g', { opacity: st.opacity });
  const tip = el('title');
  tip.textContent = a.title;
  group.appendChild(tip);

  const lineAttrs: Record<string, string | number> = {
    x1, y1, x2: bx, y2: by,
    stroke: st.color,
    'stroke-width': strokeW,
    'stroke-linecap': 'round',
    fill: 'none',
  };
  if (st.dash) {
    lineAttrs['stroke-dasharray'] = `${(size * 0.24).toFixed(1)} ${(size * 0.17).toFixed(1)}`;
  }
  const line = el('line', lineAttrs);
  const head = el('polygon', {
    points: `${x2.toFixed(1)},${y2.toFixed(1)} ${(bx + px * headHalf).toFixed(1)},${(by + py * headHalf).toFixed(1)} ${(bx - px * headHalf).toFixed(1)},${(by - py * headHalf).toFixed(1)}`,
    fill: st.color,
  });
  group.appendChild(line);
  group.appendChild(head);
  g.appendChild(group);

  if (animate) {
    try {
      group.animate([{ opacity: 0 }, { opacity: st.opacity }], { duration: 120, easing: 'ease-out' });
      if (!st.dash) {
        const len = Math.hypot(bx - x1, by - y1);
        line.style.strokeDasharray = String(len);
        const anim = line.animate(
          [{ strokeDashoffset: len }, { strokeDashoffset: 0 }],
          { duration: 190, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' },
        );
        anim.onfinish = () => {
          line.style.strokeDasharray = '';
        };
      }
    } catch {
      /* 忽略动画异常 */
    }
  }
}

function drawRing(g: SVGGElement, svg: SVGSVGElement, container: HTMLElement, sq: string, color: string, widthFrac: number, dashed: boolean, title: string): void {
  const c = squareCenter(container, svg, sq);
  if (!c) return;
  const s = c.size * 0.94;
  const attrs: Record<string, string | number> = {
    x: c.x - s / 2,
    y: c.y - s / 2,
    width: s,
    height: s,
    rx: c.size * 0.18,
    ry: c.size * 0.18,
    fill: 'none',
    stroke: color,
    'stroke-width': Math.max(2, c.size * widthFrac),
    opacity: 0.95,
  };
  if (dashed) attrs['stroke-dasharray'] = `${(c.size * 0.14).toFixed(1)} ${(c.size * 0.1).toFixed(1)}`;
  const rect = el('rect', attrs);
  const tip = el('title');
  tip.textContent = title;
  rect.appendChild(tip);
  g.appendChild(rect);
}

function drawLowConf(g: SVGGElement, svg: SVGSVGElement, container: HTMLElement, sq: string): void {
  const c = squareCenter(container, svg, sq);
  if (!c) return;
  const r = c.size * 0.42;
  const attrs: Record<string, string | number> = {
    cx: c.x, cy: c.y, r,
    fill: 'rgba(211,58,44,0.10)',
    stroke: '#d33a2c',
    'stroke-width': Math.max(3, c.size * 0.075),
  };
  const circle = el('circle', attrs);
  circle.setAttribute('class', 'ov-pulse');
  const tip = el('title');
  tip.textContent = `低置信格 ${sq}（待确认）`;
  circle.appendChild(tip);
  g.appendChild(circle);
}

function drawHint(g: SVGGElement, svg: SVGSVGElement, container: HTMLElement, sq: string): void {
  const c = squareCenter(container, svg, sq);
  if (!c) return;
  const circle = el('circle', {
    cx: c.x, cy: c.y, r: Math.max(3, c.size * 0.12),
    fill: 'rgba(55,65,81,0.62)',
    stroke: 'rgba(255,255,255,0.75)',
    'stroke-width': 1.2,
  });
  const tip = el('title');
  tip.textContent = `可落点 ${sq}`;
  circle.appendChild(tip);
  g.appendChild(circle);
}

function drawBox(g: SVGGElement, svg: SVGSVGElement, container: HTMLElement, sq: string, kind: ArrowKind, title: string): void {
  const c = squareCenter(container, svg, sq);
  if (!c) return;
  const st = ARROW_STYLE[kind];
  const s = c.size * 0.92;
  const rect = el('rect', {
    x: c.x - s / 2,
    y: c.y - s / 2,
    width: s,
    height: s,
    rx: c.size * 0.16,
    ry: c.size * 0.16,
    fill: st.color,
    'fill-opacity': 0.18,
    stroke: st.color,
    'stroke-opacity': 0.95,
    'stroke-width': Math.max(2, c.size * 0.055),
  });
  if (st.dash) {
    rect.setAttribute('stroke-dasharray', `${Math.max(1, c.size * 0.015).toFixed(1)} ${Math.max(4, c.size * 0.08).toFixed(1)}`);
    rect.setAttribute('stroke-linecap', 'round');
  }
  const tip = el('title');
  tip.textContent = title;
  rect.appendChild(tip);
  g.appendChild(rect);
}

/** 重绘覆盖层。几何尺寸或图元签名变化时才重绘。 */
export function renderOverlay(svg: SVGSVGElement, data: OverlayData, animate = true): void {
  const container = svg.parentElement;
  if (!container) return;
  const w = svg.clientWidth;
  const h = svg.clientHeight;
  if (!w || !h) return;
  const sig = `${w}x${h}|${JSON.stringify(data)}`;
  if (sigMap.get(svg) === sig) return;
  const changed = sigMap.has(svg);
  sigMap.set(svg, sig);
  svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
  svg.setAttribute('width', String(w));
  svg.setAttribute('height', String(h));
  const doAnim = animate && changed;
  fadeOutOld(svg, doAnim);

  const root = el('g');
  const gRings = el('g');
  const gBoxes = el('g');
  const gArrows = el('g');
  const gHints = el('g');
  const gLow = el('g');

  if (data.lastMoveTo) {
    drawRing(gRings, svg, container, data.lastMoveTo, '#e6a817', 0.085, false, `对方上一手 → ${data.lastMoveTo}`);
  }
  if (data.lastMoveFrom) {
    drawRing(gRings, svg, container, data.lastMoveFrom, '#e6a817', 0.05, true, `对方上一手 ${data.lastMoveFrom} → ${data.lastMoveTo || ''}`);
  }
  // 每个落点/起点只画最强等级的框，次选先画、首选后画（首选在上层）
  const boxKind = new Map<string, ArrowKind>();
  for (const a of data.arrows) {
    for (const sq of [a.from, a.to]) {
      const cur = boxKind.get(sq);
      if (!cur || KIND_RANK[a.kind] > KIND_RANK[cur]) boxKind.set(sq, a.kind);
    }
  }
  for (const kind of DRAW_ORDER) {
    for (const a of data.arrows) {
      if (a.kind !== kind) continue;
      const label = `${ARROW_STYLE[kind].label} ${a.from}→${a.to}`;
      for (const sq of [a.from, a.to]) {
        if (boxKind.get(sq) === kind) drawBox(gBoxes, svg, container, sq, kind, label);
      }
    }
  }
  // 次选先画、首选后画（首选在上层）
  for (const kind of DRAW_ORDER) {
    for (const a of data.arrows) {
      if (a.kind === kind) drawArrow(gArrows, svg, container, a, doAnim);
    }
  }
  for (const sq of data.hints) drawHint(gHints, svg, container, sq);
  for (const sq of data.lowConf) drawLowConf(gLow, svg, container, sq);

  root.appendChild(gRings);
  root.appendChild(gBoxes);
  root.appendChild(gHints);
  root.appendChild(gArrows);
  root.appendChild(gLow);
  svg.appendChild(root);
}

export function clearOverlay(svg: SVGSVGElement): void {
  sigMap.delete(svg);
  while (svg.firstChild) svg.removeChild(svg.firstChild);
}

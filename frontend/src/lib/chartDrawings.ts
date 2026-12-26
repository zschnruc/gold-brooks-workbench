/**
 * Hand-drawn chart tools (TradingView-style): data model, persistence and
 * pure geometry helpers shared by the chart canvas renderer and unit tests.
 *
 * A drawing anchors to bar timestamps (not indices) so it survives data
 * refreshes / replays; prices are in the instrument's quote currency.
 */
export type DrawingKind =
  | "trendline"
  | "ray"
  | "hline"
  | "vline"
  | "channel"
  | "rect"
  | "fib"
  | "text";

/** Active toolbar selection: "cursor" selects/edits, any kind places a new drawing. */
export type DrawingTool = "cursor" | DrawingKind;

export interface DrawingPoint {
  /** Bar timestamp exactly as returned by the backend (`Bar.ts`). */
  ts: string;
  price: number;
}

export interface Drawing {
  id: string;
  kind: DrawingKind;
  points: DrawingPoint[];
  color: string;
  lineWidth: number;
  /** Text label (text tool only). */
  text?: string;
  /** Parallel channel vertical price offset for the second line. */
  offset?: number;
  createdAt?: number;
}

export interface DrawingToolMeta {
  kind: DrawingKind;
  label: string;
  hint: string;
}

export const DRAWING_TOOLS: DrawingToolMeta[] = [
  { kind: "trendline", label: "趋势线", hint: "两点确定趋势线（起点 → 终点）" },
  { kind: "ray", label: "射线", hint: "两点确定起点与方向，向右延伸" },
  { kind: "hline", label: "水平线", hint: "单击确定价格，横贯图表" },
  { kind: "vline", label: "垂直线", hint: "单击确定时间，纵贯图表" },
  { kind: "channel", label: "平行通道", hint: "两点定主线，第三点确定通道宽度" },
  { kind: "rect", label: "矩形", hint: "两个对角点确定价格 / 时间区间" },
  { kind: "fib", label: "斐波那契回撤", hint: "两点定高低点，自动标注回撤位" },
  { kind: "text", label: "文字标注", hint: "单击放置文字说明" },
];

export const DRAWING_KINDS: DrawingKind[] = DRAWING_TOOLS.map((t) => t.kind);

export const DRAWING_TOOL_META: Record<DrawingKind, DrawingToolMeta> = DRAWING_TOOLS.reduce(
  (acc, t) => {
    acc[t.kind] = t;
    return acc;
  },
  {} as Record<DrawingKind, DrawingToolMeta>
);

/** TradingView-like palette (blue default, plus ink / red / green / gold / violet). */
export const DRAWING_COLORS = ["#2962FF", "#1D1B18", "#C94B3C", "#1F8A70", "#B2863B", "#7B61FF"];
export const DEFAULT_DRAWING_COLOR = DRAWING_COLORS[0];
export const DRAWING_LINE_WIDTHS = [1, 2, 3] as const;
export const DEFAULT_DRAWING_LINE_WIDTH = 2;

export const FIB_LEVELS = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1, 1.272, 1.618] as const;

export function requiredClicks(kind: DrawingKind): number {
  if (kind === "hline" || kind === "vline" || kind === "text") return 1;
  if (kind === "channel") return 3;
  return 2;
}

/** Number of draggable control points rendered for a drawing. */
export function handleCount(drawing: Pick<Drawing, "kind" | "points">): number {
  if (drawing.kind === "hline" || drawing.kind === "vline") return 0;
  if (drawing.kind === "channel") return Math.min(drawing.points.length, 2) + 1;
  return Math.min(drawing.points.length, 2);
}

/** Fibonacci retracement price between start (level 0) and end (level 1). */
export function fibLevelPrice(startPrice: number, endPrice: number, level: number): number {
  return startPrice + (endPrice - startPrice) * level;
}

/** Linear interpolation of price along the line p0 → p1 at parameter t. */
export function linePriceAt(price0: number, price1: number, t: number): number {
  return price0 + (price1 - price0) * t;
}

/**
 * Price offset of a parallel channel's second line given a third click.
 * `i0`, `i1`, `iClick` are bar indices (horizontal positions) of the two
 * base points and the third click.
 */
export function computeChannelOffset(
  price0: number,
  price1: number,
  i0: number,
  i1: number,
  clickPrice: number,
  clickIndex: number
): number {
  if (i1 === i0) return clickPrice - price0;
  const t = (clickIndex - i0) / (i1 - i0);
  return clickPrice - linePriceAt(price0, price1, t);
}

export function clampLineWidth(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_DRAWING_LINE_WIDTH;
  return Math.max(1, Math.min(3, Math.round(value)));
}

let idSeq = 0;

export function createDrawingId(): string {
  idSeq += 1;
  const rand = Math.random().toString(36).slice(2, 6);
  return `d_${Date.now().toString(36)}_${idSeq.toString(36)}_${rand}`;
}

const KIND_SET = new Set<string>(DRAWING_KINDS);
const HEX_COLOR = /^#[0-9a-fA-F]{3,8}$/;

function finiteNumber(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

function sanitizePoint(raw: unknown): DrawingPoint | null {
  if (!raw || typeof raw !== "object") return null;
  const p = raw as Record<string, unknown>;
  if (typeof p.ts !== "string" || !p.ts || !finiteNumber(p.price)) return null;
  return { ts: p.ts, price: p.price };
}

/** Validate untrusted (localStorage) data into a clean drawing list. */
export function sanitizeDrawings(raw: unknown): Drawing[] {
  if (!Array.isArray(raw)) return [];
  const out: Drawing[] = [];
  const seen = new Set<string>();
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const r = item as Record<string, unknown>;
    if (typeof r.kind !== "string" || !KIND_SET.has(r.kind)) continue;
    const kind = r.kind as DrawingKind;
    if (!Array.isArray(r.points)) continue;
    const points = r.points.map(sanitizePoint).filter((p): p is DrawingPoint => p !== null);
    if (!points.length) continue;
    const need = kind === "channel" ? 2 : requiredClicks(kind);
    if (points.length < need) continue;
    const trimmed = points.slice(0, need);
    let text: string | undefined;
    if (kind === "text") {
      if (typeof r.text !== "string") continue;
      text = r.text.trim();
      if (!text) continue;
    }
    let id = typeof r.id === "string" && r.id ? r.id : createDrawingId();
    if (seen.has(id)) id = createDrawingId();
    seen.add(id);
    const color = typeof r.color === "string" && HEX_COLOR.test(r.color) ? r.color : DEFAULT_DRAWING_COLOR;
    const lineWidth = finiteNumber(r.lineWidth) ? clampLineWidth(r.lineWidth) : DEFAULT_DRAWING_LINE_WIDTH;
    const d: Drawing = {
      id,
      kind,
      points: trimmed,
      color,
      lineWidth,
    };
    if (text !== undefined) d.text = text;
    if (kind === "channel") d.offset = finiteNumber(r.offset) ? r.offset : 0;
    if (finiteNumber(r.createdAt)) d.createdAt = r.createdAt;
    out.push(d);
  }
  return out;
}

export const DRAWINGS_KEY_PREFIX = "gold-pa-drawings-v1:";

export function drawingsStorageKey(symbol: string): string {
  return `${DRAWINGS_KEY_PREFIX}${symbol.toUpperCase()}`;
}

export function loadDrawings(symbol: string): Drawing[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(drawingsStorageKey(symbol));
    if (!raw) return [];
    return sanitizeDrawings(JSON.parse(raw));
  } catch {
    return [];
  }
}

export function saveDrawings(symbol: string, drawings: Drawing[]): void {
  if (typeof window === "undefined") return;
  try {
    const key = drawingsStorageKey(symbol);
    if (!drawings.length) {
      window.localStorage.removeItem(key);
    } else {
      window.localStorage.setItem(key, JSON.stringify(drawings));
    }
  } catch {
    // ignore storage failures (quota / privacy mode)
  }
}

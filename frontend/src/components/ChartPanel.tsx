import { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import {
  ColorType,
  CrosshairMode,
  LineStyle,
  TickMarkType,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type LineWidth,
  type Logical,
  type MouseEventParams,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";

import { round2, type TradingResult } from "../lib/replayTrading";
import type { ChartLayers } from "../lib/chartLayers";
import {
  FIB_LEVELS,
  computeChannelOffset,
  createDrawingId,
  fibLevelPrice,
  requiredClicks,
  type Drawing,
  type DrawingKind,
  type DrawingPoint,
  type DrawingTool,
} from "../lib/chartDrawings";
import type { Annotation, Bar, SwingPoint, Wedge } from "../types";
import {
  barTimeSec,
  directionCN,
  fmtClock,
  fmtMoney,
  fmtQty,
  goldSessionCN,
  fmtMonth,
  fmtMonthDay,
  fmtPercent,
  fmtPlainPrice,
  fmtPrice,
  fmtShort,
  fmtYear,
  sessionLabel,
  setupShort,
  signedMoney,
  signedPct,
  statusCN,
} from "../lib/format";

const C = {
  bg: "#FBF8F2",
  text: "#8C8374",
  grid: "#EFE8DB",
  border: "#E4DBCB",
  bull: "#C94B3C",
  bear: "#1F8A70",
  ema: "#B2863B",
  amber: "#C58A2B",
  rejected: "#9C9589",
  expired: "#B7AFA1",
  ink: "#1D1B18",
  blue: "#3B6FA1",
  swing: "#B9AD98",
  tradeSl: "#B0693C",
  tradeTp: "#3B6FA1",
  tradeOrder: "#B2863B",
};

interface Band {
  left: number;
  top: number;
  width: number;
  height: number;
}

interface OverlayLine {
  key: string;
  kind: "entry" | "stop" | "target" | "order";
  y: number;
  top: number;
  price: number;
  label: string;
  sub: string;
  tone: "long" | "short" | "sl" | "tp" | "order";
  draggable: boolean;
  orderId?: string;
}

interface OverlayState {
  separators: { x: number; label: string; key: string }[];
  risk: Band | null;
  reward: Band | null;
  tradeRisk: Band | null;
  tradeReward: Band | null;
  tradeLines: OverlayLine[];
  width: number;
  height: number;
}

interface LineDrag {
  key: string;
  kind: "stop" | "target" | "order";
  orderId?: string;
  price: number;
  y: number;
  startPrice: number;
  moved: boolean;
}

interface Props {
  bars: Bar[];
  swingHighs: SwingPoint[];
  swingLows: SwingPoint[];
  wedges: Wedge[];
  annotations: Annotation[];
  selected: Annotation | null;
  /** Paper trading state evaluated at the current replay cursor. */
  trading: TradingResult | null;
  onUpdateBracket: (patch: { stop?: number | null; target?: number | null }) => void;
  onCancelOrder: (id: string) => void;
  onModifyOrder: (id: string, price: number) => void;
  /** Which chart overlays are visible (toggled from the toolbar "显示" menu). */
  layers: ChartLayers;
  /** Hand-drawn tools (trend lines, channels, rectangles, fibonacci, text). */
  drawings: Drawing[];
  activeTool: DrawingTool;
  drawingColor: string;
  drawingLineWidth: number;
  onDrawingsChange: (next: Drawing[]) => void;
  /** Called after a drawing is placed / text committed / tool cancelled (resets to cursor). */
  onToolFinish: () => void;
  /** When filtering to Asian/US only, compress away the hidden-session whitespace. */
  compactSession: boolean;
  /** In replay mode, stepping one bar keeps the user's current zoom/pan instead of resetting the view. */
  replayActive: boolean;
  viewRequest: { mode: "recent" | "all"; token: number } | null;
  onSelectAnnotation: (id: number | null) => void;
  onBarClick: (bar: Bar) => void;
}

interface TimeMap {
  toPlot: (realSec: number) => UTCTimestamp | null;
  toReal: (plotSec: number) => number;
  barByPlot: Map<number, Bar>;
}

function markerColor(a: Annotation): string {
  if (a.status === "pending") return C.amber;
  if (a.status === "confirmed") return a.direction === "long" ? C.bull : C.bear;
  if (a.status === "rejected") return C.rejected;
  return C.expired;
}

function markerSetupShort(code: string): string {
  if (code === "WEDGE_BOTTOM") return "楔底";
  if (code === "WEDGE_TOP") return "楔顶";
  return setupShort(code);
}

function markerText(a: Annotation, isSelected: boolean): string {
  const base = `${markerSetupShort(a.setup_code)} ${a.direction === "long" ? "多" : "空"}`;
  const prefix = isSelected ? "● " : "";
  if (a.status === "rejected") return `${prefix}✕ ${base}`;
  if (a.status === "expired") return `${prefix}${base} 过期`;
  return `${prefix}${base}`;
}

function roundRectPath(ctx: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, r: number) {
  const rr = Math.min(r, w / 2, h / 2);
  ctx.beginPath();
  ctx.moveTo(x + rr, y);
  ctx.lineTo(x + w - rr, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + rr);
  ctx.lineTo(x + w, y + h - rr);
  ctx.quadraticCurveTo(x + w, y + h, x + w - rr, y + h);
  ctx.lineTo(x + rr, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - rr);
  ctx.lineTo(x, y + rr);
  ctx.quadraticCurveTo(x, y, x + rr, y);
  ctx.closePath();
}

function distToSegment(px: number, py: number, x1: number, y1: number, x2: number, y2: number): number {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const len2 = dx * dx + dy * dy;
  if (len2 === 0) return Math.hypot(px - x1, py - y1);
  let t = ((px - x1) * dx + (py - y1) * dy) / len2;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
}

function roundPrice(v: number): number {
  return Math.round(v * 100) / 100;
}

/** Money labels follow the paper-account currency (USD for gold, CNY for CN futures). */
function tradeMoney(n: number | null | undefined, currency: string | undefined): string {
  return fmtMoney(n, currency === "CNY" ? "CNY" : "USD");
}

function tradeMoneySigned(n: number | null | undefined, currency: string | undefined): string {
  return signedMoney(n, currency === "CNY" ? "CNY" : "USD");
}

export default function ChartPanel({
  bars,
  swingHighs,
  swingLows,
  wedges,
  annotations,
  selected,
  trading,
  onUpdateBracket,
  onCancelOrder,
  onModifyOrder,
  layers,
  drawings,
  activeTool,
  drawingColor,
  drawingLineWidth,
  onDrawingsChange,
  onToolFinish,
  compactSession,
  replayActive,
  viewRequest,
  onSelectAnnotation,
  onBarClick,
}: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const emaRef = useRef<ISeriesApi<"Line"> | null>(null);
  const wedgeSeriesRef = useRef<ISeriesApi<"Line">[]>([]);
  const priceLinesRef = useRef<IPriceLine[]>([]);
  const tradePriceLinesRef = useRef<IPriceLine[]>([]);
  const overlayRafRef = useRef<number | null>(null);
  const datasetKeyRef = useRef<string>("");
  const prevBarsMetaRef = useRef<{ len: number; firstTs: string; replay: boolean } | null>(null);
  const replayRightPadRef = useRef<number>(4);

  const barsRef = useRef(bars);
  barsRef.current = bars;
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const annotationsRef = useRef(annotations);
  annotationsRef.current = annotations;
  const layersRef = useRef(layers);
  layersRef.current = layers;
  const tradingRef = useRef<TradingResult | null>(trading);
  tradingRef.current = trading;
  const dragRef = useRef<LineDrag | null>(null);
  const onSelectRef = useRef(onSelectAnnotation);
  onSelectRef.current = onSelectAnnotation;
  const onBarClickRef = useRef(onBarClick);
  onBarClickRef.current = onBarClick;
  const onUpdateBracketRef = useRef(onUpdateBracket);
  onUpdateBracketRef.current = onUpdateBracket;
  const onCancelOrderRef = useRef(onCancelOrder);
  onCancelOrderRef.current = onCancelOrder;
  const onModifyOrderRef = useRef(onModifyOrder);
  onModifyOrderRef.current = onModifyOrder;
  const replayActiveRef = useRef(replayActive);
  replayActiveRef.current = replayActive;

  // In a session-only view, map the visible bars onto a continuous timeline so
  // hidden sessions do not leave huge empty gaps while keeping real timestamps
  // for axis labels, tooltips and annotations.
  const timeMap = useMemo<TimeMap>(() => {
    const plotByReal = new Map<number, number>();
    const realByPlot = new Map<number, number>();
    const barByPlot = new Map<number, Bar>();
    const anchor = bars.length ? barTimeSec(bars[0].ts) : 0;
    bars.forEach((b, i) => {
      const real = barTimeSec(b.ts);
      const plot = compactSession ? anchor + i * 300 : real;
      plotByReal.set(real, plot);
      realByPlot.set(plot, real);
      barByPlot.set(plot, b);
    });
    return {
      toPlot: (realSec: number) =>
        compactSession
          ? ((plotByReal.get(realSec) ?? null) as UTCTimestamp | null)
          : (realSec as UTCTimestamp),
      toReal: (plotSec: number) => (compactSession ? (realByPlot.get(plotSec) ?? plotSec) : plotSec),
      barByPlot,
    };
  }, [bars, compactSession]);
  const timeMapRef = useRef(timeMap);
  timeMapRef.current = timeMap;

  const [hover, setHover] = useState<{ bar: Bar; x: number; y: number } | null>(null);
  const [overlay, setOverlay] = useState<OverlayState>({
    separators: [],
    risk: null,
    reward: null,
    tradeRisk: null,
    tradeReward: null,
    tradeLines: [],
    width: 0,
    height: 0,
  });
  const [denseView, setDenseView] = useState(false);
  const [drag, setDrag] = useState<LineDrag | null>(null);
  const dragActive = drag !== null;

  // ------------------------------------------------------------------
  // Hand-drawn overlays (TradingView-style drawing tools)
  // ------------------------------------------------------------------
  const idxByTs = useMemo(() => {
    const map = new Map<string, number>();
    bars.forEach((b, i) => map.set(b.ts, i));
    return map;
  }, [bars]);
  const idxByTsRef = useRef(idxByTs);
  idxByTsRef.current = idxByTs;

  const drawingsRef = useRef(drawings);
  drawingsRef.current = drawings;
  const activeToolRef = useRef(activeTool);
  activeToolRef.current = activeTool;
  const drawingColorRef = useRef(drawingColor);
  drawingColorRef.current = drawingColor;
  const drawingLineWidthRef = useRef(drawingLineWidth);
  drawingLineWidthRef.current = drawingLineWidth;
  const onDrawingsChangeRef = useRef(onDrawingsChange);
  onDrawingsChangeRef.current = onDrawingsChange;
  const onToolFinishRef = useRef(onToolFinish);
  onToolFinishRef.current = onToolFinish;

  const [selectedDrawingId, setSelectedDrawingId] = useState<string | null>(null);
  const selectedDrawingIdRef = useRef<string | null>(null);
  selectedDrawingIdRef.current = selectedDrawingId;
  const [textDraft, setTextDraft] = useState<{ point: DrawingPoint; x: number; y: number; value: string } | null>(null);
  const textDraftRef = useRef(textDraft);
  textDraftRef.current = textDraft;

  const draftRef = useRef<{ kind: DrawingKind; points: DrawingPoint[]; hover: DrawingPoint | null } | null>(null);
  const dragDrawingRef = useRef<{
    id: string;
    mode: "move" | "handle";
    handle: { kind: "point" | "offset"; index?: number } | null;
    startPoint: DrawingPoint;
    startIdx: number;
    orig: Drawing;
    current: Drawing;
  } | null>(null);
  const drawingCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const paintRafRef = useRef<number | null>(null);

  const getStageMetrics = useCallback(() => {
    const el = containerRef.current;
    const chart = chartRef.current;
    if (!el || !chart) return null;
    const width = el.clientWidth;
    const height = el.clientHeight;
    if (width <= 0 || height <= 0) return null;
    let plotRight = width;
    let plotBottom = height;
    try {
      plotRight = Math.max(40, width - chart.priceScale("right").width());
      plotBottom = Math.max(40, height - chart.timeScale().height());
    } catch {
      // chart not fully laid out yet
    }
    return { width, height, plotRight, plotBottom };
  }, []);

  const pixelForPoint = useCallback((point: DrawingPoint): { x: number; y: number } | null => {
    const chart = chartRef.current;
    const series = candleRef.current;
    if (!chart || !series) return null;
    const idx = idxByTsRef.current.get(point.ts);
    if (idx === undefined) return null;
    const x = chart.timeScale().logicalToCoordinate(idx as unknown as Logical);
    const y = series.priceToCoordinate(point.price);
    if (x === null || y === null) return null;
    const px = Number(x);
    const py = Number(y);
    if (!Number.isFinite(px) || !Number.isFinite(py)) return null;
    return { x: px, y: py };
  }, []);

  /** Convert a client (mouse) position into a bar timestamp + price anchor. */
  const drawingPointAt = useCallback((clientX: number, clientY: number): { point: DrawingPoint; x: number; y: number } | null => {
    const el = containerRef.current;
    const chart = chartRef.current;
    const series = candleRef.current;
    if (!el || !chart || !series) return null;
    const bs = barsRef.current;
    if (!bs.length) return null;
    const rect = el.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    const logical = chart.timeScale().coordinateToLogical(x);
    if (logical === null) return null;
    const idx = Math.max(0, Math.min(bs.length - 1, Math.round(Number(logical))));
    const rawPrice = series.coordinateToPrice(y);
    if (rawPrice === null || !Number.isFinite(Number(rawPrice))) return null;
    return {
      point: { ts: bs[idx].ts, price: roundPrice(Number(rawPrice)) },
      x,
      y,
    };
  }, []);

  const handlesForDrawingPx = useCallback((d: Drawing) => {
    const out: { x: number; y: number; kind: "point" | "offset"; index?: number }[] = [];
    if (d.kind === "hline" || d.kind === "vline") return out;
    d.points.forEach((p, index) => {
      const px = pixelForPoint(p);
      if (px) out.push({ x: px.x, y: px.y, kind: "point", index });
    });
    if (d.kind === "channel" && d.points.length >= 2) {
      const px = pixelForPoint({ ts: d.points[0].ts, price: d.points[0].price + (d.offset ?? 0) });
      if (px) out.push({ x: px.x, y: px.y, kind: "offset" });
    }
    return out;
  }, [pixelForPoint]);

  const hitTestDrawing = useCallback((d: Drawing, x: number, y: number): boolean => {
    const series = candleRef.current;
    if (!series) return false;
    const tol = 6;
    if (d.kind === "hline") {
      const py = series.priceToCoordinate(d.points[0].price);
      return py !== null && Math.abs(Number(py) - y) <= tol;
    }
    if (d.kind === "vline") {
      const p = pixelForPoint(d.points[0]);
      return p !== null && Math.abs(p.x - x) <= tol;
    }
    if (d.kind === "text") {
      const p = pixelForPoint(d.points[0]);
      if (!p) return false;
      const w = (d.text?.length ?? 1) * 12 + 14;
      return x >= p.x - 2 && x <= p.x + w + 2 && y >= p.y - 2 && y <= p.y + 24;
    }
    const pts = d.points.map(pixelForPoint);
    if (pts.length < 2 || pts.some((p) => p === null)) return false;
    const p0 = pts[0] as { x: number; y: number };
    const p1 = pts[1] as { x: number; y: number };
    if (d.kind === "trendline" || d.kind === "ray") {
      return distToSegment(x, y, p0.x, p0.y, p1.x, p1.y) <= tol;
    }
    if (d.kind === "channel") {
      const off = d.offset ?? 0;
      const y0 = series.priceToCoordinate(d.points[0].price + off);
      const y1 = series.priceToCoordinate(d.points[1].price + off);
      if (y0 === null || y1 === null) return distToSegment(x, y, p0.x, p0.y, p1.x, p1.y) <= tol;
      const q0 = { x: p0.x, y: Number(y0) };
      const q1 = { x: p1.x, y: Number(y1) };
      return (
        distToSegment(x, y, p0.x, p0.y, p1.x, p1.y) <= tol ||
        distToSegment(x, y, q0.x, q0.y, q1.x, q1.y) <= tol ||
        distToSegment(x, y, p0.x, p0.y, q0.x, q0.y) <= tol ||
        distToSegment(x, y, p1.x, p1.y, q1.x, q1.y) <= tol
      );
    }
    if (d.kind === "rect") {
      const left = Math.min(p0.x, p1.x);
      const right = Math.max(p0.x, p1.x);
      const top = Math.min(p0.y, p1.y);
      const bottom = Math.max(p0.y, p1.y);
      const nearEdge = (px: number, py: number) => px >= left - tol && px <= right + tol && py >= top - tol && py <= bottom + tol;
      if (!nearEdge(x, y)) return false;
      return (
        Math.abs(x - left) <= tol ||
        Math.abs(x - right) <= tol ||
        Math.abs(y - top) <= tol ||
        Math.abs(y - bottom) <= tol ||
        (x >= left && x <= right && y >= top && y <= bottom)
      );
    }
    if (d.kind === "fib") {
      if (distToSegment(x, y, p0.x, p0.y, p1.x, p1.y) <= tol) return true;
      const xLeft = Math.min(p0.x, p1.x) - tol;
      const xRight = Math.max(p0.x, p1.x) + tol;
      if (x < xLeft || x > xRight) return false;
      for (const level of FIB_LEVELS) {
        const py = series.priceToCoordinate(fibLevelPrice(d.points[0].price, d.points[1].price, level));
        if (py !== null && Math.abs(Number(py) - y) <= tol) return true;
      }
      return false;
    }
    return false;
  }, [pixelForPoint]);

  const findDrawingAt = useCallback((x: number, y: number): Drawing | null => {
    const list = drawingsRef.current;
    for (let i = list.length - 1; i >= 0; i--) {
      if (hitTestDrawing(list[i], x, y)) return list[i];
    }
    return null;
  }, [hitTestDrawing]);

  const paintDrawings = useCallback(() => {
    const canvas = drawingCanvasRef.current;
    const el = containerRef.current;
    const chart = chartRef.current;
    const series = candleRef.current;
    if (!canvas || !el || !chart || !series) return;
    const dpr = window.devicePixelRatio || 1;
    const width = el.clientWidth;
    const height = el.clientHeight;
    if (width <= 0 || height <= 0) return;
    const bw = Math.round(width * dpr);
    const bh = Math.round(height * dpr);
    if (canvas.width !== bw) canvas.width = bw;
    if (canvas.height !== bh) canvas.height = bh;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    if (!layersRef.current.drawings) return;
    const metrics = getStageMetrics();
    if (!metrics) return;
    const plotRight = metrics.plotRight;
    const plotBottom = metrics.plotBottom;
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, 0, plotRight, plotBottom);
    ctx.clip();

    const ts = chart.timeScale();
    const toPx = (p: DrawingPoint): { x: number; y: number } | null => {
      const idx = idxByTsRef.current.get(p.ts);
      if (idx === undefined) return null;
      const x = ts.logicalToCoordinate(idx as unknown as Logical);
      if (x === null) return null;
      const y = series.priceToCoordinate(p.price);
      if (y === null) return null;
      return { x: Number(x), y: Number(y) };
    };
    const yOfPrice = (price: number): number | null => {
      const y = series.priceToCoordinate(price);
      return y === null ? null : Number(y);
    };

    const drawTag = (text: string, px: number, py: number, bg: string, align: "left" | "right" | "center" = "left") => {
      ctx.font = '600 10.5px Inter, "PingFang SC", "Microsoft YaHei", sans-serif';
      const tw = ctx.measureText(text).width;
      const w = tw + 12;
      const h = 18;
      let left = px;
      if (align === "right") left = px - w;
      else if (align === "center") left = px - w / 2;
      left = Math.max(2, Math.min(plotRight - w - 2, left));
      const top = Math.max(2, Math.min(plotBottom - h - 2, py));
      ctx.fillStyle = bg;
      roundRectPath(ctx, left, top, w, h, 4);
      ctx.fill();
      ctx.fillStyle = "#fff";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText(text, left + 6, top + h / 2 + 0.5);
    };

    const strokeSeg = (x1: number, y1: number, x2: number, y2: number, color: string, lw: number, halo: boolean) => {
      if (halo) {
        ctx.save();
        ctx.globalAlpha = 0.2;
        ctx.strokeStyle = color;
        ctx.lineWidth = lw + 6;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();
        ctx.restore();
      }
      ctx.strokeStyle = color;
      ctx.lineWidth = lw;
      ctx.lineCap = "round";
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    };

    const extendRay = (x0: number, y0: number, x1: number, y1: number) => {
      const dx = x1 - x0;
      const dy = y1 - y0;
      if (Math.abs(dx) < 1e-6 && Math.abs(dy) < 1e-6) return { x: x1, y: y1 };
      let t = Infinity;
      if (dx > 1e-6) t = Math.min(t, (plotRight - x0) / dx);
      else if (dx < -1e-6) t = Math.min(t, -x0 / dx);
      if (dy > 1e-6) t = Math.min(t, (plotBottom - y0) / dy);
      else if (dy < -1e-6) t = Math.min(t, -y0 / dy);
      if (!Number.isFinite(t) || t < 1) t = 1;
      return { x: x0 + dx * t, y: y0 + dy * t };
    };

    const drawOne = (d: Drawing, selected: boolean, preview: boolean) => {
      const color = d.color;
      const lw = d.lineWidth;
      const alpha = preview ? 0.72 : 1;
      ctx.save();
      ctx.globalAlpha = alpha;
      ctx.lineJoin = "round";

      if (d.kind === "hline") {
        const y = yOfPrice(d.points[0].price);
        if (y === null) {
          ctx.restore();
          return;
        }
        strokeSeg(0, y, plotRight, y, color, lw, selected);
        if (selected) {
          const hx = Math.max(18, Math.min(plotRight - 18, plotRight * 0.5));
          ctx.fillStyle = "#fffdf8";
          ctx.strokeStyle = color;
          ctx.lineWidth = 1.8;
          ctx.beginPath();
          ctx.arc(hx, y, 4.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
        if (!preview) drawTag(d.points[0].price.toFixed(2), plotRight - 6, y - 22, color, "right");
        ctx.restore();
        return;
      }

      if (d.kind === "vline") {
        const p = toPx(d.points[0]);
        if (!p) {
          ctx.restore();
          return;
        }
        strokeSeg(p.x, 0, p.x, plotBottom, color, lw, selected);
        if (selected) {
          ctx.fillStyle = "#fffdf8";
          ctx.strokeStyle = color;
          ctx.lineWidth = 1.8;
          ctx.beginPath();
          ctx.arc(p.x, plotBottom * 0.5, 4.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
        if (!preview) drawTag(fmtShort(d.points[0].ts), p.x + 5, plotBottom - 24, color, "left");
        ctx.restore();
        return;
      }

      if (d.kind === "text") {
        const p = toPx(d.points[0]);
        if (!p) {
          ctx.restore();
          return;
        }
        const label = d.text ?? "";
        ctx.font = '600 12px Inter, "PingFang SC", "Microsoft YaHei", sans-serif';
        const tw = ctx.measureText(label).width;
        const boxW = tw + 12;
        const boxH = 22;
        ctx.fillStyle = preview ? "rgba(255,253,248,0.72)" : "rgba(255,253,248,0.94)";
        roundRectPath(ctx, p.x, p.y, boxW, boxH, 5);
        ctx.fill();
        ctx.strokeStyle = color;
        ctx.lineWidth = selected ? 2 : 1.2;
        ctx.stroke();
        ctx.fillStyle = color;
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.fillText(label, p.x + 6, p.y + boxH / 2 + 0.5);
        ctx.restore();
        return;
      }

      const mapped = d.points.map(toPx);
      if (mapped.length < 2 || mapped.some((p) => p === null)) {
        ctx.restore();
        return;
      }
      const p0 = mapped[0] as { x: number; y: number };
      const p1 = mapped[1] as { x: number; y: number };

      if (d.kind === "trendline") {
        strokeSeg(p0.x, p0.y, p1.x, p1.y, color, lw, selected);
      } else if (d.kind === "ray") {
        const end = extendRay(p0.x, p0.y, p1.x, p1.y);
        strokeSeg(p0.x, p0.y, end.x, end.y, color, lw, selected);
      } else if (d.kind === "channel") {
        const off = d.offset ?? 0;
        const y0 = yOfPrice(d.points[0].price + off);
        const y1 = yOfPrice(d.points[1].price + off);
        if (y0 === null || y1 === null) {
          ctx.restore();
          return;
        }
        const q0 = { x: p0.x, y: Number(y0) };
        const q1 = { x: p1.x, y: Number(y1) };
        ctx.fillStyle = color;
        ctx.globalAlpha = alpha * 0.08;
        ctx.beginPath();
        ctx.moveTo(p0.x, p0.y);
        ctx.lineTo(p1.x, p1.y);
        ctx.lineTo(q1.x, q1.y);
        ctx.lineTo(q0.x, q0.y);
        ctx.closePath();
        ctx.fill();
        ctx.globalAlpha = alpha;
        strokeSeg(p0.x, p0.y, p1.x, p1.y, color, lw, selected);
        strokeSeg(q0.x, q0.y, q1.x, q1.y, color, lw, selected);
      } else if (d.kind === "rect") {
        const left = Math.min(p0.x, p1.x);
        const right = Math.max(p0.x, p1.x);
        const top = Math.min(p0.y, p1.y);
        const bottom = Math.max(p0.y, p1.y);
        ctx.fillStyle = color;
        ctx.globalAlpha = alpha * 0.1;
        ctx.fillRect(left, top, right - left, bottom - top);
        ctx.globalAlpha = alpha;
        ctx.strokeStyle = color;
        ctx.lineWidth = lw;
        if (preview) ctx.setLineDash([5, 4]);
        ctx.strokeRect(left, top, right - left, bottom - top);
        ctx.setLineDash([]);
      } else if (d.kind === "fib") {
        const xLeft = Math.min(p0.x, p1.x);
        const xRight = Math.max(p0.x, p1.x);
        ctx.strokeStyle = color;
        ctx.globalAlpha = alpha * 0.35;
        ctx.lineWidth = 1;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(p0.x, p0.y);
        ctx.lineTo(p1.x, p1.y);
        ctx.stroke();
        ctx.setLineDash([]);
        for (const level of FIB_LEVELS) {
          const price = fibLevelPrice(d.points[0].price, d.points[1].price, level);
          const y = yOfPrice(price);
          if (y === null) continue;
          const strong = level === 0 || level === 1;
          const mid = level === 0.382 || level === 0.5 || level === 0.618;
          ctx.globalAlpha = alpha * (strong ? 0.95 : mid ? 0.8 : 0.55);
          ctx.strokeStyle = color;
          ctx.lineWidth = strong || mid ? Math.max(1, lw - 0.6) : 1;
          ctx.beginPath();
          ctx.moveTo(xLeft, y);
          ctx.lineTo(xRight, y);
          ctx.stroke();
          ctx.globalAlpha = alpha;
          if (!preview) {
            const lvlText = strong ? String(level) : level.toFixed(3).replace(/0+$/, "");
            const label = `${lvlText} (${price.toFixed(2)})`;
            ctx.font = '600 10px Inter, "PingFang SC", "Microsoft YaHei", sans-serif';
            const tw = ctx.measureText(label).width;
            const tx = xRight + 6 + tw <= plotRight ? xRight + 6 : Math.max(2, xRight - tw - 6);
            ctx.fillStyle = color;
            ctx.textAlign = "left";
            ctx.textBaseline = "middle";
            ctx.fillText(label, tx, y - 1);
          }
        }
      }
      ctx.restore();
    };

    const activeDrag = dragDrawingRef.current;
    const list = activeDrag
      ? drawingsRef.current.map((d) => (d.id === activeDrag.current.id ? activeDrag.current : d))
      : drawingsRef.current;
    for (const d of list) {
      drawOne(d, d.id === selectedDrawingIdRef.current, false);
    }
    const selectedDrawing = list.find((d) => d.id === selectedDrawingIdRef.current);
    if (selectedDrawing) {
      for (const h of handlesForDrawingPx(selectedDrawing)) {
        ctx.save();
        ctx.fillStyle = "#fffdf8";
        ctx.strokeStyle = selectedDrawing.color;
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        ctx.arc(h.x, h.y, 4.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
        ctx.restore();
      }
    }

    const draft = draftRef.current;
    if (draft) {
      const color = drawingColorRef.current;
      const lw = drawingLineWidthRef.current;
      for (const p of draft.points) {
        const px = toPx(p);
        if (!px) continue;
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(px.x, px.y, 3.5, 0, Math.PI * 2);
        ctx.fill();
      }
      const hover = draft.hover;
      if (draft.kind === "channel") {
        if (hover && draft.points.length === 1) {
          drawOne({ id: "__draft", kind: "trendline", points: [draft.points[0], hover], color, lineWidth: lw }, false, true);
        } else if (hover && draft.points.length === 2) {
          const [p0, p1] = draft.points;
          const i0 = idxByTsRef.current.get(p0.ts) ?? 0;
          const i1 = idxByTsRef.current.get(p1.ts) ?? 0;
          const iH = idxByTsRef.current.get(hover.ts) ?? i1;
          const offset = computeChannelOffset(p0.price, p1.price, i0, i1, hover.price, iH);
          drawOne({ id: "__draft", kind: "channel", points: [p0, p1], offset, color, lineWidth: lw }, false, true);
        }
      } else if (hover && draft.points.length === 1) {
        drawOne({ id: "__draft", kind: draft.kind, points: [draft.points[0], hover], color, lineWidth: lw }, false, true);
      }
    }

    ctx.restore();
  }, [getStageMetrics, handlesForDrawingPx]);

  const schedulePaint = useCallback(() => {
    if (paintRafRef.current !== null) return;
    paintRafRef.current = window.requestAnimationFrame(() => {
      paintRafRef.current = null;
      paintDrawings();
    });
  }, [paintDrawings]);

  const finishDrawing = useCallback((d: Drawing) => {
    onDrawingsChangeRef.current([...drawingsRef.current, d]);
    selectedDrawingIdRef.current = d.id;
    setSelectedDrawingId(d.id);
    draftRef.current = null;
    onToolFinishRef.current();
    schedulePaint();
  }, [schedulePaint]);

  const applyDragToDrawing = useCallback((
    orig: Drawing,
    mode: "move" | "handle",
    handle: { kind: "point" | "offset"; index?: number } | null,
    startIdx: number,
    startPoint: DrawingPoint,
    curPoint: DrawingPoint
  ): Drawing => {
    const next: Drawing = { ...orig, points: orig.points.map((p) => ({ ...p })) };
    const bs = barsRef.current;
    const map = idxByTsRef.current;
    const curIdx = map.get(curPoint.ts) ?? startIdx;
    const priceDelta = roundPrice(curPoint.price - startPoint.price);
    if (mode === "handle" && handle?.kind === "offset") {
      next.offset = roundPrice((orig.offset ?? 0) + priceDelta);
      return next;
    }
    if (mode === "handle" && handle?.index !== undefined && orig.points[handle.index]) {
      const origIdx = map.get(orig.points[handle.index].ts) ?? startIdx;
      const delta = curIdx - startIdx;
      const targetIdx = Math.max(0, Math.min(bs.length - 1, origIdx + delta));
      next.points[handle.index] = {
        ts: bs[targetIdx].ts,
        price: roundPrice(orig.points[handle.index].price + priceDelta),
      };
      return next;
    }
    next.points = orig.points.map((p) => {
      const i = map.get(p.ts);
      if (i === undefined) return { ...p, price: roundPrice(p.price + priceDelta) };
      const target = Math.max(0, Math.min(bs.length - 1, i + (curIdx - startIdx)));
      return { ts: bs[target].ts, price: roundPrice(p.price + priceDelta) };
    });
    return next;
  }, []);

  const cancelTextDraft = useCallback(() => {
    if (!textDraftRef.current) return;
    setTextDraft(null);
    setSelectedDrawingId(null);
    draftRef.current = null;
    onToolFinishRef.current();
    schedulePaint();
  }, [schedulePaint]);

  const commitTextDraft = useCallback(() => {
    const td = textDraftRef.current;
    if (!td) return;
    const value = td.value.trim();
    setTextDraft(null);
    if (!value) {
      setSelectedDrawingId(null);
      draftRef.current = null;
      onToolFinishRef.current();
      schedulePaint();
      return;
    }
    finishDrawing({
      id: createDrawingId(),
      kind: "text",
      points: [td.point],
      color: drawingColorRef.current,
      lineWidth: drawingLineWidthRef.current,
      text: value,
      createdAt: Date.now(),
    });
  }, [finishDrawing, schedulePaint]);

  const handleOverlayPointerDown = useCallback((e: ReactPointerEvent<HTMLCanvasElement>) => {
    if (e.button !== 0) return;
    if (textDraftRef.current) return;
    const tool = activeToolRef.current;
    if (tool === "cursor" || !layersRef.current.drawings) return;
    const metrics = getStageMetrics();
    const el = containerRef.current;
    if (!metrics || !el) return;
    const rect = el.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    if (x > metrics.plotRight + 1 || y > metrics.plotBottom + 1) return;
    const at = drawingPointAt(e.clientX, e.clientY);
    if (!at) return;
    e.preventDefault();
    e.stopPropagation();
    const kind = tool as DrawingKind;
    const color = drawingColorRef.current;
    const lineWidth = drawingLineWidthRef.current;
    if (kind === "text") {
      draftRef.current = null;
      setSelectedDrawingId(null);
      setTextDraft({
        point: at.point,
        x: Math.max(2, Math.min(at.x, metrics.plotRight - 170)),
        y: Math.max(2, Math.min(at.y, metrics.plotBottom - 34)),
        value: "",
      });
      schedulePaint();
      return;
    }
    if (kind === "hline" || kind === "vline") {
      finishDrawing({ id: createDrawingId(), kind, points: [at.point], color, lineWidth, createdAt: Date.now() });
      return;
    }
    const current = draftRef.current;
    const pts = current && current.kind === kind ? current.points : [];
    const need = requiredClicks(kind);
    if (pts.length + 1 < need) {
      draftRef.current = { kind, points: [...pts, at.point], hover: at.point };
      setSelectedDrawingId(null);
      schedulePaint();
      return;
    }
    if (kind === "channel") {
      const [p0, p1] = pts;
      const i0 = idxByTsRef.current.get(p0.ts) ?? 0;
      const i1 = idxByTsRef.current.get(p1.ts) ?? 0;
      const iC = idxByTsRef.current.get(at.point.ts) ?? i1;
      const offset = computeChannelOffset(p0.price, p1.price, i0, i1, at.point.price, iC);
      finishDrawing({ id: createDrawingId(), kind, points: [p0, p1], offset, color, lineWidth, createdAt: Date.now() });
      return;
    }
    finishDrawing({ id: createDrawingId(), kind, points: [pts[0], at.point], color, lineWidth, createdAt: Date.now() });
  }, [drawingPointAt, finishDrawing, getStageMetrics, schedulePaint]);

  const handleOverlayPointerMove = useCallback((e: ReactPointerEvent<HTMLCanvasElement>) => {
    const draft = draftRef.current;
    if (!draft) return;
    const at = drawingPointAt(e.clientX, e.clientY);
    if (!at) return;
    draftRef.current = { ...draft, hover: at.point };
    schedulePaint();
  }, [drawingPointAt, schedulePaint]);


  const updateOverlayNow = useCallback(() => {
    const chart = chartRef.current;
    const series = candleRef.current;
    const el = containerRef.current;
    if (!chart || !series || !el) return;
    const width = el.clientWidth;
    const height = el.clientHeight;
    const ts = chart.timeScale();
    const range = ts.getVisibleLogicalRange();
    const nextDense = Boolean(range && range.to - range.from > 240);
    setDenseView((prev) => (prev === nextDense ? prev : nextDense));
    const bs = barsRef.current;
    const lv = layersRef.current;
    const seps: OverlayState["separators"] = [];
    const seen = new Set<string>();
    if (lv.sessions) {
      for (const b of bs) {
        if (seen.has(b.session_date)) continue;
        seen.add(b.session_date);
        const plotTime = timeMapRef.current.toPlot(barTimeSec(b.ts));
        if (plotTime === null) continue;
        const rawX = ts.timeToCoordinate(plotTime);
        if (rawX !== null) {
          const x = Number(rawX);
          if (x >= -10 && x <= width + 10) {
            seps.push({ x, label: sessionLabel(b.session_date), key: b.session_date });
          }
        }
      }
    }

    let risk: OverlayState["risk"] = null;
    let reward: OverlayState["reward"] = null;
    const sel = selectedRef.current;
    if (sel && lv.levels) {
      const plotTime = timeMapRef.current.toPlot(barTimeSec(sel.signal_bar_ts));
      const rawX = plotTime === null ? null : ts.timeToCoordinate(plotTime);
      const x = rawX === null ? 0 : Number(rawX);
      const left = Math.max(0, Math.min(width - 6, x));
      const right = Math.max(left, width - 74);
      const entryPrice = sel.entry_price ?? sel.entry_trigger;
      const rawYEntry = series.priceToCoordinate(entryPrice);
      const rawYStop = series.priceToCoordinate(sel.stop_price);
      const rawYT1 = series.priceToCoordinate(sel.target_1);
      const yEntry = rawYEntry === null ? null : Number(rawYEntry);
      const yStop = rawYStop === null ? null : Number(rawYStop);
      const yT1 = rawYT1 === null ? null : Number(rawYT1);
      if (yEntry !== null && yStop !== null) {
        risk = {
          left,
          width: Math.max(0, right - left),
          top: Math.min(yEntry, yStop),
          height: Math.max(0, Math.abs(yEntry - yStop)),
        };
      }
      if (yEntry !== null && yT1 !== null) {
        reward = {
          left,
          width: Math.max(0, right - left),
          top: Math.min(yEntry, yT1),
          height: Math.max(0, Math.abs(yEntry - yT1)),
        };
      }
    }

    // Paper trading overlays: position bands, entry / stop / target / order tags.
    let tradeRisk: Band | null = null;
    let tradeReward: Band | null = null;
    const tradeLines: OverlayLine[] = [];
    const tr = tradingRef.current;
    const dragNow = dragRef.current;
    if (tr && tr.last_price !== null && lv.tradeLines) {
      const yOf = (price: number): number | null => {
        const raw = series.priceToCoordinate(price);
        return raw === null ? null : Number(raw);
      };
      const right = Math.max(0, width - 70);
      const pos = tr.position;
      if (pos) {
        const stopPrice = dragNow?.kind === "stop" ? dragNow.price : pos.stop;
        const targetPrice = dragNow?.kind === "target" ? dragNow.price : pos.target;
        const entryY = yOf(pos.avg_price);

        let bandLeft = 0;
        const entryPlot = timeMapRef.current.toPlot(barTimeSec(pos.opened_bar_ts));
        const rawEntryX = entryPlot === null ? null : ts.timeToCoordinate(entryPlot);
        if (rawEntryX !== null) {
          bandLeft = Math.max(0, Math.min(width - 6, Number(rawEntryX)));
        }

        if (entryY !== null) {
          const stopY = stopPrice !== null ? yOf(stopPrice) : null;
          const targetY = targetPrice !== null ? yOf(targetPrice) : null;
          if (stopY !== null) {
            tradeRisk = {
              left: bandLeft,
              width: Math.max(0, right - bandLeft),
              top: Math.min(entryY, stopY),
              height: Math.max(0, Math.abs(entryY - stopY)),
            };
          }
          if (targetY !== null) {
            tradeReward = {
              left: bandLeft,
              width: Math.max(0, right - bandLeft),
              top: Math.min(entryY, targetY),
              height: Math.max(0, Math.abs(entryY - targetY)),
            };
          }
          tradeLines.push({
            key: "pos-entry",
            kind: "entry",
            y: entryY,
            top: 0,
            price: pos.avg_price,
            label: `${pos.side === "buy" ? "多" : "空"} ${fmtQty(pos.qty)} @ ${fmtPlainPrice(pos.avg_price)}`,
            sub: `${tradeMoneySigned(pos.unrealized_pnl, tr?.account.currency)} ${signedPct(pos.unrealized_pct)}`,
            tone: pos.side === "buy" ? "long" : "short",
            draggable: false,
          });
        }
        if (stopPrice !== null) {
          const y = yOf(stopPrice);
          if (y !== null) {
            tradeLines.push({
              key: "pos-stop",
              kind: "stop",
              y,
              top: 0,
              price: stopPrice,
              label: `止损 ${fmtPlainPrice(stopPrice)}`,
              sub: `风险 ${tradeMoney(Math.abs(pos.avg_price - stopPrice) * pos.qty, tr?.account.currency)}`,
              tone: "sl",
              draggable: true,
            });
          }
        }
        if (targetPrice !== null) {
          const y = yOf(targetPrice);
          if (y !== null) {
            tradeLines.push({
              key: "pos-target",
              kind: "target",
              y,
              top: 0,
              price: targetPrice,
              label: `止盈 ${fmtPlainPrice(targetPrice)}`,
              sub: `目标 ${tradeMoney(Math.abs(targetPrice - pos.avg_price) * pos.qty, tr?.account.currency)}`,
              tone: "tp",
              draggable: true,
            });
          }
        }
      }
      for (const o of tr.orders) {
        const preview = dragNow?.kind === "order" && dragNow.orderId === o.id;
        const price = preview ? dragNow.price : o.price;
        const y = yOf(price);
        if (y === null) continue;
        tradeLines.push({
          key: `order-${o.id}`,
          kind: "order",
          y,
          top: 0,
          price,
          label: `${o.side === "buy" ? "买" : "卖"}${o.kind === "limit" ? "限价" : "止损"} ${fmtQty(o.qty)}`,
          sub: fmtPlainPrice(price),
          tone: "order",
          draggable: true,
          orderId: o.id,
        });
      }
    }

    // Stack tags from top to bottom so nearby lines do not overlap.
    tradeLines.sort((a, b) => a.y - b.y);
    let lastTop = -Infinity;
    for (const line of tradeLines) {
      let t = Math.max(2, Math.min(height - 22, line.y - 10));
      if (t < lastTop + 22) t = lastTop + 22;
      t = Math.min(t, height - 22);
      line.top = t;
      lastTop = t;
    }

    setOverlay({ separators: seps, risk, reward, tradeRisk, tradeReward, tradeLines, width, height });
  }, []);

  const scheduleOverlay = useCallback(() => {
    if (overlayRafRef.current !== null) return;
    overlayRafRef.current = window.requestAnimationFrame(() => {
      overlayRafRef.current = null;
      updateOverlayNow();
      paintDrawings();
    });
  }, [updateOverlayNow, paintDrawings]);

  // Drag stop / target / pending-order lines directly on the chart.
  useEffect(() => {
    if (!dragActive) return;
    const onMove = (ev: PointerEvent) => {
      const chart = chartRef.current;
      const series = candleRef.current;
      const el = containerRef.current;
      if (!chart || !series || !el) return;
      const cur = dragRef.current;
      if (!cur) return;
      const rect = el.getBoundingClientRect();
      const y = Math.max(0, Math.min(rect.height, ev.clientY - rect.top));
      const raw = series.coordinateToPrice(y);
      if (raw === null) return;
      const price = Math.max(0.01, round2(Number(raw)));
      const next: LineDrag = {
        ...cur,
        price,
        y,
        moved: cur.moved || Math.abs(price - cur.startPrice) >= 0.005,
      };
      dragRef.current = next;
      setDrag(next);
      scheduleOverlay();
    };
    const onUp = () => {
      const cur = dragRef.current;
      dragRef.current = null;
      setDrag(null);
      if (cur && cur.moved && Math.abs(cur.price - cur.startPrice) >= 0.005) {
        if (cur.kind === "stop") onUpdateBracketRef.current({ stop: cur.price });
        else if (cur.kind === "target") onUpdateBracketRef.current({ target: cur.price });
        else if (cur.kind === "order" && cur.orderId) onModifyOrderRef.current(cur.orderId, cur.price);
      }
      scheduleOverlay();
    };
    const onCancel = () => {
      dragRef.current = null;
      setDrag(null);
      scheduleOverlay();
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
    };
  }, [dragActive, scheduleOverlay]);

  const startLineDrag = useCallback((e: ReactPointerEvent<HTMLDivElement>, line: OverlayLine) => {
    if (!line.draggable) return;
    if (line.kind !== "stop" && line.kind !== "target" && line.kind !== "order") return;
    e.preventDefault();
    e.stopPropagation();
    const next: LineDrag = {
      key: line.key,
      kind: line.kind,
      orderId: line.orderId,
      price: line.price,
      y: line.y,
      startPrice: line.price,
      moved: false,
    };
    dragRef.current = next;
    setDrag(next);
  }, []);

  // Drawing layer: repaint on dataset / state changes, cancel drafts on tool change,
  // handle cursor-mode selection dragging via capture listeners, and keys.
  useEffect(() => {
    schedulePaint();
  }, [drawings, activeTool, layers.drawings, selectedDrawingId, textDraft, bars, timeMap, compactSession, schedulePaint]);

  useEffect(() => {
    draftRef.current = null;
    dragDrawingRef.current = null;
    if (textDraftRef.current) setTextDraft(null);
    if (containerRef.current) containerRef.current.style.cursor = "";
    schedulePaint();
  }, [activeTool, schedulePaint]);

  useEffect(() => {
    if (!layers.drawings) {
      draftRef.current = null;
      dragDrawingRef.current = null;
      if (selectedDrawingIdRef.current) {
        selectedDrawingIdRef.current = null;
        setSelectedDrawingId(null);
      }
      if (textDraftRef.current) setTextDraft(null);
    }
    schedulePaint();
  }, [layers.drawings, schedulePaint]);

  useEffect(() => {
    if (selectedDrawingId && !drawings.some((d) => d.id === selectedDrawingId)) {
      setSelectedDrawingId(null);
    }
  }, [drawings, selectedDrawingId]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const hitAt = (clientX: number, clientY: number): { drawing: Drawing; handle: { kind: "point" | "offset"; index?: number } | null } | null => {
      const chart = chartRef.current;
      const series = candleRef.current;
      if (!chart || !series || !layersRef.current.drawings) return null;
      const rect = el.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      const metrics = getStageMetrics();
      if (metrics && (x > metrics.plotRight + 1 || y > metrics.plotBottom + 1)) return null;
      const selId = selectedDrawingIdRef.current;
      if (selId) {
        const sel = drawingsRef.current.find((d) => d.id === selId);
        if (sel) {
          for (const h of handlesForDrawingPx(sel)) {
            if (Math.hypot(h.x - x, h.y - y) <= 8) {
              return { drawing: sel, handle: { kind: h.kind, index: h.index } };
            }
          }
        }
      }
      const found = findDrawingAt(x, y);
      if (found) return { drawing: found, handle: null };
      return null;
    };

    const onDown = (ev: PointerEvent) => {
      if (ev.button !== 0) return;
      if (activeToolRef.current !== "cursor") return;
      if (!layersRef.current.drawings) return;
      if (textDraftRef.current) return;
      const hit = hitAt(ev.clientX, ev.clientY);
      if (!hit) {
        if (selectedDrawingIdRef.current) {
          selectedDrawingIdRef.current = null;
          setSelectedDrawingId(null);
          schedulePaint();
        }
        return;
      }
      const at = drawingPointAt(ev.clientX, ev.clientY);
      if (!at) return;
      ev.preventDefault();
      ev.stopPropagation();
      const target = hit.drawing;
      const startIdx = idxByTsRef.current.get(at.point.ts) ?? 0;
      const orig: Drawing = { ...target, points: target.points.map((p) => ({ ...p })) };
      dragDrawingRef.current = {
        id: target.id,
        mode: hit.handle ? "handle" : "move",
        handle: hit.handle,
        startPoint: at.point,
        startIdx,
        orig,
        current: orig,
      };
      selectedDrawingIdRef.current = target.id;
      setSelectedDrawingId(target.id);
      schedulePaint();
    };
    el.addEventListener("pointerdown", onDown, true);

    const onMove = (ev: PointerEvent) => {
      const dragNow = dragDrawingRef.current;
      if (dragNow) {
        const at = drawingPointAt(ev.clientX, ev.clientY);
        if (!at) return;
        const next = applyDragToDrawing(
          dragNow.orig,
          dragNow.mode,
          dragNow.handle,
          dragNow.startIdx,
          dragNow.startPoint,
          at.point
        );
        dragDrawingRef.current = { ...dragNow, current: next };
        schedulePaint();
        return;
      }
      if (activeToolRef.current !== "cursor" || !layersRef.current.drawings || textDraftRef.current) {
        el.style.cursor = "";
        return;
      }
      el.style.cursor = hitAt(ev.clientX, ev.clientY) ? "pointer" : "";
    };
    const onUp = () => {
      const dragNow = dragDrawingRef.current;
      if (!dragNow) return;
      dragDrawingRef.current = null;
      if (JSON.stringify(dragNow.current) !== JSON.stringify(dragNow.orig)) {
        onDrawingsChangeRef.current(drawingsRef.current.map((d) => (d.id === dragNow.id ? dragNow.current : d)));
      }
      schedulePaint();
    };
    const onCancel = () => {
      if (dragDrawingRef.current) {
        dragDrawingRef.current = null;
        schedulePaint();
      }
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onCancel);
    return () => {
      el.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onCancel);
    };
  }, [applyDragToDrawing, drawingPointAt, findDrawingAt, getStageMetrics, handlesForDrawingPx, schedulePaint]);

  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      const target = ev.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable) return;
      }
      if (ev.key === "Escape") {
        if (textDraftRef.current) {
          ev.preventDefault();
          cancelTextDraft();
          return;
        }
        if (activeToolRef.current !== "cursor") {
          ev.preventDefault();
          draftRef.current = null;
          onToolFinishRef.current();
          schedulePaint();
          return;
        }
        if (selectedDrawingIdRef.current) {
          selectedDrawingIdRef.current = null;
          setSelectedDrawingId(null);
          schedulePaint();
        }
        return;
      }
      if (ev.key === "Delete" || ev.key === "Backspace") {
        const selId = selectedDrawingIdRef.current;
        if (!selId || activeToolRef.current !== "cursor" || textDraftRef.current) return;
        const exists = drawingsRef.current.some((d) => d.id === selId);
        if (!exists) return;
        ev.preventDefault();
        selectedDrawingIdRef.current = null;
        setSelectedDrawingId(null);
        onDrawingsChangeRef.current(drawingsRef.current.filter((d) => d.id !== selId));
        schedulePaint();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [cancelTextDraft, schedulePaint]);

  // Create chart once on mount.
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = createChart(el, {
      width: el.clientWidth || 800,
      height: el.clientHeight || 480,
      layout: {
        background: { type: ColorType.Solid, color: C.bg },
        textColor: C.text,
        fontFamily:
          'Inter, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif',
        fontSize: 11,
      },
      grid: {
        vertLines: { color: C.grid, style: LineStyle.Solid },
        horzLines: { color: C.grid, style: LineStyle.Solid },
      },
      rightPriceScale: {
        borderColor: C.border,
        scaleMargins: { top: 0.12, bottom: 0.1 },
      },
      leftPriceScale: { visible: false },
      timeScale: {
        borderColor: C.border,
        timeVisible: true,
        secondsVisible: false,
        rightOffset: 4,
        barSpacing: 7,
        minBarSpacing: 2,
        tickMarkFormatter: (time: Time, tickMarkType: TickMarkType) => {
          const ms = timeMapRef.current.toReal(Number(time)) * 1000;
          if (tickMarkType === TickMarkType.Year) return fmtYear(ms);
          if (tickMarkType === TickMarkType.Month) return fmtMonth(ms);
          if (tickMarkType === TickMarkType.DayOfMonth) return fmtMonthDay(ms);
          return fmtClock(ms);
        },
      },
      localization: {
        timeFormatter: (time: Time) => fmtShort(new Date(timeMapRef.current.toReal(Number(time)) * 1000).toISOString()),
        priceFormatter: (price: number) => price.toFixed(2),
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "#C4B9A5", width: 1, style: LineStyle.Dashed, labelBackgroundColor: C.ink },
        horzLine: { color: "#C4B9A5", width: 1, style: LineStyle.Dashed, labelBackgroundColor: C.ink },
      },
      handleScroll: { mouseWheel: true, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { axisPressedMouseMove: true, mouseWheel: true, pinch: true },
    });
    chartRef.current = chart;

    const candle = chart.addCandlestickSeries({
      upColor: C.bull,
      downColor: C.bear,
      borderUpColor: C.bull,
      borderDownColor: C.bear,
      wickUpColor: C.bull,
      wickDownColor: C.bear,
      priceFormat: { type: "price", precision: 2, minMove: 0.01 },
    });
    candleRef.current = candle;

    const ema = chart.addLineSeries({
      color: C.ema,
      lineWidth: 1 as LineWidth,
      priceLineVisible: false,
      lastValueVisible: false,
      crosshairMarkerVisible: false,
    });
    emaRef.current = ema;

    const handleClick = (param: MouseEventParams) => {
      if (param.time === undefined || !param.point) return;
      const bar = timeMapRef.current.barByPlot.get(Number(param.time));
      if (!bar) return;
      onBarClickRef.current(bar);
      // In replay mode a click repositions the replay head; do not jump the view
      // to an annotation on that bar (which would fight the replay pan logic).
      if (replayActiveRef.current) return;
      const hits = annotationsRef.current.filter(
        (a) => a.signal_bar_ts === bar.ts || a.entry_bar_ts === bar.ts
      );
      if (hits.length) {
        const current = selectedRef.current;
        const chosen =
          hits.find((a) => a.id === current?.id) ||
          hits.find((a) => a.status === "pending") ||
          hits[0];
        onSelectRef.current(chosen.id);
      } else if (selectedRef.current) {
        onSelectRef.current(null);
      }
    };
    chart.subscribeClick(handleClick);

    const handleCrosshair = (param: MouseEventParams) => {
      if (param.time === undefined || !param.point || param.point.x < 0 || param.point.y < 0) {
        setHover(null);
        return;
      }
      const bar = timeMapRef.current.barByPlot.get(Number(param.time));
      if (!bar) {
        setHover(null);
        return;
      }
      setHover({ bar, x: param.point.x, y: param.point.y });
    };
    chart.subscribeCrosshairMove(handleCrosshair);

    const onRange = () => scheduleOverlay();
    chart.timeScale().subscribeVisibleLogicalRangeChange(onRange);

    const ro = new ResizeObserver(() => {
      if (!containerRef.current) return;
      const w = containerRef.current.clientWidth;
      const h = containerRef.current.clientHeight;
      if (w > 0 && h > 0) {
        chart.applyOptions({ width: w, height: h });
        scheduleOverlay();
      }
    });
    ro.observe(el);

    scheduleOverlay();

    return () => {
      ro.disconnect();
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(onRange);
      chart.unsubscribeClick(handleClick);
      chart.unsubscribeCrosshairMove(handleCrosshair);
      if (overlayRafRef.current !== null) {
        window.cancelAnimationFrame(overlayRafRef.current);
        overlayRafRef.current = null;
      }
      if (paintRafRef.current !== null) {
        window.cancelAnimationFrame(paintRafRef.current);
        paintRafRef.current = null;
      }
      chart.remove();
      chartRef.current = null;
      candleRef.current = null;
      emaRef.current = null;
      wedgeSeriesRef.current = [];
      priceLinesRef.current = [];
      tradePriceLinesRef.current = [];
    };
  }, [scheduleOverlay]);

  // Price data.
  const datasetKey = useMemo(
    () => `${bars.length}|${bars[0]?.ts ?? ""}|${bars[bars.length - 1]?.ts ?? ""}|${bars[0]?.session_date ?? ""}`,
    [bars]
  );

  useEffect(() => {
    const chart = chartRef.current;
    const candle = candleRef.current;
    const ema = emaRef.current;
    if (!chart || !candle || !ema) return;

    candle.setData(
      bars.flatMap((b) => {
        const time = timeMap.toPlot(barTimeSec(b.ts));
        return time === null
          ? []
          : [{ time, open: b.open, high: b.high, low: b.low, close: b.close }];
      })
    );
    ema.setData(
      bars.flatMap((b, i) => {
        const time = timeMap.toPlot(barTimeSec(b.ts));
        if (time === null) return [];
        const points: ({ time: UTCTimestamp; value: number } | { time: UTCTimestamp })[] = [];
        // In a compressed session view, break the EMA line at real-time jumps
        // so two separate sessions are not visually joined together.
        if (compactSession && i > 0) {
          const prevReal = barTimeSec(bars[i - 1].ts);
          if (barTimeSec(b.ts) - prevReal > 300) {
            const prevPlot = timeMap.toPlot(prevReal);
            if (prevPlot !== null && time - prevPlot > 1) {
              points.push({ time: (prevPlot + 1) as UTCTimestamp });
            }
          }
        }
        if (b.ema20 !== null && b.ema20 !== undefined) {
          points.push({ time, value: b.ema20 as number });
        }
        return points;
      })
    );

    const prevMeta = prevBarsMetaRef.current;
    const firstTs = bars[0]?.ts ?? "";
    prevBarsMetaRef.current = { len: bars.length, firstTs, replay: replayActive };

    if (datasetKeyRef.current !== datasetKey) {
      datasetKeyRef.current = datasetKey;
      // A single-bar replay step changes the dataset key (length), but must NOT
      // reset the user's zoom/pan. Keep the current logical range and only pan
      // by the minimum amount needed so the newest bar stays visible.
      const isReplayStep =
        replayActive &&
        prevMeta !== null &&
        prevMeta.replay &&
        prevMeta.firstTs === firstTs &&
        Math.abs(bars.length - prevMeta.len) === 1;
      if (isReplayStep) {
        if (bars.length > (prevMeta?.len ?? 0)) {
          const ts = chart.timeScale();
          const range = ts.getVisibleLogicalRange();
          if (range) {
            // Keep the newest bar visible with the same right padding the user
            // currently has, preserving zoom level and pan direction.
            const rightPad = Math.max(2, Math.min(range.to - (bars.length - 2), 40));
            replayRightPadRef.current = rightPad;
            const neededTo = bars.length - 1 + rightPad;
            if (neededTo > range.to) {
              const shift = neededTo - range.to;
              ts.setVisibleLogicalRange({ from: range.from + shift, to: range.to + shift });
            }
          }
        }
      } else if (replayActive) {
        // Entering replay or seeking: anchor the newest bar near the right edge
        // with a stable ~112-bar window, so stepping never rescales the chart.
        const to = bars.length - 1 + replayRightPadRef.current;
        const from = to - 112;
        chart.timeScale().setVisibleLogicalRange({ from, to });
      } else {
        const from = Math.max(0, bars.length - 112);
        chart.timeScale().setVisibleLogicalRange({ from, to: bars.length + 3 });
      }
    }
    scheduleOverlay();
  }, [bars, datasetKey, timeMap, replayActive, scheduleOverlay]);

  // EMA visibility.
  useEffect(() => {
    emaRef.current?.applyOptions({ visible: layers.ema });
  }, [layers.ema]);

  // View requests (recent / all).
  useEffect(() => {
    if (!viewRequest) return;
    const chart = chartRef.current;
    if (!chart || bars.length === 0) return;
    if (viewRequest.mode === "all") {
      chart.timeScale().fitContent();
      // After a maximize/layout change the container width may settle one
      // frame later; fit again so all K-lines truly span the full window.
      requestAnimationFrame(() => {
        chart.timeScale().fitContent();
        scheduleOverlay();
      });
    } else {
      const from = Math.max(0, bars.length - 112);
      chart.timeScale().setVisibleLogicalRange({ from, to: bars.length + 3 });
    }
    scheduleOverlay();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [viewRequest?.token]);

  // Scatter markers (annotations + selected entry marker + optional swings).
  const applyMarkers = useCallback(() => {
    const candle = candleRef.current;
    if (!candle) return;
    const markers: SeriesMarker<Time>[] = [];
    const lv = layers;

    if (lv.annotations) {
      for (const a of annotations) {
        const isSel = selected?.id === a.id;
        const compact = denseView && !isSel;
        const time = timeMap.toPlot(barTimeSec(a.signal_bar_ts));
        if (time === null) continue;
        markers.push({
          time,
          position: a.direction === "long" ? "belowBar" : "aboveBar",
          shape: a.status === "rejected" || a.status === "expired" ? "circle" : a.direction === "long" ? "arrowUp" : "arrowDown",
          color: markerColor(a),
          text: compact ? "" : markerText(a, isSel),
          size: isSel ? 1.35 : compact ? 0.55 : 0.95,
        });
      }

      if (selected) {
        const entryTime = selected.entry_bar_ts;
        if (entryTime) {
          const plot = timeMap.toPlot(barTimeSec(entryTime));
          if (plot !== null) {
            const entryPrice = selected.entry_price ?? selected.entry_trigger;
            markers.push({
              time: plot,
              position: selected.direction === "long" ? "belowBar" : "aboveBar",
              shape: selected.direction === "long" ? "arrowUp" : "arrowDown",
              color: C.ink,
              text: `入场 ${fmtPlainPrice(entryPrice)}`,
              size: 1.15,
            });
          }
        } else {
          // Not triggered yet: show a small trigger marker on the signal bar.
          const plot = timeMap.toPlot(barTimeSec(selected.signal_bar_ts));
          if (plot !== null) {
            markers.push({
              time: plot,
              position: selected.direction === "long" ? "belowBar" : "aboveBar",
              shape: "circle",
              color: C.ink,
              text: `触发 ${fmtPlainPrice(selected.entry_trigger)}`,
              size: 1.0,
            });
          }
        }
      }
    }

    // Paper trade fills: entries as arrows, exits as P&L circles.
    if (trading && lv.tradeMarks) {
      for (const f of trading.fills) {
        const plot = timeMap.toPlot(barTimeSec(f.bar_ts));
        if (plot === null) continue;
        if (f.action === "entry") {
          markers.push({
            time: plot,
            position: f.side === "buy" ? "belowBar" : "aboveBar",
            shape: f.side === "buy" ? "arrowUp" : "arrowDown",
            color: f.side === "buy" ? C.bull : C.bear,
            text: denseView ? "" : `${f.side === "buy" ? "买" : "卖"} ${fmtQty(f.qty)}`,
            size: 1.05,
          });
        } else {
          const pnl = f.pnl ?? 0;
          const label =
            f.reason === "sl"
              ? "止损"
              : f.reason === "tp"
                ? "止盈"
                : f.reason === "reverse"
                  ? "反手"
                  : f.reason === "order"
                    ? "挂单"
                    : "平仓";
          markers.push({
            time: plot,
            position: f.side === "sell" ? "aboveBar" : "belowBar",
            shape: "circle",
            color: pnl > 0 ? C.bull : pnl < 0 ? C.bear : C.text,
            text: denseView ? "" : `${label} ${tradeMoneySigned(pnl, trading.account.currency)}`,
            size: 0.95,
          });
        }
      }
    }

    if (lv.swings) {
      for (const p of swingHighs) {
        const plot = timeMap.toPlot(barTimeSec(p.ts));
        if (plot === null) continue;
        markers.push({
          time: plot,
          position: "aboveBar",
          shape: "circle",
          color: C.swing,
          text: "",
          size: 0.55,
        });
      }
      for (const p of swingLows) {
        const plot = timeMap.toPlot(barTimeSec(p.ts));
        if (plot === null) continue;
        markers.push({
          time: plot,
          position: "belowBar",
          shape: "circle",
          color: C.swing,
          text: "",
          size: 0.55,
        });
      }
    }

    markers.sort((a, b) => Number(a.time) - Number(b.time));
    candle.setMarkers(markers);
    scheduleOverlay();
  }, [annotations, selected, trading, layers, swingHighs, swingLows, denseView, timeMap, scheduleOverlay]);

  useEffect(() => {
    applyMarkers();
  }, [applyMarkers]);

  // Wedge lines as lightweight line series.
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    for (const s of wedgeSeriesRef.current) {
      try {
        chart.removeSeries(s);
      } catch {
        // series may already be removed with chart
      }
    }
    wedgeSeriesRef.current = [];
    if (!layers.wedges) return;
    for (const w of wedges) {
      if (!w.points || w.points.length < 2) continue;
      const line = chart.addLineSeries({
        color: w.type === "WEDGE_BOTTOM" ? "#B2863B" : "#A36D2C",
        lineWidth: 1 as LineWidth,
        lineStyle: LineStyle.Dashed,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
        autoscaleInfoProvider: () => null,
      });
      const pts = w.points
        .flatMap((p) => {
          const time = timeMap.toPlot(barTimeSec(p.ts));
          return time === null ? [] : [{ time, value: p.price }];
        })
        .sort((a, b) => Number(a.time) - Number(b.time));
      if (pts.length < 2) {
        chart.removeSeries(line);
        continue;
      }
      line.setData(pts);
      wedgeSeriesRef.current.push(line);
    }
    scheduleOverlay();
  }, [wedges, layers.wedges, timeMap, scheduleOverlay]);

  // Selected annotation horizontal price lines.
  useEffect(() => {
    const candle = candleRef.current;
    if (!candle) return;
    for (const line of priceLinesRef.current) {
      try {
        candle.removePriceLine(line);
      } catch {
        // ignore
      }
    }
    priceLinesRef.current = [];
    if (selected && layers.levels) {
      const dirColor = selected.direction === "long" ? C.bull : C.bear;
      const add = (price: number, title: string, color: string, style: LineStyle, width: LineWidth) => {
        const line = candle.createPriceLine({
          price,
          color,
          lineWidth: width,
          lineStyle: style,
          axisLabelVisible: true,
          title,
        });
        priceLinesRef.current.push(line);
      };
      add(selected.target_2, `T2 ${fmtPlainPrice(selected.target_2)}`, "#8AA8C2", LineStyle.Dotted, 1);
      add(selected.target_1, `T1 ${fmtPlainPrice(selected.target_1)}`, C.blue, LineStyle.Dashed, 1);
      add(selected.entry_trigger, `触发 ${fmtPlainPrice(selected.entry_trigger)}`, dirColor, LineStyle.Dotted, 1);
      if (selected.entry_price !== null && selected.entry_price !== selected.entry_trigger) {
        add(selected.entry_price, `入场 ${fmtPlainPrice(selected.entry_price)}`, C.ink, LineStyle.Solid, 2);
      }
      add(selected.stop_price, `止损 ${fmtPlainPrice(selected.stop_price)}`, "#8C8578", LineStyle.Dashed, 1);
    }
    scheduleOverlay();
  }, [selected, layers.levels, scheduleOverlay]);

  // Paper trading price lines: position entry / stop / target and working orders.
  const draggingKind = drag?.kind ?? null;
  const draggingOrderId = drag?.orderId ?? null;
  useEffect(() => {
    const candle = candleRef.current;
    if (!candle) return;
    for (const line of tradePriceLinesRef.current) {
      try {
        candle.removePriceLine(line);
      } catch {
        // ignore
      }
    }
    tradePriceLinesRef.current = [];
    if (trading && layers.tradeLines) {
      const add = (price: number, color: string, style: LineStyle, width: LineWidth, title: string) => {
        const line = candle.createPriceLine({
          price,
          color,
          lineWidth: width,
          lineStyle: style,
          axisLabelVisible: true,
          title,
        });
        tradePriceLinesRef.current.push(line);
      };
      const pos = trading.position;
      if (pos) {
        add(pos.avg_price, pos.side === "buy" ? C.bull : C.bear, LineStyle.Solid, 2, pos.side === "buy" ? "多均价" : "空均价");
        if (pos.stop !== null && draggingKind !== "stop") {
          add(pos.stop, C.tradeSl, LineStyle.Dashed, 1, "止损");
        }
        if (pos.target !== null && draggingKind !== "target") {
          add(pos.target, C.tradeTp, LineStyle.Dashed, 1, "止盈");
        }
      }
      for (const o of trading.orders) {
        if (draggingKind === "order" && draggingOrderId === o.id) continue;
        add(
          o.price,
          C.tradeOrder,
          o.kind === "limit" ? LineStyle.Dashed : LineStyle.Dotted,
          1,
          `${o.side === "buy" ? "买" : "卖"}${o.kind === "limit" ? "限价" : "止损"}`
        );
      }
    }
    scheduleOverlay();
  }, [trading, layers.tradeLines, draggingKind, draggingOrderId, scheduleOverlay]);

  useEffect(() => {
    if (!layers.tradeLines && dragRef.current) {
      dragRef.current = null;
      setDrag(null);
    }
    scheduleOverlay();
  }, [trading, layers, scheduleOverlay]);

  // Pan to selected annotation if it is outside the current viewport.
  useEffect(() => {
    if (!selected) return;
    const chart = chartRef.current;
    if (!chart) return;
    const idx = bars.findIndex((b) => b.ts === selected.signal_bar_ts);
    if (idx < 0) return;
    const range = chart.timeScale().getVisibleLogicalRange();
    const span = range ? Math.max(50, range.to - range.from) : 112;
    const outOfView = !range || idx < range.from + 4 || idx > range.to - 4;
    if (outOfView) {
      chart.timeScale().setVisibleLogicalRange({
        from: Math.max(0, idx - span * 0.58),
        to: Math.min(bars.length, idx + span * 0.42),
      });
    }
    scheduleOverlay();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selected?.id]);

  const hoverStyle = hover
    ? {
        left: Math.max(8, Math.min(hover.x + 16, (containerRef.current?.clientWidth ?? 800) - 214)),
        top: Math.max(8, Math.min(hover.y - 12, (containerRef.current?.clientHeight ?? 480) - 104)),
      }
    : undefined;

  return (
    <div className="chart-stage">
      <div className="chart-canvas" ref={containerRef} />
      <canvas
        ref={drawingCanvasRef}
        className={`drawing-canvas ${layers.drawings && activeTool !== "cursor" ? "drawing" : ""}`}
        aria-label="手动画线图层"
        onPointerDown={handleOverlayPointerDown}
        onPointerMove={handleOverlayPointerMove}
      />
      {textDraft && (
        <div className="drawing-text-wrap" style={{ left: `${textDraft.x}px`, top: `${textDraft.y}px` }}>
          <input
            className="drawing-text-input"
            type="text"
            autoFocus
            maxLength={80}
            value={textDraft.value}
            placeholder="输入文字，Enter 确认"
            aria-label="文字标注内容"
            onChange={(e) => setTextDraft((prev) => (prev ? { ...prev, value: e.target.value } : prev))}
            onPointerDown={(e) => e.stopPropagation()}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (e.key === "Enter") {
                e.preventDefault();
                commitTextDraft();
              } else if (e.key === "Escape") {
                e.preventDefault();
                cancelTextDraft();
              }
            }}
            onBlur={() => commitTextDraft()}
          />
          <span className="drawing-text-tip">Enter 确认 · Esc 取消</span>
        </div>
      )}
      <div className="chart-overlay">
        {overlay.separators.map((s) => (
          <div className="session-sep" key={s.key} style={{ left: `${s.x}px` }}>
            <span>{s.label}</span>
          </div>
        ))}
        {overlay.reward && (
          <div
            className="band band-reward"
            style={{
              left: `${overlay.reward.left}px`,
              top: `${overlay.reward.top}px`,
              width: `${overlay.reward.width}px`,
              height: `${overlay.reward.height}px`,
            }}
          />
        )}
        {overlay.risk && (
          <div
            className="band band-risk"
            style={{
              left: `${overlay.risk.left}px`,
              top: `${overlay.risk.top}px`,
              width: `${overlay.risk.width}px`,
              height: `${overlay.risk.height}px`,
            }}
          />
        )}
        {overlay.tradeReward && (
          <div
            className="band band-reward trade-band"
            style={{
              left: `${overlay.tradeReward.left}px`,
              top: `${overlay.tradeReward.top}px`,
              width: `${overlay.tradeReward.width}px`,
              height: `${overlay.tradeReward.height}px`,
            }}
          />
        )}
        {overlay.tradeRisk && (
          <div
            className="band band-risk trade-band"
            style={{
              left: `${overlay.tradeRisk.left}px`,
              top: `${overlay.tradeRisk.top}px`,
              width: `${overlay.tradeRisk.width}px`,
              height: `${overlay.tradeRisk.height}px`,
            }}
          />
        )}
        {drag && (
          <div
            className="trade-line-guide"
            style={{
              top: `${drag.y}px`,
              background: drag.kind === "stop" ? C.tradeSl : drag.kind === "target" ? C.tradeTp : C.tradeOrder,
            }}
          />
        )}
        {overlay.tradeLines.map((line) => (
          <div
            key={line.key}
            className={`trade-line-tag tone-${line.tone} ${line.draggable ? "draggable" : ""} ${
              drag?.key === line.key ? "dragging" : ""
            }`}
            style={{ top: `${line.top}px` }}
            onPointerDown={line.draggable ? (e) => startLineDrag(e, line) : undefined}
            title={line.draggable ? "按住拖动可调整价格，松开生效" : undefined}
          >
            <span className="tl-label">{line.label}</span>
            {line.sub && <span className="tl-sub">{line.sub}</span>}
            {line.kind === "order" && line.orderId && (
              <button
                type="button"
                className="tl-cancel"
                aria-label="取消挂单"
                title="取消挂单"
                onPointerDown={(e) => e.stopPropagation()}
                onClick={(e) => {
                  e.stopPropagation();
                  onCancelOrder(line.orderId as string);
                }}
              >
                ×
              </button>
            )}
          </div>
        ))}
      </div>
      {hover && activeTool === "cursor" && (
        <div className="chart-tooltip" style={hoverStyle}>
          <div className="tt-head">
            <span>{fmtShort(hover.bar.ts)}</span>
            <span className="tt-session">
              {sessionLabel(hover.bar.session_date)} · {goldSessionCN(hover.bar.gold_session)}
            </span>
          </div>
          <div className="tt-grid">
            <span>开</span><b>{fmtPrice(hover.bar.open)}</b>
            <span>高</span><b className="up">{fmtPrice(hover.bar.high)}</b>
            <span>低</span><b className="down">{fmtPrice(hover.bar.low)}</b>
            <span>收</span><b>{fmtPrice(hover.bar.close)}</b>
          </div>
          <div className="tt-foot">
            {hover.bar.ema20 !== null ? `EMA20 ${fmtPlainPrice(hover.bar.ema20)}` : "未完成 / 预热"}
            {hover.bar.bar_type_zh ? ` · ${hover.bar.bar_type_zh}` : ""}
          </div>
          <div className="tt-replay">
            {replayActive ? "回放中：点击 K 线仅作选择，需先退出回放才能重新选择起点" : "可从底部「从这根回放」开始"}
          </div>
        </div>
      )}
      <div className="chart-hint">
        <span className="hint-dot" />
        {activeTool !== "cursor"
          ? "画线中：在图表上点击放置锚点（趋势线/射线/矩形/斐波那契 2 点，平行通道 3 点，文字单击后输入），Esc 取消；完成后回光标模式，可拖动控制点修改、Delete 删除选中画线"
          : replayActive
            ? "回放中：点击 K 线仅选择信号 K 线（需先退出回放才能重新选择回放起点，避免误触）；底部 BUY/SELL 市价开仓，拖动图中止损 / 止盈 / 挂单线改价；空格播放/暂停，Esc 退出"
            : "点击 K 线查看 OHLC 并选择信号 K 线，也可从该根开始回放；点击标注标记进入审核；上方画线工具可手动画线（选中后可拖动控制点，Delete 删除）"}
        {compactSession ? " · 时段连续视图（已压缩非所选时段空白，刻度为真实北京时间）" : ""}
      </div>
    </div>
  );
}

export function annotationStatusText(a: Annotation): string {
  return `${statusCN(a.status)} · ${directionCN(a.direction)}`;
}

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
  type MouseEventParams,
  type SeriesMarker,
  type Time,
  type UTCTimestamp,
} from "lightweight-charts";

import { round2, type TradingResult } from "../lib/replayTrading";
import type { ChartLayers } from "../lib/chartLayers";
import type { Annotation, Bar, SwingPoint, Wedge } from "../types";
import {
  barTimeSec,
  directionCN,
  fmtClock,
  fmtQty,
  fmtUsd,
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
  statusCN,
  signedPct,
  signedUsd,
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
            sub: `${signedUsd(pos.unrealized_pnl)} ${signedPct(pos.unrealized_pct)}`,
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
              sub: `风险 ${fmtUsd(Math.abs(pos.avg_price - stopPrice) * pos.qty)}`,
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
              sub: `目标 ${fmtUsd(Math.abs(targetPrice - pos.avg_price) * pos.qty)}`,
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
    });
  }, [updateOverlayNow]);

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
            text: denseView ? "" : `${label} ${signedUsd(pnl)}`,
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
      {hover && (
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
            {replayActive ? "点击从这根开始逐根回放" : "可从底部「从这根回放」开始"}
          </div>
        </div>
      )}
      <div className="chart-hint">
        <span className="hint-dot" />
        {replayActive
          ? "回放中：点击任意 K 线切换回放起点；底部 BUY/SELL 市价开仓，拖动图中止损 / 止盈 / 挂单线改价；空格播放/暂停，Esc 退出"
          : "点击 K 线查看 OHLC 并选择信号 K 线，也可从该根开始回放；点击标注标记进入审核；底部「模拟交易」可随时开始模拟下单"}
        {compactSession ? " · 时段连续视图（已压缩非所选时段空白，刻度为真实北京时间）" : ""}
      </div>
    </div>
  );
}

export function annotationStatusText(a: Annotation): string {
  return `${statusCN(a.status)} · ${directionCN(a.direction)}`;
}

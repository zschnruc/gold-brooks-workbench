import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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

import type { ReplayTrade } from "../lib/replayTrade";
import type { Annotation, Bar, SwingPoint, Wedge } from "../types";
import {
  barTimeSec,
  directionCN,
  fmtClock,
  goldSessionCN,
  fmtMonth,
  fmtMonthDay,
  fmtPlainPrice,
  fmtPrice,
  fmtShort,
  fmtYear,
  sessionLabel,
  setupShort,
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
};

interface OverlayState {
  separators: { x: number; label: string; key: string }[];
  risk: { left: number; top: number; width: number; height: number } | null;
  reward: { left: number; top: number; width: number; height: number } | null;
  width: number;
}

interface Props {
  bars: Bar[];
  swingHighs: SwingPoint[];
  swingLows: SwingPoint[];
  wedges: Wedge[];
  annotations: Annotation[];
  selected: Annotation | null;
  /** Practice trades evaluated at the current replay cursor. */
  trades: ReplayTrade[];
  selectedTradeId: string | null;
  showEma: boolean;
  showSwings: boolean;
  showWedges: boolean;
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
  trades,
  selectedTradeId,
  showEma,
  showSwings,
  showWedges,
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
  const onSelectRef = useRef(onSelectAnnotation);
  onSelectRef.current = onSelectAnnotation;
  const onBarClickRef = useRef(onBarClick);
  onBarClickRef.current = onBarClick;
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
  const [overlay, setOverlay] = useState<OverlayState>({ separators: [], risk: null, reward: null, width: 0 });
  const [denseView, setDenseView] = useState(false);

  const updateOverlayNow = useCallback(() => {
    const chart = chartRef.current;
    const series = candleRef.current;
    const el = containerRef.current;
    if (!chart || !series || !el) return;
    const width = el.clientWidth;
    const ts = chart.timeScale();
    const range = ts.getVisibleLogicalRange();
    const nextDense = Boolean(range && range.to - range.from > 240);
    setDenseView((prev) => (prev === nextDense ? prev : nextDense));
    const bs = barsRef.current;
    const seps: OverlayState["separators"] = [];
    const seen = new Set<string>();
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

    let risk: OverlayState["risk"] = null;
    let reward: OverlayState["reward"] = null;
    const sel = selectedRef.current;
    if (sel) {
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
    setOverlay({ separators: seps, risk, reward, width });
  }, []);

  const scheduleOverlay = useCallback(() => {
    if (overlayRafRef.current !== null) return;
    overlayRafRef.current = window.requestAnimationFrame(() => {
      overlayRafRef.current = null;
      updateOverlayNow();
    });
  }, [updateOverlayNow]);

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
    emaRef.current?.applyOptions({ visible: showEma });
  }, [showEma]);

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

    // Practice trade entries and exits (with realized R on the exit marker).
    for (const t of trades) {
      if (t.status === "pending") continue;
      const isSel = selectedTradeId === t.id;
      const compact = denseView && !isSel;
      const entryPlot = timeMap.toPlot(barTimeSec(t.entry_bar_ts));
      if (entryPlot !== null) {
        markers.push({
          time: entryPlot,
          position: t.direction === "long" ? "belowBar" : "aboveBar",
          shape: t.direction === "long" ? "arrowUp" : "arrowDown",
          color: t.direction === "long" ? C.bull : C.bear,
          text: compact ? "" : `${isSel ? "● " : ""}${t.direction === "long" ? "多" : "空"} ${fmtPlainPrice(t.entry_price)}`,
          size: isSel ? 1.4 : 1.0,
        });
      }
      if (t.exit_bar_ts) {
        const exitPlot = timeMap.toPlot(barTimeSec(t.exit_bar_ts));
        if (exitPlot !== null) {
          const pnl = t.pnl_r ?? 0;
          markers.push({
            time: exitPlot,
            position: t.direction === "long" ? "belowBar" : "aboveBar",
            shape: "circle",
            color: pnl > 0 ? C.bull : pnl < 0 ? C.bear : C.text,
            text: compact ? "" : `${pnl >= 0 ? "+" : ""}${pnl.toFixed(2)}R`,
            size: isSel ? 1.35 : 0.95,
          });
        }
      }
    }

    if (showSwings) {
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
  }, [annotations, selected, trades, selectedTradeId, showSwings, swingHighs, swingLows, denseView, timeMap, scheduleOverlay]);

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
    if (!showWedges) return;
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
  }, [wedges, showWedges, timeMap, scheduleOverlay]);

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
    if (!selected) {
      scheduleOverlay();
      return;
    }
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

    // Price lines for open practice trades (and the selected trade if any).
    const openTrades = trades.filter((t) => t.status === "open").slice(-3);
    const shownTrades = selectedTradeId
      ? [...openTrades.filter((t) => t.id !== selectedTradeId), ...trades.filter((t) => t.id === selectedTradeId && t.status !== "pending")]
      : openTrades;
    for (const t of shownTrades) {
      const tag = t.direction === "long" ? "多" : "空";
      const tColor = t.direction === "long" ? C.bull : C.bear;
      add(t.entry_price, `${tag}入 ${fmtPlainPrice(t.entry_price)}`, tColor, LineStyle.Solid, 2);
      add(t.stop_price, `${tag}损 ${fmtPlainPrice(t.stop_price)}`, "#8C8578", LineStyle.Dashed, 1);
      add(t.target_price, `${tag}盈 ${fmtPlainPrice(t.target_price)}`, C.blue, LineStyle.Dashed, 1);
      if (t.exit_price !== null) {
        add(t.exit_price, `${tag}出 ${fmtPlainPrice(t.exit_price)}`, (t.pnl_r ?? 0) >= 0 ? C.bull : C.bear, LineStyle.Dotted, 1);
      }
    }
    scheduleOverlay();
  }, [selected, trades, selectedTradeId, scheduleOverlay]);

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
      <div className="chart-overlay" aria-hidden="true">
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
          ? "回放中：点击任意 K 线切换回放起点；用回放栏「做多 / 做空」模拟开仓并设止损止盈；空格播放/暂停，Esc 退出"
          : "点击 K 线查看 OHLC 并选择信号 K 线，也可从该根开始回放；点击标注标记进入审核"}
        {compactSession ? " · 时段连续视图（已压缩非所选时段空白，刻度为真实北京时间）" : ""}
      </div>
    </div>
  );
}

export function annotationStatusText(a: Annotation): string {
  return `${statusCN(a.status)} · ${directionCN(a.direction)}`;
}

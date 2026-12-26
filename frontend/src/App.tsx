import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ChartPanel from "./components/ChartPanel";
import QueuePanel, { sortAnnotations } from "./components/QueuePanel";
import AnnotationDetail from "./components/AnnotationDetail";
import NewAnnotationModal from "./components/NewAnnotationModal";
import ReplayBar from "./components/ReplayBar";
import TradeDock, { initialDockExpanded } from "./components/TradeDock";
import FetchRangeMenu from "./components/FetchRangeMenu";
import InstrumentMenu from "./components/InstrumentMenu";
import LayersMenu from "./components/LayersMenu";
import DrawingToolbar from "./components/DrawingToolbar";
import StatsPanel from "./components/StatsPanel";
import RulesPanel from "./components/RulesPanel";
import ContextPanel from "./components/ContextPanel";
import {
  AlertIcon,
  BookIcon,
  ChartIcon,
  CloseIcon,
  DatabaseIcon,
  DownloadIcon,
  InfoIcon,
  PlusIcon,
  RefreshIcon,
} from "./components/Icons";
import { api, ApiError, exportUrl, setActiveSymbol } from "./lib/api";
import {
  DEFAULT_DRAWING_COLOR,
  DEFAULT_DRAWING_LINE_WIDTH,
  loadDrawings,
  saveDrawings,
  type Drawing,
  type DrawingTool,
} from "./lib/chartDrawings";
import {
  barTimeSec,
  cycleClass,
  cycleShort,
  fmtDateTime,
  fmtPercent,
  fmtPrice,
  fmtShort,
  goldSessionCN,
  sessionLabel,
  setupShort,
} from "./lib/format";
import {
  evaluateTrading,
  loadTradeCommands,
  makeCommandId,
  round2,
  saveTradeCommands,
  validateEntryBracket,
  validatePendingPrice,
  validatePositionBracket,
  type PendingKind,
  type Side,
  type TradeCommand,
} from "./lib/replayTrading";
import { loadFetchRange, rangeLabel, saveFetchRange, type FetchRange } from "./lib/fetchRange";
import { loadChartLayers, saveChartLayers, type ChartLayers } from "./lib/chartLayers";
import { DEFAULT_INSTRUMENT, initialInstrument, normalizeSymbolInput, saveStoredInstrument } from "./lib/instruments";
import type {
  Annotation,
  Bar,
  DirectionFilter,
  InstrumentInfo,
  PublicConfig,
  SessionFilter,
  Stats,
  StatusFilter,
  Summary,
  Workbench,
} from "./types";

type Tab = "queue" | "stats" | "context" | "rules";
type Banner = { type: "error" | "info"; message: string } | null;
type Toast = { type: "success" | "error" | "info"; message: string } | null;

const DEFAULT_STATUS: StatusFilter = "active";
const DEFAULT_DIRECTION: DirectionFilter = "all";
const DEFAULT_SETUP = "all";
const KNOWN_SESSION_FILTERS = ["asian", "european", "us", "day", "night"];

function initialSessionFilter(): SessionFilter {
  const value = new URLSearchParams(window.location.search).get("session");
  return value && KNOWN_SESSION_FILTERS.includes(value) ? value : "all";
}

function initialReplayActive(): boolean {
  return new URLSearchParams(window.location.search).get("replay") === "1";
}

/** Optional 0-based bar index to start replay from, e.g. ?replay=1&bar=120. */
function initialReplayIndex(): number {
  const raw = new URLSearchParams(window.location.search).get("bar");
  if (raw === null) return 0;
  const n = Number(raw);
  return Number.isInteger(n) && n >= 0 ? n : 0;
}

function clearUrlBarParam(): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has("bar")) return;
  url.searchParams.delete("bar");
  window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
}

function errMsg(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return "操作失败，请稍后重试";
}

function EmptyState({
  fetching,
  fetchLabel,
  onFetch,
  onDemo,
  symbol,
  instrumentName,
  isFutures,
  providerLabel,
}: {
  fetching: boolean;
  fetchLabel: string;
  onFetch: () => void;
  onDemo: () => void;
  symbol: string;
  instrumentName: string;
  isFutures: boolean;
  providerLabel: string;
}) {
  return (
    <div className="empty-state">
      <div className="empty-copy">
        <div className="eyebrow">{symbol} · 5 MIN · AL BROOKS</div>
        <h2>
          把所选时间段的{isFutures ? `${symbol} ${instrumentName}` : "黄金"} 5 分钟图，
          <br />
          变成可审核的价格行为标注。
        </h2>
        <p>
          {isFutures ? (
            <>
              手动抓取 <strong>{symbol}</strong>（{instrumentName}）5 分钟 K 线并做规则分析，数据来自
              <strong>{providerLabel}</strong>：上期所 / 大商所 / 郑商所品种由 TradingVue 期货提供约 4000 根 K 线，未覆盖或不可用时自动回退东方财富期货、新浪期货，并持续累积到本地缓存。默认展示最近 3 个
              <strong>北京时间自然日</strong>，也可以在右上角「时间范围」选择最近 1–30 天或指定任意北京时间的起止区间（超出可用历史时会提示覆盖范围）。规则引擎按
              <code>pa_analyzer.py</code> 的逻辑识别 H/L 计数、楔形、摆动点与市场周期，并补全触发、止损与目标；你可以逐条确认、驳回、修改，或手动新增标注。
            </>
          ) : (
            <>
              手动抓取 XAUUSD 5 分钟 K 线并做规则分析。默认抓取最近 3 个<strong>北京时间自然日</strong>，也可以在右上角「时间范围」选择最近 1–30 天，或指定任意北京时间的起止区间（最长 31 天）。规则引擎按
              <code>pa_analyzer.py</code> 的逻辑识别 H/L 计数、楔形、摆动点与市场周期，并补全触发、止损与目标；你可以逐条确认、驳回、修改，或手动新增标注。
            </>
          )}
        </p>
        <div className="empty-actions">
          <button className="btn btn-primary btn-lg" onClick={onFetch} disabled={fetching}>
            <RefreshIcon size={16} className={fetching ? "spin" : ""} />
            {fetching ? "正在抓取…" : fetchLabel}
          </button>
          {!isFutures && (
            <button className="btn btn-ghost btn-lg" onClick={onDemo} disabled={fetching}>
              <DatabaseIcon size={16} /> 加载演示数据
            </button>
          )}
        </div>
        <div className="empty-steps">
          <span><i>01</i> 抓取 {isFutures ? `${providerLabel} ${symbol}` : "TradingVue X:GOLD"}</span>
          <span><i>02</i> 规则识别 H/L 与楔形</span>
          <span><i>03</i> 人工确认 · 手动新增标注</span>
        </div>
      </div>
      <div className="empty-art" aria-hidden="true">
        <div className="empty-art-card">
          <div className="art-head">
            <span className="art-dot" />
            <span>{symbol} 5M</span>
            <span className="art-live">{isFutures ? "FUTURES" : "DEMO"}</span>
          </div>
          <svg viewBox="0 0 340 220" className="art-svg">
            <defs>
              <pattern id="grid" width="34" height="28" patternUnits="userSpaceOnUse">
                <path d="M 34 0 L 0 0 0 28" fill="none" stroke="#E6DDCC" strokeWidth="0.7" />
              </pattern>
            </defs>
            <rect width="340" height="220" fill="url(#grid)" opacity="0.85" />
            <path d="M0 168 C40 162 65 140 95 145 S150 120 185 128 S245 90 285 84 S322 62 340 58" fill="none" stroke="#B2863B" strokeWidth="1.4" strokeDasharray="4 4" opacity="0.8" />
            <g strokeWidth="1.2">
              <line x1="34" y1="52" x2="34" y2="100" stroke="#C94B3C" /><rect x="28" y="58" width="12" height="30" rx="1.5" fill="#C94B3C" />
              <line x1="64" y1="42" x2="64" y2="88" stroke="#C94B3C" /><rect x="58" y="48" width="12" height="24" rx="1.5" fill="#C94B3C" />
              <line x1="94" y1="56" x2="94" y2="104" stroke="#1F8A70" /><rect x="88" y="64" width="12" height="28" rx="1.5" fill="#1F8A70" />
              <line x1="124" y1="68" x2="124" y2="112" stroke="#1F8A70" /><rect x="118" y="78" width="12" height="22" rx="1.5" fill="#1F8A70" />
              <line x1="154" y1="48" x2="154" y2="104" stroke="#C94B3C" /><rect x="148" y="62" width="12" height="32" rx="1.5" fill="#C94B3C" />
              <line x1="184" y1="38" x2="184" y2="90" stroke="#C94B3C" /><rect x="178" y="46" width="12" height="36" rx="1.5" fill="#C94B3C" />
              <line x1="214" y1="52" x2="214" y2="100" stroke="#1F8A70" /><rect x="208" y="60" width="12" height="24" rx="1.5" fill="#1F8A70" />
              <line x1="244" y1="60" x2="244" y2="112" stroke="#C94B3C" /><rect x="238" y="70" width="12" height="32" rx="1.5" fill="#C94B3C" />
              <line x1="274" y1="44" x2="274" y2="96" stroke="#C94B3C" /><rect x="268" y="54" width="12" height="34" rx="1.5" fill="#C94B3C" />
              <line x1="304" y1="30" x2="304" y2="82" stroke="#C94B3C" /><rect x="298" y="38" width="12" height="34" rx="1.5" fill="#C94B3C" />
            </g>
            <line x1="0" y1="116" x2="340" y2="116" stroke="#3B6FA1" strokeWidth="1" strokeDasharray="4 4" opacity="0.65" />
            <line x1="0" y1="152" x2="340" y2="152" stroke="#8C8578" strokeWidth="1" strokeDasharray="3 4" opacity="0.55" />
            <g>
              <rect x="130" y="122" width="72" height="24" rx="12" fill="#FBF1DF" stroke="#DFC28B" />
              <text x="166" y="138" textAnchor="middle" fontSize="11" fontWeight="700" fill="#8C5B12">H2 · 多</text>
            </g>
            <g>
              <rect x="244" y="184" width="74" height="22" rx="11" fill="#F2E6CE" stroke="#D8BD8E" />
              <text x="281" y="199" textAnchor="middle" fontSize="10" fontWeight="600" fill="#7A5A25">触发 3648.51</text>
            </g>
          </svg>
          <div className="art-foot">
            <span><i className="legend-dot pending" /> 规则待审</span>
            <span><i className="legend-dot confirmed" /> 已确认</span>
            <span><i className="legend-line gold" /> EMA20</span>
          </div>
        </div>
      </div>
    </div>
  );
}

function PriceHeader({
  summary,
  bars,
  config,
  replayMode = false,
}: {
  summary: Summary;
  bars: Bar[];
  config?: PublicConfig;
  replayMode?: boolean;
}) {
  const lastSession = summary.sessions[summary.sessions.length - 1];
  const sessionBars = bars.filter((b) => b.session_date === lastSession);
  const firstOpen = sessionBars[0]?.open ?? bars[0]?.open ?? summary.last_price ?? 0;
  const lastBar = bars[bars.length - 1];
  const lastClose = replayMode
    ? (lastBar?.close ?? firstOpen)
    : (summary.last_price ?? lastBar?.close ?? firstOpen);
  const change = lastClose - firstOpen;
  const pct = firstOpen > 0 ? change / firstOpen : 0;
  const cycle = replayMode ? (lastBar?.market_cycle ?? null) : summary.latest_market_cycle;
  const up = change >= 0;
  return (
    <div className="price-head">
      <div className="price-title-row">
        <h2 className="symbol-title">{summary.symbol}</h2>
        <span className="tf-badge">5M</span>
        <span className="symbol-sub">
          {summary.symbol_name ?? (summary.market === "cn_futures" ? "中国期货" : "现货黄金 / 美元")}
          {summary.market === "cn_futures" && summary.exchange ? ` · ${summary.exchange}` : ""}
        </span>
        {summary.market === "cn_futures" && <span className="futures-badge">{summary.provider_label ?? "TradingVue 期货"}</span>}
      </div>
      <div className="price-row">
        <span className={`last-price ${up ? "up" : "down"}`}>{fmtPrice(lastClose)}</span>
        <span className={`day-change ${up ? "up" : "down"}`}>
          {up ? "+" : ""}
          {change.toFixed(2)} ({fmtPercent(pct, 2)})
        </span>
        <span className={`cycle-badge ${cycleClass(cycle)}`} title="按最近 15 根 K 线相对 EMA20 的强弱计算">
          <i />
          {cycleShort(cycle)}
        </span>
      </div>
      {config && (
        <div className="price-meta">
          规则 {config.analyzer_version} · 触发窗口 {config.entry_valid_bars} 根 · T1 {config.target_r}R / T2 {config.target2_r}R
        </div>
      )}
    </div>
  );
}

const SOURCE_NAMES: Record<string, string> = {
  tradingvue: "TradingVue",
  tradingvue_futures: "TradingVue 期货",
  eastmoney: "东方财富",
  eastmoney_futures: "东方财富期货",
  sina_futures: "新浪期货",
  cnbc: "CNBC",
};

const FUTURES_SOURCE_LABELS: Record<string, string> = {
  tradingvue_futures: "TradingVue 期货",
  eastmoney_futures: "东方财富期货",
  sina_futures: "新浪期货",
};

function App() {
  const [wb, setWb] = useState<Workbench | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [fetching, setFetching] = useState(false);
  const [banner, setBanner] = useState<Banner>(null);
  const [tab, setTab] = useState<Tab>("queue");
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>(DEFAULT_STATUS);
  const [directionFilter, setDirectionFilter] = useState<DirectionFilter>(DEFAULT_DIRECTION);
  const [setupFilter, setSetupFilter] = useState<string>(DEFAULT_SETUP);
  const [sessionFilter, setSessionFilter] = useState<SessionFilter>(initialSessionFilter);
  const [chartLayers, setChartLayers] = useState<ChartLayers>(loadChartLayers);
  const [viewRequest, setViewRequest] = useState<{ mode: "recent" | "all"; token: number } | null>(null);
  const [chartMaximized, setChartMaximized] = useState(false);
  const [replayActive, setReplayActive] = useState(initialReplayActive);
  const [replayPlaying, setReplayPlaying] = useState(initialReplayActive);
  const [replayIndex, setReplayIndex] = useState(initialReplayIndex);
  const [replaySpeed, setReplaySpeed] = useState(1);
  const [clickedBar, setClickedBar] = useState<Bar | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [modalBar, setModalBar] = useState<Bar | null>(null);
  const [tradeCommands, setTradeCommands] = useState<TradeCommand[]>(() => loadTradeCommands(initialInstrument()));
  const [tradeExpanded, setTradeExpanded] = useState<boolean>(initialDockExpanded);
  const [fetchRange, setFetchRange] = useState<FetchRange>(loadFetchRange);
  const [activeSymbol, setActiveSymbolState] = useState<string>(() => initialInstrument());
  const [instruments, setInstruments] = useState<InstrumentInfo[]>([]);
  const [drawings, setDrawings] = useState<Drawing[]>(() => loadDrawings(initialInstrument()));
  const [activeTool, setActiveTool] = useState<DrawingTool>("cursor");
  const [drawingColor, setDrawingColor] = useState<string>(DEFAULT_DRAWING_COLOR);
  const [drawingLineWidth, setDrawingLineWidth] = useState<number>(DEFAULT_DRAWING_LINE_WIDTH);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [toast, setToast] = useState<Toast>(null);
  const [demoLoading, setDemoLoading] = useState(false);
  const toastTimer = useRef<number | null>(null);

  const showToast = useCallback((t: Toast) => {
    setToast(t);
    if (toastTimer.current) window.clearTimeout(toastTimer.current);
    if (t) toastTimer.current = window.setTimeout(() => setToast(null), t.type === "error" ? 6000 : 3400);
  }, []);

  const notify = useCallback(
    (type: "success" | "error" | "info", message: string) => showToast({ type, message }),
    [showToast]
  );

  useEffect(() => {
    saveTradeCommands(tradeCommands, activeSymbol);
  }, [tradeCommands, activeSymbol]);

  useEffect(() => {
    saveChartLayers(chartLayers);
  }, [chartLayers]);

  useEffect(() => {
    try {
      window.localStorage.setItem("gold-pa-dock-expanded", tradeExpanded ? "1" : "0");
    } catch {
      // ignore storage failures
    }
  }, [tradeExpanded]);

  /** Maximize/restore the K-line window: hides the page chrome and side panel so
   *  the chart card fills the whole viewport, then fits all visible K-lines in. */
  const toggleChartMaximized = useCallback(() => {
    const next = !chartMaximized;
    setChartMaximized(next);
    // Wait for the layout change (and the chart ResizeObserver) to apply
    // before re-fitting the visible range.
    window.setTimeout(
      () => setViewRequest({ mode: next ? "all" : "recent", token: Date.now() }),
      next ? 100 : 60
    );
  }, [chartMaximized]);

  useEffect(() => {
    if (!chartMaximized) return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (
        el &&
        (el.tagName === "INPUT" || el.tagName === "SELECT" || el.tagName === "TEXTAREA" || el.isContentEditable)
      ) {
        return;
      }
      if (e.key === "Escape" && !modalOpen) {
        setChartMaximized(false);
        window.setTimeout(() => setViewRequest({ mode: "recent", token: Date.now() }), 60);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [chartMaximized, modalOpen]);

  const reloadWorkbench = useCallback(async (keepSelected?: number | null) => {
    const data = await api.workbench();
    setWb(data);
    if (keepSelected !== undefined) {
      setSelectedId(keepSelected && data.annotations.some((a) => a.id === keepSelected) ? keepSelected : null);
    }
    return data;
  }, []);

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        setActiveSymbol(activeSymbol);
        let data: Workbench;
        try {
          data = await api.workbench();
        } catch (e) {
          // A stale/invalid ?symbol= or stored instrument falls back to gold.
          if (e instanceof ApiError && e.code === "UNKNOWN_INSTRUMENT" && activeSymbol !== DEFAULT_INSTRUMENT) {
            setActiveSymbol(DEFAULT_INSTRUMENT);
            saveStoredInstrument(DEFAULT_INSTRUMENT);
            if (alive) {
              setActiveSymbolState(DEFAULT_INSTRUMENT);
              setDrawings(loadDrawings(DEFAULT_INSTRUMENT));
              setTradeCommands(loadTradeCommands(DEFAULT_INSTRUMENT));
            }
            data = await api.workbench();
          } else {
            throw e;
          }
        }
        if (!alive) return;
        setWb(data);
      } catch (e) {
        if (!alive) return;
        setLoadError(errMsg(e));
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let alive = true;
    api
      .instruments()
      .then((res) => {
        if (alive && Array.isArray(res.instruments)) setInstruments(res.instruments);
      })
      .catch(() => {
        // catalog is only needed for the picker; the workbench still works
      });
    return () => {
      alive = false;
    };
  }, []);

  const sourceName = (src?: string) => (src && SOURCE_NAMES[src]) || "行情源";

  const afterDataLoaded = useCallback(
    (
      data: Workbench,
      opts: {
        demo?: boolean;
        cached?: boolean;
        fallback?: boolean;
        source?: string;
        futuresFallback?: boolean;
        futuresPrimaryError?: string;
        futuresPrimarySource?: string;
        eastmoneyMode?: string;
        cacheReason?: string;
        syncMode?: string;
        barsAdded?: number;
        deltaRequested?: number;
      } = {}
    ) => {
      setWb(data);
      setLoadError(null);
      setSelectedId(null);
      setClickedBar(null);
      setModalOpen(false);
      setTab("queue");
      setStatusFilter(DEFAULT_STATUS);
      setDirectionFilter(DEFAULT_DIRECTION);
      setSetupFilter(DEFAULT_SETUP);
      setViewRequest({ mode: "recent", token: Date.now() });
      setReplayActive(false);
      setReplayPlaying(false);
      setReplayIndex(0);
      const n = data.annotations.length;
      if (opts.demo) {
        setBanner({ type: "info", message: "当前加载的是合成演示数据（source=demo），仅用于体验工作台与规则标注，不代表真实黄金行情。" });
        showToast({ type: "success", message: `演示数据已加载：${data.summary.bar_count} 根 K 线，${n} 条规则标注` });
      } else if (opts.fallback) {
        const isEastmoneyFallback = opts.source === "eastmoney";
        setBanner({
          type: "info",
          message: isEastmoneyFallback
            ? "TradingVue 接口当前不可达，本次已自动改用东方财富（122.XAU）的 5 分钟 K 线，仍按北京时间自然日分析。"
            : "TradingVue 与东方财富接口当前不可达，本次已自动改用备用数据源 CNBC 现货黄金（XAU=）的 5 分钟 K 线，仍按北京时间自然日分析。",
        });
        showToast({
          type: "success",
          message: `已通过${isEastmoneyFallback ? "东方财富" : "CNBC 备用源"}抓取并分析 ${data.summary.bar_count} 根 K 线，生成 ${n} 条规则标注`,
        });
      } else if (opts.futuresFallback) {
        const used = sourceName(opts.source);
        const primary = sourceName(opts.futuresPrimarySource);
        const errorText =
          (data.ingest?.fetch_errors ?? []).filter(Boolean).join("；") || opts.futuresPrimaryError || "";
        const detail = errorText ? `（${errorText.slice(0, 220)}）` : "";
        const skipped = Boolean(
          opts.futuresPrimaryError?.startsWith("DATA_SOURCE_SKIPPED") && !opts.futuresPrimarySource?.startsWith("tradingvue")
        );
        let message: string;
        if (skipped) {
          message = `${primary}未配置 ${data.summary.symbol} 的代码，本次使用${used}抓取 ${data.summary.bar_count} 根 5 分钟 K 线并合并到本地累积库。`;
        } else if (opts.futuresPrimarySource === "tradingvue_futures" && opts.source === "sina_futures") {
          message = `TradingVue 期货与东方财富期货本次均不可用${detail}，已自动回退新浪期货抓取 ${data.summary.bar_count} 根 5 分钟 K 线并合并到本地累积库。`;
        } else if (opts.futuresPrimarySource === "tradingvue_futures") {
          message = `TradingVue 期货主源本次不可用${detail}，已自动回退${used}抓取 ${data.summary.bar_count} 根 5 分钟 K 线并合并到本地累积库。`;
        } else {
          message = `${primary}主源本次不可用${detail}，已自动回退${used}抓取 ${data.summary.bar_count} 根 5 分钟 K 线并合并到本地累积库。`;
        }
        setBanner({ type: "info", message });
        showToast({
          type: "success",
          message: `已通过${used}抓取并分析 ${data.summary.bar_count} 根 K 线，生成 ${n} 条规则标注`,
        });
      } else if (opts.cached) {
        const reason = opts.cacheReason || "network_error";
        if (reason === "up_to_date") {
          setBanner({
            type: "info",
            message: `本地已保存的 5 分钟 K 线已是最新，本次没有重复请求${sourceName(opts.source)}；下次只在新的 5 分钟 K 线收盘后才增量补齐。`,
          });
          showToast({ type: "info", message: `本地已是最新：${data.summary.bar_count} 根 K 线，${n} 条规则标注（未发起网络请求）` });
        } else {
          const localUpdated =
            typeof data.ingest?.meta?.local_updated_at === "string"
              ? fmtDateTime(data.ingest.meta.local_updated_at)
              : fmtDateTime(data.summary.fetched_at);
          setBanner({
            type: "info",
            message: `${sourceName(opts.source)}增量接口暂不可用（可能触发频控或接口异常），已继续使用本地保存的数据（本地更新于 ${localUpdated}），稍后会自动重试，不会重复抓全量。`,
          });
          showToast({ type: "info", message: `使用本地数据：${data.summary.bar_count} 根 K 线，${n} 条规则标注` });
        }
      } else if (opts.eastmoneyMode === "trends2_resampled_5m") {
        setBanner({
          type: "info",
          message: "东方财富 5 分钟 K 线直连接口本次未返回数据，已改用东方财富 1 分钟分时（trends2）聚合成 5 分钟 K 线并保存到本地，仍为东方财富行情。",
        });
        showToast({ type: "success", message: `已通过东方财富分时聚合抓取并分析 ${data.summary.bar_count} 根 K 线，生成 ${n} 条规则标注` });
      } else {
        setBanner(null);
        if (opts.syncMode === "incremental") {
          const added = opts.barsAdded ?? 0;
          showToast({
            type: "success",
            message:
              added > 0
                ? `增量更新 +${added} 根 K 线（本次仅请求最新 ${opts.deltaRequested ?? "?"} 根），当前共 ${data.summary.bar_count} 根，生成 ${n} 条规则标注`
                : `已向${sourceName(opts.source)}增量检查（最新 ${opts.deltaRequested ?? "?"} 根），暂无新 K 线，当前共 ${data.summary.bar_count} 根`,
          });
        } else {
          showToast({ type: "success", message: `已抓取并分析 ${data.summary.bar_count} 根 K 线，生成 ${n} 条规则标注` });
        }
      }
    },
    [showToast]
  );

  const handleFetchWithRange = useCallback(
    async (range: FetchRange) => {
      if (fetching) return;
      setFetching(true);
      setBanner(null);
      try {
        const data =
          range.mode === "days"
            ? await api.fetchData(range.days, false)
            : await api.fetchRange(range.start, range.end, false);
        afterDataLoaded(data, {
          cached: Boolean(data.ingest?.from_cache),
          cacheReason: typeof data.ingest?.cache_reason === "string" ? data.ingest.cache_reason : undefined,
          fallback: data.summary.source === "eastmoney" || data.summary.source === "cnbc",
          source: data.summary.source ?? undefined,
          futuresFallback: Boolean(data.ingest?.meta?.fallback_used),
          futuresPrimaryError:
            typeof data.ingest?.meta?.primary_error === "string" ? data.ingest.meta.primary_error : undefined,
          futuresPrimarySource:
            typeof data.ingest?.meta?.primary_source === "string" ? data.ingest.meta.primary_source : undefined,
          eastmoneyMode: typeof data.ingest?.meta?.fetch_mode === "string" ? data.ingest.meta.fetch_mode : undefined,
          syncMode: typeof data.ingest?.meta?.sync_mode === "string" ? data.ingest.meta.sync_mode : undefined,
          barsAdded: typeof data.ingest?.meta?.bars_added === "number" ? data.ingest.meta.bars_added : undefined,
          deltaRequested:
            typeof data.ingest?.meta?.delta_requested === "number" ? data.ingest.meta.delta_requested : undefined,
        });
      } catch (e) {
        const msg = errMsg(e);
        setBanner({ type: "error", message: msg });
        showToast({ type: "error", message: "抓取数据失败，请查看提示" });
      } finally {
        setFetching(false);
      }
    },
    [fetching, afterDataLoaded, showToast]
  );

  const handleFetch = useCallback(() => {
    void handleFetchWithRange(fetchRange);
  }, [handleFetchWithRange, fetchRange]);

  const applyFetchRange = useCallback(
    (next: FetchRange) => {
      setFetchRange(next);
      saveFetchRange(next);
      void handleFetchWithRange(next);
    },
    [handleFetchWithRange]
  );

  /** Persist manual drawings per instrument (localStorage, separate list per symbol). */
  const updateDrawings = useCallback(
    (next: Drawing[]) => {
      setDrawings(next);
      saveDrawings(activeSymbol, next);
    },
    [activeSymbol]
  );

  const finishDrawingTool = useCallback(() => setActiveTool("cursor"), []);

  const clearDrawings = useCallback(() => {
    if (!drawings.length) return;
    const ok = window.confirm(`清空 ${activeSymbol} 的全部手动画线（共 ${drawings.length} 条）？此操作不影响其他品种。`);
    if (!ok) return;
    updateDrawings([]);
    showToast({ type: "info", message: `已清空 ${activeSymbol} 的手动画线` });
  }, [activeSymbol, drawings.length, showToast, updateDrawings]);

  /** Switch the active instrument (spot gold or a Chinese futures contract). */
  const selectInstrument = useCallback(
    async (rawSymbol: string) => {
      const symbol = normalizeSymbolInput(rawSymbol);
      if (!symbol || symbol === activeSymbol || fetching || busyAction !== null) return;
      const prev = activeSymbol;
      // Persist the outgoing symbol's paper-trading commands before switching.
      saveTradeCommands(tradeCommands, prev);
      setBusyAction("instrument");
      setLoading(true);
      setBanner(null);
      setLoadError(null);
      setActiveSymbol(symbol);
      try {
        const data = await api.workbench();
        setActiveSymbolState(symbol);
        saveStoredInstrument(symbol);
        setDrawings(loadDrawings(symbol));
        setTradeCommands(loadTradeCommands(symbol));
        setActiveTool("cursor");
        setWb(data);
        const url = new URL(window.location.href);
        if (symbol === DEFAULT_INSTRUMENT) url.searchParams.delete("symbol");
        else url.searchParams.set("symbol", symbol);
        url.searchParams.delete("session");
        url.searchParams.delete("replay");
        url.searchParams.delete("bar");
        window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
        setSelectedId(null);
        setClickedBar(null);
        setReplayActive(false);
        setReplayPlaying(false);
        setReplayIndex(0);
        setModalOpen(false);
        setSessionFilter("all");
        setStatusFilter(DEFAULT_STATUS);
        setDirectionFilter(DEFAULT_DIRECTION);
        setSetupFilter(DEFAULT_SETUP);
        setTab("queue");
        setViewRequest({ mode: "recent", token: Date.now() });
        const label = data.summary.symbol_name ? `${symbol} ${data.summary.symbol_name}` : symbol;
        showToast({
          type: "info",
          message: data.has_data
            ? `已切换到 ${label}`
            : `已切换到 ${label} · 本地暂无 5 分钟 K 线，点击「抓取数据」拉取`,
        });
      } catch (e) {
        setActiveSymbol(prev);
        showToast({ type: "error", message: errMsg(e) });
      } finally {
        setLoading(false);
        setBusyAction(null);
      }
    },
    [activeSymbol, fetching, busyAction, tradeCommands, showToast]
  );

  const handleDemo = useCallback(async () => {
    if (fetching || demoLoading) return;
    setDemoLoading(true);
    setBanner(null);
    try {
      const data = await api.loadDemo();
      afterDataLoaded(data, { demo: true });
    } catch (e) {
      const msg = errMsg(e);
      setBanner({ type: "error", message: msg });
      showToast({ type: "error", message: "加载演示数据失败" });
    } finally {
      setDemoLoading(false);
    }
  }, [fetching, demoLoading, afterDataLoaded, showToast]);

  const stats: Stats | null = wb?.stats ?? null;
  const annotations = wb?.annotations ?? [];
  const bars = wb?.bars ?? [];

  const isFutures =
    (wb?.summary.market ?? (activeSymbol === DEFAULT_INSTRUMENT ? "xauusd" : "cn_futures")) === "cn_futures";
  const activeInfo = useMemo(
    () => instruments.find((i) => i.symbol === activeSymbol) ?? null,
    [instruments, activeSymbol]
  );
  const activeName =
    wb?.summary.symbol === activeSymbol
      ? wb.summary.symbol_name ?? activeInfo?.name ?? (isFutures ? "中国期货" : "现货黄金 / 美元")
      : activeInfo?.name ?? (isFutures ? "中国期货" : "现货黄金 / 美元");
  const activeProviderLabel =
    (isFutures ? FUTURES_SOURCE_LABELS[wb?.summary.source ?? ""] : undefined) ??
    activeInfo?.provider_label ??
    wb?.config?.instrument?.provider_label ??
    (isFutures ? "TradingVue 期货" : "TradingVue");
  /** Paper account currency/unit: international (spot gold) trades in USD/oz,
   *  domestic Chinese futures in CNY/lots. */
  const tradeCurrency: "USD" | "CNY" = isFutures ? "CNY" : "USD";
  const tradeQtyUnit = isFutures ? "手" : "盎司";

  const sessionKeys = useMemo(() => {
    const keys = wb?.config?.gold_sessions?.keys;
    if (Array.isArray(keys) && keys.length > 0) return keys;
    return isFutures ? ["day", "night"] : ["asian", "european", "us"];
  }, [wb?.config?.gold_sessions?.keys, isFutures]);

  const sessionCounts = useMemo(() => {
    const c: Record<string, number> = { all: bars.length };
    for (const k of sessionKeys) c[k] = 0;
    for (const b of bars) {
      const key = b.gold_session;
      if (key) c[key] = (c[key] ?? 0) + 1;
    }
    return c;
  }, [bars, sessionKeys]);

  const sessionBars = useMemo(
    () => (sessionFilter === "all" ? bars : bars.filter((b) => b.gold_session === sessionFilter)),
    [bars, sessionFilter]
  );
  const sessionBarTimes = useMemo(() => new Set(sessionBars.map((b) => b.ts)), [sessionBars]);
  const sessionAnnotations = useMemo(
    () => (sessionFilter === "all" ? annotations : annotations.filter((a) => a.gold_session === sessionFilter)),
    [annotations, sessionFilter]
  );
  const sessionSwingHighs = useMemo(
    () => (sessionFilter === "all" ? (wb?.swing_highs ?? []) : (wb?.swing_highs ?? []).filter((p) => sessionBarTimes.has(p.ts))),
    [wb?.swing_highs, sessionFilter, sessionBarTimes]
  );
  const sessionSwingLows = useMemo(
    () => (sessionFilter === "all" ? (wb?.swing_lows ?? []) : (wb?.swing_lows ?? []).filter((p) => sessionBarTimes.has(p.ts))),
    [wb?.swing_lows, sessionFilter, sessionBarTimes]
  );
  const sessionWedges = useMemo(
    () =>
      sessionFilter === "all"
        ? (wb?.wedges ?? [])
        : (wb?.wedges ?? []).filter((w) => w.points.every((p) => sessionBarTimes.has(p.ts))),
    [wb?.wedges, sessionFilter, sessionBarTimes]
  );

  // Replay reveals bars (and every derived overlay) one 5-minute bar at a time,
  // so future candles, EMA, swings, wedges and annotations are never spoiled.
  const replayCursor = Math.min(replayIndex, Math.max(0, sessionBars.length - 1));
  const replayBars = useMemo(
    () => (replayActive ? sessionBars.slice(0, replayCursor + 1) : sessionBars),
    [sessionBars, replayActive, replayCursor]
  );
  const replayCutoff = replayBars.length ? barTimeSec(replayBars[replayBars.length - 1].ts) : null;

  const replayAnnotations = useMemo(
    () =>
      replayActive && replayCutoff !== null
        ? sessionAnnotations.filter((a) => barTimeSec(a.signal_bar_ts) <= replayCutoff)
        : sessionAnnotations,
    [sessionAnnotations, replayActive, replayCutoff]
  );
  const replaySwingHighs = useMemo(
    () =>
      replayActive && replayCutoff !== null
        ? sessionSwingHighs.filter((p) => barTimeSec(p.ts) <= replayCutoff)
        : sessionSwingHighs,
    [sessionSwingHighs, replayActive, replayCutoff]
  );
  const replaySwingLows = useMemo(
    () =>
      replayActive && replayCutoff !== null
        ? sessionSwingLows.filter((p) => barTimeSec(p.ts) <= replayCutoff)
        : sessionSwingLows,
    [sessionSwingLows, replayActive, replayCutoff]
  );
  const replayWedges = useMemo(
    () =>
      replayActive && replayCutoff !== null
        ? sessionWedges
            .map((w) => ({ ...w, points: w.points.filter((p) => barTimeSec(p.ts) <= replayCutoff) }))
            .filter((w) => w.points.length >= 2)
        : sessionWedges,
    [sessionWedges, replayActive, replayCutoff]
  );

  // Paper trading is evaluated deterministically against bars up to the current
  // replay head (or all bars when not replaying), so scrubbing stays consistent.
  const tradingCursor = replayActive ? replayCursor : Math.max(0, sessionBars.length - 1);
  const trading = useMemo(
    () => evaluateTrading(tradeCommands, sessionBars, tradingCursor, { currency: tradeCurrency }),
    [tradeCommands, sessionBars, tradingCursor, tradeCurrency]
  );
  const tradeCurrentBar = sessionBars.length
    ? sessionBars[Math.min(Math.max(tradingCursor, 0), sessionBars.length - 1)]
    : null;

  const setupOptions = useMemo(() => {
    const set = new Set<string>();
    annotations.forEach((a) => set.add(a.setup_code));
    return Array.from(set).sort((a, b) => {
      const order = (s: string) => (s.startsWith("H") ? 0 : s.startsWith("L") ? 1 : s.startsWith("WEDGE") ? 2 : 3);
      return order(a) - order(b) || a.localeCompare(b);
    });
  }, [annotations]);

  const visibleAnnotations = useMemo(() => {
    let list = replayAnnotations;
    if (statusFilter === "active") list = list.filter((a) => a.status === "pending" || a.status === "confirmed");
    else if (statusFilter !== "all") list = list.filter((a) => a.status === statusFilter);
    if (directionFilter !== "all") list = list.filter((a) => a.direction === directionFilter);
    if (setupFilter !== "all") list = list.filter((a) => a.setup_code === setupFilter);
    return sortAnnotations(list);
  }, [replayAnnotations, statusFilter, directionFilter, setupFilter]);

  const selected = useMemo(
    () => visibleAnnotations.find((a) => a.id === selectedId) ?? null,
    [visibleAnnotations, selectedId]
  );

  useEffect(() => {
    if (selectedId !== null && wb?.has_data && !visibleAnnotations.some((a) => a.id === selectedId)) {
      setSelectedId(null);
    }
  }, [visibleAnnotations, selectedId, wb?.has_data]);

  const pendingAll = useMemo(() => replayAnnotations.filter((a) => a.status === "pending"), [replayAnnotations]);
  const nextPending = useMemo(() => {
    const rest = pendingAll.filter((a) => a.id !== selectedId);
    return sortAnnotations(rest)[0] ?? null;
  }, [pendingAll, selectedId]);

  const filtersActive =
    sessionFilter !== "all" ||
    statusFilter !== DEFAULT_STATUS ||
    directionFilter !== DEFAULT_DIRECTION ||
    setupFilter !== DEFAULT_SETUP;

  const handleSessionChange = (next: SessionFilter) => {
    setSessionFilter(next);
    setClickedBar(null);
    if (replayActive) {
      setReplayIndex(0);
      setReplayPlaying(false);
    }
    clearUrlBarParam();
    const url = new URL(window.location.href);
    if (next === "all") url.searchParams.delete("session");
    else url.searchParams.set("session", next);
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  };

  // Switching instruments (gold <-> futures) changes the available sessions.
  useEffect(() => {
    if (sessionFilter === "all" || sessionKeys.includes(sessionFilter)) return;
    setSessionFilter("all");
    const url = new URL(window.location.href);
    if (url.searchParams.has("session")) {
      url.searchParams.delete("session");
      window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    }
  }, [sessionFilter, sessionKeys]);

  // Keep ?replay=1&bar=N in sync so a replay view (including the paper-trading
  // state, which is replayed deterministically up to the cursor) survives reload.
  useEffect(() => {
    const url = new URL(window.location.href);
    if (replayActive) {
      url.searchParams.set("replay", "1");
      if (sessionBars.length > 0 && replayCursor > 0) url.searchParams.set("bar", String(replayCursor));
      else url.searchParams.delete("bar");
    } else {
      url.searchParams.delete("replay");
      url.searchParams.delete("bar");
    }
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }, [replayActive, replayCursor, sessionBars.length]);

  useEffect(() => {
    if (!replayActive || !replayPlaying || sessionBars.length === 0) return;
    if (replayCursor >= sessionBars.length - 1) {
      setReplayPlaying(false);
      return;
    }
    const timer = window.setTimeout(
      () => setReplayIndex(Math.min(replayCursor + 1, sessionBars.length - 1)),
      Math.max(40, Math.round(600 / replaySpeed))
    );
    return () => window.clearTimeout(timer);
  }, [replayActive, replayPlaying, replayCursor, replaySpeed, sessionBars.length]);

  const startReplay = useCallback(() => {
    clearUrlBarParam();
    setReplayIndex(0);
    setReplayPlaying(true);
    setReplayActive(true);
    setClickedBar(null);
    setSelectedId(null);
    setActiveTool("cursor");
  }, []);

  /** TradingView-style bar replay: click any candle to keep all earlier bars
   *  and start stepping forward from that exact bar. While a replay is running
   *  the user must exit it first (avoids accidental re-entry via bar clicks). */
  const replayFromBar = useCallback(
    (bar: Bar) => {
      if (replayActive) return;
      const idx = sessionBars.findIndex((b) => b.ts === bar.ts);
      if (idx < 0) return;
      setReplayIndex(idx);
      setReplayPlaying(true);
      setReplayActive(true);
      setClickedBar(bar);
      setSelectedId(null);
      setActiveTool("cursor");
    },
    [sessionBars, replayActive]
  );

  const handleBarClick = useCallback(
    (bar: Bar) => {
      // During replay a click only selects the bar (signal-bar / trade anchor);
      // starting another replay requires exiting the current one first.
      setClickedBar(bar);
    },
    []
  );

  const startReplayFromClicked = useCallback(() => {
    if (clickedBar) replayFromBar(clickedBar);
  }, [clickedBar, replayFromBar]);

  const exitReplay = useCallback(() => {
    clearUrlBarParam();
    setReplayActive(false);
    setReplayPlaying(false);
    setReplayIndex(0);
  }, []);

  const pauseReplay = useCallback(() => setReplayPlaying(false), []);

  const appendTradeCommand = useCallback((cmd: Omit<TradeCommand, "id" | "created_at">) => {
    setTradeCommands((prev) => [
      ...prev,
      { ...cmd, id: makeCommandId(), created_at: new Date().toISOString() },
    ]);
  }, []);

  /** Market orders placed outside replay automatically start replay at the
   *  clicked bar (or the first bar) so the trade can be stepped through. */
  const ensureTradingBar = useCallback((): { bar: Bar; entered: boolean } | null => {
    if (sessionBars.length === 0) return null;
    if (replayActive) {
      const idx = Math.min(replayCursor, sessionBars.length - 1);
      return { bar: sessionBars[idx], entered: false };
    }
    let idx = 0;
    if (clickedBar) {
      const found = sessionBars.findIndex((b) => b.ts === clickedBar.ts);
      if (found >= 0) idx = found;
    }
    setReplayIndex(idx);
    setReplayActive(true);
    setReplayPlaying(false);
    setSelectedId(null);
    return { bar: sessionBars[idx], entered: true };
  }, [sessionBars, replayActive, replayCursor, clickedBar]);

  /** Bar timestamp used for commands that act on the current state
   *  (close / bracket / cancel / modify). When not replaying this is the last bar. */
  const currentCommandBarTs = useCallback((): string | null => {
    if (sessionBars.length === 0) return null;
    if (replayActive) return sessionBars[Math.min(replayCursor, sessionBars.length - 1)].ts;
    return sessionBars[sessionBars.length - 1].ts;
  }, [sessionBars, replayActive, replayCursor]);

  const placeMarketOrder = useCallback(
    (side: Side, qty: number) => {
      const ctx = ensureTradingBar();
      if (!ctx) return;
      if (!(qty > 0) || !Number.isFinite(qty)) {
        showToast({ type: "error", message: "请输入有效的下单数量（大于 0）" });
        return;
      }
      setReplayPlaying(false);
      const price = ctx.bar.close;
      appendTradeCommand({
        type: "place",
        side,
        kind: "market",
        qty,
        stop: null,
        target: null,
        bar_ts: ctx.bar.ts,
      });
      showToast({
        type: "success",
        message: `${ctx.entered ? `已从 ${fmtShort(ctx.bar.ts)} 开始回放 · ` : ""}${side === "buy" ? "买入" : "卖出"} ${qty} ${tradeQtyUnit} @ ${price.toFixed(2)}`,
      });
    },
    [ensureTradingBar, appendTradeCommand, showToast, tradeQtyUnit]
  );

  const placePendingOrder = useCallback(
    (input: {
      side: Side;
      kind: PendingKind;
      qty: number;
      price: number;
      stop: number | null;
      target: number | null;
    }) => {
      if (!replayActive || sessionBars.length === 0) {
        showToast({ type: "error", message: "挂单需要处于逐根回放中：请先点击「逐根回放」或点击图表任意 K 线选择起点" });
        return;
      }
      const bar = sessionBars[Math.min(replayCursor, sessionBars.length - 1)];
      if (!(input.qty > 0) || !Number.isFinite(input.qty)) {
        showToast({ type: "error", message: "请输入有效的下单数量（大于 0）" });
        return;
      }
      const err =
        validatePendingPrice(input.side, input.kind, input.price, bar.close) ??
        validateEntryBracket(input.side, input.price, input.stop, input.target);
      if (err) {
        showToast({ type: "error", message: err });
        return;
      }
      setReplayPlaying(false);
      appendTradeCommand({
        type: "place",
        side: input.side,
        kind: input.kind,
        qty: input.qty,
        price: round2(input.price),
        stop: input.stop === null ? null : round2(input.stop),
        target: input.target === null ? null : round2(input.target),
        bar_ts: bar.ts,
      });
      showToast({
        type: "success",
        message: `已挂${input.side === "buy" ? "买入" : "卖出"}${input.kind === "limit" ? "限价" : "止损"}单 ${input.qty} ${tradeQtyUnit} @ ${input.price.toFixed(2)}`,
      });
    },
    [replayActive, sessionBars, replayCursor, appendTradeCommand, showToast, tradeQtyUnit]
  );

  const closePosition = useCallback(
    (qty: number | null) => {
      const pos = trading.position;
      const barTs = currentCommandBarTs();
      if (!pos || !barTs) return;
      const closeQty = qty === null ? pos.qty : Math.min(qty, pos.qty);
      if (!(closeQty > 0)) return;
      setReplayPlaying(false);
      appendTradeCommand({ type: "close", qty: closeQty, bar_ts: barTs });
      showToast({
        type: "success",
        message: `已按 ${(trading.last_price ?? pos.last_price).toFixed(2)} 平仓 ${closeQty} ${tradeQtyUnit}`,
      });
    },
    [trading.position, trading.last_price, currentCommandBarTs, appendTradeCommand, showToast, tradeQtyUnit]
  );

  const updateTradeBracket = useCallback(
    (patch: { stop?: number | null; target?: number | null }) => {
      const pos = trading.position;
      const barTs = currentCommandBarTs();
      if (!pos || !barTs) return;
      const current = trading.last_price ?? pos.last_price;
      const nextStop = patch.stop === undefined ? pos.stop : patch.stop;
      const nextTarget = patch.target === undefined ? pos.target : patch.target;
      const err = validatePositionBracket(pos.side, current, nextStop, nextTarget);
      if (err) {
        showToast({ type: "error", message: err });
        return;
      }
      const cmd: Omit<TradeCommand, "id" | "created_at"> = { type: "bracket", bar_ts: barTs };
      if (patch.stop !== undefined) cmd.stop = patch.stop;
      if (patch.target !== undefined) cmd.target = patch.target;
      appendTradeCommand(cmd);
      const parts: string[] = [];
      if (patch.stop !== undefined) parts.push(patch.stop === null ? "止损已移除" : `止损 ${patch.stop.toFixed(2)}`);
      if (patch.target !== undefined) parts.push(patch.target === null ? "止盈已移除" : `止盈 ${patch.target.toFixed(2)}`);
      showToast({ type: "success", message: parts.join(" · ") || "止损 / 止盈已更新" });
    },
    [trading.position, trading.last_price, currentCommandBarTs, appendTradeCommand, showToast]
  );

  const cancelOrder = useCallback(
    (id: string) => {
      const barTs = currentCommandBarTs();
      if (!barTs) return;
      setReplayPlaying(false);
      appendTradeCommand({ type: "cancel", order_id: id, bar_ts: barTs });
      showToast({ type: "info", message: "已取消挂单" });
    },
    [currentCommandBarTs, appendTradeCommand, showToast]
  );

  const modifyOrder = useCallback(
    (id: string, price: number) => {
      const order = trading.orders.find((o) => o.id === id);
      const barTs = currentCommandBarTs();
      const current = trading.last_price;
      if (!order || !barTs || current === null) return;
      const p = round2(price);
      const err = validatePendingPrice(order.side, order.kind, p, current);
      if (err) {
        showToast({ type: "error", message: err });
        return;
      }
      appendTradeCommand({ type: "modify", order_id: id, price: p, bar_ts: barTs });
      showToast({ type: "success", message: `挂单价已调整为 ${p.toFixed(2)}` });
    },
    [trading.orders, trading.last_price, currentCommandBarTs, appendTradeCommand, showToast]
  );

  const resetAccount = useCallback(() => {
    setTradeCommands([]);
    showToast({ type: "info", message: "模拟账户已重置：持仓、挂单与交易记录已清空" });
  }, [showToast]);

  const stepReplay = useCallback(
    (delta: number) => {
      setReplayPlaying(false);
      setReplayIndex((i) => Math.max(0, Math.min(sessionBars.length - 1, i + delta)));
    },
    [sessionBars.length]
  );

  const seekReplay = useCallback(
    (next: number) => {
      setReplayPlaying(false);
      setReplayIndex(Math.max(0, Math.min(sessionBars.length - 1, next)));
    },
    [sessionBars.length]
  );

  const toggleReplayPlay = useCallback(() => {
    if (replayPlaying) {
      setReplayPlaying(false);
      return;
    }
    if (replayCursor >= sessionBars.length - 1) setReplayIndex(0);
    setReplayPlaying(true);
  }, [replayPlaying, replayCursor, sessionBars.length]);

  useEffect(() => {
    if (!replayActive || modalOpen) return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (
        el &&
        (el.tagName === "INPUT" || el.tagName === "SELECT" || el.tagName === "TEXTAREA" || el.isContentEditable)
      ) {
        return;
      }
      if (e.key === "ArrowRight") {
        e.preventDefault();
        stepReplay(1);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        stepReplay(-1);
      } else if (e.code === "Space") {
        e.preventDefault();
        toggleReplayPlay();
      } else if (e.key === "Escape") {
        exitReplay();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [replayActive, modalOpen, stepReplay, toggleReplayPlay, exitReplay]);

  const resetFilters = () => {
    handleSessionChange("all");
    setStatusFilter(DEFAULT_STATUS);
    setDirectionFilter(DEFAULT_DIRECTION);
    setSetupFilter(DEFAULT_SETUP);
  };

  const lastCompleteBar = useMemo(() => {
    for (let i = replayBars.length - 1; i >= 0; i--) {
      if (replayBars[i].is_complete) return replayBars[i];
    }
    return null;
  }, [replayBars]);

  const openNewModal = () => {
    const bar = clickedBar && clickedBar.is_complete ? clickedBar : lastCompleteBar;
    if (!bar) {
      showToast({ type: "error", message: "当前没有完整 K 线，无法新增标注" });
      return;
    }
    setModalBar(bar);
    setModalOpen(true);
  };

  const handlePatch = useCallback(
    async (payload: Record<string, unknown>) => {
      if (!selected) return;
      setBusyAction("patch");
      try {
        await api.patchAnnotation(selected.id, payload);
        await reloadWorkbench(selected.id);
        if (payload.status === "confirmed") showToast({ type: "success", message: "已确认标注" });
        else if (payload.status === "rejected") showToast({ type: "success", message: "已驳回标注" });
        else if (payload.status === "pending") showToast({ type: "success", message: "已重新打开为待审核" });
        else showToast({ type: "success", message: "修改已保存" });
      } catch (e) {
        const msg = errMsg(e);
        showToast({ type: "error", message: msg });
        try {
          await reloadWorkbench(selected.id);
        } catch {
          // ignore refresh failure; original error toast remains
        }
        throw e;
      } finally {
        setBusyAction(null);
      }
    },
    [selected, reloadWorkbench, showToast]
  );

  const handleCreate = useCallback(
    async (payload: Record<string, unknown>): Promise<Annotation> => {
      setBusyAction("create");
      try {
        const ann = await api.createAnnotation(payload);
        const data = await api.workbench();
        setWb(data);
        setModalOpen(false);
        setSelectedId(ann.id);
        setTab("queue");
        setClickedBar(null);
        showToast({ type: "success", message: "手动标注已创建" });
        return ann;
      } catch (e) {
        showToast({ type: "error", message: errMsg(e) });
        throw e;
      } finally {
        setBusyAction(null);
      }
    },
    [showToast]
  );

  const handleNextPending = () => {
    if (nextPending) {
      setSelectedId(nextPending.id);
      setTab("queue");
    }
  };

  const handleSelectAnnotation = useCallback((id: number | null) => {
    setSelectedId(id);
    if (id !== null) setTab("queue");
  }, []);

  const hasData = Boolean(wb?.has_data && bars.length > 0);
  const summary = wb?.summary;

  const dateRange = summary && summary.sessions.length > 0
    ? `${summary.sessions[0]} → ${summary.sessions[summary.sessions.length - 1]}`
    : "等待数据";

  const dataSourceChip = summary?.is_demo ? (
    <span className="source-chip demo" title="合成演示数据，不代表真实行情">
      <i /> 演示数据
    </span>
  ) : summary?.source === "tradingvue" ? (
    <span className="source-chip" title="TradingVue 行情 · X:GOLD（黄金现货/美元 5 分钟 K 线；首次抓取后保存在本地，之后只增量请求缺失的最新 K 线）">
      <i /> TradingVue · X:GOLD
    </span>
  ) : summary?.source === "eastmoney" ? (
    <span className="source-chip fallback" title="TradingVue 不可达时的回退源：东方财富 122.XAU（5 分钟 K 线接口 klt=5；首次抓取后保存在本地，之后只增量请求缺失的最新 K 线）">
      <i /> 东方财富 · 122.XAU
    </span>
  ) : summary?.source === "cnbc" ? (
    <span className="source-chip fallback" title="TradingVue 与东方财富均不可达时的最后备用源：CNBC 现货黄金 XAU= 5 分钟 K 线">
      <i /> CNBC 备用源 · XAU=
    </span>
  ) : summary?.source === "tradingvue_futures" ? (
    <span
      className="source-chip futures"
      title={`TradingVue 期货 ${summary.symbol} 5 分钟 K 线（mkt.tradingvue.com /v1/{shfe|dce|zce}/other/spechisperiodkline，主连代码 {品种}666，单次约 4000 根）；数据保存在本地并持续累积，不可用时自动回退东方财富期货、新浪期货`}
    >
      <i /> TradingVue 期货 · {summary.symbol}
    </span>
  ) : summary?.source === "eastmoney_futures" ? (
    <span
      className="source-chip futures fallback"
      title={`东方财富期货 ${summary.symbol} 5 分钟 K 线（push2his kline/get klt=5，单次约 4000 根；TradingVue 期货未覆盖该品种或本次不可用时的备用源）；数据保存在本地并持续累积，不可用时自动回退新浪期货`}
    >
      <i /> 东方财富期货 · {summary.symbol}
    </span>
  ) : summary?.source === "sina_futures" ? (
    <span
      className="source-chip futures fallback"
      title={`新浪期货 ${summary.symbol} 5 分钟 K 线（InnerFuturesNewService.getFewMinLine；TradingVue 期货与东方财富期货均不可用时的备用源）；数据保存在本地并持续累积`}
    >
      <i /> 新浪期货 · {summary.symbol}
    </span>
  ) : null;

  return (
    <div className={`app-shell${chartMaximized ? " chart-maximized" : ""}`}>
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            <svg viewBox="0 0 40 40" width="36" height="36">
              <rect width="40" height="40" rx="11" fill="#1D1B18" />
              <path d="M11 24V15M11 10v3M11 26v4" stroke="#D3AE6C" strokeWidth="2" strokeLinecap="round" />
              <rect x="8" y="15" width="6" height="9" rx="1.5" fill="#D3AE6C" />
              <path d="M20 29V18M20 12v3M20 31v2" stroke="#D3AE6C" strokeWidth="2" strokeLinecap="round" />
              <rect x="17" y="18" width="6" height="11" rx="1.5" fill="#D3AE6C" />
              <path d="M29 22V11M29 7v2M29 24v4" stroke="#F4E7CD" strokeWidth="2" strokeLinecap="round" />
              <rect x="26" y="11" width="6" height="11" rx="1.5" fill="#F4E7CD" />
            </svg>
          </div>
          <div className="brand-text">
            <div className="brand-name">GOLD PA</div>
            <div className="brand-sub">黄金 5 分钟 · 价格行为工作台</div>
          </div>
        </div>

        <div className="topbar-center">
          <InstrumentMenu
            value={activeSymbol}
            instruments={instruments}
            activeInfo={activeInfo}
            busy={loading || fetching || busyAction !== null}
            onSelect={selectInstrument}
          />
          {hasData && summary ? (
            <>
              <div className="date-chip">
                <span className="date-dot" />
                <b>{summary.sessions[summary.sessions.length - 1]}</b>
                <span className="date-range">
                  {summary.range_mode === "custom"
                    ? `自定义区间 · ${summary.sessions.length} 个交易日`
                    : `前 ${summary.sessions.length} 个交易日`}
                </span>
                <span className="date-full" title={`${summary.sessions[0]} → ${summary.sessions[summary.sessions.length - 1]}`}>
                  {dateRange}
                </span>
              </div>
              {dataSourceChip}
              <span className="top-bars">{summary.bar_count} 根 5M</span>
            </>
          ) : (
            <span className="top-empty-hint">等待数据 · {activeSymbol} · {rangeLabel(fetchRange)} · 5 分钟</span>
          )}
        </div>

        <div className="topbar-actions">
          <FetchRangeMenu value={fetchRange} busy={fetching} onApply={applyFetchRange} />
          <button
            className="btn btn-primary"
            onClick={handleFetch}
            disabled={fetching}
            title={
              fetchRange.mode === "days"
                ? isFutures
                  ? `手动刷新：按「${rangeLabel(fetchRange)}」向 TradingVue 期货（未覆盖或不可用时依次回退东方财富期货、新浪期货）抓取 ${activeSymbol} 5 分钟 K 线并重新分析；数据保存在本地持续累积（不自动轮询、不做实时推送）`
                  : `手动刷新：按「${rangeLabel(fetchRange)}」向 TradingVue（X:GOLD，失败时回退东方财富/CNBC）抓取并重新分析；5 天以内优先使用本地增量缓存，未收盘或处于退避期时不发请求（不自动轮询、不做实时推送）`
                : `手动刷新：按所选北京时间区间 ${rangeLabel(fetchRange)} 抓取并重新分析（不自动轮询、不做实时推送）`
            }
          >
            <RefreshIcon size={15} className={fetching ? "spin" : ""} />
            {fetching ? "刷新中…" : hasData ? "刷新数据" : "抓取数据"}
          </button>
        </div>
      </header>

      {fetching && <div className="top-progress" />}

      <main className={`workspace ${hasData ? "" : "workspace-empty"}`}>
        <section className="chart-card">
          {banner && (
            <div className={`data-banner ${banner.type}`}>
              <div className="data-banner-main">
                {banner.type === "error" ? <AlertIcon size={16} /> : <InfoIcon size={16} />}
                <span>{banner.message}</span>
              </div>
              <div className="data-banner-actions">
                {banner.type === "error" && (
                  <>
                    <button className="btn btn-sm btn-ghost" onClick={handleFetch} disabled={fetching}>
                      重试抓取
                    </button>
                    {!isFutures && (
                      <button className="btn btn-sm btn-ghost" onClick={handleDemo} disabled={demoLoading}>
                        加载演示数据
                      </button>
                    )}
                  </>
                )}
                <button className="icon-btn small" onClick={() => setBanner(null)} aria-label="关闭提示">
                  <CloseIcon size={14} />
                </button>
              </div>
            </div>
          )}

          {loading ? (
            <div className="loading-state">
              <div className="loader" />
              <div>
                <b>正在载入工作台</b>
                <p>读取本地规则分析结果与标注…</p>
              </div>
            </div>
          ) : loadError ? (
            <div className="loading-state error-state">
              <AlertIcon size={26} />
              <div>
                <b>无法载入工作台</b>
                <p>{loadError}</p>
                <button className="btn btn-primary btn-sm" onClick={() => window.location.reload()}>
                  重新载入
                </button>
              </div>
            </div>
          ) : !hasData || !summary ? (
            <EmptyState
              fetching={fetching || demoLoading}
              fetchLabel={
                fetchRange.mode === "days" ? `抓取最近 ${fetchRange.days} 个交易日` : `抓取所选时间范围`
              }
              onFetch={handleFetch}
              onDemo={handleDemo}
              symbol={activeSymbol}
              instrumentName={activeName}
              isFutures={isFutures}
              providerLabel={activeProviderLabel}
            />
          ) : (
            <>
              <div className="chart-header">
                <PriceHeader summary={summary} bars={replayBars} config={wb?.config} replayMode={replayActive} />
                <div className="chart-header-actions">
                  <button
                    className="btn btn-ghost btn-sm refresh-inline-btn"
                    onClick={handleFetch}
                    disabled={fetching}
                    title="手动刷新：以本地已保存的 K 线为起点，只增量请求最新缺失的 5 分钟 K 线并重新分析（不自动更新）"
                  >
                    <RefreshIcon size={14} className={fetching ? "spin" : ""} />
                    {fetching ? "刷新中…" : "手动刷新"}
                  </button>
                  <button className="btn btn-ghost btn-sm" onClick={openNewModal} title="以选中的 K 线为信号 K 线，手动新增一条标注">
                    <PlusIcon size={14} /> 新增标注
                  </button>
                  <div className="export-group">
                    <a className="btn btn-ghost btn-sm" href={exportUrl("json")} title="导出全部标注与数据摘要为 JSON">
                      <DownloadIcon size={14} /> JSON
                    </a>
                    <a className="btn btn-ghost btn-sm" href={exportUrl("csv")} title="导出标注表格为 CSV（UTF-8 BOM）">
                      <DownloadIcon size={14} /> CSV
                    </a>
                  </div>
                  <button
                    className="icon-btn"
                    onClick={() => setViewRequest({ mode: "recent", token: Date.now() })}
                    title="回到最近约 112 根 K 线"
                    aria-label="回到最近视图"
                  >
                    <ChartIcon size={16} />
                  </button>
                  <button
                    className={`icon-btn${chartMaximized ? " active" : ""}`}
                    onClick={toggleChartMaximized}
                    title={
                      chartMaximized
                        ? "还原 K 线窗口（退出最大化，恢复最近约 112 根视图，Esc）"
                        : "最大化 K 线窗口：铺满整个页面并显示全部 K 线"
                    }
                    aria-label={chartMaximized ? "还原 K 线窗口" : "最大化 K 线窗口"}
                    aria-pressed={chartMaximized}
                  >
                    {chartMaximized ? (
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M9 4H4v5M15 4h5v5M9 20H4v-5M15 20h5v-5" />
                      </svg>
                    ) : (
                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                        <path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" />
                      </svg>
                    )}
                  </button>
                </div>
              </div>

              <div className="session-bar">
                <div className="session-picker">
                  <span className="session-picker-label">交易时段</span>
                  <div className="session-seg" role="group" aria-label={isFutures ? "期货交易时段筛选" : "黄金交易时段筛选"}>
                    {["all", ...sessionKeys].map((key) => {
                      const win = key === "all" ? null : wb.config?.gold_sessions?.windows[key];
                      const label = key === "all" ? "全部" : goldSessionCN(key);
                      return (
                        <button
                          key={key}
                          type="button"
                          className={`session-seg-btn ${sessionFilter === key ? "active" : ""}`}
                          onClick={() => handleSessionChange(key)}
                          aria-pressed={sessionFilter === key}
                          title={
                            win
                              ? `${label} ${win.text}（北京时间，${wb.config?.gold_sessions?.label ?? ""}）· ${sessionCounts[key] ?? 0} 根 K 线`
                              : `显示全部时段 · ${sessionCounts.all} 根 K 线`
                          }
                        >
                          <span className="session-seg-name">{label}</span>
                          {win && <span className="session-seg-win">{win.text}</span>}
                          <span className="session-seg-count">{sessionCounts[key] ?? 0}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div className="session-note">
                  <span className="season-badge">{wb.config?.gold_sessions?.label ?? "北京时间"}</span>
                  <span>
                    {isFutures
                      ? `日盘 ${wb.config?.gold_sessions?.windows.day?.text ?? "09:00–15:15"} · 夜盘 ${
                          wb.config?.gold_sessions?.windows.night?.text ?? "21:00–次日 03:00"
                        }（北京时间）`
                      : `亚盘 ${wb.config?.gold_sessions?.windows.asian?.text ?? "09:00–15:00"} · 美盘 ${
                          wb.config?.gold_sessions?.windows.us?.text ?? "22:30–次日 05:00"
                        }（美东 RTH 09:30–16:00）`}
                  </span>
                  {sessionFilter !== "all" && (
                    <span className="session-note-active">
                      仅显示{goldSessionCN(sessionFilter)} {sessionBars.length} 根 K 线
                    </span>
                  )}
                </div>
              </div>

              <div className="filter-bar">
                <div className="filters-left">
                  <label className="filter-select">
                    <span>状态</span>
                    <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}>
                      <option value="active">活跃（待审 + 已确认）</option>
                      <option value="pending">待审核</option>
                      <option value="confirmed">已确认</option>
                      <option value="rejected">已驳回</option>
                      <option value="expired">已过期</option>
                      <option value="all">全部</option>
                    </select>
                  </label>
                  <label className="filter-select">
                    <span>方向</span>
                    <select value={directionFilter} onChange={(e) => setDirectionFilter(e.target.value as DirectionFilter)}>
                      <option value="all">全部</option>
                      <option value="long">做多</option>
                      <option value="short">做空</option>
                    </select>
                  </label>
                  <label className="filter-select">
                    <span>结构</span>
                    <select value={setupFilter} onChange={(e) => setSetupFilter(e.target.value)}>
                      <option value="all">全部结构</option>
                      {setupOptions.map((code) => (
                        <option key={code} value={code}>
                          {setupShort(code)} ({code})
                        </option>
                      ))}
                    </select>
                  </label>
                  {filtersActive && (
                    <button className="link-btn reset-link" onClick={resetFilters}>
                      重置
                    </button>
                  )}
                </div>
                <div className="filters-right">
                  <LayersMenu value={chartLayers} onChange={setChartLayers} />
                </div>
              </div>

              <DrawingToolbar
                activeTool={activeTool}
                onToolChange={setActiveTool}
                color={drawingColor}
                onColorChange={setDrawingColor}
                lineWidth={drawingLineWidth}
                onLineWidthChange={setDrawingLineWidth}
                count={drawings.length}
                onClear={clearDrawings}
              />

              <ChartPanel
                bars={replayBars}
                swingHighs={replaySwingHighs}
                swingLows={replaySwingLows}
                wedges={replayWedges}
                annotations={visibleAnnotations}
                selected={selected}
                trading={trading}
                onUpdateBracket={updateTradeBracket}
                onCancelOrder={cancelOrder}
                onModifyOrder={modifyOrder}
                layers={chartLayers}
                drawings={drawings}
                activeTool={activeTool}
                drawingColor={drawingColor}
                drawingLineWidth={drawingLineWidth}
                onDrawingsChange={updateDrawings}
                onToolFinish={finishDrawingTool}
                compactSession={sessionFilter !== "all"}
                replayActive={replayActive}
                viewRequest={viewRequest}
                onSelectAnnotation={handleSelectAnnotation}
                onBarClick={handleBarClick}
              />

              <ReplayBar
                active={replayActive}
                playing={replayPlaying}
                index={replayCursor}
                total={sessionBars.length}
                speed={replaySpeed}
                currentBar={replayBars[replayBars.length - 1] ?? null}
                prevBar={replayBars.length > 1 ? replayBars[replayBars.length - 2] : null}
                clickedBar={clickedBar}
                onStart={startReplay}
                onStartFromBar={startReplayFromClicked}
                onExit={exitReplay}
                onTogglePlay={toggleReplayPlay}
                onStep={stepReplay}
                onSeek={seekReplay}
                onSpeed={setReplaySpeed}
              />

              <TradeDock
                result={trading}
                currentBar={tradeCurrentBar}
                replayActive={replayActive}
                expanded={tradeExpanded}
                onExpandedChange={setTradeExpanded}
                onPauseReplay={pauseReplay}
                onPlaceMarket={placeMarketOrder}
                onPlacePending={placePendingOrder}
                onClosePosition={closePosition}
                onUpdateBracket={updateTradeBracket}
                onCancelOrder={cancelOrder}
                onResetAccount={resetAccount}
                notify={notify}
                currency={tradeCurrency}
                qtyUnit={tradeQtyUnit}
              />

              <div className="chart-footer">
                <div className="chart-footer-left">
                  {chartLayers.annotations && (
                    <>
                      <span className="legend-item"><i className="legend-dot pending" /> 待审核</span>
                      <span className="legend-item"><i className="legend-dot confirmed" /> 已确认</span>
                      <span className="legend-item"><i className="legend-dot rejected" /> 已驳回 / 过期</span>
                    </>
                  )}
                  {chartLayers.ema && <span className="legend-item"><i className="legend-line gold" /> EMA20</span>}
                  {chartLayers.wedges && <span className="legend-item"><i className="legend-line dashed" /> 楔形连接</span>}
                  {chartLayers.drawings && drawings.length > 0 && (
                    <span className="legend-item"><i className="legend-line" style={{ background: "#2962FF" }} /> 手动画线</span>
                  )}
                  {chartLayers.sessions && <span className="legend-item"><i className="legend-line sep" /> 交易日分隔</span>}
                  {chartLayers.levels && <span className="legend-item"><i className="legend-band" /> 选中标注盈亏区间</span>}
                  {chartLayers.tradeMarks && trading.fills.length > 0 && (
                    <span className="legend-item"><i className="legend-dot trade" /> 模拟成交</span>
                  )}
                  {chartLayers.tradeLines && trading.position && (
                    <span className="legend-item"><i className="legend-line trade" /> 持仓 / 挂单价位</span>
                  )}
                </div>
                <div className="chart-footer-right">
                  {clickedBar ? (
                    <span className="clicked-bar-chip" title="新增标注时默认使用这根 K 线作为信号 K 线">
                      已选 K 线 <b>{fmtShort(clickedBar.ts)}</b> · 高 {fmtPrice(clickedBar.high)} / 低 {fmtPrice(clickedBar.low)}
                    </span>
                  ) : (
                    <span className="muted-small">点击 K 线可选择信号 K 线</span>
                  )}
                </div>
              </div>
            </>
          )}
        </section>

        {hasData && wb && summary && (
          <aside className="side-panel">
            <div className="side-tabs" role="tablist">
              <button className={`side-tab ${tab === "queue" ? "active" : ""}`} onClick={() => setTab("queue")} role="tab" aria-selected={tab === "queue"}>
                审核队列
                <span className="tab-count">{pendingAll.length}</span>
              </button>
              <button className={`side-tab ${tab === "stats" ? "active" : ""}`} onClick={() => setTab("stats")} role="tab" aria-selected={tab === "stats"}>
                复盘统计
              </button>
              <button className={`side-tab ${tab === "context" ? "active" : ""}`} onClick={() => setTab("context")} role="tab" aria-selected={tab === "context"}>
                框架复盘
              </button>
              <button className={`side-tab ${tab === "rules" ? "active" : ""}`} onClick={() => setTab("rules")} role="tab" aria-selected={tab === "rules"}>
                规则说明
              </button>
            </div>
            <div className="side-body">
              {tab === "queue" &&
                (selected ? (
                  <AnnotationDetail
                    annotation={selected}
                    busy={busyAction !== null}
                    hasNextPending={Boolean(nextPending)}
                    onBack={() => setSelectedId(null)}
                    onNextPending={handleNextPending}
                    onPatch={handlePatch}
                  />
                ) : (
                  <QueuePanel
                    annotations={visibleAnnotations}
                    totalCount={annotations.length}
                    pendingCount={pendingAll.length}
                    filtersActive={filtersActive}
                    onSelect={(id) => setSelectedId(id)}
                    onResetFilters={resetFilters}
                    onNewAnnotation={openNewModal}
                  />
                ))}
              {tab === "stats" && stats && <StatsPanel stats={stats} />}
              {tab === "context" && <ContextPanel ctx={wb.context_v2} version={wb.config.analyzer_version} />}
              {tab === "rules" && <RulesPanel config={wb.config} />}
            </div>
          </aside>
        )}
      </main>

      <footer className="app-footer">
        <span className="footer-warning">仅供学习与复盘，不构成投资建议</span>
        <span className="footer-meta">
          {summary ? (
            <>
              {summary.is_demo
                ? "合成演示数据"
                : summary.source === "tradingvue"
                  ? "TradingVue X:GOLD"
                : summary.source === "tradingvue_futures"
                  ? `TradingVue 期货 ${summary.symbol}`
                : summary.source === "eastmoney_futures"
                  ? `东方财富期货 ${summary.symbol}（备用源）`
                  : summary.source === "sina_futures"
                    ? `新浪期货 ${summary.symbol}（备用源）`
                    : summary.source === "cnbc"
                      ? "CNBC 备用源 XAU="
                      : summary.source === "eastmoney"
                        ? "东方财富 122.XAU"
                        : isFutures
                          ? `TradingVue 期货 ${activeSymbol}`
                          : "TradingVue X:GOLD"}{" "}
              · 数据指纹 {summary.data_hash_short || "—"} ·{" "}
              {summary.fetched_at ? `抓取于 ${fmtShort(summary.fetched_at)}` : "—"}
              {summary.intraday_gap_count > 0 ? ` · 盘内缺口 ${summary.intraday_gap_count}` : ""}
            </>
          ) : (
            "pa_analyzer_v2.0 · 本地运行 · 行情数据与密钥不入 Git"
          )}
        </span>
        <span className="footer-right">Gold Brooks Workbench v0.14.0</span>
      </footer>

      <NewAnnotationModal
        open={modalOpen}
        signalBar={modalBar}
        busy={busyAction === "create"}
        onClose={() => setModalOpen(false)}
        onCreate={handleCreate}
      />

      {toast && (
        <div className={`toast ${toast.type}`} role="status">
          {toast.type === "success" ? (
            <span className="toast-icon">✓</span>
          ) : toast.type === "error" ? (
            <AlertIcon size={15} />
          ) : (
            <InfoIcon size={15} />
          )}
          <span>{toast.message}</span>
          <button className="toast-close" onClick={() => setToast(null)} aria-label="关闭">
            <CloseIcon size={13} />
          </button>
        </div>
      )}
    </div>
  );
}

export default App;

/**
 * Chart overlay visibility ("显示" menu). Persisted in localStorage so the
 * user's chosen set of visible chart markings survives reloads.
 */
export interface ChartLayers {
  /** EMA20 line. */
  ema: boolean;
  /** Rule-based annotation markers (signal arrows, setup/direction text, selected entry/trigger marker). */
  annotations: boolean;
  /** Selected annotation horizontal price lines (trigger/entry/stop/T1/T2) + risk/reward bands. */
  levels: boolean;
  /** Confirmed swing highs / lows (3 bars each side). */
  swings: boolean;
  /** Wedge trend-line connections. */
  wedges: boolean;
  /** Trading-day separator lines and date labels. */
  sessions: boolean;
  /** Paper-trading fill markers (entries/exits + P&L). */
  tradeMarks: boolean;
  /** Paper-trading price lines, draggable tags and risk/reward bands (position + working orders). */
  tradeLines: boolean;
  /** Hand-drawn trend lines, channels, rectangles, fibonacci retracements and text notes. */
  drawings: boolean;
}

export type ChartLayerKey = keyof ChartLayers;

export const CHART_LAYERS_KEY = "gold-pa-chart-layers-v1";

export const DEFAULT_CHART_LAYERS: ChartLayers = {
  ema: true,
  annotations: true,
  levels: true,
  swings: false,
  wedges: true,
  sessions: true,
  tradeMarks: true,
  tradeLines: true,
  drawings: true,
};

export interface ChartLayerMeta {
  key: ChartLayerKey;
  label: string;
  hint: string;
}

export interface ChartLayerGroup {
  title: string;
  items: ChartLayerMeta[];
}

export const CHART_LAYER_GROUPS: ChartLayerGroup[] = [
  {
    title: "指标",
    items: [{ key: "ema", label: "EMA20", hint: "20 周期指数移动均线" }],
  },
  {
    title: "分析标注",
    items: [
      { key: "annotations", label: "规则标注标记", hint: "信号箭头、结构/方向文字、入场触发标记" },
      { key: "levels", label: "选中标注价位线", hint: "触发 / 入场 / 止损 / T1 / T2 与盈亏色带" },
      { key: "swings", label: "摆动点", hint: "左右各 3 根确认的高低点" },
      { key: "wedges", label: "楔形连线", hint: "楔形趋势连线" },
    ],
  },
  {
    title: "时段",
    items: [{ key: "sessions", label: "交易日分隔线", hint: "交易日竖向分隔与日期" }],
  },
  {
    title: "手动画线",
    items: [{ key: "drawings", label: "手动画线", hint: "趋势线 / 射线 / 水平线 / 垂直线 / 平行通道 / 矩形 / 斐波那契 / 文字" }],
  },
  {
    title: "模拟交易",
    items: [
      { key: "tradeMarks", label: "模拟成交标记", hint: "买卖开平仓箭头与盈亏" },
      { key: "tradeLines", label: "持仓 / 挂单线与标签", hint: "均价、止损、止盈、挂单线与标签" },
    ],
  },
];

export const CHART_LAYER_KEYS = CHART_LAYER_GROUPS.flatMap((g) => g.items.map((i) => i.key));

export function loadChartLayers(): ChartLayers {
  try {
    const raw = window.localStorage.getItem(CHART_LAYERS_KEY);
    if (!raw) return { ...DEFAULT_CHART_LAYERS };
    const parsed = JSON.parse(raw) as Partial<Record<ChartLayerKey, unknown>> | null;
    if (!parsed || typeof parsed !== "object") return { ...DEFAULT_CHART_LAYERS };
    const next: ChartLayers = { ...DEFAULT_CHART_LAYERS };
    for (const key of CHART_LAYER_KEYS) {
      if (typeof parsed[key] === "boolean") next[key] = parsed[key] as boolean;
    }
    return next;
  } catch {
    return { ...DEFAULT_CHART_LAYERS };
  }
}

export function saveChartLayers(layers: ChartLayers): void {
  try {
    window.localStorage.setItem(CHART_LAYERS_KEY, JSON.stringify(layers));
  } catch {
    // ignore storage failures
  }
}

import type { Bar, Direction } from "../types";

/** A practice trade placed on a replay bar. Entry is assumed at the bar's close
 *  (or a user-specified price on that bar), and stops/targets are checked on
 *  subsequent bars' high/low. Everything is recomputed deterministically from
 *  the order list + current replay cursor, so seeking backwards never desyncs. */
export type TradeDirection = Direction;
export type TradeStatus = "pending" | "open" | "win" | "loss" | "manual";
export type TradeExitReason = "target" | "stop" | "manual" | null;

export interface ManualExit {
  bar_ts: string;
  price: number;
}

export interface ReplayTradeOrder {
  id: string;
  direction: TradeDirection;
  entry_bar_ts: string;
  entry_price: number;
  stop_price: number;
  target_price: number;
  note?: string;
  created_at: string;
  manual_exit?: ManualExit | null;
}

export interface ReplayTrade extends ReplayTradeOrder {
  entry_session?: string;
  risk: number;
  reward: number;
  rr: number;
  status: TradeStatus;
  exit_bar_ts: string | null;
  exit_price: number | null;
  exit_reason: TradeExitReason;
  /** Realized P&L when closed; floating P&L at current replay close when open. */
  pnl_points: number | null;
  pnl_r: number | null;
  bars_held: number | null;
}

export interface DirectionTradeStat {
  total: number;
  closed: number;
  wins: number;
  losses: number;
  breakeven: number;
  win_rate: number | null;
  total_points: number;
  total_r: number;
}

export interface ReplayTradeSummary {
  /** Orders whose entry bar has been reached by the replay cursor. */
  total: number;
  closed: number;
  open: number;
  pending: number;
  wins: number;
  losses: number;
  breakeven: number;
  win_rate: number | null;
  total_pnl_points: number;
  total_pnl_r: number;
  avg_r: number | null;
  profit_factor: number | null;
  payoff_ratio: number | null;
  max_drawdown_r: number;
  by_direction: Record<TradeDirection, DirectionTradeStat>;
  by_session: Record<string, DirectionTradeStat>;
}

export function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

function emptyStat(): DirectionTradeStat {
  return {
    total: 0,
    closed: 0,
    wins: 0,
    losses: 0,
    breakeven: 0,
    win_rate: null,
    total_points: 0,
    total_r: 0,
  };
}

/** Suggest bracket prices around the current bar close using ATR (fallback to bar range). */
export function suggestTradePrices(
  bar: Bar,
  direction: TradeDirection,
  rr = 2
): { entry_price: number; stop_price: number; target_price: number } {
  const entry = round2(bar.close);
  const atr = bar.atr && bar.atr > 0 ? bar.atr : Math.max(bar.high - bar.low, 1);
  const dist = Math.max(0.5, round2(atr * 0.8));
  const sign = direction === "long" ? 1 : -1;
  return {
    entry_price: entry,
    stop_price: round2(entry - sign * dist),
    target_price: round2(entry + sign * dist * rr),
  };
}

/** Validate a bracket before placing a practice order. */
export function validateOrderPrices(
  direction: TradeDirection,
  entry: number,
  stop: number,
  target: number
): string | null {
  if (![entry, stop, target].every((n) => Number.isFinite(n) && n > 0)) {
    return "入场价、止损价与止盈价都必须是大于 0 的有效数字。";
  }
  if (direction === "long" && !(stop < entry && target > entry)) {
    return "做多需要：止损价 < 入场价 < 止盈价。";
  }
  if (direction === "short" && !(stop > entry && target < entry)) {
    return "做空需要：止盈价 < 入场价 < 止损价。";
  }
  return null;
}

/** Evaluate one order against bars up to `cursorIndex` (inclusive). */
export function evaluateTrade(order: ReplayTradeOrder, bars: Bar[], cursorIndex: number): ReplayTrade {
  const risk = round2(Math.abs(order.entry_price - order.stop_price));
  const reward = round2(Math.abs(order.target_price - order.entry_price));
  const sign = order.direction === "long" ? 1 : -1;
  const entryIdx = bars.findIndex((b) => b.ts === order.entry_bar_ts);
  const base: ReplayTrade = {
    ...order,
    entry_session: entryIdx >= 0 ? (bars[entryIdx].gold_session ?? "other") : undefined,
    risk,
    reward,
    rr: risk > 0 ? reward / risk : 0,
    status: "pending",
    exit_bar_ts: null,
    exit_price: null,
    exit_reason: null,
    pnl_points: null,
    pnl_r: null,
    bars_held: null,
  };

  if (entryIdx < 0 || cursorIndex < entryIdx) return base;

  const end = Math.min(cursorIndex, bars.length - 1);
  const closed = (bar: Bar, idx: number, exitPrice: number, reason: TradeExitReason): ReplayTrade => {
    const pnl = round2(sign * (exitPrice - order.entry_price));
    return {
      ...base,
      status: reason === "stop" ? "loss" : reason === "target" ? "win" : "manual",
      exit_bar_ts: bar.ts,
      exit_price: round2(exitPrice),
      exit_reason: reason,
      pnl_points: pnl,
      pnl_r: risk > 0 ? pnl / risk : null,
      bars_held: idx - entryIdx,
    };
  };

  for (let i = entryIdx + 1; i <= end; i++) {
    const bar = bars[i];
    // A manual close on this bar takes priority over bracket fills.
    if (order.manual_exit && order.manual_exit.bar_ts === bar.ts) {
      return closed(bar, i, order.manual_exit.price, "manual");
    }
    const hitStop =
      order.direction === "long" ? bar.low <= order.stop_price : bar.high >= order.stop_price;
    const hitTarget =
      order.direction === "long" ? bar.high >= order.target_price : bar.low <= order.target_price;
    // Conservative intrabar assumption: if a single candle touches both, stop wins.
    if (hitStop) return closed(bar, i, order.stop_price, "stop");
    if (hitTarget) return closed(bar, i, order.target_price, "target");
  }

  const lastBar = bars[end];
  const floating = round2(sign * (lastBar.close - order.entry_price));
  return {
    ...base,
    status: "open",
    pnl_points: floating,
    pnl_r: risk > 0 ? floating / risk : null,
    bars_held: end - entryIdx,
  };
}

function accumulate(stat: DirectionTradeStat, trade: ReplayTrade): void {
  stat.total += 1;
  if (trade.status === "pending") return;
  stat.total_points += trade.pnl_points ?? 0;
  stat.total_r += trade.pnl_r ?? 0;
  if (trade.status === "open") return;
  stat.closed += 1;
  const pnl = trade.pnl_points ?? 0;
  if (pnl > 0) stat.wins += 1;
  else if (pnl < 0) stat.losses += 1;
  else stat.breakeven += 1;
}

/** Evaluate all orders and aggregate performance statistics. */
export function evaluateTrades(
  orders: ReplayTradeOrder[],
  bars: Bar[],
  cursorIndex: number
): { trades: ReplayTrade[]; summary: ReplayTradeSummary } {
  const trades = orders.map((o) => evaluateTrade(o, bars, cursorIndex));
  const byDirection: Record<TradeDirection, DirectionTradeStat> = { long: emptyStat(), short: emptyStat() };
  const bySession: Record<string, DirectionTradeStat> = {};

  for (const t of trades) {
    const session = t.entry_session ?? "other";
    if (!bySession[session]) bySession[session] = emptyStat();
    accumulate(byDirection[t.direction], t);
    accumulate(bySession[session], t);
  }

  const startedTrades = trades.filter((t) => t.status !== "pending");
  const closedTrades = trades.filter((t) => t.status !== "pending" && t.status !== "open");
  const wins = closedTrades.filter((t) => (t.pnl_points ?? 0) > 0);
  const losses = closedTrades.filter((t) => (t.pnl_points ?? 0) < 0);
  const breakeven = closedTrades.length - wins.length - losses.length;
  const totalPnlPoints = round2(trades.reduce((s, t) => s + (t.pnl_points ?? 0), 0));
  const totalPnlR = round2(trades.reduce((s, t) => s + (t.pnl_r ?? 0), 0));
  const grossWinR = wins.reduce((s, t) => s + (t.pnl_r ?? 0), 0);
  const grossLossR = Math.abs(losses.reduce((s, t) => s + (t.pnl_r ?? 0), 0));
  const decided = wins.length + losses.length;

  // Equity curve in R ordered by exit bar, then entry bar, to measure drawdown.
  const exitOrder = [...closedTrades].sort((a, b) => {
    const ai = bars.findIndex((x) => x.ts === a.exit_bar_ts);
    const bi = bars.findIndex((x) => x.ts === b.exit_bar_ts);
    if (ai !== bi) return ai - bi;
    return bars.findIndex((x) => x.ts === a.entry_bar_ts) - bars.findIndex((x) => x.ts === b.entry_bar_ts);
  });
  let equity = 0;
  let peak = 0;
  let maxDrawdown = 0;
  for (const t of exitOrder) {
    equity += t.pnl_r ?? 0;
    if (equity > peak) peak = equity;
    if (peak - equity > maxDrawdown) maxDrawdown = peak - equity;
  }

  for (const stat of Object.values(byDirection)) {
    stat.win_rate = stat.wins + stat.losses > 0 ? stat.wins / (stat.wins + stat.losses) : null;
    stat.total_points = round2(stat.total_points);
    stat.total_r = round2(stat.total_r);
  }
  for (const stat of Object.values(bySession)) {
    stat.win_rate = stat.wins + stat.losses > 0 ? stat.wins / (stat.wins + stat.losses) : null;
    stat.total_points = round2(stat.total_points);
    stat.total_r = round2(stat.total_r);
  }

  return {
    trades,
    summary: {
      total: startedTrades.length,
      closed: closedTrades.length,
      open: trades.filter((t) => t.status === "open").length,
      pending: trades.filter((t) => t.status === "pending").length,
      wins: wins.length,
      losses: losses.length,
      breakeven,
      win_rate: decided > 0 ? wins.length / decided : null,
      total_pnl_points: totalPnlPoints,
      total_pnl_r: totalPnlR,
      avg_r: startedTrades.length > 0 ? round2(totalPnlR / startedTrades.length) : null,
      profit_factor: grossLossR > 0 ? grossWinR / grossLossR : null,
      payoff_ratio:
        wins.length > 0 && losses.length > 0
          ? grossWinR / wins.length / (grossLossR / losses.length)
          : null,
      max_drawdown_r: round2(maxDrawdown),
      by_direction: byDirection,
      by_session: bySession,
    },
  };
}

const STORAGE_KEY = "gold-pa-replay-trades-v1";

export function loadTradeOrders(): ReplayTradeOrder[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((x): x is ReplayTradeOrder => {
      if (!x || typeof x !== "object") return false;
      const o = x as Partial<ReplayTradeOrder>;
      return (
        typeof o.id === "string" &&
        (o.direction === "long" || o.direction === "short") &&
        typeof o.entry_bar_ts === "string" &&
        typeof o.entry_price === "number" &&
        typeof o.stop_price === "number" &&
        typeof o.target_price === "number"
      );
    });
  } catch {
    return [];
  }
}

export function saveTradeOrders(orders: ReplayTradeOrder[]): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(orders));
  } catch {
    // storage unavailable (private mode / quota) — keep in-memory state only
  }
}

export function makeTradeId(): string {
  return `t_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

export function tradesToCsv(trades: ReplayTrade[]): string {
  const header = [
    "方向",
    "入场时间(北京时间)",
    "入场价",
    "止损价",
    "止盈价",
    "R:R",
    "状态",
    "出场时间(北京时间)",
    "出场价",
    "出场原因",
    "盈亏(点)",
    "盈亏(R)",
    "持有K线",
    "备注",
  ];
  const rows = trades.map((t) => {
    const sign = t.direction === "long" ? "多" : "空";
    const status =
      t.status === "pending"
        ? "未到入场"
        : t.status === "open"
          ? "持有中"
          : t.status === "win"
            ? "止盈"
            : t.status === "loss"
              ? "止损"
              : "手动平仓";
    const reason = t.exit_reason === "target" ? "止盈" : t.exit_reason === "stop" ? "止损" : t.exit_reason === "manual" ? "手动" : "";
    return [
      sign,
      t.entry_bar_ts,
      t.entry_price.toFixed(2),
      t.stop_price.toFixed(2),
      t.target_price.toFixed(2),
      t.rr.toFixed(2),
      status,
      t.exit_bar_ts ?? "",
      t.exit_price !== null ? t.exit_price.toFixed(2) : "",
      reason,
      t.pnl_points !== null ? t.pnl_points.toFixed(2) : "",
      t.pnl_r !== null ? t.pnl_r.toFixed(2) : "",
      t.bars_held !== null ? String(t.bars_held) : "",
      (t.note ?? "").replace(/"/g, '""'),
    ]
      .map((v) => `"${v}"`)
      .join(",");
  });
  return "\uFEFF" + [header.join(","), ...rows].join("\r\n");
}

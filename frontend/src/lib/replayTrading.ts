import type { Bar } from "../types";

/**
 * TradingView-style replay paper trading engine (deterministic).
 *
 * - Netting account (one position per symbol), like TradingView paper trading.
 * - Market orders fill at the close of the current replay bar.
 * - Limit / stop orders are working from the next bar; stop-loss / take-profit
 *   brackets work intrabar.
 * - Intrabar path follows TradingView's OHLC assumption: an up bar (close >= open)
 *   is assumed to visit low first then high; a down bar visits high first then
 *   low. This decides which of SL / TP triggers first inside the same candle and
 *   also the fill order of pending orders.
 * - Every action is stored as a command anchored to a replay bar timestamp, so
 *   the whole account (position, orders, fills, history, stats) is recomputed
 *   deterministically for any replay cursor — scrubbing backwards/forwards never
 *   desyncs state.
 */

export type Side = "buy" | "sell";
export type OrderKind = "market" | "limit" | "stop";
export type PendingKind = "limit" | "stop";
export type FillReason = "market" | "limit" | "stop" | "close" | "manual" | "order" | "reverse" | "sl" | "tp";
export type CloseReason = "manual" | "sl" | "tp" | "order" | "reverse";

export const PAPER_INITIAL_BALANCE = 100000;
export const PAPER_LEVERAGE = 100;
export const QTY_PRESETS = [1, 10, 50, 100];
export const QTY_UNIT = "盎司";

/** Account currency: international instruments (spot gold) trade in USD,
 *  domestic Chinese futures in CNY. Display-only; the engine math is identical. */
export type PaperCurrency = "USD" | "CNY";

export function paperCurrencyFor(market: string | undefined | null): PaperCurrency {
  return market === "cn_futures" ? "CNY" : "USD";
}

export function qtyUnitFor(market: string | undefined | null): string {
  return market === "cn_futures" ? "手" : QTY_UNIT;
}

const EPS = 1e-9;

export interface TradeCommand {
  id: string;
  created_at: string;
  /** Replay bar at which the user performed this action. */
  bar_ts: string;
  type: "place" | "close" | "bracket" | "cancel" | "modify";
  /** place */
  side?: Side;
  kind?: OrderKind;
  qty?: number;
  price?: number;
  stop?: number | null;
  target?: number | null;
  note?: string;
  /** close / bracket / cancel / modify */
  order_id?: string;
}

export interface TradeFill {
  id: string;
  bar_ts: string;
  index: number;
  /** Execution side: buy = buy order, sell = sell order. */
  side: Side;
  action: "entry" | "exit";
  reason: FillReason;
  price: number;
  qty: number;
  /** Realized P&L for exits (USD); null for entries. */
  pnl: number | null;
  /** Side of the position this fill belongs to (entry: opened side, exit: closed side). */
  position_side: Side;
  order_id?: string;
}

export interface ClosedTrade {
  id: string;
  position_side: Side;
  qty: number;
  entry_avg: number;
  exit_price: number;
  entry_bar_ts: string;
  entry_index: number;
  exit_bar_ts: string;
  exit_index: number;
  reason: CloseReason;
  pnl: number;
  /** Price move % (P&L / notional). */
  pnl_pct: number;
  /** P&L divided by risk to the stop that was active at exit; null if no stop. */
  r_multiple: number | null;
  bars_held: number;
  session: string;
}

export interface OpenPositionView {
  side: Side;
  qty: number;
  avg_price: number;
  last_price: number;
  stop: number | null;
  target: number | null;
  unrealized_pnl: number;
  unrealized_pct: number;
  margin: number;
  risk_amount: number | null;
  reward_amount: number | null;
  rr: number | null;
  opened_bar_ts: string;
  bars_held: number;
  session: string;
}

export interface WorkingOrderView {
  id: string;
  side: Side;
  kind: PendingKind;
  qty: number;
  price: number;
  stop: number | null;
  target: number | null;
  created_bar_ts: string;
  distance: number;
  distance_pct: number;
}

export interface PaperAccount {
  initial_balance: number;
  leverage: number;
  currency: string;
  balance: number;
  equity: number;
  realized_pnl: number;
  unrealized_pnl: number;
  margin_used: number;
  free_margin: number;
  margin_level: number | null;
  total_return_pct: number;
  max_drawdown: number;
  max_drawdown_pct: number;
}

export interface SideStat {
  trades: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  net_pnl: number;
  total_r: number;
  avg_r: number | null;
}

export interface TradingStats {
  trades: number;
  wins: number;
  losses: number;
  breakeven: number;
  win_rate: number | null;
  net_pnl: number;
  gross_profit: number;
  gross_loss: number;
  profit_factor: number | null;
  avg_win: number | null;
  avg_loss: number | null;
  payoff_ratio: number | null;
  expectancy: number | null;
  largest_win: number | null;
  largest_loss: number | null;
  max_drawdown: number;
  max_drawdown_pct: number;
  total_volume: number;
  total_r: number;
  avg_r: number | null;
  by_side: Record<Side, SideStat>;
  by_session: Record<string, SideStat>;
}

export interface EquityPoint {
  bar_ts: string;
  value: number;
}

export interface TradingResult {
  account: PaperAccount;
  position: OpenPositionView | null;
  orders: WorkingOrderView[];
  fills: TradeFill[];
  history: ClosedTrade[];
  stats: TradingStats;
  equity_curve: EquityPoint[];
  last_price: number | null;
  last_bar_ts: string | null;
  cursor_index: number;
}

/* ------------------------------------------------------------------ */
/* Numeric helpers                                                     */
/* ------------------------------------------------------------------ */

export function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

export function roundQty(n: number): number {
  return Math.round((n + Number.EPSILON) * 10000) / 10000;
}

function sessionKey(bar: Bar): string {
  return bar.gold_session ?? "other";
}

/* ------------------------------------------------------------------ */
/* Internal simulation types                                           */
/* ------------------------------------------------------------------ */

interface WorkingOrderInternal {
  id: string;
  side: Side;
  kind: PendingKind;
  qty: number;
  price: number;
  stop: number | null;
  target: number | null;
  created_index: number;
  created_bar_ts: string;
}

interface PositionInternal {
  side: Side;
  qty: number;
  avg: number;
  stop: number | null;
  target: number | null;
  opened_index: number;
  opened_bar_ts: string;
  session: string;
}

interface Trigger {
  type: "order" | "sl" | "tp";
  order?: WorkingOrderInternal;
  side: Side;
  mode: PendingKind;
  price: number;
  priority: number;
}

interface FillSource {
  kind: "market" | "limit" | "stop" | "close" | "sl" | "tp";
  stop?: number | null;
  target?: number | null;
  order_id?: string;
}

/** A stop-like trigger activates when price moves through the level in the
 *  direction of the order: buy stop on rise, sell stop on fall. Limit orders
 *  (including take-profit) activate on the opposite move. */
function triggersOnRise(t: Trigger): boolean {
  return (t.side === "buy") === (t.mode === "stop");
}

function triggerRank(t: Trigger): number {
  if (t.type === "order") return 0 + t.priority * 0.001;
  if (t.type === "sl") return 1;
  return 2;
}

/* ------------------------------------------------------------------ */
/* Core evaluation                                                     */
/* ------------------------------------------------------------------ */

export function evaluateTrading(
  commands: TradeCommand[],
  bars: Bar[],
  cursorIndex: number,
  opts?: { currency?: PaperCurrency }
): TradingResult {
  const accountCurrency: PaperCurrency = opts?.currency ?? "USD";
  const n = bars.length;
  const end = n === 0 ? -1 : Math.max(0, Math.min(Math.floor(cursorIndex), n - 1));

  let balance = PAPER_INITIAL_BALANCE;
  let position: PositionInternal | null = null;
  let working: WorkingOrderInternal[] = [];
  const fills: TradeFill[] = [];
  const history: ClosedTrade[] = [];

  const indexByTs = new Map<string, number>();
  bars.forEach((b, i) => {
    if (!indexByTs.has(b.ts)) indexByTs.set(b.ts, i);
  });

  const commandsByIndex = new Map<number, TradeCommand[]>();
  if (end >= 0) {
    for (const cmd of commands) {
      const idx = indexByTs.get(cmd.bar_ts);
      if (idx === undefined || idx > end) continue;
      const list = commandsByIndex.get(idx);
      if (list) list.push(cmd);
      else commandsByIndex.set(idx, [cmd]);
    }
  }

  const collectTriggers = (): Trigger[] => {
    const list: Trigger[] = [];
    working.forEach((o, idx) => {
      list.push({
        type: "order",
        order: o,
        side: o.side,
        mode: o.kind,
        price: o.price,
        priority: idx,
      });
    });
    if (position) {
      const exitSide: Side = position.side === "buy" ? "sell" : "buy";
      if (position.stop !== null) {
        list.push({ type: "sl", side: exitSide, mode: "stop", price: position.stop, priority: 1000 });
      }
      if (position.target !== null) {
        list.push({ type: "tp", side: exitSide, mode: "limit", price: position.target, priority: 2000 });
      }
    }
    return list;
  };

  const pushFill = (
    data: Omit<TradeFill, "id" | "bar_ts" | "index">,
    bar: Bar,
    index: number
  ): void => {
    fills.push({ id: `f${fills.length + 1}`, bar_ts: bar.ts, index, ...data });
  };

  /** Close `closedQty` of the current position at `price`; returns realized P&L. */
  const closeAgainstPosition = (
    closedQty: number,
    price: number,
    bar: Bar,
    index: number,
    reason: CloseReason
  ): number => {
    const pos = position!;
    const dir = pos.side === "buy" ? 1 : -1;
    const pnl = round2((price - pos.avg) * dir * closedQty);
    balance = round2(balance + pnl);
    const riskPerUnit = pos.stop !== null ? Math.abs(pos.avg - pos.stop) : null;
    history.push({
      id: `c${history.length + 1}`,
      position_side: pos.side,
      qty: closedQty,
      entry_avg: pos.avg,
      exit_price: round2(price),
      entry_bar_ts: pos.opened_bar_ts,
      entry_index: pos.opened_index,
      exit_bar_ts: bar.ts,
      exit_index: index,
      reason,
      pnl,
      pnl_pct: round2((pnl / (pos.avg * closedQty)) * 100),
      r_multiple:
        riskPerUnit !== null && riskPerUnit > EPS ? round2(pnl / (riskPerUnit * closedQty)) : null,
      bars_held: index - pos.opened_index,
      session: pos.session,
    });
    pos.qty = roundQty(pos.qty - closedQty);
    if (pos.qty <= 0) {
      pos.qty = 0;
      position = null;
    }
    return pnl;
  };

  const fill = (side: Side, qtyRaw: number, priceRaw: number, bar: Bar, index: number, src: FillSource): void => {
    const qty = roundQty(qtyRaw);
    if (qty <= 0 || !Number.isFinite(qty)) return;
    const price = round2(priceRaw);
    const pos = position;

    if (!pos) {
      position = {
        side,
        qty,
        avg: price,
        stop: src.stop ?? null,
        target: src.target ?? null,
        opened_index: index,
        opened_bar_ts: bar.ts,
        session: sessionKey(bar),
      };
      pushFill({ side, action: "entry", reason: src.kind, price, qty, pnl: null, position_side: side, order_id: src.order_id }, bar, index);
      return;
    }

    if (pos.side === side) {
      const total = roundQty(pos.qty + qty);
      pos.avg = round2((pos.avg * pos.qty + price * qty) / total);
      pos.qty = total;
      if (src.stop !== undefined && src.stop !== null) pos.stop = round2(src.stop);
      if (src.target !== undefined && src.target !== null) pos.target = round2(src.target);
      pushFill({ side, action: "entry", reason: src.kind, price, qty, pnl: null, position_side: side, order_id: src.order_id }, bar, index);
      return;
    }

    // Opposite side: net against the open position, possibly reversing.
    const closeQty = roundQty(Math.min(qty, pos.qty));
    const remainder = roundQty(qty - closeQty);
    let reason: CloseReason;
    if (src.kind === "sl") reason = "sl";
    else if (src.kind === "tp") reason = "tp";
    else if (src.kind === "close") reason = "manual";
    else if (src.kind === "market") reason = remainder > 0 ? "reverse" : "manual";
    else reason = "order";

    const closedSide = pos.side;
    const realized = closeAgainstPosition(closeQty, price, bar, index, reason);
    pushFill(
      { side, action: "exit", reason, price, qty: closeQty, pnl: realized, position_side: closedSide, order_id: src.order_id },
      bar,
      index
    );

    if (remainder > 0) {
      position = {
        side,
        qty: remainder,
        avg: price,
        stop: src.stop ?? null,
        target: src.target ?? null,
        opened_index: index,
        opened_bar_ts: bar.ts,
        session: sessionKey(bar),
      };
      pushFill(
        { side, action: "entry", reason: src.kind, price, qty: remainder, pnl: null, position_side: side, order_id: src.order_id },
        bar,
        index
      );
    }
  };

  const executeTrigger = (t: Trigger, price: number, bar: Bar, index: number): void => {
    if (t.type === "order" && t.order) {
      const order = t.order;
      if (!working.includes(order)) return;
      working = working.filter((o) => o !== order);
      fill(t.side, order.qty, price, bar, index, {
        kind: order.kind,
        stop: order.stop,
        target: order.target,
        order_id: order.id,
      });
      return;
    }
    if (t.type === "sl" || t.type === "tp") {
      if (!position) return;
      const level = t.type === "sl" ? position.stop : position.target;
      if (level === null || Math.abs(level - t.price) > 1e-6) return;
      const exitSide: Side = position.side === "buy" ? "sell" : "buy";
      fill(exitSide, position.qty, price, bar, index, { kind: t.type });
    }
  };

  const applyCommand = (cmd: TradeCommand, bar: Bar, index: number): void => {
    switch (cmd.type) {
      case "place": {
        const side = cmd.side;
        const qty = roundQty(cmd.qty ?? 0);
        if (!side || qty <= 0) return;
        const kind = cmd.kind ?? "market";
        const stop = cmd.stop === undefined || cmd.stop === null ? null : round2(cmd.stop);
        const target = cmd.target === undefined || cmd.target === null ? null : round2(cmd.target);
        if (kind === "market") {
          fill(side, qty, bar.close, bar, index, { kind: "market", stop, target });
          return;
        }
        const price = round2(cmd.price ?? 0);
        if (!Number.isFinite(price) || price <= 0) return;
        working.push({
          id: cmd.id,
          side,
          kind,
          qty,
          price,
          stop,
          target,
          created_index: index,
          created_bar_ts: bar.ts,
        });
        return;
      }
      case "close": {
        if (!position) return;
        const requested = cmd.qty !== undefined && cmd.qty !== null ? roundQty(cmd.qty) : position.qty;
        const qty = roundQty(Math.min(position.qty, requested));
        if (qty <= 0) return;
        const exitSide: Side = position.side === "buy" ? "sell" : "buy";
        fill(exitSide, qty, bar.close, bar, index, { kind: "close" });
        return;
      }
      case "bracket": {
        if (!position) return;
        if (cmd.stop !== undefined) position.stop = cmd.stop === null ? null : round2(cmd.stop);
        if (cmd.target !== undefined) position.target = cmd.target === null ? null : round2(cmd.target);
        return;
      }
      case "cancel": {
        working = working.filter((o) => o.id !== cmd.order_id);
        return;
      }
      case "modify": {
        const order = working.find((o) => o.id === cmd.order_id);
        if (order && typeof cmd.price === "number" && Number.isFinite(cmd.price) && cmd.price > 0) {
          order.price = round2(cmd.price);
        }
        return;
      }
      default:
        return;
    }
  };

  /** Gap / open handling: anything already beyond its trigger fills at the open. */
  const processOpen = (bar: Bar, index: number): void => {
    for (let guard = 0; guard < 200; guard++) {
      const hits = collectTriggers().filter((t) =>
        triggersOnRise(t) ? bar.open >= t.price - EPS : bar.open <= t.price + EPS
      );
      if (hits.length === 0) return;
      hits.sort((a, b) => triggerRank(a) - triggerRank(b));
      executeTrigger(hits[0], bar.open, bar, index);
    }
  };

  /** Nearest trigger level crossed while price moves monotonically from -> to. */
  const pickMoveHit = (list: Trigger[], from: number, to: number): { trigger: Trigger; price: number } | null => {
    if (to > from + EPS) {
      let best = Infinity;
      let cands: Trigger[] = [];
      for (const t of list) {
        if (!triggersOnRise(t)) continue;
        if (t.price >= from - EPS && t.price <= to + EPS) {
          if (t.price < best - EPS) {
            best = t.price;
            cands = [t];
          } else if (Math.abs(t.price - best) <= EPS) {
            cands.push(t);
          }
        }
      }
      if (cands.length === 0) return null;
      cands.sort((a, b) => triggerRank(a) - triggerRank(b));
      return { trigger: cands[0], price: best };
    }
    if (to < from - EPS) {
      let best = -Infinity;
      let cands: Trigger[] = [];
      for (const t of list) {
        if (triggersOnRise(t)) continue;
        if (t.price <= from + EPS && t.price >= to - EPS) {
          if (t.price > best + EPS) {
            best = t.price;
            cands = [t];
          } else if (Math.abs(t.price - best) <= EPS) {
            cands.push(t);
          }
        }
      }
      if (cands.length === 0) return null;
      cands.sort((a, b) => triggerRank(a) - triggerRank(b));
      return { trigger: cands[0], price: best };
    }
    return null;
  };

  const processMove = (bar: Bar, index: number, fromRaw: number, to: number): void => {
    let from = fromRaw;
    for (let guard = 0; guard < 200; guard++) {
      const hit = pickMoveHit(collectTriggers(), from, to);
      if (!hit) return;
      executeTrigger(hit.trigger, hit.price, bar, index);
      from = hit.price;
    }
  };

  for (let i = 0; i <= end; i++) {
    const bar = bars[i];
    processOpen(bar, i);
    // Up bar: open -> low -> high -> close. Down bar: open -> high -> low -> close.
    const first = bar.close >= bar.open ? bar.low : bar.high;
    const second = bar.close >= bar.open ? bar.high : bar.low;
    let cursorPrice = bar.open;
    for (const point of [first, second, bar.close]) {
      processMove(bar, i, cursorPrice, point);
      cursorPrice = point;
    }
    const cmds = commandsByIndex.get(i);
    if (cmds) {
      for (const cmd of cmds) applyCommand(cmd, bar, i);
    }
  }

  /* ---------------- Snapshot views ---------------- */

  const lastBar = end >= 0 ? bars[end] : null;
  const lastPrice = lastBar ? lastBar.close : null;

  // Read through a helper: TypeScript's control-flow analysis cannot see writes
  // that happen inside the matching closures above, so it would narrow to null.
  const readPosition = (): PositionInternal | null => position;
  const readWorking = (): WorkingOrderInternal[] => working;

  let positionView: OpenPositionView | null = null;
  const pos = readPosition();
  if (pos && lastPrice !== null) {
    const dir = pos.side === "buy" ? 1 : -1;
    const upnl = round2((lastPrice - pos.avg) * dir * pos.qty);
    const margin = round2((lastPrice * pos.qty) / PAPER_LEVERAGE);
    const riskAmount = pos.stop !== null ? round2(Math.abs(pos.avg - pos.stop) * pos.qty) : null;
    const rewardAmount = pos.target !== null ? round2(Math.abs(pos.target - pos.avg) * pos.qty) : null;
    positionView = {
      side: pos.side,
      qty: pos.qty,
      avg_price: pos.avg,
      last_price: lastPrice,
      stop: pos.stop,
      target: pos.target,
      unrealized_pnl: upnl,
      unrealized_pct: pos.avg > 0 ? round2(((lastPrice - pos.avg) / pos.avg) * 100 * dir) : 0,
      margin,
      risk_amount: riskAmount,
      reward_amount: rewardAmount,
      rr: riskAmount !== null && riskAmount > 0 && rewardAmount !== null ? round2(rewardAmount / riskAmount) : null,
      opened_bar_ts: pos.opened_bar_ts,
      bars_held: end - pos.opened_index,
      session: pos.session,
    };
  }

  const orders: WorkingOrderView[] = readWorking().map((o) => ({
    id: o.id,
    side: o.side,
    kind: o.kind,
    qty: o.qty,
    price: o.price,
    stop: o.stop,
    target: o.target,
    created_bar_ts: o.created_bar_ts,
    distance: lastPrice !== null ? round2(o.price - lastPrice) : 0,
    distance_pct: lastPrice ? round2(((o.price - lastPrice) / lastPrice) * 100) : 0,
  }));

  const realizedPnl = round2(balance - PAPER_INITIAL_BALANCE);
  const unrealizedRaw = positionView ? positionView.unrealized_pnl : 0;
  const equity = round2(balance + unrealizedRaw);
  const marginUsed = positionView ? positionView.margin : 0;
  const freeMargin = round2(equity - marginUsed);

  const stats = computeStats(history);

  const equityCurve: EquityPoint[] = [];
  if (bars.length > 0) equityCurve.push({ bar_ts: bars[0].ts, value: PAPER_INITIAL_BALANCE });
  let running = PAPER_INITIAL_BALANCE;
  for (const t of history) {
    running = round2(running + t.pnl);
    equityCurve.push({ bar_ts: t.exit_bar_ts, value: running });
  }

  const account: PaperAccount = {
    initial_balance: PAPER_INITIAL_BALANCE,
    leverage: PAPER_LEVERAGE,
    currency: accountCurrency,
    balance,
    equity,
    realized_pnl: realizedPnl,
    unrealized_pnl: unrealizedRaw,
    margin_used: marginUsed,
    free_margin: freeMargin,
    margin_level: marginUsed > 0 ? round2((equity / marginUsed) * 100) : null,
    total_return_pct: round2(((equity - PAPER_INITIAL_BALANCE) / PAPER_INITIAL_BALANCE) * 100),
    max_drawdown: stats.max_drawdown,
    max_drawdown_pct: stats.max_drawdown_pct,
  };

  return {
    account,
    position: positionView,
    orders,
    fills,
    history,
    stats,
    equity_curve: equityCurve,
    last_price: lastPrice,
    last_bar_ts: lastBar ? lastBar.ts : null,
    cursor_index: end,
  };
}

/* ------------------------------------------------------------------ */
/* Statistics                                                          */
/* ------------------------------------------------------------------ */

function emptySideStat(): SideStat {
  return { trades: 0, wins: 0, losses: 0, win_rate: null, net_pnl: 0, total_r: 0, avg_r: null };
}

function accumulateSide(stat: SideStat, t: ClosedTrade): void {
  stat.trades += 1;
  if (t.pnl > 0) stat.wins += 1;
  else if (t.pnl < 0) stat.losses += 1;
  stat.net_pnl = round2(stat.net_pnl + t.pnl);
  stat.total_r = round2(stat.total_r + (t.r_multiple ?? 0));
}

function finalizeSide(stat: SideStat): void {
  const decided = stat.wins + stat.losses;
  stat.win_rate = decided > 0 ? stat.wins / decided : null;
  stat.avg_r = stat.trades > 0 ? round2(stat.total_r / stat.trades) : null;
}

export function computeStats(history: ClosedTrade[]): TradingStats {
  const wins = history.filter((t) => t.pnl > 0);
  const losses = history.filter((t) => t.pnl < 0);
  const breakeven = history.length - wins.length - losses.length;
  const grossProfit = round2(wins.reduce((s, t) => s + t.pnl, 0));
  const grossLoss = round2(Math.abs(losses.reduce((s, t) => s + t.pnl, 0)));
  const netPnl = round2(history.reduce((s, t) => s + t.pnl, 0));
  const decided = wins.length + losses.length;
  const totalR = round2(history.reduce((s, t) => s + (t.r_multiple ?? 0), 0));
  const rCount = history.filter((t) => t.r_multiple !== null).length;

  const bySide: Record<Side, SideStat> = { buy: emptySideStat(), sell: emptySideStat() };
  const bySession: Record<string, SideStat> = {};
  for (const t of history) {
    accumulateSide(bySide[t.position_side], t);
    if (!bySession[t.session]) bySession[t.session] = emptySideStat();
    accumulateSide(bySession[t.session], t);
  }
  finalizeSide(bySide.buy);
  finalizeSide(bySide.sell);
  Object.values(bySession).forEach(finalizeSide);

  // Realized equity curve drawdown.
  let bal = PAPER_INITIAL_BALANCE;
  let peak = PAPER_INITIAL_BALANCE;
  let maxDd = 0;
  let maxDdPct = 0;
  for (const t of history) {
    bal = round2(bal + t.pnl);
    if (bal > peak) peak = bal;
    const dd = round2(peak - bal);
    if (dd > maxDd) maxDd = dd;
    if (peak > 0) {
      const ddPct = (dd / peak) * 100;
      if (ddPct > maxDdPct) maxDdPct = ddPct;
    }
  }

  return {
    trades: history.length,
    wins: wins.length,
    losses: losses.length,
    breakeven,
    win_rate: decided > 0 ? wins.length / decided : null,
    net_pnl: netPnl,
    gross_profit: grossProfit,
    gross_loss: grossLoss,
    profit_factor: grossLoss > 0 ? round2(grossProfit / grossLoss) : null,
    avg_win: wins.length > 0 ? round2(grossProfit / wins.length) : null,
    avg_loss: losses.length > 0 ? round2(grossLoss / losses.length) : null,
    payoff_ratio:
      wins.length > 0 && losses.length > 0 && grossLoss > 0
        ? round2(grossProfit / wins.length / (grossLoss / losses.length))
        : null,
    expectancy: history.length > 0 ? round2(netPnl / history.length) : null,
    largest_win: wins.length > 0 ? round2(Math.max(...wins.map((t) => t.pnl))) : null,
    largest_loss: losses.length > 0 ? round2(Math.min(...losses.map((t) => t.pnl))) : null,
    max_drawdown: round2(maxDd),
    max_drawdown_pct: round2(maxDdPct),
    total_volume: roundQty(history.reduce((s, t) => s + t.qty, 0)),
    total_r: totalR,
    avg_r: rCount > 0 ? round2(totalR / rCount) : null,
    by_side: bySide,
    by_session: bySession,
  };
}

/* ------------------------------------------------------------------ */
/* Suggestions & validation                                            */
/* ------------------------------------------------------------------ */

function atrOfBar(bar: Bar): number {
  const atr = bar.atr;
  if (typeof atr === "number" && atr > 0) return atr;
  return Math.max(bar.high - bar.low, 0.5);
}

/** Default bracket around a market entry: 0.8x ATR stop and `rr`x reward. */
export function suggestBracketPrices(
  side: Side,
  entry: number,
  bar: Bar | null,
  rr = 2
): { stop: number; target: number } {
  const dist = Math.max(0.5, round2((bar ? atrOfBar(bar) : 5) * 0.8));
  const dir = side === "buy" ? 1 : -1;
  return {
    stop: round2(entry - dir * dist),
    target: round2(entry + dir * dist * rr),
  };
}

/** Default price for a pending order: 0.5x ATR away from the current close. */
export function suggestPendingPrice(side: Side, kind: PendingKind, current: number, bar: Bar | null): number {
  const offset = Math.max(0.5, round2((bar ? atrOfBar(bar) : 5) * 0.5));
  const buy = side === "buy";
  if (kind === "limit") return round2(buy ? current - offset : current + offset);
  return round2(buy ? current + offset : current - offset);
}

export function validateEntryBracket(side: Side, entry: number, stop: number | null, target: number | null): string | null {
  if (!Number.isFinite(entry) || entry <= 0) return "开仓价必须是大于 0 的数字";
  if (stop !== null) {
    if (!Number.isFinite(stop) || stop <= 0) return "止损价必须是大于 0 的数字";
    if (side === "buy" && !(stop < entry)) return "买入（做多）的止损价必须低于开仓价";
    if (side === "sell" && !(stop > entry)) return "卖出（做空）的止损价必须高于开仓价";
  }
  if (target !== null) {
    if (!Number.isFinite(target) || target <= 0) return "止盈价必须是大于 0 的数字";
    if (side === "buy" && !(target > entry)) return "买入（做多）的止盈价必须高于开仓价";
    if (side === "sell" && !(target < entry)) return "卖出（做空）的止盈价必须低于开仓价";
  }
  return null;
}

export function validatePendingPrice(side: Side, kind: PendingKind, price: number, current: number): string | null {
  if (!Number.isFinite(price) || price <= 0) return "委托价必须是大于 0 的数字";
  if (kind === "limit") {
    if (side === "buy" && !(price < current)) return "买入限价必须低于当前价（想立即成交请直接用 BUY 市价买入）";
    if (side === "sell" && !(price > current)) return "卖出限价必须高于当前价（想立即成交请直接用 SELL 市价卖出）";
  } else {
    if (side === "buy" && !(price > current)) return "买入止损（突破买入）必须高于当前价";
    if (side === "sell" && !(price < current)) return "卖出止损（跌破卖出）必须低于当前价";
  }
  return null;
}

export function validatePositionBracket(
  positionSide: Side,
  current: number,
  stop: number | null,
  target: number | null
): string | null {
  if (stop !== null) {
    if (!Number.isFinite(stop) || stop <= 0) return "止损价必须是大于 0 的数字";
    if (positionSide === "buy" && !(stop < current)) return "多头持仓的止损价必须低于当前价";
    if (positionSide === "sell" && !(stop > current)) return "空头持仓的止损价必须高于当前价";
  }
  if (target !== null) {
    if (!Number.isFinite(target) || target <= 0) return "止盈价必须是大于 0 的数字";
    if (positionSide === "buy" && !(target > current)) return "多头持仓的止盈价必须高于当前价";
    if (positionSide === "sell" && !(target < current)) return "空头持仓的止盈价必须低于当前价";
  }
  return null;
}

/* ------------------------------------------------------------------ */
/* Persistence                                                         */
/* ------------------------------------------------------------------ */

const STORAGE_KEY = "gold-pa-replay-trading-v2";

/** Commands are scoped per instrument so switching symbols never leaks trades. */
export function tradeCommandsStorageKey(symbol: string): string {
  return `${STORAGE_KEY}:${(symbol || "XAUUSD").toUpperCase()}`;
}

function parseCommandList(raw: string | null): TradeCommand[] {
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((x): x is TradeCommand => {
      if (!x || typeof x !== "object") return false;
      const c = x as Partial<TradeCommand>;
      if (typeof c.id !== "string" || typeof c.bar_ts !== "string" || typeof c.created_at !== "string") return false;
      return (
        c.type === "place" ||
        c.type === "close" ||
        c.type === "bracket" ||
        c.type === "cancel" ||
        c.type === "modify"
      );
    });
  } catch {
    return [];
  }
}

export function loadTradeCommands(symbol = "XAUUSD"): TradeCommand[] {
  try {
    const key = tradeCommandsStorageKey(symbol);
    const raw = window.localStorage.getItem(key);
    if (raw) return parseCommandList(raw);
    // One-time migration: the pre-v0.13.0 store was a single global list.
    const legacy = window.localStorage.getItem(STORAGE_KEY);
    if (legacy && symbol.toUpperCase() === "XAUUSD") {
      const commands = parseCommandList(legacy);
      window.localStorage.setItem(key, JSON.stringify(commands));
      window.localStorage.removeItem(STORAGE_KEY);
      return commands;
    }
    return [];
  } catch {
    return [];
  }
}

export function saveTradeCommands(commands: TradeCommand[], symbol = "XAUUSD"): void {
  try {
    window.localStorage.setItem(tradeCommandsStorageKey(symbol), JSON.stringify(commands));
  } catch {
    // storage unavailable (private mode / quota) — keep in-memory state only
  }
}

export function makeCommandId(): string {
  return `cmd_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

/* ------------------------------------------------------------------ */
/* Labels & export                                                     */
/* ------------------------------------------------------------------ */

export function sideCN(side: Side): string {
  return side === "buy" ? "买入" : "卖出";
}

export function positionSideCN(side: Side): string {
  return side === "buy" ? "多头" : "空头";
}

export function closeReasonCN(reason: CloseReason): string {
  switch (reason) {
    case "sl":
      return "止损";
    case "tp":
      return "止盈";
    case "reverse":
      return "反手";
    case "order":
      return "挂单成交";
    default:
      return "手动平仓";
  }
}

export function orderKindCN(kind: PendingKind): string {
  return kind === "limit" ? "限价" : "止损";
}

export function tradesToCsv(
  history: ClosedTrade[],
  opts?: { currency?: string; qtyUnit?: string }
): string {
  const currency = opts?.currency ?? "USD";
  const qtyUnit = opts?.qtyUnit ?? "盎司";
  const header = [
    "序号",
    "开仓时间(北京时间)",
    "平仓时间(北京时间)",
    "方向",
    `数量(${qtyUnit})`,
    "开仓均价",
    "平仓价",
    "平仓原因",
    "持有K线",
    `盈亏(${currency})`,
    "盈亏(%)",
    "R倍数",
    "时段",
  ];
  const rows = history.map((t, i) =>
    [
      String(i + 1),
      t.entry_bar_ts,
      t.exit_bar_ts,
      t.position_side === "buy" ? "多" : "空",
      String(t.qty),
      t.entry_avg.toFixed(2),
      t.exit_price.toFixed(2),
      closeReasonCN(t.reason),
      String(t.bars_held),
      t.pnl.toFixed(2),
      t.pnl_pct.toFixed(2),
      t.r_multiple !== null ? t.r_multiple.toFixed(2) : "",
      t.session,
    ]
      .map((v) => `"${String(v).replace(/"/g, '""')}"`)
      .join(",")
  );
  return "\uFEFF" + [header.map((h) => `"${h}"`).join(","), ...rows].join("\r\n");
}

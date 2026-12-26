import test from "node:test";
import assert from "node:assert/strict";
import {
  PAPER_INITIAL_BALANCE,
  PAPER_LEVERAGE,
  evaluateTrading,
  paperCurrencyFor,
  qtyUnitFor,
  suggestBracketPrices,
  suggestPendingPrice,
  tradesToCsv,
  validateEntryBracket,
  validatePendingPrice,
  validatePositionBracket,
  type TradeCommand,
} from "../src/lib/replayTrading.ts";
import type { Bar } from "../src/types";

let seq = 0;
function C(bar_ts: string, partial: Omit<TradeCommand, "id" | "created_at" | "bar_ts">): TradeCommand {
  seq += 1;
  return { id: `cmd${seq}`, created_at: "2026-12-26T00:00:00Z", bar_ts, ...partial };
}

function makeBar(ts: string, o: number, h: number, l: number, c: number, extra: Partial<Bar> = {}): Bar {
  return {
    ts,
    session_date: "2026-12-25",
    gold_session: "us",
    open: o,
    high: h,
    low: l,
    close: c,
    is_complete: true,
    ema20: null,
    atr: 4,
    bar_type: null,
    bar_type_zh: null,
    market_cycle: null,
    ...extra,
  };
}

const BARS = [
  makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
  makeBar("2026-12-25T01:05:00Z", 100, 106, 99.5, 105),
  makeBar("2026-12-25T01:10:00Z", 105, 106, 103, 104),
  makeBar("2026-12-25T01:15:00Z", 104, 109, 103, 108),
];

test("empty bars produce a clean initial account", () => {
  const r = evaluateTrading([], [], 0);
  assert.equal(r.last_price, null);
  assert.equal(r.position, null);
  assert.equal(r.fills.length, 0);
  assert.equal(r.history.length, 0);
  assert.equal(r.account.equity, PAPER_INITIAL_BALANCE);
  assert.equal(r.account.balance, PAPER_INITIAL_BALANCE);
  assert.equal(r.stats.trades, 0);
  assert.equal(r.stats.win_rate, null);
});

test("market buy fills at the current replay close and marks to market as bars advance", () => {
  const orders = [C(BARS[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 })];
  const r0 = evaluateTrading(orders, BARS, 0);
  assert.equal(r0.fills.length, 1);
  assert.equal(r0.fills[0].price, 100);
  assert.equal(r0.fills[0].action, "entry");
  assert.equal(r0.position?.qty, 10);
  assert.equal(r0.position?.avg_price, 100);
  assert.equal(r0.position?.unrealized_pnl, 0);
  assert.equal(r0.account.balance, PAPER_INITIAL_BALANCE);
  assert.equal(r0.account.margin_used, 10); // 100 * 10 / 100
  assert.equal(r0.account.free_margin, PAPER_INITIAL_BALANCE - 10);

  const r1 = evaluateTrading(orders, BARS, 1);
  assert.equal(r1.position?.unrealized_pnl, 50); // (105 - 100) * 10
  assert.equal(r1.position?.unrealized_pct, 5);
  assert.equal(r1.account.equity, 100050);
  assert.equal(r1.account.realized_pnl, 0);
  assert.equal(r1.account.margin_used, 10.5); // 105 * 10 / 100
  assert.equal(r1.account.free_margin, 100039.5);

  // Cursor time-travel: earlier cursor shows the earlier state again.
  const back = evaluateTrading(orders, BARS, 0);
  assert.equal(back.position?.last_price, 100);
  assert.equal(back.account.equity, PAPER_INITIAL_BALANCE);
});

test("market sell opens a short and floating P&L has the opposite sign", () => {
  const orders = [C(BARS[0].ts, { type: "place", side: "sell", kind: "market", qty: 5 })];
  const r = evaluateTrading(orders, BARS, 1);
  assert.equal(r.position?.side, "sell");
  assert.equal(r.position?.avg_price, 100);
  assert.equal(r.position?.unrealized_pnl, -25); // (100 - 105) * 5
  assert.equal(r.position?.unrealized_pct, -5);
  assert.equal(r.fills[0].side, "sell");
  assert.equal(r.fills[0].action, "entry");
});

test("manual close realizes P&L, updates balance and stats, and leaves no position", () => {
  const orders = [
    C(BARS[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(BARS[1].ts, { type: "close" }),
  ];
  const r = evaluateTrading(orders, BARS, 1);
  assert.equal(r.position, null);
  assert.equal(r.fills.length, 2);
  assert.equal(r.fills[1].action, "exit");
  assert.equal(r.fills[1].price, 105);
  assert.equal(r.fills[1].pnl, 50);
  assert.equal(r.fills[1].reason, "manual");
  assert.equal(r.account.balance, 100050);
  assert.equal(r.account.realized_pnl, 50);
  assert.equal(r.account.unrealized_pnl, 0);
  assert.equal(r.account.equity, 100050);
  assert.equal(r.account.margin_used, 0);
  assert.equal(r.history.length, 1);
  assert.equal(r.history[0].pnl, 50);
  assert.equal(r.history[0].pnl_pct, 5);
  assert.equal(r.history[0].reason, "manual");
  assert.equal(r.history[0].bars_held, 1);
  assert.equal(r.stats.trades, 1);
  assert.equal(r.stats.wins, 1);
  assert.equal(r.stats.win_rate, 1);
  assert.equal(r.stats.net_pnl, 50);
  assert.equal(r.stats.profit_factor, null);
});

test("adding to a position averages the entry; partial close realizes pro-rata P&L", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 111, 99, 110),
    makeBar("2026-12-25T01:10:00Z", 110, 121, 109, 120),
  ];
  const orders = [
    C(bars[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(bars[1].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(bars[2].ts, { type: "close", qty: 5 }),
  ];
  const r = evaluateTrading(orders, bars, 2);
  assert.equal(r.position?.qty, 15);
  assert.equal(r.position?.avg_price, 105);
  assert.equal(r.history.length, 1);
  assert.equal(r.history[0].qty, 5);
  assert.equal(r.history[0].entry_avg, 105);
  assert.equal(r.history[0].pnl, 75); // (120 - 105) * 5
  assert.equal(r.account.balance, 100075);
  assert.equal(r.position?.unrealized_pnl, 225); // (120 - 105) * 15
  assert.equal(r.account.equity, 100300);
});

test("opposite market order larger than the position closes and reverses", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 100, 98, 99),
    makeBar("2026-12-25T01:10:00Z", 99, 103, 98, 102),
  ];
  const orders = [
    C(bars[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(bars[1].ts, { type: "place", side: "sell", kind: "market", qty: 15 }),
  ];
  const r = evaluateTrading(orders, bars, 1);
  assert.equal(r.position?.side, "sell");
  assert.equal(r.position?.qty, 5);
  assert.equal(r.position?.avg_price, 99);
  assert.equal(r.history.length, 1);
  assert.equal(r.history[0].reason, "reverse");
  assert.equal(r.history[0].pnl, -10); // (99 - 100) * 10
  assert.equal(r.fills.filter((f) => f.action === "entry").length, 2);
  assert.equal(r.fills.filter((f) => f.action === "exit").length, 1);

  const r2 = evaluateTrading(orders, bars, 2);
  assert.equal(r2.position?.unrealized_pnl, -15); // (99 - 102) * 5
  assert.equal(r2.account.equity, 99975);
});

test("two working orders at the same price both fill on the same bar", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 101, 95, 98),
  ];
  const orders = [
    C(bars[0].ts, { type: "place", side: "buy", kind: "limit", qty: 5, price: 97 }),
    C(bars[0].ts, { type: "place", side: "buy", kind: "limit", qty: 5, price: 97 }),
  ];
  const r = evaluateTrading(orders, bars, 1);
  assert.equal(r.orders.length, 0);
  assert.equal(r.position?.qty, 10);
  assert.equal(r.position?.avg_price, 97);
  assert.equal(r.fills.length, 2);
});

test("attached bracket: green bar hits stop first even if the high also reaches target", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 112, 94, 108), // up bar: open -> low -> high -> close
  ];
  const orders = [
    C(bars[0].ts, {
      type: "place",
      side: "buy",
      kind: "market",
      qty: 10,
      stop: 95,
      target: 110,
    }),
  ];
  const r = evaluateTrading(orders, bars, 1);
  assert.equal(r.position, null);
  assert.equal(r.history.length, 1);
  assert.equal(r.history[0].reason, "sl");
  assert.equal(r.history[0].exit_price, 95);
  assert.equal(r.history[0].pnl, -50);
  assert.equal(r.history[0].r_multiple, -1);
});

test("attached bracket: red bar hits target first when the high comes before the low", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 108, 112, 94, 100), // down bar: open -> high -> low -> close
  ];
  const orders = [
    C(bars[0].ts, {
      type: "place",
      side: "buy",
      kind: "market",
      qty: 10,
      stop: 95,
      target: 110,
    }),
  ];
  const r = evaluateTrading(orders, bars, 1);
  assert.equal(r.history[0].reason, "tp");
  assert.equal(r.history[0].exit_price, 110);
  assert.equal(r.history[0].pnl, 100);
  assert.equal(r.history[0].r_multiple, 2);
});

test("short brackets: TP is a buy limit (hit on the way down), SL is a buy stop (hit on the way up)", () => {
  // Green bar: low first -> target 90 hit before stop 105.
  const green = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 108, 89, 106),
  ];
  const shortOrders = [
    C(green[0].ts, { type: "place", side: "sell", kind: "market", qty: 10, stop: 105, target: 90 }),
  ];
  const win = evaluateTrading(shortOrders, green, 1);
  assert.equal(win.history[0].reason, "tp");
  assert.equal(win.history[0].exit_price, 90);
  assert.equal(win.history[0].pnl, 100);

  // Red bar: high first -> stop 105 hit before target 90.
  const red = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 101, 106, 89, 92),
  ];
  const shortOrders2 = [
    C(red[0].ts, { type: "place", side: "sell", kind: "market", qty: 10, stop: 105, target: 90 }),
  ];
  const loss = evaluateTrading(shortOrders2, red, 1);
  assert.equal(loss.history[0].reason, "sl");
  assert.equal(loss.history[0].exit_price, 105);
  assert.equal(loss.history[0].pnl, -50);
});

test("gap through stop or target fills at the bar open, not at the bracket price", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 90, 92, 88, 91), // gaps below stop 95
  ];
  const orders = [
    C(bars[0].ts, { type: "place", side: "buy", kind: "market", qty: 10, stop: 95, target: 110 }),
  ];
  const r = evaluateTrading(orders, bars, 1);
  assert.equal(r.history[0].reason, "sl");
  assert.equal(r.history[0].exit_price, 90);
  assert.equal(r.history[0].pnl, -100);

  const bars2 = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 115, 116, 114, 115), // gaps above target 110
  ];
  const r2 = evaluateTrading(orders, bars2, 1);
  assert.equal(r2.history[0].reason, "tp");
  assert.equal(r2.history[0].exit_price, 115);
  assert.equal(r2.history[0].pnl, 150);
});

test("pending buy limit fills when price trades down to it; gaps fill at the open", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 101, 96, 99),
  ];
  const orders = [C(bars[0].ts, { type: "place", side: "buy", kind: "limit", qty: 10, price: 98 })];
  const r0 = evaluateTrading(orders, bars, 0);
  assert.equal(r0.position, null);
  assert.equal(r0.orders.length, 1);
  assert.equal(r0.orders[0].price, 98);
  assert.equal(r0.orders[0].distance, -2);

  const r1 = evaluateTrading(orders, bars, 1);
  assert.equal(r1.orders.length, 0);
  assert.equal(r1.position?.avg_price, 98);
  assert.equal(r1.position?.qty, 10);
  assert.equal(r1.fills[0].reason, "limit");
  assert.equal(r1.fills[0].index, 1);

  const gap = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 95, 97, 94, 96),
  ];
  const r2 = evaluateTrading(orders, gap, 1);
  assert.equal(r2.position?.avg_price, 95); // price improvement at the open
});

test("pending order with attached bracket: brackets become active on the fill bar", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 101, 96, 99),
    makeBar("2026-12-25T01:10:00Z", 99, 104, 98, 103),
    makeBar("2026-12-25T01:15:00Z", 103, 109, 102, 108),
  ];
  const orders = [
    C(bars[0].ts, { type: "place", side: "buy", kind: "limit", qty: 10, price: 98, stop: 95, target: 105 }),
  ];
  const r1 = evaluateTrading(orders, bars, 1);
  assert.equal(r1.position?.avg_price, 98);
  assert.equal(r1.position?.stop, 95);
  assert.equal(r1.position?.target, 105);
  const r3 = evaluateTrading(orders, bars, 3);
  assert.equal(r3.position, null);
  assert.equal(r3.history[0].reason, "tp");
  assert.equal(r3.history[0].exit_price, 105);
  assert.equal(r3.history[0].pnl, 70);
  assert.equal(r3.history[0].entry_bar_ts, bars[1].ts);
});

test("pending sell stop (breakout) fills on the way down and opens a short", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 100.5, 96, 99),
    makeBar("2026-12-25T01:10:00Z", 99, 104, 98, 103),
  ];
  const orders = [C(bars[0].ts, { type: "place", side: "sell", kind: "stop", qty: 10, price: 97 })];
  const r1 = evaluateTrading(orders, bars, 1);
  assert.equal(r1.position?.side, "sell");
  assert.equal(r1.position?.avg_price, 97);
  assert.equal(r1.fills[0].reason, "stop");

  const r2 = evaluateTrading(orders, bars, 2);
  assert.equal(r2.position?.unrealized_pnl, -60); // (97 - 103) * 10
});

test("bracket command sets, updates and removes stop/target on the open position", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 101, 97, 100),
    makeBar("2026-12-25T01:10:00Z", 100, 101, 94, 100),
    makeBar("2026-12-25T01:15:00Z", 100, 110, 96, 109),
  ];
  const orders = [
    C(bars[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(bars[0].ts, { type: "bracket", stop: 95 }),
    C(bars[1].ts, { type: "bracket", stop: null, target: 108 }),
  ];
  const r0 = evaluateTrading(orders, bars, 0);
  assert.equal(r0.position?.stop, 95);
  assert.equal(r0.position?.target, null);

  // At the end of bar 1 the bracket command of bar 1 has replaced stop with target.
  const r1 = evaluateTrading(orders, bars, 1);
  assert.equal(r1.position?.stop, null);
  assert.equal(r1.position?.target, 108);

  const r2 = evaluateTrading(orders, bars, 2);
  assert.equal(r2.position?.stop, null); // removed before the low of bar 2
  assert.equal(r2.position?.target, 108);
  assert.equal(r2.history.length, 0);

  const r3 = evaluateTrading(orders, bars, 3);
  assert.equal(r3.history[0].reason, "tp");
  assert.equal(r3.history[0].exit_price, 108);
  assert.equal(r3.history[0].pnl, 80);

  // Stop set at bar 0 stays active from bar 1 and triggers on bar 1.
  const stopOnly = [
    C(bars[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(bars[0].ts, { type: "bracket", stop: 98 }),
  ];
  const rStop = evaluateTrading(stopOnly, bars, 1);
  assert.equal(rStop.history[0].reason, "sl");
  assert.equal(rStop.history[0].exit_price, 98);
  assert.equal(rStop.history[0].pnl, -20);
});

test("cancel and modify commands update working orders", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
    makeBar("2026-12-25T01:05:00Z", 100, 101, 96, 100),
    makeBar("2026-12-25T01:10:00Z", 100, 101, 97, 100),
  ];
  const placeLow = [C(bars[0].ts, { type: "place", side: "buy", kind: "limit", qty: 10, price: 95 })];
  // bar 1 low is 96, so the 95 order is untouched -> cancel at bar 1 removes it before bar 2.
  const canceled = [...placeLow, C(bars[1].ts, { type: "cancel", order_id: placeLow[0].id })];
  const rCancel = evaluateTrading(canceled, bars, 2);
  assert.equal(rCancel.position, null);
  assert.equal(rCancel.orders.length, 0);

  // Modify the 95 limit up to 98 at bar 1; bar 2 (low 97) fills it.
  const modified = [
    ...placeLow,
    C(bars[1].ts, { type: "modify", order_id: placeLow[0].id, price: 98 }),
  ];
  const rMod = evaluateTrading(modified, bars, 2);
  assert.equal(rMod.position?.avg_price, 98);
  assert.equal(rMod.fills[0].index, 2);
});

test("commands placed on future bars are ignored and seeking back removes their effects", () => {
  const orders = [
    C(BARS[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(BARS[3].ts, { type: "close" }),
  ];
  const early = evaluateTrading(orders, BARS, 2);
  assert.equal(early.position?.qty, 10);
  assert.equal(early.history.length, 0);
  assert.equal(early.account.realized_pnl, 0);
  assert.equal(early.fills.length, 1);

  const r0 = evaluateTrading(orders, BARS, 0);
  assert.equal(r0.position?.qty, 10);
  assert.equal(r0.history.length, 0);

  const late = evaluateTrading(orders, BARS, 3);
  assert.equal(late.position, null);
  assert.equal(late.history.length, 1);
  assert.equal(late.history[0].pnl, 80);
});

test("statistics: win rate, profit factor, payoff, drawdown and long/short split", () => {
  const bars = [
    makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100, { gold_session: "asian" }),
    makeBar("2026-12-25T01:05:00Z", 100, 106, 99, 105, { gold_session: "asian" }),
    makeBar("2026-12-25T01:10:00Z", 105, 106, 99, 104, { gold_session: "us" }),
    makeBar("2026-12-25T01:15:00Z", 104, 108, 99, 99, { gold_session: "us" }),
    makeBar("2026-12-25T01:20:00Z", 99, 99, 93, 94, { gold_session: "us" }),
  ];
  const orders = [
    // Trade 1: long 10 @100, manual close @105 -> +50 (no stop -> no R)
    C(bars[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(bars[1].ts, { type: "close" }),
    // Trade 2: short 10 @105, stop 110, target 100 -> bar 3 low 99 hits TP -> +50, R = +1
    C(bars[1].ts, { type: "place", side: "sell", kind: "market", qty: 10, stop: 110, target: 100 }),
    // Trade 3: long 10 @99, stop 95, target 110 -> bar 4 low 93 hits SL -> -40, R = -1
    C(bars[3].ts, { type: "place", side: "buy", kind: "market", qty: 10, stop: 95, target: 110 }),
  ];
  const r = evaluateTrading(orders, bars, 4);
  assert.equal(r.history.length, 3);
  assert.deepEqual(
    r.history.map((t) => t.pnl),
    [50, 50, -40]
  );
  assert.equal(r.history[1].reason, "tp");
  assert.equal(r.history[1].r_multiple, 1);
  assert.equal(r.history[2].reason, "sl");
  assert.equal(r.history[2].r_multiple, -1);

  const s = r.stats;
  assert.equal(s.trades, 3);
  assert.equal(s.wins, 2);
  assert.equal(s.losses, 1);
  assert.ok(s.win_rate !== null && Math.abs(s.win_rate - 2 / 3) < 1e-9);
  assert.equal(s.net_pnl, 60);
  assert.equal(s.gross_profit, 100);
  assert.equal(s.gross_loss, 40);
  assert.equal(s.profit_factor, 2.5);
  assert.equal(s.avg_win, 50);
  assert.equal(s.avg_loss, 40);
  assert.equal(s.payoff_ratio, 1.25);
  assert.equal(s.expectancy, 20);
  assert.equal(s.largest_win, 50);
  assert.equal(s.largest_loss, -40);
  assert.equal(s.max_drawdown, 40);
  assert.equal(s.max_drawdown_pct, 0.04);
  assert.equal(s.total_volume, 30);
  assert.equal(s.total_r, 0);
  assert.equal(s.avg_r, 0);

  assert.equal(s.by_side.buy.trades, 2);
  assert.equal(s.by_side.buy.wins, 1);
  assert.equal(s.by_side.buy.losses, 1);
  assert.equal(s.by_side.buy.net_pnl, 10);
  assert.equal(s.by_side.sell.trades, 1);
  assert.equal(s.by_side.sell.wins, 1);
  assert.equal(s.by_side.sell.net_pnl, 50);
  // Sections of bars 1-4 are all "us"? bars[1] is asian; short opened on bar 1 (asian).
  assert.equal(s.by_session.asian.trades, 2);
  assert.equal(s.by_session.us.trades, 1);

  assert.equal(r.account.balance, PAPER_INITIAL_BALANCE + 60);
  assert.equal(r.account.realized_pnl, 60);
  assert.equal(r.account.equity, PAPER_INITIAL_BALANCE + 60);
  assert.equal(r.account.max_drawdown, 40);
  assert.equal(r.account.total_return_pct, 0.06);
  assert.equal(r.equity_curve.length, 4);
  assert.equal(r.equity_curve[0].value, PAPER_INITIAL_BALANCE);
  assert.equal(r.equity_curve[3].value, PAPER_INITIAL_BALANCE + 60);
});

test("margin level is reported while a position is open", () => {
  const r = evaluateTrading(
    [C(BARS[0].ts, { type: "place", side: "buy", kind: "market", qty: 100 })],
    BARS,
    1
  );
  // margin = 105 * 100 / 100 = 105; equity = 100000 + 500 = 100500
  assert.equal(r.account.margin_used, 105);
  assert.equal(r.account.equity, 100500);
  assert.ok(r.account.margin_level !== null && Math.abs(r.account.margin_level - (100500 / 105) * 100) < 0.01);
  assert.equal(r.position?.risk_amount, null);
  assert.equal(r.position?.rr, null);
});

test("position view exposes risk/reward amounts and R:R when brackets are set", () => {
  const r = evaluateTrading(
    [C(BARS[0].ts, { type: "place", side: "buy", kind: "market", qty: 10, stop: 95, target: 110 })],
    BARS,
    1
  );
  assert.equal(r.position?.risk_amount, 50);
  assert.equal(r.position?.reward_amount, 100);
  assert.equal(r.position?.rr, 2);
  assert.equal(r.position?.unrealized_pnl, 50);
  assert.equal(r.position?.bars_held, 1);
});

test("input validation and suggestion helpers", () => {
  assert.equal(validateEntryBracket("buy", 100, 95, 110), null);
  assert.ok(validateEntryBracket("buy", 100, 105, 110));
  assert.ok(validateEntryBracket("buy", 100, 95, 90));
  assert.equal(validateEntryBracket("sell", 100, 105, 90), null);
  assert.ok(validateEntryBracket("sell", 100, 95, 90));
  assert.ok(validateEntryBracket("sell", 100, 105, 110));

  assert.equal(validatePendingPrice("buy", "limit", 98, 100), null);
  assert.ok(validatePendingPrice("buy", "limit", 102, 100));
  assert.ok(validatePendingPrice("sell", "limit", 98, 100));
  assert.equal(validatePendingPrice("sell", "limit", 102, 100), null);
  assert.equal(validatePendingPrice("buy", "stop", 102, 100), null);
  assert.ok(validatePendingPrice("buy", "stop", 98, 100));
  assert.ok(validatePendingPrice("sell", "stop", 102, 100));
  assert.equal(validatePendingPrice("sell", "stop", 98, 100), null);

  assert.equal(validatePositionBracket("buy", 100, 98, 103), null);
  assert.ok(validatePositionBracket("buy", 100, 101, 103));
  assert.ok(validatePositionBracket("sell", 100, 98, 97));
  assert.equal(validatePositionBracket("sell", 100, 102, 97), null);
  assert.equal(validatePositionBracket("buy", 100, null, null), null);

  const bar = makeBar("2026-12-25T01:00:00Z", 100, 106, 94, 100, { atr: 5 });
  const b = suggestBracketPrices("buy", 100, bar); // 0.8*5 = 4 stop, 8 target
  assert.equal(b.stop, 96);
  assert.equal(b.target, 108);
  const s = suggestBracketPrices("sell", 100, bar);
  assert.equal(s.stop, 104);
  assert.equal(s.target, 92);
  assert.equal(suggestPendingPrice("buy", "limit", 100, bar), 97.5);
  assert.equal(suggestPendingPrice("sell", "limit", 100, bar), 102.5);
  assert.equal(suggestPendingPrice("buy", "stop", 100, bar), 102.5);
  assert.equal(suggestPendingPrice("sell", "stop", 100, bar), 97.5);

  assert.equal(PAPER_LEVERAGE, 100);
});

test("paper account currency follows the instrument market (USD gold / CNY futures)", () => {
  assert.equal(paperCurrencyFor("xauusd"), "USD");
  assert.equal(paperCurrencyFor(undefined), "USD");
  assert.equal(paperCurrencyFor("cn_futures"), "CNY");
  assert.equal(qtyUnitFor("xauusd"), "盎司");
  assert.equal(qtyUnitFor("cn_futures"), "手");

  const orders = [C(BARS[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 })];
  assert.equal(evaluateTrading(orders, BARS, 0).account.currency, "USD");
  assert.equal(evaluateTrading(orders, BARS, 0, { currency: "CNY" }).account.currency, "CNY");
});

test("closed-trade CSV headers carry the account currency and qty unit", () => {
  const orders = [
    C(BARS[0].ts, { type: "place", side: "buy", kind: "market", qty: 10 }),
    C(BARS[2].ts, { type: "close", qty: 10 }),
  ];
  const r = evaluateTrading(orders, BARS, 2);
  assert.equal(r.history.length, 1);

  const usd = tradesToCsv(r.history);
  assert.ok(usd.includes("数量(盎司)"));
  assert.ok(usd.includes("盈亏(USD)"));

  const cny = tradesToCsv(r.history, { currency: "CNY", qtyUnit: "手" });
  assert.ok(cny.includes("数量(手)"));
  assert.ok(cny.includes("盈亏(CNY)"));
  assert.ok(!cny.includes("盈亏(USD)"));
});

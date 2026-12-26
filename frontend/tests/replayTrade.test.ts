import test from "node:test";
import assert from "node:assert/strict";
import {
  evaluateTrade,
  evaluateTrades,
  suggestTradePrices,
  tradesToCsv,
  validateOrderPrices,
  type ReplayTradeOrder,
} from "../src/lib/replayTrade.ts";
import type { Bar } from "../src/types";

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

const BARS: Bar[] = [
  makeBar("2026-12-25T01:00:00Z", 100, 101, 99, 100),
  makeBar("2026-12-25T01:05:00Z", 100, 104, 99.5, 103),
  makeBar("2026-12-25T01:10:00Z", 103, 104, 95, 96),
  makeBar("2026-12-25T01:15:00Z", 96, 97, 94, 95, { gold_session: "asian" }),
  makeBar("2026-12-25T01:20:00Z", 95, 98, 94, 97),
];

const LONG: ReplayTradeOrder = {
  id: "t1",
  direction: "long",
  entry_bar_ts: BARS[0].ts,
  entry_price: 100,
  stop_price: 98,
  target_price: 104,
  created_at: "2026-12-25T00:00:00Z",
};

test("long target hit on bar 1", () => {
  const t = evaluateTrade(LONG, BARS, 1);
  assert.equal(t.status, "win");
  assert.equal(t.exit_reason, "target");
  assert.equal(t.exit_bar_ts, BARS[1].ts);
  assert.equal(t.exit_price, 104);
  assert.equal(t.pnl_points, 4);
  assert.equal(t.pnl_r, 2);
  assert.equal(t.bars_held, 1);
});

test("intrabar both stop and target touched resolves to stop (conservative)", () => {
  // Entry on bar 1 (close 103); bar 2 has high 104 and low 95 -> both hit, stop wins.
  const order: ReplayTradeOrder = { ...LONG, entry_bar_ts: BARS[1].ts, entry_price: 103, stop_price: 98, target_price: 104 };
  const t = evaluateTrade(order, BARS, 2);
  assert.equal(t.status, "loss");
  assert.equal(t.exit_reason, "stop");
  assert.equal(t.exit_price, 98);
  assert.equal(t.pnl_points, -5);
  assert.equal(t.pnl_r, -1);
  assert.equal(t.bars_held, 1);
});

test("pending before entry bar and deterministic when cursor moves backwards", () => {
  const pending = evaluateTrade({ ...LONG, entry_bar_ts: BARS[3].ts }, BARS, 1);
  assert.equal(pending.status, "pending");
  assert.equal(pending.pnl_points, null);
  assert.equal(pending.pnl_r, null);

  const at1 = evaluateTrade(LONG, BARS, 1);
  const back = evaluateTrade(LONG, BARS, 0);
  assert.equal(at1.status, "win");
  assert.equal(back.status, "open");
  assert.equal(back.pnl_points, 0);
  assert.equal(back.bars_held, 0);
});

test("floating P&L for open trade follows latest replay close", () => {
  const wide = { ...LONG, stop_price: 90, target_price: 110 };
  const t = evaluateTrade(wide, BARS, 4);
  assert.equal(t.status, "open");
  assert.equal(t.exit_bar_ts, null);
  assert.equal(t.pnl_points, -3);
  assert.equal(t.pnl_r, -0.3);
});

test("short target and stop", () => {
  const SHORT: ReplayTradeOrder = {
    ...LONG,
    id: "s1",
    direction: "short",
    entry_price: 100,
    stop_price: 105,
    target_price: 96,
  };
  const win = evaluateTrade(SHORT, BARS, 2);
  assert.equal(win.status, "win");
  assert.equal(win.exit_price, 96);
  assert.equal(win.pnl_points, 4);
  assert.equal(win.pnl_r, 0.8);

  const tightStop = evaluateTrade({ ...SHORT, stop_price: 102 }, BARS, 1);
  assert.equal(tightStop.status, "loss");
  assert.equal(tightStop.exit_price, 102);
  assert.equal(tightStop.pnl_points, -2);
});

test("manual close takes priority at its bar", () => {
  const order: ReplayTradeOrder = {
    ...LONG,
    manual_exit: { bar_ts: BARS[1].ts, price: 102.5 },
  };
  const t = evaluateTrade(order, BARS, 4);
  assert.equal(t.status, "manual");
  assert.equal(t.exit_reason, "manual");
  assert.equal(t.exit_price, 102.5);
  assert.equal(t.pnl_points, 2.5);
  assert.equal(t.pnl_r, 1.25);
});

test("summary aggregates win rate, R, direction breakdown and max drawdown", () => {
  const orders: ReplayTradeOrder[] = [
    { ...LONG, id: "a", entry_bar_ts: BARS[0].ts, target_price: 104, stop_price: 98 }, // +2R on bar1
    { ...LONG, id: "b", entry_bar_ts: BARS[1].ts, entry_price: 103, target_price: 108, stop_price: 100 }, // -1R on bar2 (low 95)
    {
      ...LONG,
      id: "c",
      direction: "short",
      entry_bar_ts: BARS[3].ts,
      entry_price: 95,
      stop_price: 100,
      target_price: 90,
    },
  ];
  const { summary } = evaluateTrades(orders, BARS, 4);
  assert.equal(summary.total, 3);
  assert.equal(summary.closed, 2);
  assert.equal(summary.open, 1);
  assert.equal(summary.wins, 1);
  assert.equal(summary.losses, 1);
  assert.equal(summary.win_rate, 0.5);
  assert.equal(summary.total_pnl_r, 0.6);
  assert.equal(summary.avg_r, 0.2);
  assert.equal(summary.max_drawdown_r, 1);
  assert.equal(summary.by_direction.long.closed, 2);
  assert.equal(summary.by_direction.short.total, 1);
  assert.equal(summary.by_session.asian.total, 1);
});

test("suggestTradePrices and validateOrderPrices", () => {
  const long = suggestTradePrices(BARS[0], "long", 2);
  assert.equal(long.entry_price, 100);
  assert.equal(long.stop_price, 96.8);
  assert.equal(long.target_price, 106.4);
  assert.equal(validateOrderPrices("long", long.entry_price, long.stop_price, long.target_price), null);
  assert.ok(validateOrderPrices("long", 100, 101, 104));

  const short = suggestTradePrices(BARS[0], "short", 3);
  assert.equal(short.stop_price, 103.2);
  assert.equal(short.target_price, 90.4);
  assert.equal(validateOrderPrices("short", short.entry_price, short.stop_price, short.target_price), null);
  assert.ok(validateOrderPrices("short", 100, 98, 104));
});

test("tradesToCsv produces BOM, header and rows", () => {
  const csv = tradesToCsv([evaluateTrade(LONG, BARS, 1)]);
  assert.ok(csv.startsWith("\uFEFF"));
  assert.ok(csv.includes("盈亏(R)"));
  assert.ok(csv.includes("2.00"));
});

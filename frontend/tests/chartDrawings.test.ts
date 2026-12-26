import test from "node:test";
import assert from "node:assert/strict";

import {
  DRAWING_COLORS,
  DRAWING_TOOLS,
  FIB_LEVELS,
  clampLineWidth,
  computeChannelOffset,
  createDrawingId,
  drawingsStorageKey,
  fibLevelPrice,
  handleCount,
  linePriceAt,
  requiredClicks,
  sanitizeDrawings,
  type Drawing,
} from "../src/lib/chartDrawings.ts";

function drawing(partial: Partial<Drawing>): Drawing {
  return {
    id: "d1",
    kind: "trendline",
    points: [
      { ts: "2026-12-25 09:00", price: 100 },
      { ts: "2026-12-25 10:00", price: 110 },
    ],
    color: "#2962FF",
    lineWidth: 2,
    ...partial,
  };
}

test("tool catalog covers the common TradingView drawing tools", () => {
  const kinds = DRAWING_TOOLS.map((t) => t.kind);
  for (const k of ["trendline", "ray", "hline", "vline", "channel", "rect", "fib", "text"]) {
    assert.ok(kinds.includes(k as never), `missing ${k}`);
  }
  for (const t of DRAWING_TOOLS) {
    assert.ok(t.label.length > 0 && t.hint.length > 0);
  }
  assert.ok(DRAWING_COLORS.length >= 4);
});

test("requiredClicks and handleCount match each tool's interaction", () => {
  assert.equal(requiredClicks("hline"), 1);
  assert.equal(requiredClicks("vline"), 1);
  assert.equal(requiredClicks("text"), 1);
  assert.equal(requiredClicks("trendline"), 2);
  assert.equal(requiredClicks("rect"), 2);
  assert.equal(requiredClicks("fib"), 2);
  assert.equal(requiredClicks("channel"), 3);

  assert.equal(handleCount({ kind: "hline", points: [{ ts: "t", price: 1 }] }), 0);
  assert.equal(handleCount({ kind: "vline", points: [{ ts: "t", price: 1 }] }), 0);
  assert.equal(handleCount(drawing({ kind: "trendline" })), 2);
  assert.equal(handleCount(drawing({ kind: "channel" })), 3);
});

test("fibLevelPrice interpolates retracement levels and extends beyond 0..1", () => {
  assert.equal(fibLevelPrice(100, 200, 0), 100);
  assert.equal(fibLevelPrice(100, 200, 0.5), 150);
  assert.equal(fibLevelPrice(100, 200, 1), 200);
  assert.equal(fibLevelPrice(200, 100, 0.618), 200 - 61.8);
  assert.ok(Math.abs(fibLevelPrice(100, 200, 1.618) - 261.8) < 1e-9);
  assert.ok(FIB_LEVELS.includes(0.618));
});

test("parallel channel offset is the vertical distance from the base line at the third click", () => {
  // Base line from (index 0, 100) to (index 10, 200): at index 5 base price is 150.
  assert.equal(linePriceAt(100, 200, 0.5), 150);
  assert.equal(computeChannelOffset(100, 200, 0, 10, 170, 5), 20);
  assert.equal(computeChannelOffset(100, 200, 0, 10, 130, 5), -20);
  // Degenerate vertical base line: fall back to price difference at p0.
  assert.equal(computeChannelOffset(100, 300, 4, 4, 140, 4), 40);
});

test("clampLineWidth keeps widths within 1..3", () => {
  assert.equal(clampLineWidth(0), 1);
  assert.equal(clampLineWidth(2.4), 2);
  assert.equal(clampLineWidth(9), 3);
  assert.equal(clampLineWidth(Number.NaN), 2);
});

test("sanitizeDrawings drops malformed rows and normalizes fields", () => {
  const raw = [
    { id: "a", kind: "trendline", points: [{ ts: "t1", price: 10 }, { ts: "t2", price: 12 }], color: "#ff0000", lineWidth: 5 },
    { id: "b", kind: "channel", points: [{ ts: "t1", price: 10 }, { ts: "t2", price: 12 }], offset: 1.5 },
    { id: "c", kind: "hline", points: [{ ts: "t1", price: 10 }], color: "not-a-color" },
    { id: "d", kind: "text", points: [{ ts: "t1", price: 10 }], text: "  突破   " },
    { id: "e", kind: "text", points: [{ ts: "t1", price: 10 }], text: "   " },
    { id: "f", kind: "bogus", points: [{ ts: "t1", price: 10 }] },
    { id: "g", kind: "rect", points: [{ ts: "t1", price: 10 }] }, // needs 2 points
    { id: "a", kind: "ray", points: [{ ts: "t3", price: 1 }, { ts: "t4", price: 2 }] }, // duplicate id
    null,
    "nope",
  ];
  const out = sanitizeDrawings(raw);
  assert.equal(out.length, 5);
  assert.equal(out[0].id, "a");
  assert.equal(out[0].lineWidth, 3);
  assert.equal(out[1].kind, "channel");
  assert.equal(out[1].offset, 1.5);
  assert.equal(out[2].color, DRAWING_COLORS[0]);
  assert.equal(out[2].lineWidth, 2);
  assert.equal(out[3].id, "d");
  assert.equal(out[3].text, "突破");
  // The duplicate id row is kept but re-keyed so React keys stay unique.
  assert.equal(out[4].kind, "ray");
  assert.notEqual(out[4].id, "a");
  assert.equal(sanitizeDrawings({}).length, 0);
});

test("sanitizeDrawings assigns a fresh id when missing or duplicated", () => {
  const dup = sanitizeDrawings([
    { kind: "hline", points: [{ ts: "t", price: 5 }] },
    { id: "x", kind: "vline", points: [{ ts: "t", price: 5 }] },
    { id: "x", kind: "vline", points: [{ ts: "u", price: 6 }] },
  ]);
  assert.equal(dup.length, 3);
  assert.ok(dup[0].id.length > 0);
  assert.equal(dup[1].id, "x");
  assert.notEqual(dup[2].id, "x");
  const ids = new Set(dup.map((d) => d.id));
  assert.equal(ids.size, 3);
});

test("createDrawingId is unique and storage keys are per-symbol", () => {
  const a = createDrawingId();
  const b = createDrawingId();
  assert.notEqual(a, b);
  assert.ok(a.startsWith("d_"));
  assert.equal(drawingsStorageKey("au0"), "gold-pa-drawings-v1:AU0");
  assert.equal(drawingsStorageKey("XAUUSD"), "gold-pa-drawings-v1:XAUUSD");
  // Node environment has no window: load returns empty and save is a no-op.
  assert.deepEqual(sanitizeDrawings([]), []);
});

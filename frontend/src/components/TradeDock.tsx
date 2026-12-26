import { useEffect, useRef, useState } from "react";
import type { Bar } from "../types";
import {
  PAPER_INITIAL_BALANCE,
  PAPER_LEVERAGE,
  QTY_PRESETS,
  closeReasonCN,
  orderKindCN,
  round2,
  roundQty,
  sideCN,
  suggestBracketPrices,
  suggestPendingPrice,
  tradesToCsv,
  validateEntryBracket,
  validatePendingPrice,
  validatePositionBracket,
  type OpenPositionView,
  type PendingKind,
  type Side,
  type TradingResult,
} from "../lib/replayTrading";
import {
  fmtMoney,
  fmtPercent,
  fmtPrice,
  fmtQty,
  fmtShort,
  goldSessionCN,
  signedMoney,
  signedPct,
} from "../lib/format";
import { ChevronDownIcon, ChevronUpIcon, CloseIcon } from "./Icons";

type DockTab = "positions" | "orders" | "account" | "stats";
type Popover = "bracket" | "pending" | null;
type NotifyType = "success" | "error" | "info";

interface Props {
  result: TradingResult;
  /** Active replay bar (or last bar when not replaying). */
  currentBar: Bar | null;
  replayActive: boolean;
  expanded: boolean;
  onExpandedChange: (v: boolean) => void;
  onPauseReplay: () => void;
  onPlaceMarket: (side: Side, qty: number) => void;
  onPlacePending: (input: {
    side: Side;
    kind: PendingKind;
    qty: number;
    price: number;
    stop: number | null;
    target: number | null;
  }) => void;
  onClosePosition: (qty: number | null) => void;
  onUpdateBracket: (patch: { stop?: number | null; target?: number | null }) => void;
  onCancelOrder: (id: string) => void;
  onResetAccount: () => void;
  notify: (type: NotifyType, message: string) => void;
  /** Account currency: USD for spot gold, CNY for Chinese futures. */
  currency?: "USD" | "CNY";
  /** Quantity unit label: 盎司 (oz) for gold, 手 (lots) for futures. */
  qtyUnit?: string;
}

const QTY_KEY = "gold-pa-ticket-qty";
const TAB_KEY = "gold-pa-dock-tab";
const TABS_EXPANDED_KEY = "gold-pa-dock-expanded";

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // ignore storage failures
  }
}

function initialQty(): string {
  const raw = readStorage(QTY_KEY);
  if (raw && Number(raw) > 0) return raw;
  return "10";
}

function initialDockTab(): DockTab {
  const raw = readStorage(TAB_KEY);
  return raw === "orders" || raw === "account" || raw === "stats" ? raw : "positions";
}

export function initialDockExpanded(): boolean {
  return readStorage(TABS_EXPANDED_KEY) === "1";
}

function parseNum(raw: string): number | null {
  const s = raw.trim();
  if (s === "") return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

function toneClass(n: number): string {
  return n > 0 ? "up" : n < 0 ? "down" : "";
}

function profitFactorText(trading: TradingResult): string {
  const s = trading.stats;
  if (s.profit_factor !== null) return s.profit_factor.toFixed(2);
  if (s.gross_profit > 0) return "∞";
  return "—";
}

/* ------------------------------------------------------------------ */
/* Inline editable stop / target cell in the position row              */
/* ------------------------------------------------------------------ */

function BracketInput({
  kind,
  value,
  positionSide,
  current,
  onApply,
  notify,
}: {
  kind: "stop" | "target";
  value: number | null;
  positionSide: Side;
  current: number;
  onApply: (patch: { stop?: number | null; target?: number | null }) => void;
  notify: (type: NotifyType, message: string) => void;
}) {
  const toText = (v: number | null) => (v !== null ? v.toFixed(2) : "");
  const [draft, setDraft] = useState(toText(value));
  const skipCommitRef = useRef(false);

  useEffect(() => {
    setDraft(toText(value));
  }, [value]);

  const revert = () => setDraft(toText(value));

  const commit = () => {
    if (skipCommitRef.current) {
      skipCommitRef.current = false;
      return;
    }
    const raw = draft.trim();
    if (raw === "") {
      if (value !== null) onApply(kind === "stop" ? { stop: null } : { target: null });
      return;
    }
    const num = parseNum(raw);
    if (num === null) {
      notify("error", kind === "stop" ? "止损价格式无效" : "止盈价格式无效");
      revert();
      return;
    }
    const rounded = round2(num);
    if (rounded <= 0) {
      notify("error", "价格必须大于 0");
      revert();
      return;
    }
    if (value !== null && Math.abs(rounded - value) < 0.005) {
      setDraft(rounded.toFixed(2));
      return;
    }
    const err =
      kind === "stop"
        ? validatePositionBracket(positionSide, current, rounded, null)
        : validatePositionBracket(positionSide, current, null, rounded);
    if (err) {
      notify("error", err);
      revert();
      return;
    }
    onApply(kind === "stop" ? { stop: rounded } : { target: rounded });
  };

  return (
    <input
      className={`tv-cell-input ${value === null ? "empty" : ""}`}
      value={draft}
      placeholder={kind === "stop" ? "设止损" : "设止盈"}
      inputMode="decimal"
      aria-label={kind === "stop" ? "止损价" : "止盈价"}
      title={kind === "stop" ? "输入止损价后回车生效，清空可移除止损" : "输入止盈价后回车生效，清空可移除止盈"}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          e.currentTarget.blur();
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          skipCommitRef.current = true;
          revert();
          e.currentTarget.blur();
        }
      }}
    />
  );
}

/* ------------------------------------------------------------------ */
/* Realized equity sparkline                                            */
/* ------------------------------------------------------------------ */

function EquitySparkline({ result }: { result: TradingResult }) {
  const pts = result.equity_curve;
  if (pts.length < 2) {
    return <div className="tv-spark-empty">暂无已平仓交易 · 平仓后显示资金曲线</div>;
  }
  const W = 260;
  const H = 46;
  const P = 5;
  const values = pts.map((p) => p.value);
  const base = PAPER_INITIAL_BALANCE;
  const min = Math.min(...values, base);
  const max = Math.max(...values, base);
  const span = max - min || 1;
  const x = (i: number) => P + (i / (pts.length - 1)) * (W - P * 2);
  const y = (v: number) => H - P - ((v - min) / span) * (H - P * 2);
  const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
  const last = values[values.length - 1];
  const yBase = y(base);
  const color = last >= base ? "var(--bull)" : "var(--bear)";
  return (
    <svg className="tv-spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="已实现资金曲线">
      <line x1={P} x2={W - P} y1={yBase} y2={yBase} stroke="var(--line-strong)" strokeWidth="1" strokeDasharray="3 3" />
      <path d={d} fill="none" stroke={color} strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/* ------------------------------------------------------------------ */
/* Main dock                                                            */
/* ------------------------------------------------------------------ */

export default function TradeDock({
  result,
  currentBar,
  replayActive,
  expanded,
  onExpandedChange,
  onPauseReplay,
  onPlaceMarket,
  onPlacePending,
  onClosePosition,
  onUpdateBracket,
  onCancelOrder,
  onResetAccount,
  notify,
  currency = "USD",
  qtyUnit = "盎司",
}: Props) {
  const money = (n: number | null | undefined, digits = 2) => fmtMoney(n, currency, digits);
  const moneySigned = (n: number | null | undefined) => signedMoney(n, currency);
  const [tab, setTab] = useState<DockTab>(initialDockTab);
  const [qtyInput, setQtyInput] = useState(initialQty);
  const [popover, setPopover] = useState<Popover>(null);
  const [popError, setPopError] = useState("");
  const [bracketDraft, setBracketDraft] = useState<{ stop: string; target: string }>({ stop: "", target: "" });
  const [pendingDraft, setPendingDraft] = useState<{
    side: Side;
    kind: PendingKind;
    price: string;
    qty: string;
    stop: string;
    target: string;
  }>({ side: "buy", kind: "limit", price: "", qty: "10", stop: "", target: "" });
  const popRef = useRef<HTMLDivElement | null>(null);

  const { account, position, orders, stats, history } = result;
  const lastPrice = result.last_price;

  useEffect(() => {
    writeStorage(TAB_KEY, tab);
  }, [tab]);

  useEffect(() => {
    if (parseNum(qtyInput) !== null && Number(qtyInput) > 0) writeStorage(QTY_KEY, qtyInput);
  }, [qtyInput]);

  // Close popovers on outside click / Escape without leaking Escape to replay-exit.
  useEffect(() => {
    if (!popover) return;
    const onDown = (e: PointerEvent) => {
      const target = e.target as HTMLElement | null;
      if (!target) return;
      if (popRef.current && popRef.current.contains(target)) return;
      if (target.closest("[data-pop-trigger]")) return;
      setPopover(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setPopover(null);
      }
    };
    window.addEventListener("pointerdown", onDown, true);
    window.addEventListener("keydown", onKey, true);
    return () => {
      window.removeEventListener("pointerdown", onDown, true);
      window.removeEventListener("keydown", onKey, true);
    };
  }, [popover]);

  // Bracket popover only makes sense while a position is open.
  useEffect(() => {
    if (popover === "bracket" && !position) setPopover(null);
  }, [popover, position]);

  const setQtyStep = (delta: number) => {
    const cur = parseNum(qtyInput);
    if (cur === null || cur <= 0) {
      setQtyInput("10");
      return;
    }
    const step = cur >= 20 ? 10 : 1;
    const next = Math.max(0.01, roundQty(cur + delta * step));
    setQtyInput(String(next));
  };

  const handleMarket = (side: Side) => {
    if (!currentBar) return;
    const qty = parseNum(qtyInput);
    if (qty === null || qty <= 0) {
      notify("error", "请输入有效的下单数量（大于 0）");
      return;
    }
    setPopover(null);
    onPlaceMarket(side, roundQty(qty));
  };

  /* ---------------- Bracket popover ---------------- */

  const openBracketPopover = () => {
    if (!position) {
      notify("info", "开仓后才能设置止损 / 止盈");
      return;
    }
    const cur = lastPrice ?? position.last_price;
    const sug = suggestBracketPrices(position.side, cur, currentBar);
    setBracketDraft({
      stop: position.stop !== null ? position.stop.toFixed(2) : sug.stop.toFixed(2),
      target: position.target !== null ? position.target.toFixed(2) : sug.target.toFixed(2),
    });
    setPopError("");
    onPauseReplay();
    setPopover("bracket");
  };

  const fillAtrBracket = () => {
    if (!position) return;
    const cur = lastPrice ?? position.last_price;
    const sug = suggestBracketPrices(position.side, cur, currentBar);
    setBracketDraft({ stop: sug.stop.toFixed(2), target: sug.target.toFixed(2) });
    setPopError("");
  };

  const applyBracketPopover = () => {
    if (!position) return;
    const cur = lastPrice ?? position.last_price;
    const stopRaw = bracketDraft.stop.trim();
    const targetRaw = bracketDraft.target.trim();
    const stop = stopRaw === "" ? null : parseNum(stopRaw);
    const target = targetRaw === "" ? null : parseNum(targetRaw);
    if ((stopRaw !== "" && stop === null) || (targetRaw !== "" && target === null)) {
      setPopError("止损 / 止盈价必须是有效数字");
      return;
    }
    const stopVal = stop === null ? null : round2(stop);
    const targetVal = target === null ? null : round2(target);
    const err = validatePositionBracket(position.side, cur, stopVal, targetVal);
    if (err) {
      setPopError(err);
      return;
    }
    onUpdateBracket({ stop: stopVal, target: targetVal });
    setPopover(null);
  };

  /* ---------------- Pending order popover ---------------- */

  const openPendingPopover = () => {
    if (!currentBar || !replayActive) {
      notify("info", "挂单需要处于逐根回放中：请先点击「逐根回放」，或点击图表任意 K 线选择起点");
      return;
    }
    const qty = parseNum(qtyInput);
    setPendingDraft({
      side: "buy",
      kind: "limit",
      price: String(suggestPendingPrice("buy", "limit", currentBar.close, currentBar)),
      qty: String(qty !== null && qty > 0 ? roundQty(qty) : 10),
      stop: "",
      target: "",
    });
    setPopError("");
    onPauseReplay();
    setPopover("pending");
  };

  const pickPendingType = (side: Side, kind: PendingKind) => {
    if (!currentBar) return;
    setPendingDraft((d) => ({
      ...d,
      side,
      kind,
      price: String(suggestPendingPrice(side, kind, currentBar.close, currentBar)),
    }));
    setPopError("");
  };

  const submitPending = () => {
    if (!currentBar) return;
    const price = parseNum(pendingDraft.price);
    const qty = parseNum(pendingDraft.qty);
    if (price === null || price <= 0) {
      setPopError("请输入有效的委托价");
      return;
    }
    if (qty === null || qty <= 0) {
      setPopError("请输入有效的数量（大于 0）");
      return;
    }
    const stopRaw = pendingDraft.stop.trim();
    const targetRaw = pendingDraft.target.trim();
    const stop = stopRaw === "" ? null : parseNum(stopRaw);
    const target = targetRaw === "" ? null : parseNum(targetRaw);
    if ((stopRaw !== "" && stop === null) || (targetRaw !== "" && target === null)) {
      setPopError("止损 / 止盈价必须是有效数字");
      return;
    }
    const p = round2(price);
    const s = stop === null ? null : round2(stop);
    const t = target === null ? null : round2(target);
    const err =
      validatePendingPrice(pendingDraft.side, pendingDraft.kind, p, currentBar.close) ??
      validateEntryBracket(pendingDraft.side, p, s, t);
    if (err) {
      setPopError(err);
      return;
    }
    onPlacePending({ side: pendingDraft.side, kind: pendingDraft.kind, qty: roundQty(qty), price: p, stop: s, target: t });
    setPopover(null);
  };

  const exportCsv = () => {
    const csv = tradesToCsv(history, { currency, qtyUnit });
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "replay-trades.csv";
    a.click();
    URL.revokeObjectURL(url);
  };

  const toggleTab = (next: DockTab) => {
    setTab(next);
    if (!expanded) onExpandedChange(true);
  };

  const halfQty = position ? roundQty(position.qty / 2) : 0;
  const canHalf = position ? halfQty > 0 && halfQty < position.qty : false;
  const bracketArmed = position !== null && (position.stop !== null || position.target !== null);
  const bracketTitle = position
    ? `当前持仓止损/止盈：${position.stop !== null ? position.stop.toFixed(2) : "未设"} / ${position.target !== null ? position.target.toFixed(2) : "未设"}（也可在图表上拖动止损止盈线）`
    : "开仓后才能设置止损 / 止盈";

  return (
    <div className={`tv-dock ${expanded ? "expanded" : ""}`}>
      {expanded && (
        <div className="tv-body">
          <div className="tv-body-head">
            <div className="tv-tabs" role="tablist" aria-label="模拟交易面板">
              <button
                type="button"
                role="tab"
                aria-selected={tab === "positions"}
                className={`tv-tab ${tab === "positions" ? "active" : ""}`}
                onClick={() => setTab("positions")}
              >
                持仓<span className="tv-tab-count">{position ? 1 : 0}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === "orders"}
                className={`tv-tab ${tab === "orders" ? "active" : ""}`}
                onClick={() => setTab("orders")}
              >
                订单<span className="tv-tab-count">{orders.length}</span>
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === "account"}
                className={`tv-tab ${tab === "account" ? "active" : ""}`}
                onClick={() => setTab("account")}
              >
                账户
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={tab === "stats"}
                className={`tv-tab ${tab === "stats" ? "active" : ""}`}
                onClick={() => setTab("stats")}
              >
                统计<span className="tv-tab-count">{stats.trades}</span>
              </button>
            </div>
            <div className="tv-head-metrics">
              <span className="tv-hm">
                净值 <b>{money(account.equity)}</b>
              </span>
              <span className="tv-hm tv-hide-md">
                余额 <b>{money(account.balance)}</b>
              </span>
              <span className="tv-hm">
                浮动 <b className={toneClass(account.unrealized_pnl)}>{moneySigned(account.unrealized_pnl)}</b>
              </span>
              <span className="tv-hm tv-hide-md">
                已实现 <b className={toneClass(account.realized_pnl)}>{moneySigned(account.realized_pnl)}</b>
              </span>
            </div>
            <button type="button" className="tv-collapse-btn" onClick={() => onExpandedChange(false)} title="收起模拟交易面板">
              <ChevronDownIcon size={15} /> 收起
            </button>
          </div>

          <div className="tv-tab-body">
            {/* ---------------- Positions ---------------- */}
            {tab === "positions" &&
              (!position ? (
                <div className="tv-empty">
                  <b>当前没有持仓</b>
                  <p>
                    点击下方 <em className="buy-text">BUY</em> / <em className="sell-text">SELL</em> 以当前回放 K 线的收盘价市价开仓；开仓后可在此设置止损止盈，或在图表上拖动止损 / 止盈线，价格触及即自动平仓。
                    若已有挂单，也会在价格触及触发价时自动成交。
                  </p>
                </div>
              ) : (
                <PositionRow
                  position={position}
                  canHalf={canHalf}
                  halfQty={halfQty}
                  onClose={onClosePosition}
                  onUpdateBracket={onUpdateBracket}
                  notify={notify}
                  currency={currency}
                  qtyUnit={qtyUnit}
                />
              ))}

            {/* ---------------- Orders ---------------- */}
            {tab === "orders" &&
              (orders.length === 0 ? (
                <div className="tv-empty">
                  <b>没有挂单</b>
                  <p>
                    点击底部 <em>挂单</em> 可按限价 / 止损价委托，价格触及触发价时自动成交；也可在图表上左右拖动挂单线调整触发价，点击标签上的 × 取消。
                  </p>
                </div>
              ) : (
                <div className="tv-table tv-orders-table">
                  <div className="tv-tr tv-th">
                    <span>挂单</span>
                    <span>触发价</span>
                    <span>距现价</span>
                    <span>附带止损 / 止盈</span>
                    <span className="tv-right">操作</span>
                  </div>
                  {orders.map((o) => (
                    <div className="tv-tr tv-order-row" key={o.id}>
                      <span className="tv-order-name">
                        <i className={`tv-side-chip sm ${o.side}`}>{o.side === "buy" ? "买" : "卖"}</i>
                        {sideCN(o.side)}
                        {orderKindCN(o.kind)} · {fmtQty(o.qty)} {qtyUnit}
                      </span>
                      <span className="tv-num tv-strong">{fmtPrice(o.price)}</span>
                      <span className="tv-num tv-muted">
                        {o.distance >= 0 ? "+" : ""}
                        {o.distance.toFixed(2)} · {signedPct(o.distance_pct)}
                      </span>
                      <span className="tv-num tv-muted">
                        {o.stop !== null || o.target !== null
                          ? `SL ${o.stop !== null ? fmtPrice(o.stop) : "—"} / TP ${o.target !== null ? fmtPrice(o.target) : "—"}`
                          : "—"}
                      </span>
                      <span className="tv-right">
                        <button type="button" className="tv-mini-btn" onClick={() => onCancelOrder(o.id)}>
                          取消
                        </button>
                      </span>
                    </div>
                  ))}
                </div>
              ))}

            {/* ---------------- Account ---------------- */}
            {tab === "account" && (
              <div className="tv-account">
                <div className="tv-account-top">
                  <div className="tv-account-hero">
                    <span>账户净值 · Equity</span>
                    <b>{money(account.equity)}</b>
                    <em className={toneClass(account.total_return_pct)}>
                      总收益率 {signedPct(account.total_return_pct)} · 初始 {money(account.initial_balance)}
                    </em>
                  </div>
                  <div className="tv-spark-wrap">
                    <span className="tv-spark-label">已实现资金曲线</span>
                    <EquitySparkline result={result} />
                  </div>
                </div>
                <div className="tv-metrics">
                  <div className="tv-metric">
                    <span>账户余额</span>
                    <b>{money(account.balance)}</b>
                  </div>
                  <div className="tv-metric">
                    <span>已实现盈亏</span>
                    <b className={toneClass(account.realized_pnl)}>{moneySigned(account.realized_pnl)}</b>
                  </div>
                  <div className="tv-metric">
                    <span>浮动盈亏</span>
                    <b className={toneClass(account.unrealized_pnl)}>{moneySigned(account.unrealized_pnl)}</b>
                  </div>
                  <div className="tv-metric">
                    <span>占用保证金</span>
                    <b>{money(account.margin_used)}</b>
                  </div>
                  <div className="tv-metric">
                    <span>可用资金</span>
                    <b>{money(account.free_margin)}</b>
                  </div>
                  <div className="tv-metric">
                    <span>保证金比例</span>
                    <b>{account.margin_level !== null ? `${account.margin_level.toFixed(2)}%` : "—"}</b>
                  </div>
                  <div className="tv-metric">
                    <span>杠杆 / 合约</span>
                    <b>
                      1:{PAPER_LEVERAGE} · {qtyUnit}
                    </b>
                  </div>
                  <div className="tv-metric">
                    <span>最大回撤（已实现）</span>
                    <b className={account.max_drawdown > 0 ? "down" : ""}>
                      {money(account.max_drawdown)}
                      {account.max_drawdown > 0 ? ` (${account.max_drawdown_pct.toFixed(2)}%)` : ""}
                    </b>
                  </div>
                  <div className="tv-metric">
                    <span>已平仓 / 胜率</span>
                    <b>
                      {stats.trades} 笔 · {fmtPercent(stats.win_rate)}
                    </b>
                  </div>
                </div>
                <div className="tv-account-foot">
                  <span className="tv-note">
                    模拟账户规则：市价单按当前回放 K 线收盘价成交；限价 / 止损挂单及止损止盈从下一根 K 线起按 OHLC 路径撮合（阳线先低后高、阴线先高后低，跳空按开盘价成交）；不计手续费、点差与滑点。
                  </span>
                  <button type="button" className="tv-mini-btn danger" onClick={onResetAccount}>
                    重置模拟账户
                  </button>
                </div>
              </div>
            )}

            {/* ---------------- Stats & history ---------------- */}
            {tab === "stats" && (
              <div className="tv-stats">
                <div className="tv-stat-cards">
                  <div className="tv-stat-card">
                    <span>已实现净盈亏</span>
                    <b className={toneClass(stats.net_pnl)}>{moneySigned(stats.net_pnl)}</b>
                    <em>
                      多头 {stats.by_side.buy.trades} 笔 / 空头 {stats.by_side.sell.trades} 笔
                    </em>
                  </div>
                  <div className="tv-stat-card">
                    <span>胜率</span>
                    <b>{stats.trades > 0 ? fmtPercent(stats.win_rate) : "—"}</b>
                    <em>
                      赢 {stats.wins} / 输 {stats.losses}
                      {stats.breakeven > 0 ? ` / 平 ${stats.breakeven}` : ""}
                    </em>
                  </div>
                  <div className="tv-stat-card">
                    <span>利润因子</span>
                    <b>{profitFactorText(result)}</b>
                    <em>
                      盈 {money(stats.gross_profit)} / 亏 {money(stats.gross_loss)}
                    </em>
                  </div>
                  <div className="tv-stat-card">
                    <span>平均每笔</span>
                    <b className={stats.expectancy !== null ? toneClass(stats.expectancy) : ""}>
                      {stats.expectancy !== null ? moneySigned(stats.expectancy) : "—"}
                    </b>
                    <em>
                      平均盈利 {stats.avg_win !== null ? money(stats.avg_win) : "—"} / 亏损{" "}
                      {stats.avg_loss !== null ? money(stats.avg_loss) : "—"}
                    </em>
                  </div>
                  <div className="tv-stat-card">
                    <span>最大回撤</span>
                    <b className={stats.max_drawdown > 0 ? "down" : ""}>{money(stats.max_drawdown)}</b>
                    <em>
                      最大回撤 {stats.max_drawdown_pct.toFixed(2)}% · 平均 {stats.avg_r !== null ? `${stats.avg_r.toFixed(2)}R` : "—"}
                    </em>
                  </div>
                  <div className="tv-stat-card">
                    <span>多空分项</span>
                    <b className="tv-stat-split">
                      <span className={toneClass(stats.by_side.buy.net_pnl)}>多 {moneySigned(stats.by_side.buy.net_pnl)}</span>
                      <span className={toneClass(stats.by_side.sell.net_pnl)}>空 {moneySigned(stats.by_side.sell.net_pnl)}</span>
                    </b>
                    <em>
                      胜率 多 {fmtPercent(stats.by_side.buy.win_rate)} / 空 {fmtPercent(stats.by_side.sell.win_rate)}
                    </em>
                  </div>
                </div>
                <div className="tv-history">
                  <div className="tv-history-head">
                    <b>已平仓记录（{history.length}）</b>
                    <button type="button" className="tv-mini-btn" onClick={exportCsv} disabled={history.length === 0}>
                      导出 CSV
                    </button>
                  </div>
                  {history.length === 0 ? (
                    <div className="tv-history-empty">还没有已平仓的交易。价格触及止损 / 止盈、手动平仓或反手后，会在这里生成记录并计入统计。</div>
                  ) : (
                    <div className="tv-table tv-history-table">
                      <div className="tv-tr tv-th">
                        <span>平仓时间</span>
                        <span>方向</span>
                        <span>数量</span>
                        <span>开仓均价</span>
                        <span>平仓价</span>
                        <span>原因</span>
                        <span>持有</span>
                        <span className="tv-right">盈亏</span>
                      </div>
                      {[...history].reverse().map((t) => (
                        <div className="tv-tr tv-history-row" key={t.id} title={`开仓 ${fmtShort(t.entry_bar_ts)} · ${goldSessionCN(t.session)}`}>
                          <span className="tv-num">{fmtShort(t.exit_bar_ts)}</span>
                          <span>
                            <i className={`tv-side-chip sm ${t.position_side}`}>{t.position_side === "buy" ? "多" : "空"}</i>
                          </span>
                          <span className="tv-num">{fmtQty(t.qty)}</span>
                          <span className="tv-num">{fmtPrice(t.entry_avg)}</span>
                          <span className="tv-num">{fmtPrice(t.exit_price)}</span>
                          <span className={`tv-reason-tag ${t.reason}`}>{closeReasonCN(t.reason)}</span>
                          <span className="tv-num tv-muted">{t.bars_held} 根</span>
                          <span className={`tv-num tv-right tv-strong ${toneClass(t.pnl)}`}>
                            {moneySigned(t.pnl)}
                            <em className="tv-hist-pct">{signedPct(t.pnl_pct)}</em>
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ---------------- Popovers ---------------- */}
      {popover === "bracket" && position && (
        <div className="tv-popover" ref={popRef} role="dialog" aria-label="持仓止损止盈">
          <div className="tv-pop-head">
            <b>{position.side === "buy" ? "多头" : "空头"}持仓 · 止损 / 止盈</b>
            <button type="button" className="tv-pop-close" onClick={() => setPopover(null)} aria-label="关闭">
              <CloseIcon size={13} />
            </button>
          </div>
          <p className="tv-pop-hint">
            {position.side === "buy" ? "多头" : "空头"} {fmtQty(position.qty)} {qtyUnit}，开仓均价 {fmtPrice(position.avg_price)}，当前价{" "}
            {fmtPrice(lastPrice ?? position.last_price)}。修改后从下一根 K 线起生效；清空可移除。
          </p>
          <div className="tv-pop-grid two">
            <label>
              <span>止损价</span>
              <input
                type="number"
                step="0.01"
                value={bracketDraft.stop}
                onChange={(e) => setBracketDraft((d) => ({ ...d, stop: e.target.value }))}
                placeholder="留空 = 不设止损"
              />
            </label>
            <label>
              <span>止盈价</span>
              <input
                type="number"
                step="0.01"
                value={bracketDraft.target}
                onChange={(e) => setBracketDraft((d) => ({ ...d, target: e.target.value }))}
                placeholder="留空 = 不设止盈"
              />
            </label>
          </div>
          {bracketDraft.stop.trim() !== "" && bracketDraft.target.trim() !== "" && parseNum(bracketDraft.stop) !== null && parseNum(bracketDraft.target) !== null && (
            <div className="tv-pop-calc">
              {(() => {
                const s = parseNum(bracketDraft.stop)!;
                const t = parseNum(bracketDraft.target)!;
                const risk = Math.abs(position.avg_price - s) * position.qty;
                const reward = Math.abs(t - position.avg_price) * position.qty;
                return (
                  <>
                    风险 <b>{money(risk)}</b> · 潜在盈利 <b>{money(reward)}</b> · 盈亏比{" "}
                    <b>{risk > 0 ? (reward / risk).toFixed(2) : "—"}R</b>
                  </>
                );
              })()}
            </div>
          )}
          <div className="tv-pop-quick">
            <button type="button" onClick={fillAtrBracket}>
              按 ATR 建议（0.8×ATR 止损 / 2R 止盈）
            </button>
            <button
              type="button"
              onClick={() => {
                setBracketDraft({ stop: "", target: "" });
                setPopError("");
              }}
            >
              清空
            </button>
          </div>
          {popError && <div className="tv-pop-error">{popError}</div>}
          <div className="tv-pop-actions">
            <button type="button" className="tv-btn ghost" onClick={() => setPopover(null)}>
              取消
            </button>
            <button type="button" className="tv-btn primary" onClick={applyBracketPopover}>
              应用到持仓
            </button>
          </div>
        </div>
      )}

      {popover === "pending" && currentBar && (
        <div className="tv-popover wide" ref={popRef} role="dialog" aria-label="挂单">
          <div className="tv-pop-head">
            <b>挂单 · 限价 / 止损</b>
            <button type="button" className="tv-pop-close" onClick={() => setPopover(null)} aria-label="关闭">
              <CloseIcon size={13} />
            </button>
          </div>
          <p className="tv-pop-hint">
            当前回放价 {fmtPrice(currentBar.close)}（{fmtShort(currentBar.ts)}）。挂单在下一根 K 线起监控，价格触及触发价时按 K 线路径成交。
          </p>
          <div className="tv-pop-row">
            <div className="tv-seg" role="group" aria-label="方向">
              <button
                type="button"
                className={`tv-seg-btn buy ${pendingDraft.side === "buy" ? "active" : ""}`}
                onClick={() => pickPendingType("buy", pendingDraft.kind)}
              >
                买入 / 做多
              </button>
              <button
                type="button"
                className={`tv-seg-btn sell ${pendingDraft.side === "sell" ? "active" : ""}`}
                onClick={() => pickPendingType("sell", pendingDraft.kind)}
              >
                卖出 / 做空
              </button>
            </div>
            <div className="tv-seg" role="group" aria-label="挂单类型">
              <button
                type="button"
                className={`tv-seg-btn ${pendingDraft.kind === "limit" ? "active" : ""}`}
                onClick={() => pickPendingType(pendingDraft.side, "limit")}
              >
                限价单
              </button>
              <button
                type="button"
                className={`tv-seg-btn ${pendingDraft.kind === "stop" ? "active" : ""}`}
                onClick={() => pickPendingType(pendingDraft.side, "stop")}
              >
                止损单
              </button>
            </div>
          </div>
          <div className="tv-pop-grid three">
            <label>
              <span>{pendingDraft.kind === "limit" ? "限价委托价" : "止损触发价"}</span>
              <input
                type="number"
                step="0.01"
                value={pendingDraft.price}
                onChange={(e) => {
                  setPendingDraft((d) => ({ ...d, price: e.target.value }));
                  setPopError("");
                }}
              />
            </label>
            <label>
              <span>数量（{qtyUnit}）</span>
              <input
                type="number"
                step="1"
                min="0.01"
                value={pendingDraft.qty}
                onChange={(e) => {
                  setPendingDraft((d) => ({ ...d, qty: e.target.value }));
                  setPopError("");
                }}
              />
            </label>
            <label>
              <span>附带止损（可选）</span>
              <input
                type="number"
                step="0.01"
                value={pendingDraft.stop}
                placeholder="成交后自动挂出"
                onChange={(e) => {
                  setPendingDraft((d) => ({ ...d, stop: e.target.value }));
                  setPopError("");
                }}
              />
            </label>
            <label>
              <span>附带止盈（可选）</span>
              <input
                type="number"
                step="0.01"
                value={pendingDraft.target}
                placeholder="成交后自动挂出"
                onChange={(e) => {
                  setPendingDraft((d) => ({ ...d, target: e.target.value }));
                  setPopError("");
                }}
              />
            </label>
          </div>
          <p className="tv-pop-hint small">
            {pendingDraft.side === "buy" && pendingDraft.kind === "limit" && "买入限价需低于当前价，价格回落到该价或更低时买入。"}
            {pendingDraft.side === "buy" && pendingDraft.kind === "stop" && "买入止损（突破买入）需高于当前价，价格向上突破该价时买入。"}
            {pendingDraft.side === "sell" && pendingDraft.kind === "limit" && "卖出限价需高于当前价，价格反弹到该价或更高时卖出。"}
            {pendingDraft.side === "sell" && pendingDraft.kind === "stop" && "卖出止损（跌破卖出）需低于当前价，价格跌破该价时卖出。"}
          </p>
          {popError && <div className="tv-pop-error">{popError}</div>}
          <div className="tv-pop-actions">
            <button type="button" className="tv-btn ghost" onClick={() => setPopover(null)}>
              取消
            </button>
            <button type="button" className={`tv-btn ${pendingDraft.side === "buy" ? "buy" : "sell"}`} onClick={submitPending}>
              挂{pendingDraft.side === "buy" ? "买入" : "卖出"}
              {pendingDraft.kind === "limit" ? "限价" : "止损"}单
            </button>
          </div>
        </div>
      )}

      {/* ---------------- Ticket strip (always visible) ---------------- */}
      <div className="tv-ticket">
        <div className="tv-strip-left">
          <span className="tv-paper-badge" title={`回放模拟交易 · 初始资金 ${money(PAPER_INITIAL_BALANCE)} · 杠杆 1:${PAPER_LEVERAGE}`}>
            <i /> 模拟交易
          </span>
          {position ? (
            <button
              type="button"
              className="tv-strip-pos clickable"
              onClick={() => toggleTab("positions")}
              title="展开持仓明细"
            >
              <b className={`tv-pos-side ${position.side}`}>{position.side === "buy" ? "多" : "空"}</b>
              <span className="tv-strip-qty">{fmtQty(position.qty)}</span>
              <span className="tv-strip-at">@{fmtPrice(position.avg_price)}</span>
              <b className={toneClass(position.unrealized_pnl)}>{moneySigned(position.unrealized_pnl)}</b>
            </button>
          ) : (
            <span className="tv-strip-pos muted">空仓</span>
          )}
          <span className="tv-strip-sep" />
          <span className="tv-strip-metric">
            净值 <b>{money(account.equity)}</b>
          </span>
          <span className="tv-strip-metric tv-hide-md">
            可用 <b>{money(account.free_margin)}</b>
          </span>
          {!replayActive && <span className="tv-strip-hint">未在回放 · 点击 BUY/SELL 将自动从选中 K 线开始回放</span>}
        </div>

        <div className="tv-ticket-right">
          <div className="tv-qty" title={`下单数量（${qtyUnit}）`}>
            <button type="button" onClick={() => setQtyStep(-1)} aria-label="减少数量">
              −
            </button>
            <input
              value={qtyInput}
              onChange={(e) => setQtyInput(e.target.value)}
              inputMode="decimal"
              list="tv-qty-list"
              aria-label={`数量（${qtyUnit}）`}
            />
            <button type="button" onClick={() => setQtyStep(1)} aria-label="增加数量">
              +
            </button>
            <span className="tv-qty-unit">{qtyUnit}</span>
            <datalist id="tv-qty-list">
              {QTY_PRESETS.map((q) => (
                <option key={q} value={q} />
              ))}
            </datalist>
          </div>
          <button
            type="button"
            className={`tv-pill ${bracketArmed ? "armed" : ""}`}
            data-pop-trigger
            onClick={openBracketPopover}
            title={bracketTitle}
          >
            止损/止盈
          </button>
          <button
            type="button"
            className={`tv-pill ${orders.length > 0 ? "armed" : ""}`}
            data-pop-trigger
            onClick={openPendingPopover}
            title="按限价或止损价挂单（需要处于逐根回放中）"
          >
            挂单{orders.length > 0 ? ` ${orders.length}` : ""}
          </button>
          <button
            type="button"
            className="tv-side-btn sell"
            onClick={() => handleMarket("sell")}
            disabled={!currentBar}
            title="市价卖出（SELL）：无持仓时开空，持多时平多 / 反手"
          >
            <span>SELL</span>
            <b>{currentBar ? fmtPrice(currentBar.close) : "—"}</b>
          </button>
          <button
            type="button"
            className="tv-side-btn buy"
            onClick={() => handleMarket("buy")}
            disabled={!currentBar}
            title="市价买入（BUY）：无持仓时开多，持空时平空 / 反手"
          >
            <span>BUY</span>
            <b>{currentBar ? fmtPrice(currentBar.close) : "—"}</b>
          </button>
          <button
            type="button"
            className="tv-expand-btn"
            onClick={() => onExpandedChange(!expanded)}
            aria-expanded={expanded}
            title={expanded ? "收起交易面板" : "展开持仓 / 订单 / 账户 / 统计"}
            aria-label={expanded ? "收起交易面板" : "展开交易面板"}
          >
            {expanded ? <ChevronDownIcon size={16} /> : <ChevronUpIcon size={16} />}
          </button>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Position row                                                         */
/* ------------------------------------------------------------------ */

function PositionRow({
  position,
  canHalf,
  halfQty,
  onClose,
  onUpdateBracket,
  notify,
  currency = "USD",
  qtyUnit = "盎司",
}: {
  position: OpenPositionView;
  canHalf: boolean;
  halfQty: number;
  onClose: (qty: number | null) => void;
  onUpdateBracket: (patch: { stop?: number | null; target?: number | null }) => void;
  notify: (type: NotifyType, message: string) => void;
  currency?: "USD" | "CNY";
  qtyUnit?: string;
}) {
  const money = (n: number | null | undefined, digits = 2) => fmtMoney(n, currency, digits);
  const moneySigned = (n: number | null | undefined) => signedMoney(n, currency);
  const side = position.side;
  const pnlClass = toneClass(position.unrealized_pnl);
  return (
    <div className="tv-pos-wrap">
      <div className="tv-table tv-pos-table">
        <div className="tv-tr tv-th">
          <span>持仓</span>
          <span>数量</span>
          <span>开仓均价</span>
          <span>最新价</span>
          <span>止损</span>
          <span>止盈</span>
          <span className="tv-right">浮动盈亏</span>
          <span className="tv-right">操作</span>
        </div>
        <div className="tv-tr tv-pos-row">
          <span>
            <i className={`tv-side-chip ${side}`}>{side === "buy" ? "BUY" : "SELL"}</i>
            <em className="tv-pos-cn">{side === "buy" ? "多头" : "空头"}</em>
          </span>
          <span className="tv-num tv-strong">{fmtQty(position.qty)}</span>
          <span className="tv-num">{fmtPrice(position.avg_price)}</span>
          <span className={`tv-num ${pnlClass}`}>{fmtPrice(position.last_price)}</span>
          <span>
            <BracketInput
              kind="stop"
              value={position.stop}
              positionSide={side}
              current={position.last_price}
              onApply={onUpdateBracket}
              notify={notify}
            />
          </span>
          <span>
            <BracketInput
              kind="target"
              value={position.target}
              positionSide={side}
              current={position.last_price}
              onApply={onUpdateBracket}
              notify={notify}
            />
          </span>
          <span className={`tv-right tv-pnl-cell ${pnlClass}`}>
            <b>{moneySigned(position.unrealized_pnl)}</b>
            <em>{signedPct(position.unrealized_pct)}</em>
          </span>
          <span className="tv-right tv-pos-actions">
            <button
              type="button"
              className="tv-mini-btn"
              disabled={!canHalf}
              onClick={() => onClose(halfQty)}
              title={canHalf ? `平掉一半（${fmtQty(halfQty)} ${qtyUnit}）` : "数量过小，无法平半"}
            >
              平半
            </button>
            <button type="button" className="tv-mini-btn primary" onClick={() => onClose(null)} title="按当前收盘价全部平仓">
              平仓
            </button>
          </span>
        </div>
      </div>
      <div className="tv-pos-meta">
        <span>
          占用保证金 <b>{money(position.margin)}</b>
        </span>
        <span>
          止损风险 <b>{position.risk_amount !== null ? money(position.risk_amount) : "未设止损"}</b>
        </span>
        <span>
          潜在盈利 <b>{position.reward_amount !== null ? money(position.reward_amount) : "未设止盈"}</b>
        </span>
        <span>
          盈亏比 <b>{position.rr !== null ? `${position.rr.toFixed(2)}R` : "—"}</b>
        </span>
        <span>
          开仓 <b>{fmtShort(position.opened_bar_ts)}</b> · 持有 <b>{position.bars_held}</b> 根 · {goldSessionCN(position.session)}
        </span>
        <span className="tv-pos-meta-tip">提示：可直接修改上方止损 / 止盈输入框（回车生效、清空移除），或在图表上拖动对应价格线。</span>
      </div>
    </div>
  );
}

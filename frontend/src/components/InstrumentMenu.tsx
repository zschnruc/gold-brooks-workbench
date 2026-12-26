import { useEffect, useMemo, useRef, useState } from "react";
import { CheckIcon, ChevronDownIcon } from "./Icons";
import { groupInstruments, isValidCustomSymbol, normalizeSymbolInput } from "../lib/instruments";
import type { InstrumentInfo } from "../types";

interface Props {
  value: string;
  instruments: InstrumentInfo[];
  activeInfo?: InstrumentInfo | null;
  busy?: boolean;
  onSelect: (symbol: string) => void;
}

function MarketIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M4 19V5" />
      <path d="M4 19h16" />
      <path d="M7 15l4-4 3 2 5-6" />
      <path d="M16 7h3v3" />
    </svg>
  );
}

export default function InstrumentMenu({ value, instruments, activeInfo, busy = false, onSelect }: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const rootRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (ev: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(ev.target as Node)) setOpen(false);
    };
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        ev.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", onDown, true);
    document.addEventListener("keydown", onKey, true);
    const timer = window.setTimeout(() => inputRef.current?.focus(), 0);
    return () => {
      document.removeEventListener("pointerdown", onDown, true);
      document.removeEventListener("keydown", onKey, true);
      window.clearTimeout(timer);
    };
  }, [open]);

  useEffect(() => {
    if (!open) setQuery("");
  }, [open]);

  const current: InstrumentInfo | null = useMemo(() => {
    return activeInfo ?? instruments.find((i) => i.symbol === value) ?? null;
  }, [activeInfo, instruments, value]);

  const normalizedQuery = normalizeSymbolInput(query);
  const groups = useMemo(() => {
    if (!normalizedQuery) return groupInstruments(instruments);
    const q = query.trim().toLowerCase();
    const qUpper = normalizedQuery;
    const filtered = instruments.filter(
      (i) => i.symbol.includes(qUpper) || i.name.toLowerCase().includes(q) || i.exchange.includes(query.trim())
    );
    return groupInstruments(filtered);
  }, [instruments, normalizedQuery, query]);

  const customCode =
    normalizedQuery &&
    isValidCustomSymbol(normalizedQuery) &&
    !instruments.some((i) => i.symbol === normalizedQuery)
      ? normalizedQuery
      : null;

  const pick = (symbol: string) => {
    if (busy) return;
    setOpen(false);
    if (symbol !== value) onSelect(symbol);
  };

  return (
    <div className="instrument-menu" ref={rootRef}>
      <button
        type="button"
        className={`instrument-trigger ${open ? "open" : ""}`}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="dialog"
        aria-expanded={open}
        disabled={busy}
        title="切换行情品种：现货黄金 XAUUSD 或中国期货 5 分钟 K 线"
      >
        <span className="instrument-trigger-icon"><MarketIcon /></span>
        <b>{value}</b>
        <span className="instrument-trigger-name">{current?.name ?? "选择品种"}</span>
        {current?.market === "cn_futures" && <span className="instrument-tag">期货</span>}
        <ChevronDownIcon size={12} className={`range-chev ${open ? "open" : ""}`} />
      </button>
      {open && (
        <div className="instrument-pop" role="dialog" aria-label="选择行情品种">
          <div className="instrument-pop-head">
            <b>行情品种</b>
            <span>现货黄金 XAUUSD + 中国期货 5 分钟</span>
          </div>
          <div className="instrument-search-wrap">
            <input
              ref={inputRef}
              className="instrument-search"
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && customCode) pick(customCode);
              }}
              placeholder="搜索代码或名称：AU0 / 螺纹钢 / RB2705"
              aria-label="搜索期货品种或合约代码"
              spellCheck={false}
            />
          </div>
          <div className="instrument-list">
            {groups.length === 0 && !customCode && (
              <div className="instrument-empty">没有匹配的品种；可直接输入期货合约代码（如 RB2705）</div>
            )}
            {groups.map((group) => (
              <div className="instrument-group" key={group.title}>
                <div className="instrument-group-title">{group.title}</div>
                {group.items.map((item) => {
                  const active = item.symbol === value;
                  return (
                    <button
                      key={item.symbol}
                      type="button"
                      className={`instrument-item ${active ? "active" : ""}`}
                      onClick={() => pick(item.symbol)}
                      aria-pressed={active}
                    >
                      <span className="instrument-item-code">{item.symbol}</span>
                      <span className="instrument-item-name">{item.name}</span>
                      {item.market === "cn_futures" && (
                        <span className="instrument-item-meta">{item.exchange}</span>
                      )}
                      {active && <span className="instrument-item-check"><CheckIcon size={12} /></span>}
                    </button>
                  );
                })}
              </div>
            ))}
            {customCode && (
              <div className="instrument-group">
                <div className="instrument-group-title">自定义合约</div>
                <button type="button" className="instrument-item custom" onClick={() => pick(customCode)}>
                  <span className="instrument-item-code">{customCode}</span>
                  <span className="instrument-item-name">使用自定义期货合约代码（东方财富期货 5 分钟，不可用时回退新浪期货）</span>
                </button>
              </div>
            )}
          </div>
          <div className="instrument-pop-foot">
            <span>期货数据源：东方财富期货 5 分钟（主源，失败回退新浪期货；本地持续累积）</span>
          </div>
        </div>
      )}
    </div>
  );
}

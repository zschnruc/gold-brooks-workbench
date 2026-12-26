import { useEffect, useRef, useState } from "react";
import { ChevronDownIcon } from "./Icons";
import {
  DAYS_PRESETS,
  MAX_CUSTOM_SPAN_DAYS,
  MAX_DAYS,
  beijingDayEndInput,
  beijingDayStartInput,
  beijingNowInput,
  defaultCustomRange,
  rangeLabel,
  validateCustomRange,
  type FetchRange,
} from "../lib/fetchRange";

interface Props {
  value: FetchRange;
  busy: boolean;
  onApply: (range: FetchRange) => void;
}

export default function FetchRangeMenu({ value, busy, onApply }: Props) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<FetchRange["mode"]>(value.mode);
  const [daysText, setDaysText] = useState("3");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const rootRef = useRef<HTMLDivElement | null>(null);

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
    return () => {
      document.removeEventListener("pointerdown", onDown, true);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [open]);

  const openMenu = () => {
    if (open) {
      setOpen(false);
      return;
    }
    const def = defaultCustomRange();
    if (value.mode === "days") {
      setMode("days");
      setDaysText(String(value.days));
      setStart(def.start);
      setEnd(def.end);
    } else {
      setMode("custom");
      setDaysText("3");
      setStart(value.start);
      setEnd(value.end);
    }
    setOpen(true);
  };

  const daysNum = Number(daysText);
  const daysOk = Number.isInteger(daysNum) && daysNum >= 1 && daysNum <= MAX_DAYS;
  const error =
    mode === "days"
      ? daysOk
        ? null
        : `请输入 1–${MAX_DAYS} 的整数天数`
      : validateCustomRange(start, end);

  const setQuickWindow = (startDaysAgo: number, opts: { endOfDay?: number; now?: boolean } = {}) => {
    const now = Date.now();
    setStart(beijingDayStartInput(startDaysAgo, now));
    if (opts.endOfDay !== undefined) setEnd(beijingDayEndInput(opts.endOfDay, now));
    else setEnd(beijingNowInput(now));
  };

  const apply = () => {
    if (error) return;
    const next: FetchRange =
      mode === "days"
        ? { mode: "days", days: daysNum }
        : { mode: "custom", start, end };
    onApply(next);
    setOpen(false);
  };

  return (
    <div className="range-menu" ref={rootRef}>
      <button
        type="button"
        className={`btn btn-ghost btn-sm range-trigger ${open ? "open" : ""}`}
        onClick={openMenu}
        aria-haspopup="dialog"
        aria-expanded={open}
        title="选择要抓取/显示的 K 线时间范围（北京时间）"
      >
        <span className="range-trigger-k">时间范围</span>
        <b>{rangeLabel(value)}</b>
        <ChevronDownIcon size={13} className="range-chev" />
      </button>
      {open && (
        <div className="range-pop" role="dialog" aria-label="选择抓取 K 线时间范围">
          <div className="range-pop-head">
            <b>抓取时间范围</b>
            <span>北京时间 · 最长 {MAX_CUSTOM_SPAN_DAYS} 天</span>
          </div>
          <div className="range-mode-tabs" role="tablist" aria-label="时间范围模式">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "days"}
              className={`range-mode-tab ${mode === "days" ? "active" : ""}`}
              onClick={() => setMode("days")}
            >
              最近 N 天
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "custom"}
              className={`range-mode-tab ${mode === "custom" ? "active" : ""}`}
              onClick={() => setMode("custom")}
            >
              自定义时间
            </button>
          </div>

          {mode === "days" ? (
            <div className="range-pane">
              <div className="range-days-row">
                <label>
                  <span>最近</span>
                  <input
                    type="number"
                    min={1}
                    max={MAX_DAYS}
                    step={1}
                    value={daysText}
                    onChange={(e) => setDaysText(e.target.value)}
                    aria-label="最近天数"
                    autoFocus
                  />
                  <span>个自然日</span>
                </label>
              </div>
              <div className="range-chips">
                {DAYS_PRESETS.map((d) => (
                  <button
                    key={d}
                    type="button"
                    className={`range-chip ${daysOk && daysNum === d ? "active" : ""}`}
                    onClick={() => setDaysText(String(d))}
                  >
                    近 {d} 天
                  </button>
                ))}
              </div>
              <p className="range-hint">
                按北京时间自然日取最近 N 天（含今天）；N ≤ 5 时走本地增量缓存，N &gt; 5 时按日期范围直接向 TradingVue 拉取。
              </p>
            </div>
          ) : (
            <div className="range-pane">
              <div className="range-custom-grid">
                <label>
                  <span>开始时间</span>
                  <input
                    type="datetime-local"
                    value={start}
                    onChange={(e) => setStart(e.target.value)}
                    aria-label="开始时间（北京时间）"
                  />
                </label>
                <label>
                  <span>结束时间</span>
                  <input
                    type="datetime-local"
                    value={end}
                    onChange={(e) => setEnd(e.target.value)}
                    aria-label="结束时间（北京时间）"
                  />
                </label>
              </div>
              <div className="range-chips">
                <button type="button" className="range-chip" onClick={() => setQuickWindow(0, { now: true })}>
                  今天
                </button>
                <button type="button" className="range-chip" onClick={() => setQuickWindow(1, { endOfDay: 1 })}>
                  昨天
                </button>
                <button type="button" className="range-chip" onClick={() => setQuickWindow(2, { now: true })}>
                  近 3 天
                </button>
                <button type="button" className="range-chip" onClick={() => setQuickWindow(6, { now: true })}>
                  近 7 天
                </button>
                <button type="button" className="range-chip" onClick={() => setQuickWindow(29, { now: true })}>
                  近 30 天
                </button>
              </div>
              <p className="range-hint">
                直接指定北京时间起止（例如某一天 09:00–15:00 的亚盘、或某个历史时段）；TradingVue 支持回溯历史区间，系统会额外多取 1 天数据用于指标预热，但只显示所选区间。
              </p>
            </div>
          )}

          {error && <div className="range-error">{error}</div>}
          <div className="range-pop-actions">
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>
              取消
            </button>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={apply}
              disabled={busy || Boolean(error)}
            >
              {busy ? "抓取中…" : "应用并抓取"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

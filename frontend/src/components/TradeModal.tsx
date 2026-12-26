import { useEffect, useState } from "react";
import type { Bar } from "../types";
import {
  round2,
  suggestTradePrices,
  validateOrderPrices,
  type TradeDirection,
} from "../lib/replayTrade";
import { fmtPrice, fmtShort } from "../lib/format";
import { CloseIcon } from "./Icons";

export interface NewTradePayload {
  direction: TradeDirection;
  entry_bar_ts: string;
  entry_price: number;
  stop_price: number;
  target_price: number;
  note: string;
}

interface Props {
  open: boolean;
  bar: Bar | null;
  initialDirection: TradeDirection;
  onClose: () => void;
  onSubmit: (payload: NewTradePayload) => void;
}

const RR_CHOICES = [1, 2, 3];

export default function TradeModal({ open, bar, initialDirection, onClose, onSubmit }: Props) {
  const [direction, setDirection] = useState<TradeDirection>(initialDirection);
  const [entry, setEntry] = useState("");
  const [stop, setStop] = useState("");
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open || !bar) return;
    const d = initialDirection;
    const p = suggestTradePrices(bar, d, 2);
    setDirection(d);
    setEntry(String(p.entry_price));
    setStop(String(p.stop_price));
    setTarget(String(p.target_price));
    setNote("");
    setError("");
  }, [open, bar?.ts, initialDirection]);

  if (!open || !bar) return null;

  function switchDirection(d: TradeDirection) {
    setDirection(d);
    if (!bar) return;
    const p = suggestTradePrices(bar, d, 2);
    setEntry(String(p.entry_price));
    setStop(String(p.stop_price));
    setTarget(String(p.target_price));
    setError("");
  }

  function applyRR(rr: number) {
    const e = Number(entry);
    const s = Number(stop);
    if (!Number.isFinite(e) || !Number.isFinite(s) || e === s) {
      setError("请先填写有效的入场价与止损价。");
      return;
    }
    const risk = Math.abs(e - s);
    const sign = direction === "long" ? 1 : -1;
    setTarget(String(round2(e + sign * risk * rr)));
    setError("");
  }

  function submit() {
    const e = Number(entry);
    const s = Number(stop);
    const t = Number(target);
    const err = validateOrderPrices(direction, e, s, t);
    if (err) {
      setError(err);
      return;
    }
    onSubmit({
      direction,
      entry_bar_ts: bar!.ts,
      entry_price: round2(e),
      stop_price: round2(s),
      target_price: round2(t),
      note: note.trim(),
    });
  }

  const risk = Number(entry) - Number(stop);
  const reward = Number(target) - Number(entry);
  const rr = direction === "long" ? reward / risk : -reward / -risk;

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal" role="dialog" aria-modal="true" aria-label="回放模拟开仓">
        <div className="modal-head">
          <div>
            <div className="modal-kicker">Replay Paper Trade</div>
            <h3>回放模拟开仓</h3>
          </div>
          <button className="icon-btn" onClick={onClose} aria-label="关闭">
            <CloseIcon size={16} />
          </button>
        </div>

        <div className="signal-bar-card">
          <div className="signal-bar-head">
            <span>入场 K 线</span>
            <b>{fmtShort(bar.ts)}</b>
            <span className="tag">ATR {bar.atr !== null && bar.atr !== undefined ? fmtPrice(bar.atr) : "—"}</span>
          </div>
          <div className="signal-ohlc">
            <span>开 <b>{fmtPrice(bar.open)}</b></span>
            <span>高 <b className="up">{fmtPrice(bar.high)}</b></span>
            <span>低 <b className="down">{fmtPrice(bar.low)}</b></span>
            <span>收 <b>{fmtPrice(bar.close)}</b></span>
          </div>
        </div>

        <div className="modal-body">
          <div className="edit-row two">
            <label>
              <span>方向</span>
              <div className="segmented">
                <button
                  type="button"
                  className={direction === "long" ? "seg long active" : "seg long"}
                  onClick={() => switchDirection("long")}
                >
                  做多
                </button>
                <button
                  type="button"
                  className={direction === "short" ? "seg short active" : "seg short"}
                  onClick={() => switchDirection("short")}
                >
                  做空
                </button>
              </div>
            </label>
            <label>
              <span>盈亏比快捷设置</span>
              <div className="rr-quick">
                {RR_CHOICES.map((rrChoice) => (
                  <button key={rrChoice} type="button" onClick={() => applyRR(rrChoice)}>
                    {rrChoice}R
                  </button>
                ))}
              </div>
            </label>
          </div>

          <div className="edit-row two">
            <label>
              <span>入场价（默认当前收盘）</span>
              <input type="number" step="0.01" value={entry} onChange={(e) => setEntry(e.target.value)} />
            </label>
            <label>
              <span>止损价</span>
              <input type="number" step="0.01" value={stop} onChange={(e) => setStop(e.target.value)} />
            </label>
          </div>
          <div className="edit-row two">
            <label>
              <span>止盈价</span>
              <input type="number" step="0.01" value={target} onChange={(e) => setTarget(e.target.value)} />
            </label>
            <label>
              <span>备注（可选）</span>
              <input type="text" value={note} placeholder="例如 H2 突破" onChange={(e) => setNote(e.target.value)} />
            </label>
          </div>

          {Number.isFinite(rr) && rr > 0 && (
            <div className="trade-bracket-hint">
              风险 <b>{fmtPrice(Math.abs(risk))}</b> · 潜在盈利 <b>{fmtPrice(Math.abs(reward))}</b> · 盈亏比{" "}
              <b>{rr.toFixed(2)}R</b>
            </div>
          )}
          <p className="form-hint">
            按当前 K 线收盘（或上方自定义价）入场，从下一根 K 线开始按最高/最低价判断是否触及止损或止盈；
            同一根 K 线同时触及两者时保守按止损先成交，不计滑点与点差。回放进度可前后拖动，交易结果会同步重算。
          </p>
          {error && <div className="form-error">{error}</div>}
        </div>

        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={onClose}>取消</button>
          <button
            className={`btn ${direction === "long" ? "btn-bull" : "btn-bear"}`}
            onClick={submit}
          >
            {direction === "long" ? "开多单" : "开空单"}
          </button>
        </div>
      </div>
    </div>
  );
}

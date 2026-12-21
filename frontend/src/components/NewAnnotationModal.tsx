import { useEffect, useState } from "react";
import type { Annotation, Bar, Direction } from "../types";
import { fmtPrice, fmtShort } from "../lib/format";
import { CloseIcon, PlusIcon } from "./Icons";

interface Props {
  open: boolean;
  signalBar: Bar | null;
  busy: boolean;
  onClose: () => void;
  onCreate: (payload: Record<string, unknown>) => Promise<Annotation>;
}

const SETUP_OPTIONS = ["H1", "H2", "H3", "L1", "L2", "L3", "WEDGE_BOTTOM", "WEDGE_TOP", "DB", "DT", "OTHER"];

function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100;
}

function buildSuggestion(bar: Bar, direction: Direction) {
  const riskBase = Math.max(bar.high - bar.low, 0.02);
  if (direction === "long") {
    const trigger = round2(bar.high + 0.01);
    const stop = round2(bar.low - 0.01);
    const risk = round2(trigger - stop);
    return { trigger, stop, t1: round2(trigger + risk), t2: round2(trigger + 2 * risk) };
  }
  const trigger = round2(bar.low - 0.01);
  const stop = round2(bar.high + 0.01);
  const risk = round2(stop - trigger);
  return { trigger, stop, t1: round2(trigger - risk), t2: round2(trigger - 2 * risk) };
}

export default function NewAnnotationModal({ open, signalBar, busy, onClose, onCreate }: Props) {
  const [direction, setDirection] = useState<Direction>("long");
  const [setup, setSetup] = useState("H2");
  const [trigger, setTrigger] = useState("");
  const [stop, setStop] = useState("");
  const [t1, setT1] = useState("");
  const [t2, setT2] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open || !signalBar) return;
    const s = buildSuggestion(signalBar, "long");
    setDirection("long");
    setSetup("H2");
    setTrigger(String(s.trigger));
    setStop(String(s.stop));
    setT1(String(s.t1));
    setT2(String(s.t2));
    setNote("");
    setError("");
  }, [open, signalBar?.ts]);

  if (!open || !signalBar) return null;

  function swapDirection(d: Direction) {
    setDirection(d);
    if (!signalBar) return;
    const s = buildSuggestion(signalBar, d);
    setTrigger(String(s.trigger));
    setStop(String(s.stop));
    setT1(String(s.t1));
    setT2(String(s.t2));
    setError("");
  }

  function recalc() {
    const tr = Number(trigger);
    const st = Number(stop);
    if (!Number.isFinite(tr) || !Number.isFinite(st) || tr === st) {
      setError("请先填写有效的触发价和止损价。");
      return;
    }
    const risk = Math.abs(tr - st);
    const sign = direction === "long" ? 1 : -1;
    setT1(String(round2(tr + sign * risk)));
    setT2(String(round2(tr + sign * risk * 2)));
    setError("");
  }

  async function submit() {
    setError("");
    const nums = { entry_trigger: Number(trigger), stop_price: Number(stop), target_1: Number(t1), target_2: Number(t2) };
    if (!Object.values(nums).every((n) => Number.isFinite(n))) {
      setError("触发价、止损价、目标 1、目标 2 必须是有效数字。");
      return;
    }
    try {
      await onCreate({
        signal_bar_ts: signalBar!.ts,
        direction,
        setup_code: setup,
        ...nums,
        review_note: note,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "新增失败");
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="手动新增标注">
        <div className="modal-head">
          <div>
            <div className="modal-kicker">手动补标</div>
            <h3>新增一条 Al Brooks 标注</h3>
          </div>
          <button className="icon-btn" onClick={onClose} disabled={busy} aria-label="关闭">
            <CloseIcon size={16} />
          </button>
        </div>

        <div className="signal-bar-card">
          <div className="signal-bar-head">
            <span>信号 K 线</span>
            <b>{fmtShort(signalBar.ts)}</b>
            <span className="tag">{signalBar.bar_type_zh || "K 线"}</span>
          </div>
          <div className="signal-ohlc">
            <span>开 <b>{fmtPrice(signalBar.open)}</b></span>
            <span>高 <b className="up">{fmtPrice(signalBar.high)}</b></span>
            <span>低 <b className="down">{fmtPrice(signalBar.low)}</b></span>
            <span>收 <b>{fmtPrice(signalBar.close)}</b></span>
          </div>
        </div>

        <div className="modal-body">
          <div className="edit-row two">
            <label>
              <span>方向</span>
              <div className="segmented">
                <button type="button" className={direction === "long" ? "seg long active" : "seg long"} onClick={() => swapDirection("long")}>
                  做多
                </button>
                <button type="button" className={direction === "short" ? "seg short active" : "seg short"} onClick={() => swapDirection("short")}>
                  做空
                </button>
              </div>
            </label>
            <label>
              <span>结构</span>
              <select value={setup} onChange={(e) => setSetup(e.target.value)}>
                {SETUP_OPTIONS.map((c) => (
                  <option key={c} value={c}>
                    {c === "WEDGE_BOTTOM" ? "WEDGE_BOTTOM (楔形底)" : c === "WEDGE_TOP" ? "WEDGE_TOP (楔形顶)" : c}
                  </option>
                ))}
              </select>
            </label>
          </div>

          <div className="edit-row two">
            <label>
              <span>入场触发价</span>
              <input type="number" step="0.01" value={trigger} onChange={(e) => setTrigger(e.target.value)} />
            </label>
            <label>
              <span>止损价</span>
              <input type="number" step="0.01" value={stop} onChange={(e) => setStop(e.target.value)} />
            </label>
          </div>
          <div className="edit-row two">
            <label>
              <span>目标 1</span>
              <input type="number" step="0.01" value={t1} onChange={(e) => setT1(e.target.value)} />
            </label>
            <label>
              <span>目标 2</span>
              <input type="number" step="0.01" value={t2} onChange={(e) => setT2(e.target.value)} />
            </label>
          </div>
          <button type="button" className="link-btn recalc-btn" onClick={recalc}>
            按触发价 / 止损价重算 1R、2R 目标
          </button>
          <label className="full-label">
            <span>备注（可选）</span>
            <textarea className="note-input" rows={2} value={note} placeholder="例如：H2 回踩 EMA20 后二次突破…" onChange={(e) => setNote(e.target.value)} />
          </label>
          <p className="form-hint">
            新增后会按“信号后 {3} 根 K 线内触发、T1=1R、同 K 线先止损”的规则自动计算触发结果；保存后不会覆盖已有规则标注。
          </p>
          {error && <div className="form-error">{error}</div>}
        </div>

        <div className="modal-actions">
          <button className="btn btn-ghost" onClick={onClose} disabled={busy}>取消</button>
          <button className="btn btn-primary" onClick={submit} disabled={busy}>
            <PlusIcon size={15} /> {busy ? "保存中…" : "保存标注"}
          </button>
        </div>
      </div>
    </div>
  );
}

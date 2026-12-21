import { useEffect, useMemo, useState } from "react";
import type { Annotation } from "../types";
import {
  aiDecisionCN,
  cycleShort,
  directionCN,
  fmtPlainPrice,
  fmtPrice,
  fmtShort,
  originCN,
  outcomeCN,
  rMultipleText,
  setupLabel,
  setupShort,
  statusCN,
} from "../lib/format";
import {
  ArrowUpIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  CloseIcon,
  EditIcon,
  SparklesIcon,
} from "./Icons";

interface Props {
  annotation: Annotation;
  aiConfigured: boolean;
  busy: boolean;
  hasNextPending: boolean;
  onBack: () => void;
  onNextPending: () => void;
  onPatch: (payload: Record<string, unknown>) => Promise<void>;
  onAiReview: () => Promise<void>;
}

const SETUP_OPTIONS = [
  "H1", "H2", "H3", "H4", "L1", "L2", "L3", "L4",
  "WEDGE_BOTTOM", "WEDGE_TOP", "DB", "DT", "OTHER",
];

interface EditState {
  direction: "long" | "short";
  setup_code: string;
  entry_trigger: string;
  stop_price: string;
  target_1: string;
  target_2: string;
  review_note: string;
}

function toEditState(a: Annotation): EditState {
  return {
    direction: a.direction,
    setup_code: a.setup_code,
    entry_trigger: fmtPlainPrice(a.entry_trigger),
    stop_price: fmtPlainPrice(a.stop_price),
    target_1: fmtPlainPrice(a.target_1),
    target_2: fmtPlainPrice(a.target_2),
    review_note: a.review_note || "",
  };
}

function computeTargets(direction: "long" | "short", trigger: number, stop: number): [number, number] {
  const risk = Math.abs(trigger - stop);
  const sign = direction === "long" ? 1 : -1;
  const round = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;
  return [round(trigger + sign * risk), round(trigger + sign * risk * 2)];
}

export default function AnnotationDetail({
  annotation: a,
  aiConfigured,
  busy,
  hasNextPending,
  onBack,
  onNextPending,
  onPatch,
  onAiReview,
}: Props) {
  const [editing, setEditing] = useState(false);
  const [form, setForm] = useState<EditState>(() => toEditState(a));
  const [noteDraft, setNoteDraft] = useState(a.review_note || "");
  const [formError, setFormError] = useState("");
  const [noteSaving, setNoteSaving] = useState(false);

  useEffect(() => {
    setEditing(false);
    setForm(toEditState(a));
    setNoteDraft(a.review_note || "");
    setFormError("");
  }, [a.id]);

  useEffect(() => {
    if (!editing) setForm(toEditState(a));
    setNoteDraft(a.review_note || "");
  }, [a.review_note, a.entry_trigger, a.stop_price, a.target_1, a.target_2, a.direction, a.setup_code, editing]);

  const risk = Math.abs(a.entry_trigger - a.stop_price);
  const reward1 = Math.abs(a.target_1 - a.entry_trigger);
  const rMultiple = risk > 0 ? reward1 / risk : 0;
  const setupOptions = useMemo(() => {
    if (SETUP_OPTIONS.includes(a.setup_code)) return SETUP_OPTIONS;
    return [a.setup_code, ...SETUP_OPTIONS];
  }, [a.setup_code]);

  const statusClass = `status-pill status-${a.status}`;
  const outcomeClass =
    a.outcome === "win" ? "outcome-win" : a.outcome === "loss" ? "outcome-loss" : "outcome-neutral";

  async function saveEdit() {
    setFormError("");
    const trigger = Number(form.entry_trigger);
    const stop = Number(form.stop_price);
    const t1 = Number(form.target_1);
    const t2 = Number(form.target_2);
    if (![trigger, stop, t1, t2].every((n) => Number.isFinite(n))) {
      setFormError("四个价格都必须是有效数字。");
      return;
    }
    const changed: Record<string, unknown> = {};
    if (form.direction !== a.direction) changed.direction = form.direction;
    if (form.setup_code !== a.setup_code) changed.setup_code = form.setup_code;
    if (trigger !== a.entry_trigger) changed.entry_trigger = trigger;
    if (stop !== a.stop_price) changed.stop_price = stop;
    if (t1 !== a.target_1) changed.target_1 = t1;
    if (t2 !== a.target_2) changed.target_2 = t2;
    if ((form.review_note || "") !== (a.review_note || "")) changed.review_note = form.review_note || "";
    if (Object.keys(changed).length === 0) {
      setEditing(false);
      return;
    }
    try {
      await onPatch(changed);
      setEditing(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "保存失败");
    }
  }

  async function saveNote() {
    if ((noteDraft || "") === (a.review_note || "")) return;
    setNoteSaving(true);
    try {
      await onPatch({ review_note: noteDraft || "" });
    } catch {
      // parent shows toast; keep draft so user can retry
    } finally {
      setNoteSaving(false);
    }
  }

  function recalcTargets() {
    const trigger = Number(form.entry_trigger);
    const stop = Number(form.stop_price);
    if (!Number.isFinite(trigger) || !Number.isFinite(stop) || trigger === stop) {
      setFormError("请先填写有效的触发价和止损价。");
      return;
    }
    const [t1, t2] = computeTargets(form.direction, trigger, stop);
    setForm((f) => ({ ...f, target_1: fmtPlainPrice(t1), target_2: fmtPlainPrice(t2) }));
    setFormError("");
  }

  function setDirection(direction: "long" | "short") {
    setForm((f) => {
      const trigger = Number(f.entry_trigger);
      const stop = Number(f.stop_price);
      const valid = Number.isFinite(trigger) && Number.isFinite(stop) && trigger !== stop;
      if (!valid) return { ...f, direction };
      const [t1, t2] = computeTargets(direction, trigger, stop);
      return { ...f, direction, target_1: fmtPlainPrice(t1), target_2: fmtPlainPrice(t2) };
    });
  }

  return (
    <div className="detail">
      <div className="detail-topbar">
        <button className="link-btn" onClick={onBack}>
          <ChevronLeftIcon size={14} /> 返回队列
        </button>
        <div className="detail-topbar-right">
          <span className={statusClass}>{statusCN(a.status)}</span>
          {hasNextPending && (
            <button className="link-btn" onClick={onNextPending} title="跳到下一条待审核标注">
              下一条待审 <ChevronRightIcon size={14} />
            </button>
          )}
        </div>
      </div>

      <div className="detail-hero">
        <div className="detail-hero-left">
          <span className={`setup-badge big ${a.direction}`}>{setupShort(a.setup_code)}</span>
          <div>
            <div className="detail-title">{setupLabel(a.setup_code)}</div>
            <div className="detail-sub">
              <span className={a.direction === "long" ? "dir-long" : "dir-short"}>{directionCN(a.direction)}</span>
              <span className="dot-sep">·</span>
              <span>{originCN(a.origin)}</span>
              <span className="dot-sep">·</span>
              <span>{cycleShort(a.market_cycle)}</span>
            </div>
          </div>
        </div>
        <div className={`outcome-chip ${outcomeClass}`}>
          {outcomeCN(a.outcome)}
          {a.r_multiple !== null && <b>{rMultipleText(a.r_multiple)}</b>}
        </div>
      </div>

      <div className="detail-time-row">
        <div>
          <span className="k">信号 K 线</span>
          <b>{fmtShort(a.signal_bar_ts)}</b>
        </div>
        <div>
          <span className="k">触发 K 线</span>
          <b>{a.entry_bar_ts ? fmtShort(a.entry_bar_ts) : "—"}</b>
        </div>
        <div>
          <span className="k">所属交易日</span>
          <b>{a.session_date}</b>
        </div>
      </div>

      {!editing ? (
        <>
          <div className="price-card">
            <div className="price-card-head">
              <span>交易计划</span>
              <span className="rr-note">T1 ≈ {rMultiple.toFixed(1)}R · 风险 {fmtPrice(risk)}</span>
            </div>
            <div className="price-grid">
              <div className="price-cell">
                <label>触发价</label>
                <b>{fmtPrice(a.entry_trigger)}</b>
              </div>
              <div className="price-cell">
                <label>入场价</label>
                <b>{a.entry_price !== null ? fmtPrice(a.entry_price) : <span className="muted">待触发</span>}</b>
              </div>
              <div className="price-cell stop">
                <label>止损</label>
                <b>{fmtPrice(a.stop_price)}</b>
              </div>
              <div className="price-cell target">
                <label>目标 1</label>
                <b>{fmtPrice(a.target_1)}</b>
              </div>
              <div className="price-cell target">
                <label>目标 2</label>
                <b>{fmtPrice(a.target_2)}</b>
              </div>
              <div className="price-cell">
                <label>方向 / 结构</label>
                <b className={a.direction === "long" ? "dir-long" : "dir-short"}>
                  {directionCN(a.direction)} · {setupShort(a.setup_code)}
                </b>
              </div>
            </div>
          </div>

          <section className="detail-section">
            <h4>规则依据</h4>
            <p>{a.rationale}</p>
          </section>

          <section className="detail-section">
            <h4>失效条件</h4>
            <p>{a.invalidation}</p>
          </section>

          <section className={`ai-card ${a.ai_status === "ok" ? "ai-ok" : a.ai_status === "error" ? "ai-error" : ""}`}>
            <div className="ai-card-head">
              <div className="ai-card-title">
                <SparklesIcon size={15} />
                <span>AI 辅助点评</span>
                {a.ai_status === "ok" && a.ai_decision && (
                  <span className={`ai-verdict ${a.ai_decision}`}>{aiDecisionCN(a.ai_decision)}</span>
                )}
              </div>
              {a.ai_status === "ok" && a.ai_confidence !== null && (
                <span className="ai-conf">置信度 {(a.ai_confidence * 100).toFixed(0)}%</span>
              )}
            </div>

            {a.ai_status === "ok" ? (
              <>
                <p className="ai-text">{a.ai_rationale}</p>
                {a.ai_invalidation && (
                  <p className="ai-line">
                    <span>AI 失效条件</span>
                    {a.ai_invalidation}
                  </p>
                )}
                {a.ai_risk_flags.length > 0 && (
                  <div className="risk-flags">
                    {a.ai_risk_flags.map((f, i) => (
                      <span key={i} className="risk-flag">
                        {f}
                      </span>
                    ))}
                  </div>
                )}
                <div className="ai-foot">
                  <span>
                    {a.ai_model || "LLM"} · {fmtShort(a.ai_reviewed_at)}
                  </span>
                  {aiConfigured && (
                    <button className="link-btn" onClick={() => { void onAiReview().catch(() => undefined); }} disabled={busy}>
                      {busy ? "点评中…" : "重新点评"}
                    </button>
                  )}
                </div>
              </>
            ) : a.ai_status === "error" ? (
              <div className="ai-error-body">
                <p>上一条 AI 点评失败：{a.ai_error || "未知错误"}</p>
                {aiConfigured ? (
                  <button className="btn btn-gold btn-sm" onClick={() => { void onAiReview().catch(() => undefined); }} disabled={busy}>
                    <SparklesIcon size={13} /> {busy ? "点评中…" : "重试 AI 点评"}
                  </button>
                ) : (
                  <p className="ai-muted">当前未配置 LLM，规则标注和人工审核不受影响。</p>
                )}
              </div>
            ) : (
              <div className="ai-empty-body">
                <p>
                  可选：让大模型只看截至信号 K 线收盘的数据，复核结构与风险，不会改变规则信号或你的审核结论。
                </p>
                {aiConfigured ? (
                  <button className="btn btn-gold btn-sm" onClick={() => { void onAiReview().catch(() => undefined); }} disabled={busy}>
                    <SparklesIcon size={13} /> {busy ? "点评中…" : "AI 点评这条标注"}
                  </button>
                ) : (
                  <p className="ai-muted">
                    未配置大模型。在项目根目录 <code>.env</code> 中填写 <code>LLM_BASE_URL</code>、
                    <code>LLM_API_KEY</code>、<code>LLM_MODEL</code> 后重启后端即可启用。
                  </p>
                )}
              </div>
            )}
          </section>

          <section className="detail-section">
            <div className="section-head-row">
              <h4>复盘备注</h4>
              {(noteDraft || "") !== (a.review_note || "") && (
                <button className="link-btn" onClick={saveNote} disabled={busy || noteSaving}>
                  {noteSaving ? "保存中…" : "保存备注"}
                </button>
              )}
            </div>
            <textarea
              className="note-input"
              rows={3}
              value={noteDraft}
              placeholder="记录你对这笔结构的理解、执行细节或疑问…"
              onChange={(e) => setNoteDraft(e.target.value)}
            />
          </section>

          <div className="detail-actions">
            <button
              className="btn btn-primary grow"
              disabled={busy || a.status === "confirmed"}
              onClick={() => { void onPatch({ status: "confirmed" }).catch(() => undefined); }}
            >
              <CheckIcon size={15} /> {a.status === "confirmed" ? "已确认" : "确认标注"}
            </button>
            <button
              className="btn btn-ghost"
              disabled={busy || a.status === "rejected"}
              onClick={() => { void onPatch({ status: "rejected" }).catch(() => undefined); }}
              title="驳回这条标注"
            >
              <CloseIcon size={15} /> {a.status === "rejected" ? "已驳回" : "驳回"}
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => setEditing(true)}>
              <EditIcon size={14} /> 修改
            </button>
          </div>
        </>
      ) : (
        <div className="edit-form">
          <div className="edit-row two">
            <label>
              <span>方向</span>
              <div className="segmented">
                <button
                  type="button"
                  className={form.direction === "long" ? "seg long active" : "seg long"}
                  onClick={() => setDirection("long")}
                >
                  <ArrowUpIcon size={12} /> 做多
                </button>
                <button
                  type="button"
                  className={form.direction === "short" ? "seg short active" : "seg short"}
                  onClick={() => setDirection("short")}
                >
                  做空
                </button>
              </div>
            </label>
            <label>
              <span>结构</span>
              <select value={form.setup_code} onChange={(e) => setForm((f) => ({ ...f, setup_code: e.target.value }))}>
                {setupOptions.map((c) => (
                  <option key={c} value={c}>
                    {c === "WEDGE_BOTTOM" ? "WEDGE_BOTTOM (楔形底)" : c === "WEDGE_TOP" ? "WEDGE_TOP (楔形顶)" : c}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="edit-row two">
            <label>
              <span>触发价</span>
              <input
                type="number"
                step="0.01"
                value={form.entry_trigger}
                onChange={(e) => setForm((f) => ({ ...f, entry_trigger: e.target.value }))}
              />
            </label>
            <label>
              <span>止损价</span>
              <input
                type="number"
                step="0.01"
                value={form.stop_price}
                onChange={(e) => setForm((f) => ({ ...f, stop_price: e.target.value }))}
              />
            </label>
          </div>
          <div className="edit-row two">
            <label>
              <span>目标 1</span>
              <input
                type="number"
                step="0.01"
                value={form.target_1}
                onChange={(e) => setForm((f) => ({ ...f, target_1: e.target.value }))}
              />
            </label>
            <label>
              <span>目标 2</span>
              <input
                type="number"
                step="0.01"
                value={form.target_2}
                onChange={(e) => setForm((f) => ({ ...f, target_2: e.target.value }))}
              />
            </label>
          </div>
          <button type="button" className="link-btn recalc-btn" onClick={recalcTargets}>
            按触发价 / 止损价重算 1R、2R 目标
          </button>
          <label className="full-label">
            <span>复盘备注</span>
            <textarea
              className="note-input"
              rows={3}
              value={form.review_note}
              onChange={(e) => setForm((f) => ({ ...f, review_note: e.target.value }))}
            />
          </label>
          <p className="form-hint">修改会标记为人工处理，重新抓取/分析不会覆盖；所有改动写入审计日志。</p>
          {formError && <div className="form-error">{formError}</div>}
          <div className="detail-actions">
            <button className="btn btn-primary grow" disabled={busy} onClick={saveEdit}>
              <CheckIcon size={15} /> {busy ? "保存中…" : "保存修改"}
            </button>
            <button className="btn btn-ghost" disabled={busy} onClick={() => { setEditing(false); setForm(toEditState(a)); setFormError(""); }}>
              取消
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

import type { Annotation } from "../types";
import {
  directionCN,
  fmtPlainPrice,
  fmtShort,
  originCN,
  outcomeCN,
  setupShort,
  statusCN,
} from "../lib/format";
import { AlertIcon, BookIcon, ChevronRightIcon, PlusIcon } from "./Icons";

interface Props {
  annotations: Annotation[];
  totalCount: number;
  pendingCount: number;
  filtersActive: boolean;
  onSelect: (id: number) => void;
  onResetFilters: () => void;
  onNewAnnotation: () => void;
}

const STATUS_ORDER: Record<string, number> = { pending: 0, confirmed: 1, rejected: 2, expired: 3 };

export function sortAnnotations(list: Annotation[]): Annotation[] {
  return [...list].sort((a, b) => {
    const so = (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9);
    if (so !== 0) return so;
    return b.signal_bar_ts.localeCompare(a.signal_bar_ts);
  });
}

export default function QueuePanel({
  annotations,
  totalCount,
  pendingCount,
  filtersActive,
  onSelect,
  onResetFilters,
  onNewAnnotation,
}: Props) {
  const sorted = sortAnnotations(annotations);

  return (
    <div className="queue-panel">
      <div className="queue-head">
        <div>
          <div className="panel-kicker">Review Queue</div>
          <h3>标注审核</h3>
        </div>
        <div className="queue-counts">
          <span className="count-pill pending">待审 {pendingCount}</span>
          <span className="count-pill">显示 {annotations.length}</span>
        </div>
      </div>

      <div className="queue-actions">
        <button className="btn btn-sm btn-ghost" onClick={onNewAnnotation}>
          <PlusIcon size={14} /> 手动新增
        </button>
        <span className="queue-mode-note" title="K 线不会自动更新；需要新数据时点击上方“刷新数据”">
          手动更新 · 非实时
        </span>
      </div>

      {sorted.length === 0 ? (
        <div className="queue-empty">
          <div className="empty-icon">
            <BookIcon size={22} />
          </div>
          <h4>{totalCount === 0 ? "还没有规则标注" : "当前筛选下没有标注"}</h4>
          <p>
            {totalCount === 0
              ? "抓取数据后，移植自 pa_analyzer 的规则引擎会自动识别 H/L 与楔形；也可以手动补标。"
              : "换一个状态、方向或结构筛选，或者重置筛选查看全部标注。"}
          </p>
          {filtersActive ? (
            <button className="btn btn-ghost btn-sm" onClick={onResetFilters}>
              重置筛选
            </button>
          ) : (
            <button className="btn btn-ghost btn-sm" onClick={onNewAnnotation}>
              <PlusIcon size={14} /> 手动新增标注
            </button>
          )}
        </div>
      ) : (
        <div className="ann-list">
          {sorted.map((a) => {
            return (
              <button key={a.id} className={`ann-item status-${a.status}`} onClick={() => onSelect(a.id)}>
                <span className={`ann-rail ${a.direction}`} />
                <span className="ann-main">
                  <span className="ann-row1">
                    <span className={`setup-badge ${a.direction}`}>{setupShort(a.setup_code)}</span>
                    <b className={a.direction === "long" ? "dir-long" : "dir-short"}>{directionCN(a.direction)}</b>
                    <span className={`mini-status ${a.status}`}>{statusCN(a.status)}</span>
                    {(a.outcome === "win" || a.outcome === "loss") && (
                      <span className={`mini-outcome ${a.outcome}`}>{outcomeCN(a.outcome)}</span>
                    )}
                  </span>
                  <span className="ann-row2">
                    <span>{fmtShort(a.signal_bar_ts)}</span>
                    <span className="sep">·</span>
                    <span>触发 {fmtPlainPrice(a.entry_trigger)}</span>
                    <span className="sep">·</span>
                    <span>止损 {fmtPlainPrice(a.stop_price)}</span>
                  </span>
                  <span className="ann-row3">
                    <span>{originCN(a.origin)}</span>
                    {a.review_note && (
                      <>
                        <span className="sep">·</span>
                        <span className="ann-note-preview">{a.review_note}</span>
                      </>
                    )}
                  </span>
                </span>
                <ChevronRightIcon size={15} className="ann-chevron" />
              </button>
            );
          })}
        </div>
      )}

      <div className="queue-footnote">
        <AlertIcon size={13} />
        <span>规则信号来自 pa_analyzer 移植逻辑；人工审核仅作复盘参考，不构成投资建议。</span>
      </div>
    </div>
  );
}

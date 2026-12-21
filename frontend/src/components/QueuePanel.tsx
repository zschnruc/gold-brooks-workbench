import type { AiJob, Annotation } from "../types";
import {
  directionCN,
  fmtPlainPrice,
  fmtShort,
  originCN,
  outcomeCN,
  setupShort,
  statusCN,
} from "../lib/format";
import { AlertIcon, BookIcon, ChevronRightIcon, PlusIcon, SparklesIcon } from "./Icons";

interface Props {
  annotations: Annotation[];
  totalCount: number;
  pendingCount: number;
  aiConfigured: boolean;
  aiJob: AiJob | null;
  filtersActive: boolean;
  onSelect: (id: number) => void;
  onBatchAi: () => void;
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
  aiConfigured,
  aiJob,
  filtersActive,
  onSelect,
  onBatchAi,
  onResetFilters,
  onNewAnnotation,
}: Props) {
  const sorted = sortAnnotations(annotations);
  const jobRunning = aiJob && (aiJob.status === "queued" || aiJob.status === "running");
  const progress = aiJob && aiJob.total > 0 ? Math.round((aiJob.completed / aiJob.total) * 100) : 0;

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
        {aiConfigured ? (
          <button
            className="btn btn-sm btn-gold-soft"
            onClick={onBatchAi}
            disabled={Boolean(jobRunning) || pendingCount === 0}
            title="按顺序点评最多 20 条待审核标注"
          >
            <SparklesIcon size={14} />
            {jobRunning ? `AI 点评中 ${aiJob?.completed ?? 0}/${aiJob?.total ?? 0}` : "AI 批量点评"}
          </button>
        ) : (
          <span className="queue-ai-note" title="在项目根目录 .env 配置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL 后启用">
            AI 点评未配置（可选）
          </span>
        )}
      </div>

      {aiJob && (jobRunning || aiJob.status !== "completed") && (
        <div className={`ai-job-bar ${aiJob.status}`}>
          <div className="ai-job-text">
            <span>
              {jobRunning
                ? `AI 正在复核 ${aiJob.completed}/${aiJob.total}`
                : aiJob.status === "failed"
                  ? `AI 任务失败：${aiJob.error_message || "未知错误"}`
                  : `AI 任务结束：成功 ${aiJob.completed}，失败 ${aiJob.failed}`}
            </span>
            {jobRunning && <b>{progress}%</b>}
          </div>
          {jobRunning && (
            <div className="progress-track">
              <div className="progress-fill" style={{ width: `${progress}%` }} />
            </div>
          )}
        </div>
      )}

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
            const aiText =
              a.ai_status === "ok" && a.ai_confidence !== null
                ? `AI ${(a.ai_confidence * 100).toFixed(0)}%`
                : a.ai_status === "error"
                  ? "AI 失败"
                  : null;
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
                    {aiText && (
                      <>
                        <span className="sep">·</span>
                        <span className={`ai-mini ${a.ai_status === "ok" ? (a.ai_decision || "") : "error"}`}>
                          <SparklesIcon size={10} /> {aiText}
                        </span>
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
        <span>规则信号来自 pa_analyzer 移植逻辑；AI 点评与人工审核只作复盘参考，不构成投资建议。</span>
      </div>
    </div>
  );
}

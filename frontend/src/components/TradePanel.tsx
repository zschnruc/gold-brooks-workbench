import type { ReplayTrade, ReplayTradeSummary, TradeDirection } from "../lib/replayTrade";
import { tradesToCsv } from "../lib/replayTrade";
import { fmtPercent, fmtPrice, fmtShort, goldSessionCN, rMultipleText } from "../lib/format";
import { ArrowDownIcon, ArrowUpIcon, CloseIcon, PlayIcon } from "./Icons";

interface Props {
  trades: ReplayTrade[];
  summary: ReplayTradeSummary;
  replayActive: boolean;
  selectedTradeId: string | null;
  onSelectTrade: (id: string | null) => void;
  onManualClose: (trade: ReplayTrade) => void;
  onDelete: (id: string) => void;
  onClear: () => void;
  onOpenTrade: (direction: TradeDirection) => void;
}

function statusLabel(t: ReplayTrade): string {
  switch (t.status) {
    case "pending":
      return "未到入场";
    case "open":
      return "持有中";
    case "win":
      return "止盈";
    case "loss":
      return "止损";
    default:
      return "手动平仓";
  }
}

function exitReasonLabel(t: ReplayTrade): string {
  if (t.exit_reason === "target") return "止盈";
  if (t.exit_reason === "stop") return "止损";
  if (t.exit_reason === "manual") return "手动";
  return "—";
}

function signedPoints(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}`;
}

export default function TradePanel({
  trades,
  summary,
  replayActive,
  selectedTradeId,
  onSelectTrade,
  onManualClose,
  onDelete,
  onClear,
  onOpenTrade,
}: Props) {
  const hasClosed = summary.closed > 0;
  const ordered = [...trades].reverse();

  function exportCsv() {
    const csv = tradesToCsv(trades);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "replay-trades.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="trade-panel">
      <div className="panel-heading">
        <div>
          <div className="panel-kicker">Replay Paper Trading</div>
          <h3>模拟交易统计</h3>
        </div>
        <div className="panel-heading-actions">
          {trades.length > 0 && (
            <>
              <button className="btn btn-ghost btn-sm" onClick={exportCsv} title="导出全部模拟交易为 CSV">
                导出
              </button>
              <button className="btn btn-ghost btn-sm danger-text" onClick={onClear} title="清空全部模拟交易">
                清空
              </button>
            </>
          )}
        </div>
      </div>

      {trades.length === 0 ? (
        <div className="trade-empty">
          <div className="trade-empty-icon">
            {replayActive ? <PlayIcon size={20} /> : <ArrowUpIcon size={20} />}
          </div>
          <h4>在回放中练习多空交易</h4>
          <p>
            开启「逐根回放」后，点击回放栏的<strong>做多 / 做空</strong>，设定止损与止盈价；
            推进 K 线时按最高/最低价自动结算，并统计胜率、盈亏比与 R 倍数。
          </p>
          {replayActive && (
            <div className="trade-empty-actions">
              <button className="btn btn-bull btn-sm" onClick={() => onOpenTrade("long")}>
                模拟做多
              </button>
              <button className="btn btn-bear btn-sm" onClick={() => onOpenTrade("short")}>
                模拟做空
              </button>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="trade-kpis">
            <div className="kpi">
              <span className="kpi-label">交易笔数</span>
              <b className="kpi-value">{summary.total}</b>
              <span className="kpi-sub">
                已平仓 {summary.closed} · 持仓 {summary.open}
                {summary.pending > 0 ? ` · 未到 ${summary.pending}` : ""}
              </span>
            </div>
            <div className="kpi">
              <span className="kpi-label">胜率</span>
              <b className={`kpi-value ${hasClosed ? "" : "muted"}`}>
                {fmtPercent(summary.win_rate)}
              </b>
              <span className="kpi-sub">
                赢 {summary.wins} / 输 {summary.losses}
                {summary.breakeven > 0 ? ` · 保本 ${summary.breakeven}` : ""}
              </span>
            </div>
            <div className="kpi">
              <span className="kpi-label">累计盈亏</span>
              <b className={`kpi-value ${summary.total_pnl_r >= 0 ? "up" : "down"}`}>
                {rMultipleText(summary.total_pnl_r)}
              </b>
              <span className="kpi-sub">
                {signedPoints(summary.total_pnl_points)} 美元/盎司
                {summary.open > 0 ? "（含持仓浮动）" : ""}
              </span>
            </div>
            <div className="kpi">
              <span className="kpi-label">平均 R</span>
              <b className={`kpi-value ${summary.avg_r !== null ? (summary.avg_r >= 0 ? "up" : "down") : "muted"}`}>
                {rMultipleText(summary.avg_r)}
              </b>
              <span className="kpi-sub">
                盈亏比 {summary.payoff_ratio === null ? "—" : summary.payoff_ratio.toFixed(2)} · 利润因子{" "}
                {summary.profit_factor === null ? "—" : summary.profit_factor.toFixed(2)}
              </span>
            </div>
          </div>

          <div className="trade-split">
            <div className="section-head-row">
              <h4>多空分项</h4>
              <span className="muted-small">最大回撤 {summary.max_drawdown_r.toFixed(2)}R（按平仓顺序）</span>
            </div>
            <div className="trade-split-grid">
              {(["long", "short"] as const).map((dir) => {
                const s = summary.by_direction[dir];
                return (
                  <div className={`trade-split-card ${dir}`} key={dir}>
                    <div className="split-title">
                      {dir === "long" ? <ArrowUpIcon size={13} /> : <ArrowDownIcon size={13} />}
                      <span>{dir === "long" ? "多头" : "空头"}</span>
                      <b className={s.total_r >= 0 ? "up" : "down"}>{rMultipleText(s.total_r)}</b>
                    </div>
                    <div className="split-meta">
                      {s.total} 笔 · 胜率 {fmtPercent(s.win_rate)} · {signedPoints(s.total_points)} 点
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="trade-list-section">
            <div className="section-head-row">
              <h4>交易明细</h4>
              <span className="muted-small">点击可高亮图中价位</span>
            </div>
            <div className="trade-list">
              {ordered.map((t) => {
                const isSel = selectedTradeId === t.id;
                const pnlClass = (t.pnl_points ?? 0) > 0 ? "up" : (t.pnl_points ?? 0) < 0 ? "down" : "";
                const canClose = t.status === "open";
                return (
                  <div
                    className={`trade-row ${isSel ? "selected" : ""}`}
                    key={t.id}
                    onClick={() => onSelectTrade(isSel ? null : t.id)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelectTrade(isSel ? null : t.id);
                      }
                    }}
                  >
                    <div className="trade-row-head">
                      <span className={`trade-dir-tag ${t.direction}`}>
                        {t.direction === "long" ? "多" : "空"}
                      </span>
                      <span className="trade-row-time">{fmtShort(t.entry_bar_ts)}</span>
                      <span className="trade-row-session">{goldSessionCN(t.entry_session)}</span>
                      <span className={`trade-row-status ${t.status}`}>{statusLabel(t)}</span>
                      <button
                        type="button"
                        className="trade-row-del"
                        title="删除这笔交易"
                        aria-label="删除这笔交易"
                        onClick={(e) => {
                          e.stopPropagation();
                          onDelete(t.id);
                        }}
                      >
                        <CloseIcon size={12} />
                      </button>
                    </div>
                    <div className="trade-row-grid">
                      <span>入场 <b>{fmtPrice(t.entry_price)}</b></span>
                      <span>止损 <b>{fmtPrice(t.stop_price)}</b></span>
                      <span>止盈 <b>{fmtPrice(t.target_price)}</b></span>
                    </div>
                    <div className="trade-row-foot">
                      {t.exit_bar_ts ? (
                        <span>
                          {fmtShort(t.exit_bar_ts)} · {exitReasonLabel(t)} {fmtPrice(t.exit_price)} · 持有{" "}
                          {t.bars_held ?? 0} 根
                        </span>
                      ) : t.status === "pending" ? (
                        <span>回放尚未到达入场 K 线</span>
                      ) : (
                        <span>浮动盈亏按当前回放收盘价计算</span>
                      )}
                      <span className={`trade-row-pnl ${pnlClass}`}>
                        {rMultipleText(t.pnl_r)}
                        <em>{signedPoints(t.pnl_points)}</em>
                      </span>
                    </div>
                    {canClose && (
                      <button
                        type="button"
                        className="trade-row-close"
                        onClick={(e) => {
                          e.stopPropagation();
                          onManualClose(t);
                        }}
                        title="按当前回放 K 线收盘价手动平仓"
                      >
                        手动平仓
                      </button>
                    )}
                    {t.note && <div className="trade-row-note">{t.note}</div>}
                  </div>
                );
              })}
            </div>
          </div>

          <div className="trade-note">
            成交口径：入场按所选 K 线收盘价（可调），从下一根起按高/低价触及止损或止盈成交；同一根同时触及按止损先成交，未计滑点与点差。
            拖动回放进度会按当前 K 线确定性重算全部交易与统计；数据保存在本机浏览器。
          </div>
        </>
      )}
    </div>
  );
}

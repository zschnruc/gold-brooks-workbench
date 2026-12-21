import type { PublicConfig, Stats } from "../types";
import { fmtPercent, rMultipleText } from "../lib/format";
import { AlertIcon, ChartIcon } from "./Icons";

interface Props {
  stats: Stats;
}

export default function StatsPanel({ stats }: Props) {
  const hasClosed = stats.confirmed_closed > 0;
  return (
    <div className="stats-panel">
      <div className="panel-heading">
        <div>
          <div className="panel-kicker">Review Statistics</div>
          <h3>复盘统计</h3>
        </div>
        <span className="stats-basis">已确认口径</span>
      </div>

      <div className="stats-kpis">
        <div className="kpi">
          <span className="kpi-label">已确认</span>
          <b className="kpi-value">{stats.confirmed}</b>
          <span className="kpi-sub">待审核 {stats.pending} · 已驳回 {stats.rejected} · 过期 {stats.expired}</span>
        </div>
        <div className="kpi">
          <span className="kpi-label">胜率（T1）</span>
          <b className={`kpi-value ${hasClosed ? "" : "muted"}`}>{fmtPercent(stats.win_rate)}</b>
          <span className="kpi-sub">
            赢 {stats.wins} / 输 {stats.losses}，已出结果 {stats.confirmed_closed} 条
          </span>
        </div>
        <div className="kpi">
          <span className="kpi-label">平均 R</span>
          <b className={`kpi-value ${stats.avg_r !== null ? (stats.avg_r >= 0 ? "up" : "down") : "muted"}`}>
            {rMultipleText(stats.avg_r)}
          </b>
          <span className="kpi-sub">仅计已确认且已出结果的标注</span>
        </div>
        <div className="kpi">
          <span className="kpi-label">已触发</span>
          <b className="kpi-value">{stats.triggered}</b>
          <span className="kpi-sub">持有中 {stats.open} · 已过期确认 {stats.expired_confirmed}</span>
        </div>
      </div>

      {!hasClosed && (
        <div className="stats-empty-note">
          <ChartIcon size={16} />
          <p>还没有“已确认且已出结果”的标注。先在审核队列确认几条，再回来看统计。</p>
        </div>
      )}

      <div className="setup-dist">
        <div className="section-head-row">
          <h4>结构分布</h4>
          <span className="muted-small">全部标注，含待审核</span>
        </div>
        {stats.by_setup.length === 0 ? (
          <p className="muted-small">暂无数据</p>
        ) : (
          <div className="dist-list">
            {stats.by_setup.map((s) => {
              const max = Math.max(...stats.by_setup.map((x) => x.total), 1);
              const pct = Math.max(6, Math.round((s.total / max) * 100));
              return (
                <div className="dist-row" key={s.setup_code}>
                  <span className="dist-label">{s.setup_code === "WEDGE_BOTTOM" ? "楔形底" : s.setup_code === "WEDGE_TOP" ? "楔形顶" : s.setup_code}</span>
                  <div className="dist-bar-wrap">
                    <div className="dist-bar" style={{ width: `${pct}%` }} />
                  </div>
                  <span className="dist-num">{s.total}</span>
                  <span className="dist-extra">
                    {s.wins + s.losses > 0 ? `${fmtPercent(s.win_rate)}` : "—"}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="stats-note">
        <AlertIcon size={15} />
        <p>{stats.sample_note}</p>
      </div>
    </div>
  );
}

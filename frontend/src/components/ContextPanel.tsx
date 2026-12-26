import type { ContextV2 } from "../types";
import { BookIcon } from "./Icons";

interface Props {
  ctx?: ContextV2;
  version?: string;
}

const AI_LABEL: Record<string, string> = {
  Long: "Always In Long",
  Short: "Always In Short",
  Neutral: "方向未定 / 区间",
};

const HTF_LABEL: Record<string, string> = {
  bull_trend: "多头趋势",
  bear_trend: "空头趋势",
  trading_range: "震荡区间",
  unknown: "未知",
};

const DAY_LABEL: Record<string, string> = {
  trend_day: "趋势日",
  spike_and_channel: "脉冲 + 通道日",
  trading_range_day: "区间日",
  trending_tr: "趋势性交易区间",
  reversal_day: "反转日",
  unknown: "未定",
};

const EXEC_LABEL: Record<string, string> = {
  limit_order_in_range: "区间边界限价单",
  scalp_only_or_wait: "仅顺势剥头皮或等待确认",
  stop_order_with_follow_through: "突破止损单 + 跟随确认",
  wait_for_confirmation: "等待确认",
};

const CASE_LABEL: Record<string, string> = {
  primary: "主情景",
  alternative: "备选情景",
  tail: "尾部情景",
};

export default function ContextPanel({ ctx, version }: Props) {
  if (!ctx || !ctx.version) {
    return (
      <div className="rules-panel">
        <div className="panel-heading">
          <div>
            <div className="panel-kicker">Brooks Context</div>
            <h3>框架复盘</h3>
          </div>
        </div>
        <div className="rule-source-card">
          <BookIcon size={17} />
          <p>暂无 v2.0 分析上下文，刷新数据后生成。</p>
        </div>
      </div>
    );
  }

  const ai = ctx.always_in ?? {};
  const htf = ctx.higher_tf_trend ?? {};
  const day = ctx.day_type ?? {};
  const tr = ctx.trading_range ?? {};
  const exec = ctx.execution_style ?? {};
  const levels = ctx.key_levels ?? [];
  const patterns = ctx.patterns ?? [];
  const scenarios = ctx.scenarios ?? [];

  return (
    <div className="rules-panel context-panel">
      <div className="panel-heading">
        <div>
          <div className="panel-kicker">Brooks Context · v{ctx.version}</div>
          <h3>框架复盘</h3>
        </div>
        <span className="version-pill">{version ?? `pa_analyzer_v${ctx.version}`}</span>
      </div>

      <div className="ctx-grid">
        <div className="ctx-card">
          <span className="ctx-k">Always In（当前周期）</span>
          <b className={`ctx-v ${ai.state === "Long" ? "bull" : ai.state === "Short" ? "bear" : ""}`}>
            {AI_LABEL[ai.state ?? ""] ?? ai.state ?? "—"}
          </b>
          <span className="ctx-sub">
            {ai.bars_in_state ? `已持续 ${ai.bars_in_state} 根 · ${ai.since_date ?? ""}` : ""}
          </span>
        </div>
        <div className="ctx-card">
          <span className="ctx-k">更高周期背景</span>
          <b className={`ctx-v ${htf.state === "bull_trend" ? "bull" : htf.state === "bear_trend" ? "bear" : ""}`}>
            {HTF_LABEL[htf.state ?? ""] ?? htf.state ?? "—"}
          </b>
          <span className="ctx-sub">{htf.source === "higher_tf_df" ? "日线背景" : "同周期 EMA50 斜率代理"}</span>
        </div>
        <div className="ctx-card">
          <span className="ctx-k">日类型</span>
          <b className="ctx-v">{DAY_LABEL[day.type ?? ""] ?? day.type ?? "—"}</b>
          <span className="ctx-sub">
            {day.confidence !== undefined ? `置信度 ${Math.round(day.confidence * 100)}%` : ""}
            {day.spike_atr !== undefined ? ` · 冲动 ${day.spike_atr} ATR` : ""}
          </span>
        </div>
        <div className="ctx-card">
          <span className="ctx-k">交易区间</span>
          <b className="ctx-v">{tr.is_trading_range ? "是" : "否"}</b>
          <span className="ctx-sub">
            {tr.is_trading_range && tr.range_low !== undefined && tr.range_high !== undefined
              ? `${tr.range_low} ~ ${tr.range_high} · ${tr.width_atr} ATR`
              : tr.limit_order_bias
                ? "区间过滤生效"
                : "趋势/方向性环境"}
          </span>
        </div>
      </div>

      {scenarios.length > 0 && (
        <div className="ctx-section">
          <h4>情景概率（启发式）</h4>
          {scenarios.map((s) => (
            <div className="ctx-scenario" key={s.case}>
              <div className="ctx-scenario-head">
                <b>{CASE_LABEL[s.case] ?? s.case}</b>
                <span className="ctx-prob">{Math.round(s.probability * 100)}%</span>
              </div>
              <p>{s.thesis}</p>
              <div className="ctx-scenario-detail">触发：{s.trigger}</div>
              <div className="ctx-scenario-detail">失效：{s.invalid}</div>
            </div>
          ))}
        </div>
      )}

      {levels.length > 0 && (
        <div className="ctx-section">
          <h4>关键位 / 磁点</h4>
          <div className="ctx-levels">
            {levels.slice(0, 8).map((lv, i) => (
              <div className="ctx-level-row" key={`${lv.price}-${i}`}>
                <b>{lv.price}</b>
                <span className={lv.side === "resistance" ? "bear" : "bull"}>
                  {lv.side === "resistance" ? "阻力" : "支撑"}
                </span>
                <span>{lv.types.join(" · ")}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {patterns.length > 0 && (
        <div className="ctx-section">
          <h4>形态与结构</h4>
          <div className="ctx-tags">
            {patterns.map((p, i) => (
              <span className={`ctx-tag ${p.status === "confirmed" ? "confirmed" : "forming"}`} key={`${p.name}-${i}`}>
                {p.name} · {p.status === "confirmed" ? "已确认" : "形成中"}
              </span>
            ))}
          </div>
        </div>
      )}

      {exec.style && (
        <div className="ctx-section">
          <h4>执行方式</h4>
          <p className="ctx-note">
            <b>{EXEC_LABEL[exec.style] ?? exec.style}</b>：{exec.reason}
          </p>
          {(exec.warnings ?? []).map((w, i) => (
            <p className="ctx-warn" key={i}>⚠ {w}</p>
          ))}
        </div>
      )}

      {ctx.report_text && (
        <details className="ctx-report">
          <summary>展开 Brooks 风格完整复盘</summary>
          <pre>{ctx.report_text}</pre>
        </details>
      )}

      <div className="rules-footnote">
        <span>{ctx.heuristic_note ?? "启发式规则输出，仅供研究，不构成投资建议。"}</span>
      </div>
    </div>
  );
}

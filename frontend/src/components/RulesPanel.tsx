import type { PublicConfig } from "../types";
import { BookIcon } from "./Icons";

interface Props {
  config: PublicConfig;
}

const RULE_ROWS = [
  ["1", "K 线分类", "body/range ≥ 0.50 且收盘位于区间上 30% 为 Bull Trend Bar；对称空头为 Bear Trend Bar；body/range ≤ 0.25 为 Doji，其余为区间 K。"],
  ["2", "两层背景", "Always In（Long/Short/Neutral）由因果摆动结构 HH/HL/LH/LL + EMA20 + 区间过滤逐根推导；更高周期趋势用 EMA50 斜率代理，二者分离。"],
  ["3", "H/L 点数入场", "v2.0 因果状态机：背景 + 回调腿 + 尝试计数（H1–H4 / L1–L4），含前主要摆动失效、连续强反向 K 失效与二次入场标记；直接给出入场/止损/1R·2R 目标。"],
  ["4", "因果摆动点", "左右各 3 根分形，confirm_index = i+3，需 ATR 显著性 0.30 与最小间隔去重；只在确认后才进入结构推导，无未来函数。"],
  ["5", "三推楔形", "前置趋势 + 3 个递升/递降摆动 + 动量衰减 + 收敛 + 反转确认；强趋势中标记为 minor_reversal，未确认时仅作 forming 结构展示。"],
  ["6", "区间 / 情景", "交易区间由重叠率、ATR 宽度、EMA 斜率与失败突破判定；进一步输出日类型、关键位/磁点、形态、情景概率与执行方式（详见「框架复盘」）。"],
];

export default function RulesPanel({ config }: Props) {
  return (
    <div className="rules-panel">
      <div className="panel-heading">
        <div>
          <div className="panel-kicker">Rule Engine</div>
          <h3>分析规则</h3>
        </div>
        <span className="version-pill">{config.analyzer_version}</span>
      </div>

      <div className="rule-source-card">
        <BookIcon size={17} />
        <p>
          本工作台直接运行更新后的 <code>pa_analyzer.py v2.0</code>（<code>AlBrooksPAAnalyzer</code>）作为分析引擎：
          「背景 → 结构 → 信号 → 入场/止损/目标 → 情景概率」完整流水线，因果无未来函数；
          仅补充 5 分钟黄金的本地数据接入、人工审核与触发模拟。
        </p>
      </div>

      <div className="rule-list">
        {RULE_ROWS.map(([n, title, body]) => (
          <div className="rule-row" key={n}>
            <span className="rule-num">{n}</span>
            <div>
              <b>{title}</b>
              <p>{body}</p>
            </div>
          </div>
        ))}
      </div>

      <div className="rule-plan">
        <h4>标注与计划交易</h4>
        <ul>
          <li>
            <b>H/L 标注：</b>直接采用 v2.0 状态机输出的入场触发、止损与 1R / 2R 目标（止损结合回调极值与主要摆动失效位），
            {config.tick_size} 报价精度。
          </li>
          <li>
            <b>楔形标注：</b>v2.0 三推楔形需动量衰减、收敛与反转确认才生成标注；形成中的楔形仅作图表结构展示。
          </li>
          <li>
            <b>目标：</b>T1 = {config.target_r}R，T2 = {config.target2_r}R；风险距离 = |触发价 − 止损价|。
          </li>
          <li>
            <b>触发模拟：</b>信号后 {config.entry_valid_bars} 根内触及触发价成交，最多观察 {config.horizon_bars} 根或到交易日结束；同一根 K
            线同时触及止损与 T1 时按先止损保守处理。
          </li>
          <li>
            <b>手动标注：</b>以选中的完整 K 线为信号 K 线，填写方向、结构与价格；保存前校验触发/止损/目标逻辑，并记入审计日志。
          </li>
          <li>
            <b>数据刷新：</b>不自动轮询、不做实时推送；点击“刷新数据 / 手动刷新”时以本地已保存的 K 线为起点，只增量请求缺失的最新 K 线并重跑规则分析。
          </li>
        </ul>
      </div>

      <div className="rules-footnote">
        <span>仅供学习与复盘，不构成投资建议。</span>
        <span>交易日按北京时间自然日（00:00–24:00）切分；行情优先 TradingVue（X:GOLD 黄金现货/美元），不可达时回退东方财富（122.XAU），最后回退 CNBC（XAU=）。</span>
      </div>
    </div>
  );
}

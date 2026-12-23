import type { PublicConfig } from "../types";
import { BookIcon } from "./Icons";

interface Props {
  config: PublicConfig;
}

const RULE_ROWS = [
  ["1", "K 线分类", "body/range ≥ 0.45 记趋势 K（收涨 Bull Trend / 收跌 Bear Trend），< 0.25 记 Doji，其余为 Trading Range。"],
  ["2", "EMA20 背景", "收盘价 > EMA20 为多头背景，< EMA20 为空头背景；EMA20 用 ewm(span=20, adjust=False) 等价公式。"],
  ["3", "H/L 计数", "多头背景下，从新高重置计数；回调后高点突破前一根高点记 H1、H2…；空头背景镜像记 L1、L2…。"],
  ["4", "摆动点", "左右各 3 根 K 线的局部最高/最低点；需要右侧 3 根收盘后才算确认。"],
  ["5", "楔形", "连续 3 个摆动低点依次降低且跨度 < 40 根 → 楔形底；连续 3 个摆动高点依次升高 → 楔形顶。"],
  ["6", "市场周期", "最近 15 根中收盘价在 EMA20 上方 ≥ 11 根为多头趋势，≤ 4 根为空头趋势，其余为震荡。"],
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
          本工作台的 H/L、摆动点、楔形与市场周期，直接移植自
          <code>pa_analyzer.py</code> 的 <code>AlBrooksPAAnalyzer</code>。原始阈值与计数顺序保持不变；
          仅补充了 5 分钟黄金所需的入场、止损、目标与触发模拟。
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
            <b>H/L 标注：</b>原始 <code>h_setup[i]</code> 落第 i 根（突破前高那根）；信号 K 线取 i−1，入场触发 = 信号高点 +{" "}
            {config.tick_size}，止损 = 信号低点 − {config.tick_size}（空头镜像）。
          </li>
          <li>
            <b>楔形标注：</b>第三推后再等 3 根确认，信号 K 线取确认 K 线；止损放在楔形极值之外。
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

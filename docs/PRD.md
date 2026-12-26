# 黄金 5 分钟价格行为标注工作台 PRD

| 字段 | 内容 |
| --- | --- |
| 文档版本 | v0.14.0 |
| 日期 | 2026-12-26 |
| 项目代号 | Gold Brooks Workbench |
| 产品形态 | 本地 Web 应用（单人使用） |
| 标的与周期 | XAUUSD 现货黄金 + 中国期货（79 个主连与自定义合约），5 分钟 K 线 |
| 数据源 | 黄金：TradingVue（`X:GOLD`，5 分钟 K 线）为主；不可达时回退东方财富（`122.XAU`，含分时 `trends2` 聚合成 5 分钟），最后回退 CNBC 现货黄金（`XAU=`）。中国期货：TradingVue 期货 `mkt.tradingvue.com/v1/{shfe|dce|zce}/other/spechisperiodkline`（`code=<品种>666`，约 4000 根，覆盖上期所/大商所/郑商所 70 个品种）为主；上期能源/中金所 9 个品种或 TradingVue 不可用时回退东方财富期货 `push2his.eastmoney.com/api/qt/stock/kline/get`（`secid=<市场>.<代码>&klt=5&fqt=1`，约 4000 根），再回退新浪期货 `InnerFuturesNewService.getFewMinLine`（`symbol=<代码>&type=5`，约 1023 根滚动窗口） |
| 分析核心 | 直接运行更新版 `pa_analyzer.py v2.0` 的 `AlBrooksPAAnalyzer`（因果无未来函数），经适配层接入工作台 |
| 辅助能力 | 人工确认 / 驳回 / 修改 / 手动新增（**不接入大模型**）；TradingView 风格手动画线工具（按品种保存） |
| 数据更新方式 | **手动刷新**；不自动轮询、不做实时推送 |
| 交易日口径 | **北京时间自然日**（`Asia/Shanghai` 00:00–24:00） |
| 版本管理 | Git 管理代码、文档与测试；行情、SQLite 不入库 |
| 状态 | 实现基线（v0.14.0） |

> 风险提示：本项目是图表学习与复盘工具，输出仅为规则分析结果与人工审核记录，不构成投资建议，不保证任何交易结果。

---

## 1. 一页摘要

做一个运行在本机的 Web 工作台：由用户点击“抓取数据 / 刷新数据”手动抓取 XAUUSD 或中国期货的 5 分钟 K 线（默认最近 3 个北京时间自然日，也可选择最近 1–30 天或任意北京时间起止区间，最长 31 天），使用 `pa_analyzer.py` 的 Al Brooks 分析逻辑识别 H1/H2、L1/L2、楔形底/顶、摆动高低点与市场周期，并在蜡烛图上标出信号 K 线、入场触发价、止损价和目标价。图表上各类标记可按类别显示或隐藏；用户还可以像 TradingView 一样手动画线（趋势线、射线、水平线、垂直线、平行通道、矩形、斐波那契回撤、文字标注）并拖动修改、按品种保存。

标注来源为**确定性规则分析 + 人工审核**：图上的 H/L、楔形、EMA20、市场周期必须能由 `pa_analyzer.py` 的同一套逻辑复现。用户可以在图上确认、驳回、修改或手动新增标注，所有人工操作写入审计日志。**不使用大模型**，也不需要任何外部 API Key。

**MVP 不做什么：** 不接实盘下单、不做实时行情推送或自动轮询、不接入大模型、不做多周期/其他市场扩展、不做移动端、不做多用户与云端部署、不承诺盈利（v0.12.0 起支持现货黄金 + 79 个中国期货主连 5 分钟多品种；v0.13.0 起全部品种支持回放模拟交易，国际品种美元计价、国内品种人民币计价）。

---

## 2. 背景与分析逻辑来源

### 2.1 背景

Al Brooks 的 5 分钟价格行为方法通过趋势/区间/突破的上下文，结合 H1/H2、L1/L2、楔形等结构，在信号 K 线之后用停止单入场，并把止损放在信号 K 线另一侧。工作台解决三件事：数据手动刷新与本地缓存、结构识别可复现、人工复盘可沉淀。

### 2.2 `pa_analyzer.py v2.0` 的核心逻辑（直接运行）

自 v0.7.0 起，工作台**直接运行更新版 `pa_analyzer.py v2.0`**（`backend/app/services/pa_analyzer_v2.py` 中的 `AlBrooksPAAnalyzer`），由 `pa_v2_adapter.py` 把本地 K 线转成 DataFrame 喂入并映射回工作台结构；不再使用早期 v1 的纯 Python 移植（`legacy_analyzer.py` 仅保留作历史测试基线）。v2.0 相对 v1 的核心变化：

- **Phase 0（正确性）**：因果摆动点（`confirm_index = i+3`、ATR 显著性、去重、无未来函数）、统一 K 线分类阈值、重写 H/L 点数入场状态机（背景 + 回调腿 + 尝试计数 + 入场/止损/目标/结构失效）、楔形前置趋势 + 三推 + 动量衰减 + 收敛 + 确认、市场周期拆分为 `higher_tf_trend` 与 `always_in` 并加入区间过滤。
- **Phase 1（结构）**：交易区间、缺口、突破/失败突破、关键位/磁点、第二腿与测量移动、日类型、情景概率。
- **Phase 2（形态扩展）**：双顶/双底、MTR、高潮/抛物线、三角形、头肩、开盘反转/开盘区间、趋势性区间、紧凑通道、执行方式。
- **Phase 3（数据层）**：原脚本的东方财富抓取与 SQLite 不在使用范围，行情仍由工作台的 TradingVue → 东方财富 → CNBC 数据源提供。

下表为早期 v1 移植时的逐项对照（保留作历史记录，v2.0 以脚本本身为准）：

| 模块 | 原始逻辑 | 说明 |
| --- | --- | --- |
| 预处理 | `ema20 = close.ewm(span=20, adjust=False).mean()`；`range = high - low`（0 替换为 0.0001）；`body = abs(close-open)`；`body_pct = body/range`；上下影线 | 保留公式与阈值 |
| K 线分类 | `body_pct >= 0.45`：收涨为 `Bull Trend`，收跌为 `Bear Trend`；`body_pct < 0.25`：`Doji`；其余 `Trading Range` | 保留阈值 |
| 均线背景 | 收盘价 > EMA20 为多头背景，< EMA20 为空头背景，相等为中性 | 保留 |
| H/L 计数 | 多头背景下：先在新高重置计数；出现更低高点后进入回调；随后高点突破前一根高点时计数 +1，标记 `h_setup`；空头背景镜像标记 `l_setup` | 逐行移植，计数可到 H3/H4… |
| 摆动点 | `window=3`，左右各 3 根 K 线的局部最高/最低点 | 保留；时序上需右侧 3 根确认 |
| 楔形 | 连续 3 个摆动低点依次降低、跨度 `< 40` 根 → `Wedge Bottom`；连续 3 个摆动高点依次升高、跨度 `< 40` 根 → `Wedge Top` | 保留条件；标注使用确认 K 线避免未来函数 |
| 市场周期 | 最近 15 根 K 线中收盘价高于 EMA20 的数量：`>= 11` 为 `Bull Channel / Bull Trend`，`<= 4` 为 `Bear Channel / Bear Trend`，其余 `Trading Range` | 逐根滚动计算；摘要展示最新值 |

### 2.3 从日线股票到 5 分钟黄金的适配

| 差异 | 原始脚本 | 工作台适配 |
| --- | --- | --- |
| 市场与代码 | A 股日线，`secid` 按 6 位代码映射 | 固定 `secid=122.XAU`、`klt=5`、`fqt=0`，保留可配置 |
| 分析窗口 | 240 天日线 | 最近 3 个北京时间自然日 5 分钟；在全部已抓取完整 K 线上运行分析以预热指标，只展示最近 3 日 |
| 成交量 | 参与读取 | 现货黄金 volume 恒为 0，不参与特征和展示 |
| `h_setup/l_setup` 含义 | `h_setup[i]` 标在第 i 根，表示当根高点突破前高 | 原始事件保留在当根 i；生成标注时：信号 K 线 = `i-1`，入场 K 线 = `i`，触发价 = `high[i-1] + 0.01`（空头镜像） |
| 摆动点/楔形 | 使用右侧 3 根 K 线确认，属于事后识别 | 保留识别结果；楔形标注的信号 K 线取第三推摆动点之后第 3 根确认 K 线（`third_idx + 3`），避免未来函数 |
| 入场/止损/目标 | 原脚本不输出 | 新增：止损放在信号 K 线外侧（楔形放在结构外侧），T1=1R、T2=2R，详见 6.3 节 |
| 结果评估 | 无 | 新增独立的触发模拟：信号后 3 根内触发，先止损后目标保守处理；仅用于复盘统计 |
| 多空方向 | 由 `h_setup`/`l_setup` 决定 | H1/H2/Hn 为多，L1/L2/Ln 为空，Wedge Bottom 为多，Wedge Top 为空 |

### 2.4 整体分层

1. **数据层**：手动触发抓取、时区、北京时间自然日切分、缺口检测、缓存回退与数据指纹。
2. **规则分析层（核心）**：`pa_analyzer.py` 移植逻辑 → 规则信号 → 入场/止损/目标 → 触发模拟。纯 Python，无外部服务依赖。
3. **人工审核层**：确认、驳回、修改、备注、手动新增；所有人工操作写审计日志；供统计与导出。

---

## 3. 已确认决策与默认假设

| 项目 | 决策 | 说明 |
| --- | --- | --- |
| 交易品种 | XAUUSD 现货黄金 + 中国期货 79 个主连（v0.12.0） | 黄金 `XAUUSD`；中国期货：上期所 20、上期能源 5、大商所 23、郑商所 27、中金所 4，另有自定义月份合约 |
| K 线周期 | 5 分钟 | `klt=5`；**不做实时更新**，手动刷新时以本地已保存的 K 线库为起点，只增量抓取缺失的最新 K 线 |
| 数据刷新 | **手动刷新按钮** | 工作台顶部“刷新数据”与图表操作区“手动刷新”；无自动轮询、无实时推送 |
| 数据源 | 黄金：TradingVue `X:GOLD` 为主，东方财富 `122.XAU` 次之（含分时聚合兜底），CNBC 为最后备用；中国期货：TradingVue 期货主源 → 东方财富期货 → 新浪期货 → 本地累积库 | 主源为非官方公开图表接口，适配器 + 本地缓存 + 增量同步；TradingVue 无本地数据且不可达时回退东方财富，再回退 CNBC；期货按品种自动匹配并逐级回退；界面与导出明示实际来源；不依赖成交量 |
| 分析逻辑 | `pa_analyzer.py` 的规则逻辑 | H/L 计数、K 线分类、摆动点、楔形、EMA20、市场周期 |
| 产品形态 | 本地 Web 应用 | FastAPI + React + TypeScript + Lightweight Charts |
| 标注来源 | 规则分析 + 人工审核 + 手动新增 | **不接入大模型**；保留手动新增（P0） |
| 默认交易日 | **北京时间自然日** | 以 `Asia/Shanghai` 日期为 `session_date`；取最近 3 个有数据的自然日，含当前日 |
| 交易时段 | **亚盘固定北京时间 09:00–15:00；美盘为美东 RTH 09:30–16:00（按美东冬夏令时换算北京时间）；欧盘为两者之间** | 夏令时（EDT）：亚盘 `09:00–15:00`、欧盘 `15:00–21:30`、美盘 `21:30–次日 04:00`；冬令时（EST）：亚盘 `09:00–15:00`、欧盘 `15:00–22:30`、美盘 `22:30–次日 05:00`（均为北京时间）；每根 K 线按开始时间归入 `gold_session`，其余为盘间休市 |
| 默认时间显示 | 北京时间（UTC+8） | 后端同时保存 UTC 与 `session_date` |
| 默认配色 | 涨红跌绿 | 做多红色系，做空绿色系；待审核用琥珀色 |
| 默认图面筛选 | 待审核 + 已确认 | 已驳回、已过期默认不显示在图上，可在筛选打开 |
| 演示数据 | 提供“加载演示数据”按钮 | 数据源不可用或离线评审时使用合成数据；来源标记 `demo`，界面明示 |
| Git 边界 | 代码/文档/测试入库 | `.env`、SQLite、缓存、构建产物不入库 |

---

## 4. 用户与使用场景

- **用户**：熟悉 Al Brooks 基础概念的个人交易者/学习者，关注黄金 5 分钟图，能本地启动应用。
- **主流程**：打开工作台 → 点击“抓取数据” → 规则分析自动生成标注 → 在图上查看并逐条审核 → 确认/驳回/修改/备注/手动新增 → 查看统计 → 导出 JSON/CSV。
- **刷新数据**：需要更新行情时点击“刷新数据 / 手动刷新”，先读取本地已保存的 5 分钟 K 线库，仅向主数据源（TradingVue，必要时东方财富）增量请求尚未抓到的最新一段，合并后重跑规则分析；页面不会自动更新。
- **数据源失败时**：按 TradingVue → 东方财富 → CNBC 顺序自动回退并提示实际来源；已有本地库时优先返回本地数据并标记；仅当全部来源均失败且无缓存才报错；可手动加载演示数据继续体验。
- **手动补标**：点击某根 K 线后点“新增标注”，由用户填写方向、结构、触发/止损/目标，系统校验并保存。

---

## 5. 数据需求

### 5.1 抓取

- **TradingVue 5 分钟 K 线接口（主路径，v0.4.0）**：`GET https://mkt.tradingvue.com/v1/X/other/spechisperiodkline`
  - 参数：`select=date,open,high,low,close,volume,tradeDay`、`period=5`、`code=GOLD`（黄金现货/美元）、`type=min`、`exempt=0`、`dtbeocflag=open`、`begin=-N`（取最近 N 根，可带当前未完成 K 线）。
  - 返回：`data.kline` 每行 `[时间, 开盘, 最高, 最低, 收盘, 成交量, tradeDay]`，时间为交易所时区 `Europe/Athens` 的 `YYYYMMDDHHMMSS`（冬令时 UTC+2、夏令时 UTC+3），程序按 `ZoneInfo("Europe/Athens")` 转成 UTC 再换算为北京时间键，沿用既有归一化与北京时间自然日口径；`volume` 为成交量，仅保存不参与分析。
  - 请求头带浏览器 UA、`Referer: https://www.tradingvue.com/` 与 `Origin`；通过 `httpx` 访问。
  - **本地保存与增量同步**：统一本地库 `data/cache/tradingvue_X_GOLD_5m_local.json`；首次（或 `force_refresh=true`）全量拉取最近 `FULL_BARS=1500` 根并保存，同时把原始响应保存到 `data/cache/tradingvue_X_GOLD_5m_last_response.json`。后续刷新以本地最新 K 线时间为起点计算缺口 `missing`，请求 `begin=-max(6, min(missing+3, 288))` 根并做 `bars_added` / `bars_updated` 合并；最新 K 线未收盘（`cache_reason=up_to_date`）、无新数据（5 / 15 / 30 分钟退避）或失败退避期（60 / 180 / 300 / 600 / 900 秒）内不发请求；增量失败直接返回本地库（`sync_mode=local_only`、`cache_reason=network_error`），只有本地库为空且网络失败时才抛出错误交给下一数据源。`meta.fetch_mode=tradingvue_5m` / `local_cache`，`meta.sync_mode=full` / `incremental` / `local_only`。
  - **自定义时间范围（v0.10.0）**：支持同时指定 `begin` / `end`（交易所时区 `Europe/Athens` 墙钟 `YYYYMMDDHHMMSS`）回溯历史区间；实测 `begin=-N` 与 `end` 不能组合使用，故区间请求统一换算为起止墙钟。区间模式会额外向前多取 **1 天预热前缀**（请求窗口前后再各加 15 分钟）供 EMA20 等指标预热，合并进本地库（若本地库不存在则新建 `origin_mode="range_only"` 的库，跳过增量分支），但只把所选 UTC 起止区间内的 K 线交给展示与分析；`meta.sync_mode="range"`、`meta.range_bars` / `meta.warmup_bars`。区间请求失败时若本地库能切出非空区间则回退为 `sync_mode="range_cache"`；区间无数据抛 `DATA_EMPTY_RANGE`，其余失败抛 `DATA_RANGE_FETCH_FAILED`。
- **TradingVue 期货 5 分钟接口（主源，v0.12.0，覆盖上期所 / 大商所 / 郑商所 70 个品种）**：`GET https://mkt.tradingvue.com/v1/{exchange}/other/spechisperiodkline`，`exchange` ∈ `shfe` / `dce` / `zce`；参数 `select=date,open,high,low,close,volume,tradeDay`、`period=5`、`code=<代码>`、`type=min`、`exempt=0`、`dtbeocflag=open`；全量 `begin=-4000`（返回最近约 4000 根，约 2–3 个月），区间使用 `begin` / `end`（北京时间墙钟 `YYYYMMDDHHMMSS`，起始前扩 1 天 15 分钟、结束 15 分钟缓冲），时间为北京时间墙钟右端标记。
  - **代码映射**（`instruments.futures_tradingvue_code`）：主连 `{品种}666`——上期所/大商所小写（`au666`、`rb666`、`ad666`、`m666`、`jd666`），郑商所大写（`SA666`、`AP666`、`UR666`）；具体月份合约 4 位月份——上期所/大商所小写 `rb2705`、`m2705`，郑商所大写 `SA2705`（输入 3 位月份 `SA705` 自动补 `2` 前缀为 `SA2705`）。上期能源（SC/LU/NR/BC/EC）与中金所（IF/IH/IC/IM）不在 TradingVue 期货清单中，不配置 `tradingvue_*`，直接从东方财富期货开始。
  - **解析**：`data.kline` 每行 `[date, open, high, low, close, volume, tradeDay]`，解析 `date`（`YYYYMMDDHHMMSS` 或 `YYYYMMDDHHMM` 北京时间）、校验 OHLC 有限为正且 `low<=min(open,close)`/`high>=max(open,close)`、按时间去重并过滤 `> now+15 分钟` 的未来行；统计写入 `meta`（`bars_total/bars_added/bars_updated`、`available_first/last`、`future_skipped`、`skipped_bars` 等）。
  - **本地累积库与统一回退**：每品种 `data/cache/cn_futures_{SYMBOL}_5m_local.json`；依次尝试 TradingVue 期货（若配置 `tradingvue_exchange/tradingvue_symbol`）→ 东方财富期货（若配置 `eastmoney_secid`）→ 新浪期货（`InnerFuturesNewService.getFewMinLine`，约 1023 根滚动窗口，过滤 `d > now + 5 分钟` 占位行）→ 本地库（`sync_mode=local_only`），每次成功都与本地库按时间合并并记录 `primary_source` / `fallback_used` / `fallback_source` / `primary_error` / `errors`。
- **东方财富期货 5 分钟接口（上期能源 / 中金所 9 个品种主源，其余品种一级备用，v0.11.1）**：`GET https://push2his.eastmoney.com/api/qt/stock/kline/get`，参数 `secid=<市场>.<代码>`、`ut=fa5fd1943c7b386f172d6893dbfba10b`、`klt=5`、`fqt=1`、`fields1=f1,f2,f3,f4,f5,f6`、`fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61`。
  - `secid` 由 `instruments.futures_eastmoney_secid(symbol)` 生成：上期所 `113`（小写+`m`/4 位数字，如 `113.rbm`、`113.aum`、`113.adm`、`113.rb2705`）、上期能源 `142`（`142.scm`）、大商所 `114`（`114.m2705`）、郑商所 `115`（大写+3 位月份，如 `115.SAM`、`115.SA705`，输入 4 位年份时去掉首位）、中金所 `220`（大写+`M`/4 位数字，如 `220.IFM`、`220.IF2703`）；不在产品映射中的自定义代码（如 `XX0`）无 `eastmoney_secid`，抛 `DATA_SOURCE_SKIPPED` 后直接走新浪备用源（自定义 `RB2705`/`SA2705` 等已能按品种映射自动匹配）。
  - 返回每行顺序为 `时间, 开盘, 收盘, 最高, 最低, 成交量, 成交额, 振幅, 涨跌幅, 涨跌额, 换手率`（北京时间墙钟右端标记，如 `09:05`、`15:00`、`21:05`、`23:00`）；全量拉取（`beg=0&end=20500101&lmt=5000`）实测约 4000 根（2–3 个月），区间拉取（`beg`/`end` 为北京时间起止各前后扩 1 天、`lmt=10000`）可回溯更早历史。解析时校验时间格式、OHLC 有限且为正、`low<=min(open,close)`/`high>=max(open,close)`、按时间去重并过滤 `> now+15 分钟` 的未来行，统计写入 `meta.last_batch`（`parsed/skipped/future_skipped/duplicates/code/name/decimal/dktotal`）。
  - 与黄金东方财富源共用 `providers/eastmoney.py` 的 IPv4 直连 + TLS SNI 助手 `_https_get_json`（空响应即视为频控并立即停止重试其他节点，避免加重限流）；东财频控期间（约 15 分钟窗口）自动回退新浪。
  - **新浪期货备用源**：`GET https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20_=/InnerFuturesNewService.getFewMinLine?symbol=<SINA_CODE>&type=5`（JSONP `var _t=([...]);`，每行 `d/o/h/l/c/v/p`，单次约 1023 根滚动窗口，过滤 `d > now + 5 分钟` 的未来占位行）。仅当前序来源失败时调用。
  - **本地累积库与回退**：每个品种一个 `data/cache/cn_futures_{SYMBOL}_5m_local.json`（首次自动读取旧版 `sina_futures_{SYMBOL}_5m_local.json` 合并并在成功保存后删除旧文件，`meta.store_migrated=true`），每次成功抓取与本地库按时间合并（`bars_added` / `bars_updated`，保留跨来源历史）；全部来源都失败时导出本地库（`from_cache=true`、`sync_mode=local_only`、`cache_reason=network_error`），无本地库才抛 `DATA_FETCH_FAILED`（502，消息含各来源错误）。
  - **元数据**：`meta.source`（`tradingvue_futures` / `eastmoney_futures` / `sina_futures`）、`meta.provider`、`meta.tradingvue_exchange`、`meta.tradingvue_symbol`、`meta.eastmoney_secid`、`meta.sina_symbol`、`meta.errors`、`meta.meta.fetch_mode`（`tradingvue_futures_5m` / `eastmoney_futures_kline_5m` / `sina_futures_5m` / `local_cache`）、`sync_mode`（`tradingvue_full` / `tradingvue_range` / `eastmoney_full` / `eastmoney_range` / `sina_full` / `sina_range` / `range_cache` / `local_only`）、`bars_total/bars_added/bars_updated/bars_returned`、`available_first/available_last`、`future_skipped`、`primary_source`（首个可服务来源）、`fallback_used`、`fallback_source`、`primary_error`、`store_migrated`；区间模式附加 `range_request` / `range_bars` / `warmup_bars`。`summary.provider_label` 与实际 `fetch_runs.source` 同步（`TradingVue 期货` / `东方财富期货` / `新浪期货`），回退时 `market_data` 输出 `fallback=true` 并由前端横幅提示原因。
  - **区间模式**：以所选 UTC 起止区间向前多取 **1 天预热前缀**，从返回行与本地库切片；区间内无数据抛 `DATA_RANGE_UNAVAILABLE`，消息中给出当前可用范围（`available_first` ~ `available_last`）。
- **东方财富 5 分钟 K 线接口（回退路径）**：`GET https://push2his.eastmoney.com/api/qt/stock/kline/get`
  - 参数：`secid=122.XAU`、`ut=fa5fd1943c7b386f172d6893dbfba10b`、`klt=5`、`fqt=0`、`lmt=2000`、`end=20500101`、`fields1=f1,f2,f3,f4,f5,f6`、`fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61`。
  - 返回顺序：`时间, 开盘, 收盘, 最高, 最低, 成交量, 成交额, 振幅, 涨跌幅, 涨跌额, 换手率`。**开盘后是收盘，不是最高。**
  - 请求头带浏览器 UA 和 Referer；查询串保留原始逗号；用 IPv4 直连 + 正确 TLS SNI，避开 IPv6/代理导致的空响应；空响应视为频控，立即停止重试该接口。
- **东方财富同源兜底（分时聚合）**：若 5 分钟 K 线接口未返回数据，调用 `GET https://push2his.eastmoney.com/api/qt/stock/trends2/get`，参数：`secid=122.XAU`、`ut=...`、`ndays=5`、`iscr=0`、`fields1=f1..f13`、`fields2=f51..f58`。返回每分钟 `时间, 开盘, 收盘, 最高, 最低, 成交量...`（北京时间，`volume` 为 0）；按 5 分钟桶聚合（`open` 取桶内首根有效开盘，首根开盘为 0 时取收盘；`high/low` 取极值；`close` 取末根），剔除北京时间周六/周日记录，仍按北京时间自然日取最近 3 日。`meta.fetch_mode=trends2_resampled_5m`，界面提示实际抓取方式。
- **本地保存与增量同步（v0.3.3）**：
  - 统一本地 K 线库：`data/cache/eastmoney_122_XAU_5m_local.json`，保存按北京时间排序、去重后的全部 5 分钟 K 线（含 `origin_mode`、`fetched_at`、`next_check_at`、`no_change_streak`、`failure_streak` 等同步状态）。首次启动时如已有旧缓存（`eastmoney_122_XAU_5m.json` 或 `eastmoney_122_XAU_5m_resampled.json`），自动迁移为该本地库，不重新请求。
  - **首次抓取（本地库为空）或 `force_refresh=true`**：全量拉取，`kline/get`（`lmt=2000`）优先，失败再用 `trends2/get`（5 天 1 分钟）本地聚合成 5 分钟；成功后写入本地库。`meta.sync_mode=full`。
  - **后续刷新只抓缺失段**：以本地库最新 K 线时间为准，计算缺失根数 `missing = (北京时间当前 - 最新K线) // 5min`，请求 `kline/get` 时 `lmt = max(6, min(missing + 3, 2000))`（多取 3 根用于刷新上一根未完成 K 线）；返回的增量按时间戳 upsert 合并进本地库，再返回完整合并序列入库分析。`meta.sync_mode=incremental`，并给出 `delta_requested`、`delta_received`、`bars_added`、`bars_updated`、`local_bar_count`。
  - **不重复请求**：最新本地 K 线还没收盘（当前北京时间 < 最新 K 线时间 + 5 分钟）时直接返回本地库，不发网络请求（`cache_reason=up_to_date`）；增量请求返回 0 新增/0 变更时按 5 / 15 / 30 分钟递增退避（`next_check_at`），退避期内再次点击也不发请求。
  - **失败退避与本地优先**：增量请求失败时不再连带请求 `trends2`、也不切换到 CNBC，直接返回本地库（`from_cache=true`、`cache_reason=network_error`、`sync_mode=local_only`），按 180 / 600 / 900 / 1200 / 1800 秒递增退避；工作日内且本地最新 K 线落后超过 30 分钟时，才额外尝试一次 `trends2` 分时补齐（`sync_mode=incremental_resampled`，`meta.fetch_mode=trends2_resampled_5m`）。`force_refresh` 全量失败且本地库存在时同样回退本地库。
  - 原始响应缓存仍保留：`data/cache/eastmoney_122_XAU_5m.json`（全量 5 分钟响应）、`eastmoney_122_XAU_trends_5d.json`（分时原始响应）、`eastmoney_122_XAU_5m_resampled.json`（分时聚合结果）；入库后的 K 线、标注与抓取记录保存在 `data/workbench.sqlite`。
- **备用源 CNBC**：`GET https://ts-api.cnbc.com/harmony/app/charts/5D.json?symbol=XAU=`，取 `barData.priceBars`（5 个交易日左右的 5 分钟 OHLC，`volume` 为 0）；用 `tradeTimeinMills` 换算北京时间并下取整到 5 分钟桶起点；剔除北京时间周六/周日记录后，仍按北京时间自然日取最近 3 日。原始响应缓存到 `data/cache/cnbc_XAU_5d.json`。
- 多源调度顺序：黄金为 **TradingVue `X:GOLD` → 东方财富 `122.XAU` → CNBC `XAU=`**；中国期货为 **TradingVue 期货 `spechisperiodkline`（若品种配置 `tradingvue_*`）→ 东方财富期货 `kline/get`（若配置 `eastmoney_secid`）→ 新浪期货 `getFewMinLine` → 本地累积库**。实际来源写入 `fetch_runs.source`（`tradingvue` / `eastmoney` / `cnbc` / `tradingvue_futures` / `eastmoney_futures` / `sina_futures`），前序源失败原因保留在 `meta.errors` / `meta.primary_errors` 与界面提示中。各数据源维护自己的本地库（`tradingvue_X_GOLD_5m_local.json`、`eastmoney_122_XAU_5m_local.json`、`cn_futures_{SYMBOL}_5m_local.json`），刷新失败时优先返回各自本地库，只有本地库为空且网络失败才进入下一数据源；入库时整表替换为当前来源数据，避免不同来源价格混用（期货本地库仅用于同品种跨源合并累积）。以 `meta.fetch_mode` 区分 `tradingvue_5m` / `kline_5m` / `trends2_resampled_5m` / `tradingvue_futures_5m` / `eastmoney_futures_kline_5m` / `sina_futures_5m` / `local_cache`，`meta.sync_mode` 区分 `full` / `incremental` / `incremental_resampled` / `tradingvue_full` / `tradingvue_range` / `eastmoney_full` / `eastmoney_range` / `sina_full` / `sina_range` / `range_cache` / `local_only`，`meta.cache_reason` 区分 `up_to_date` / `network_error`。
- 仅当主源与备用源均不可用且无缓存时返回用户可读错误。
- 只有调用 `POST /api/data/fetch`（手动刷新）或 `POST /api/data/demo` 时才更新数据，服务端不设定时任务。

### 5.2 归一化与校验

- 源时间按 `Asia/Shanghai` 解释，转 UTC 保存；另存 `session_date`。
- `session_date`：**北京时间自然日**，即 UTC 时间转 `Asia/Shanghai` 后的日期（00:00–24:00 为同一天），不按纽约 17:00 切日，不做夏令时换算。
- OHLC 为浮点数，价格保留 2 位小数；校验 `low <= min(open, close)`、`high >= max(open, close)`、`low <= high`、价格 > 0。
- 按 `ts_utc` 排序；重复时间戳保留最后一条并记录去重数；不做插值补 K 线。
- 缺口：相邻 K 线间隔 > 5 分钟即记录；若 `session_date` 变化则为 `session_break`（日切/跨日），否则为 `intraday_gap`（盘内缺口，界面提示）。
- 未完成 K 线：`timestamp + 5 分钟 > 当前时间` 时标记 `is_complete=false`；只展示，不参与规则分析与统计。
- 成交量：保留原值但恒为 0；展示与分析不使用。
- 数据指纹：对展示区间内 `(ts_utc, open, high, low, close)` 计算 SHA-256（完整值存库、摘要展示前 12 位），写入摘要与标注。

### 5.3 交易日与展示窗口

- 默认取数据中最近的 3 个 `session_date`（北京时间自然日，升序）作为展示和分析窗口；当前自然日只有部分 K 线属于正常情况。
- **v0.10.0 可选时间范围**：
  - `最近 N 天`（N=1–30）：按北京时间今天 00:00 往前 `N-1` 天至当前时刻（若实际数据包含今天）作为窗口；`N ≤ 5` 沿用本地优先增量抓取后按最近 N 个自然日展示，`N > 5` 转为与 `最近 N 天` 等价的区间抓取（北京时间今日 00:00 往前 N-1 天 → 现在）。
  - `自定义时间`：请求体传 `start` / `end`（北京时间 `YYYY-MM-DDTHH:mm`，必须同时提供；结束晚于当前时间时截断为当前；开始必须早于结束且不晚于当前；跨度至少 5 分钟、最长 31 天）。非法返回 422 `INVALID_RANGE`。区间无数据返回 502 `DATA_EMPTY_RANGE`，抓取失败返回 502 `DATA_RANGE_FETCH_FAILED`，且不清空已有 K 线。
  - 区间模式：TradingVue 按区间回溯并合并本地库；东方财富 / CNBC 仅约 5 个交易日滚动数据，按区间切片，覆盖不到时返回 `DATA_RANGE_UNAVAILABLE`。展示窗口为精确 UTC `[range_start, range_end]`，`fetch_runs` 记录 `range_start_utc` / `range_end_utc` / `range_days`；`summary` 输出 `range_mode: "custom" | "days"`、`range_start_utc`、`range_end_utc`、`requested_days`；工作台加载与重新分析生成标注时都按区间过滤信号 K 线。自定义区间仍额外多取 1 天前缀用于指标预热，但只展示区间内 K 线。
- 分析器在全部可用完整 K 线上运行，使 EMA20、H/L 计数、市场周期有预热；只把信号 K 线落在展示窗口内的标注返回给界面（区间模式按精确 UTC 起止过滤）。
- 图表只展示展示窗口内的 K 线；摆动点、楔形线、EMA20 同样裁剪到展示区间。
- 演示数据使用固定随机种子生成 3 个北京时间自然日（2026-12-17、12-18、12-21）的合成 5 分钟 K 线，仅用于体验，界面必须明确标注 `demo`。
- **中国期货窗口与时段（v0.11.0）**：交易时段按北京时间划分：**日盘 `day` 09:00–15:15**、**夜盘 `night` 21:00–次日 03:00**，其余时间为 `None`。`config.gold_sessions` 返回 `season="cn_futures"`、`keys=["day","night"]` 与各窗口文案；每根 K 线与标注的 `gold_session` 为 `day` / `night` / `null`。界面时段选择为 `全部 / 日盘 / 夜盘`，只显示所选时段 K 线并压缩隐藏时段空白（`?session=day|night` 同样生效）；区间抓取与最近 N 天展示规则与黄金一致。期货品种不支持合成演示数据（返回 `422 DEMO_UNAVAILABLE`）。

---

## 6. 规则分析与标注规范

### 6.1 规则分析器（`pa_analyzer.py` 移植）

**预处理**
- `ema20[i] = close[i] * (2/21) + ema20[i-1] * (19/21)`，首值 `ema20[0] = close[0]`（等价 `ewm(span=20, adjust=False)`）。
- `range = max(high - low, 0.0001)`；`body = abs(close - open)`；`body_pct = body / range`；`upper_tail = high - max(open, close)`；`lower_tail = min(open, close) - low`。

**K 线分类**
- `body_pct >= 0.45`：`close > open` → `Bull Trend`；否则 `Bear Trend`。
- `body_pct < 0.25`：`Doji`。
- 其余：`Trading Range`。

**H/L 计数**（与源文件 `count_pullback_setups` 一致）
- 初始化 `h_count=l_count=0`，`in_bull_pullback=in_bear_pullback=False`，`highest_trend_high=-inf`，`lowest_trend_low=inf`。
- 从第 2 根 K 线开始遍历：
  - 若 `close[i] > ema20[i]`（多头背景）：重置空头状态；若 `high[i] > highest_trend_high` 则更新新高并清零 `h_count` 与回调状态；若 `high[i] < high[i-1]` 进入多头回调；若处于回调且 `high[i] > high[i-1]`，则 `h_count += 1`，`h_setup[i] = h_count`，退出回调。
  - 若 `close[i] < ema20[i]`（空头背景）：镜像更新 `lowest_trend_low`、`l_count`、`in_bear_pullback`，`l_setup[i] = l_count`。
  - 若相等：全部计数与状态清零。
- `h_setup[i]` 标记的是“高点突破前一根高点”的那根 K 线 i；生成标注时信号 K 线为 `i-1`、入场 K 线为 `i`。

**摆动点**
- `window=3`；`i` 在 `[3, n-3)` 内：
  - 摆动高点：`high[i] >= high[i±w]`（w=1..3）。
  - 摆动低点：`low[i] <= low[i±w]`（w=1..3）。
- 输出保留 `index, ts, price`；摆动点在其后第 3 根 K 线收盘后才被确认。

**楔形**
- 连续 3 个摆动低点满足 `price1 > price2 > price3` 且 `index3 - index1 < 40` → `WEDGE_BOTTOM`（看多反转）。
- 连续 3 个摆动高点满足 `price1 < price2 < price3` 且 `index3 - index1 < 40` → `WEDGE_TOP`（看空反转）。
- 原始循环允许相邻三推重叠；分析器保留原始识别结果；生成标注时按 `(type, third_index)` 去重，信号 K 线取 `confirmed_index = third_index + 3`（第三推被右侧 3 根确认的那根），若超出数据范围则跳过。

**市场周期**
- 对每根 K 线 i，取截至 i 的最近 15 根（不足 15 根按已有根数）：
  - 收盘价 > EMA20 的数量 `>= 11` → `Bull Channel / Bull Trend`；
  - `<= 4` → `Bear Channel / Bear Trend`；
  - 其余 → `Trading Range`。
- 界面用颜色/文字显示当前（最新一根）市场周期，并可在详情中显示信号 K 线当时的状态。

### 6.2 规则标注生成

| 规则事件 | 方向 | 信号 K 线 | 入场触发 | 止损 | 结构代码 |
| --- | --- | --- | --- | --- | --- |
| 多头 `h_setup[i] = n` | 多 | `i-1` | `high[i-1] + 0.01` | `low[i-1] - 0.01` | `H{n}` |
| 空头 `l_setup[i] = n` | 空 | `i-1` | `low[i-1] - 0.01` | `high[i-1] + 0.01` | `L{n}` |
| `WEDGE_BOTTOM` 第三推确认 | 多 | `third_idx + 3` | `high[signal] + 0.01` | `min(third_low, low[signal]) - 0.01` | `WEDGE_BOTTOM` |
| `WEDGE_TOP` 第三推确认 | 空 | `third_idx + 3` | `low[signal] - 0.01` | `max(third_high, high[signal]) + 0.01` | `WEDGE_TOP` |

- 规则目标：`risk = |entry_trigger - stop|`；`target_1 = entry_trigger + risk`（多）/ `- risk`（空）；`target_2 = entry_trigger + 2*risk` / `- 2*risk`；全部按 0.01 四舍五入。若 `risk <= 0` 丢弃并记录。
- 规则标注 `origin` 为 `legacy`（H/L）或 `wedge`。
- 规则理由由模板生成并带具体数值：例如 `EMA20 上方多头背景，回调后当根高点突破前一根高点，H6 计数成立；触发价=前高+0.01，止损=信号K线低点-0.01`。楔形理由写明三推价格与确认 K 线。
- `key` 唯一标识：`sha1(origin|signal_bar_ts|setup_code|direction)`；重新分析时同一 key 不重复创建。
- 人工处理过的标注（`human_touched=1`）在重新分析时保留字段、状态和备注；未被人工处理的规则标注可更新或清理。

### 6.3 触发模拟与结果

仅用于复盘统计，不是可执行回测；**规则分析不使用信号 K 线之后的数据**，触发模拟独立运行。

- 从信号 K 线后第一根 K 线开始，最多看 `entry_valid_bars=3` 根：
  - 多头：`high >= entry_trigger` 即触发；`entry_price = max(entry_trigger, open)`。
  - 空头：`low <= entry_trigger` 即触发；`entry_price = min(entry_trigger, open)`。
- 3 根内未触发：
  - 若信号 K 线之后已存在满 3 根完整 K 线 → `outcome=expired`，`status=expired`；
  - 若数据末端不足 3 根 → `outcome=pending_trigger`，`status=pending`。
- 触发后逐根检查，持有上限为 `min(交易日结束, 入场后 24 根 K 线)`：
  - 同一根 K 线同时触及止损与 T1：按**先止损**保守处理，`outcome=loss`，`r_multiple=-1`。
  - 先触及止损 → `loss`，`-1R`；先触及 T1 → `win`，`r_multiple = (target_1 - entry_price) / (entry_price - stop)`（空头镜像）。
  - 到期限都未触及 → `outcome=open`，不计入胜率。
- 实际入场价若因跳空偏离触发价，仍按上述实际风险计算 R。
- 标注状态：`pending`（待审核）→ `confirmed` / `rejected`；自动过期可进入 `expired`。已确认/已驳回仍可被人工改回。
- 统计只计入 `confirmed` 且 `outcome in {win, loss}` 的标注。

### 6.4 图面标注

- **K 线**：涨红跌绿；5 分钟周期；底部北京时间；每个交易日（北京时间自然日）边界画竖线并标注 `session_date`。
- **图层开关（v0.10.0，v0.11.0 扩充为 9 类）**：图表筛选栏右侧「显示」弹层按分组管理 9 类标记，可逐项显示/隐藏，支持「全部显示 / 恢复默认」，底部图例随图层同步显隐，状态保存在 `localStorage`（`gold-pa-chart-layers-v1`）：
  - 指标：`EMA20`（默认显示，金色细线）；
  - 分析标注：`规则标注标记`（默认显示；信号 K 线箭头、结构/方向文字，以及选中标注的入场/触发标记）、`选中标注价位线`（默认显示；触发/入场/止损/T1/T2 水平线与盈亏色带）、`摆动点`（默认隐藏；高点上/低点下小圆点）、`楔形连线`（默认显示；连接三个摆动点的金色虚线）；
  - 时段：`交易日分隔线`（默认显示；竖线 + 日期标签）；
  - 手动画线：`手动画线`（默认显示；用户绘制的趋势线/射线/水平线/垂直线/平行通道/矩形/斐波那契/文字标注，关闭后画布清空且不可选中/编辑）；
  - 模拟交易：`模拟成交标记`（默认显示；买卖箭头、平仓原因与盈亏）、`持仓/挂单线与标签`（默认显示；持仓均价/止损/止盈、挂单价格线、风险收益色带及可拖动标签）。
- **手动画线（v0.11.0，参照 TradingView）**：
  - 工具条位于图表上方：光标（选择/拖动）、趋势线、射线、水平线、垂直线、平行通道、矩形、斐波那契回撤、文字标注；右侧为 6 色调色板（`#2962FF / #1D1B18 / #C94B3C / #1F8A70 / #B2863B / #7B61FF`）、3 档线宽（1/2/3）、当前品种画线数量与「清空」。
  - 交互：激活工具后在图表绘图区点击放置锚点，移动鼠标实时预览；趋势线/射线/矩形/斐波那契 2 点，水平线/垂直线 1 点，平行通道 3 点（前两点定主线、第 3 点按相对主线的垂直价差确定平行线及填充区间），文字标注单击后弹出输入框（Enter 确认 / Esc 取消）。完成后自动回到光标模式并选中新画线，`Esc` 可取消当前工具或取消选中。
  - 编辑：光标模式下点击画线选中（控制点高亮 + 光晕），拖动整条画线平移（时间与价格同步位移），拖动控制点修改端点/角点/通道宽度，`Delete` / `Backspace` 删除选中项，点击空白取消选中；鼠标悬停可拖动对象时显示手型光标。
  - 渲染：独立高 DPI canvas 叠加层，按逻辑索引 ↔ 像素（`logicalToCoordinate`）与价 axis（`priceToCoordinate`）实时换算，裁剪在绘图区内（不覆盖价格轴与时间轴）；缩放/平移/窗口缩放/刷新/回放/切换品种均自动重绘；水平线显示价格标签、垂直线显示北京时间标签、斐波那契显示各价位标签、通道与矩形带半透明填充。
  - 数据模型：`Drawing { id, kind, points: [{ts, price}], color, lineWidth, text?, offset?, createdAt? }`，锚定 K 线时间戳与价格，因此数据刷新/回放后位置不漂移；按品种存入 `localStorage` 键 `gold-pa-drawings-v1:{SYMBOL}`（读取时校验并归一化，非法项丢弃），切换品种时加载对应列表；不写入后端、不参与导出。
- **规则标注**：
  - 信号 K 线：多头下方 / 空头上方的三角或箭头标记；短标签 `H2 多`、`L1 空`、`楔底 多`、`楔顶 空`。
  - 待审核：琥珀色；已确认：多头红 / 空头绿；已驳回：灰色（默认隐藏）；已过期：浅灰（默认隐藏）。
  - 选中：显示入场标记（带 `入场 3648.50` 标签）、入场/止损/T1/T2 水平线，以及入场—止损、入场—T1 的淡色风险/收益带。
- **自适应密度**：最近 112 根视图显示完整文字标签；可视区间超过约 240 根 K 线时普通标注退化为小箭头/圆点，仅选中项显示文字，避免标签重叠。
- **默认筛选**：图中显示 `pending` + `confirmed`；队列可按状态、方向、结构筛选。
- **交易时段视图**：图表上方提供 `全部 / 亚盘 / 欧盘 / 美盘` 分段选择并标出各时段当前北京时间窗口与 K 线数（亚盘固定 09:00–15:00；美盘为美东 RTH 09:30–16:00 换算结果，随美东冬夏令时切换）；仅亚盘或仅美盘时，图表只显示对应 `gold_session` 的 K 线，并压缩隐藏时段的空白（时间轴刻度、提示与标注仍显示真实北京时间，跨真实时间跳变处断开 EMA 连线，避免把两个时段误连）；右侧审核队列同步只显示该时段的标注，队列计数与“下一条待审”仅在该时段内跳转；“复盘统计”仍按全部时段计算。
- **逐根回放视图**：图表下方提供回放控制条（进入/退出回放、播放/暂停、上一根/下一根、跳到首尾、速度 `0.5×/1×/2×/4×/8×`、进度拖动、当前 K 线时间与收盘涨跌），按 5 分钟一根逐根推进（1× 为 600ms/根）；**支持 TradingView 风格的任意起点回放**：点击图表任意 K 线即可保留此前所有 K 线，并把回放游标定位到该根、从该根开始逐根自动回放（未进入回放时点击 K 线会显示“从 `<时间>` 回放”按钮，点击进入；回放中点击 K 线仅作选择，需先「退出」回放才能重新选择起点，避免误触），也支持 `?replay=1&bar=<索引>` 指定起始根（回放中游标实时同步到 URL 的 `bar` 参数，刷新后回到同一根）；**单步/播放推进时保持当前视图缩放与平移，不重置视野**，仅在新一根超出右侧可视范围时平移最小距离使其可见（进入回放或拖动进度跳转时重新定位视图）；回放时图表只显示游标及之前的 K 线、EMA20、摆动点、楔形连线与标注，价格头显示游标 K 线收盘价与当时市场周期，右侧审核队列也只显示已走到的标注，不剧透未来；支持 `←/→` 单步、`空格` 播放/暂停、`Esc` 退出，以及 `?replay=1`（可与 `?session=` 组合）直达；切换时段后从该时段第一根重新开始，手动刷新数据后自动退出回放；“复盘统计”仍按全量计算。
- **回放模拟交易面板（TradingView 式）**：底部常驻交易条（左侧模拟交易徽标、持仓摘要 / 空仓、净值与可用资金；右侧数量步进输入与 `1/10/50/100` 快捷值、`止损/止盈` 胶囊、`挂单` 胶囊、带当前价的 `SELL` / `BUY` 大按钮、展开/收起箭头）；展开区包含 `持仓 / 订单 / 账户 / 统计` 四个 tab 与底部净值/余额/浮动/已实现摘要，另有止损止盈与挂单两个弹层；持仓页可平半 / 平仓、行内编辑或弹层设置止损止盈；订单页可查看、改价、取消挂单；账户页展示净值、余额、已实现与浮动盈亏、占用保证金、可用资金、保证金比例、最大回撤与已实现资金曲线；统计页展示核心指标卡片、多空分项、已平仓明细与 CSV 导出；图表叠加持仓均价/止损/止盈与挂单价格线、风险收益色带、可拖动标签（挂单带 `×` 取消）及成交/平仓标记。

---

## 7. 功能需求

### F1 数据与手动刷新（P0）
- 一键抓取默认最近 3 个北京时间自然日，返回交易日、K 线数、缺口、未完成数、来源、缓存状态、数据指纹。
- **可选抓取时间范围（v0.10.0）**：顶栏「时间范围」提供 `最近 N 天`（1–30 个北京时间自然日；`> 5` 天转为区间抓取）与 `自定义时间`（北京时间起止 `YYYY-MM-DDTHH:mm`，最长 31 天，带今天 / 昨天 / 近 3/7/30 天快捷项），点「应用并抓取」即按所选范围抓取分析；非法范围前端即时提示并禁用按钮，服务端返回 `422 INVALID_RANGE`；区间无数据 `502 DATA_EMPTY_RANGE`、抓取失败 `502 DATA_RANGE_FETCH_FAILED` 时保留原有 K 线；历史区间由 TradingVue `begin`/`end` 回溯并额外多取 1 天预热，但只展示所选区间；选择持久化在 `localStorage`（`gold-pa-fetch-range-v1`）。
- **手动刷新**：工作台顶部提供“刷新数据”按钮，图表操作区提供“手动刷新”按钮；点击后按当前所选时间范围抓取并重跑规则分析（`最近 N ≤ 5 天`以本地已保存的 5 分钟 K 线库为起点，只向主数据源增量请求缺失的最新 K 线；`N > 5` 或自定义区间按区间向 TradingVue 拉取）；本地已是最新或处于退避期时只提示“本地已是最新/使用本地数据”，不发起网络请求。页面加载、停留期间均不自动刷新，也不做定时轮询；连续/并发点击时后端按顺序串行处理，同一时刻只有一次抓取流程会访问数据源，避免并发请求触发频控。
- **品种目录与切换（v0.12.0）**：`GET /api/instruments` 返回 **80 个品种**（现货黄金 + 79 个中国期货主连：上期所 20、上期能源 5、大商所 23、郑商所 27、中金所 4）+ 自定义合约；每项含 `provider`（`tradingvue_futures` / `eastmoney_futures`）、`provider_label`（`TradingVue 期货` / `东方财富期货`）、`tradingvue_exchange`、`tradingvue_symbol`、`eastmoney_secid` 与 `sina_symbol`（70 个上期所/大商所/郑商所品种为 `tradingvue_futures`，9 个上期能源/中金所品种为 `eastmoney_futures`）。顶栏 `InstrumentMenu` 按「现货黄金 / 中国期货 · 上期所 / 上期能源 / 大商所 / 郑商所 / 中金所」分组，支持搜索代码/名称/交易所；输入未知但合法的期货代码（正则 `^(?:[A-Z]{1,3}0|[A-Z]{1,2}\d{3,4})$`，如 `RB2705`、`SA2705`）可直接作为自定义合约并自动匹配行情源（按 `_FUTURES_PRODUCTS` 匹配 `tradingvue_exchange/tradingvue_symbol` 与 `eastmoney_secid`）。未知品种返回 `422 UNKNOWN_INSTRUMENT`，前端自动回退到 `XAUUSD`；切换品种同步 URL `?symbol=`（默认 `XAUUSD` 时省略）、清空筛选/回放/选中状态并加载该品种手动画线。
- **中国期货抓取（v0.12.0）**：`POST /api/data/fetch` 接受 `symbol`，期货按 **TradingVue 期货（70 个品种，`begin=-4000` / 区间 `begin`+`end` 墙钟，主连 `{代码}666`）→ 东方财富期货（上期能源/中金所 9 个品种主源，其余品种一级备用，`kline/get`，按品种映射 `secid`）→ 新浪期货 `getFewMinLine` → 本地累积库 `cn_futures_{SYMBOL}_5m_local.json`** 逐级尝试并合并本地历史；区间抓取向当前可服务来源传起止并多取 1 天预热，覆盖不到时 `DATA_RANGE_UNAVAILABLE` 提示可用范围；TradingVue 不可用时自动回退东方财富期货再回退新浪期货，`meta.primary_source` / `fallback_used` / `fallback_source` / `primary_error` / `errors` 记录回退链路；标注 key 含 `symbol`（`sha1(symbol|origin|signal_ts|setup_code|direction|salt)`），同一形态信号在不同品种间不冲突，旧库非手动 key 启动时自动迁移；期货空态隐藏「加载演示数据」，`/api/data/demo` 期货返回 422 `DEMO_UNAVAILABLE`。
- 抓取成功自动入库、自动运行规则分析、自动更新待审核标注。
- TradingVue 失败自动按顺序回退东方财富、CNBC 并提示实际来源；本地库存在时优先返回本地数据；全部来源均失败才可读报错；提供“加载演示数据”（合成数据，界面明确标注 `demo`）。
- 数据状态条始终可见：来源、日期范围、K 线数、异常缺口、指纹、抓取时间。

### F2 图表工作台（P0）
- 蜡烛图、EMA20；成交量不展示；缩放/平移/十字光标/OHLC 提示；交易日分隔；2 位小数价格；北京时间。
- 规则标注、摆动点、楔形线、选中标注的价位线与风险收益带。
- 筛选：交易时段（全部/亚盘/欧盘/美盘，美盘按美东 RTH 随冬夏令时换算）、状态（待审核/已确认/已驳回/已过期）、方向、结构；时段选择支持 URL 参数 `?session=asian|european|us`。
- **图表标记显示开关（v0.10.0）**：筛选栏右侧「显示」弹层按分组列出 8 类标记（EMA20、规则标注标记、选中标注价位线、摆动点、楔形连线、交易日分隔线、模拟成交标记、持仓/挂单线与标签），可逐项勾选、全部显示或恢复默认；隐藏图层时对应 DOM 叠加层（色带、分隔线、交易标签等）与 canvas 标记/线段同步消失，底部图例按图层显隐，状态刷新后保留。
- **图表最大化（v0.14.0）**：图表操作区最右侧四角图标按钮点击进入 K 线窗口最大化——`.app-shell.chart-maximized` 隐藏顶栏、页脚与右侧栏，`chart-card`（含图表头部、时段条、画线工具、K 线图、回放条与交易底栏）铺满整个视口，`chart-stage` 随 flex 扩展并由 `ResizeObserver` 重绘图表；进入时在布局完成后调用 `fitContent`（并在下一帧再拟合一次）保证全部 K 线最大化铺满窗口；按钮切换为「还原 K 线窗口」（高亮 + 四角收拢图标），再次点击或按 `Esc` 还原并恢复最近约 112 根视图。
- **逐根回放 / 任意起点回放**：图表下方控制条支持逐根播放/暂停/单步/首尾跳转/调速/拖动进度，快捷键 `←/→/空格/Esc`，`?replay=1` 可与 `?session=` 组合直达；点击图表任意 K 线可保留此前所有 K 线并从该根开始逐根回放，支持 `?replay=1&bar=<索引>` 指定起点；**回放中不允许切换起点**——点击 K 线仅作选择，必须先「退出」回放才能重新从任意 K 线开始（v0.13.0，防误触）；回放时图表、价格头与审核队列按游标截断不剧透未来，统计仍为全量。
- **回放模拟交易（TradingView 式，v0.13.0 全品种）**：底部常驻交易条按当前回放 K 线收盘价市价成交（未在回放时点击 `BUY` / `SELL` 会自动从选中 K 线或第一根开始回放），支持净额账户（单一持仓、加仓均价、平半、反手）、限价 / 止损挂单及成交后自动挂出的止损止盈、图表上拖动止损 / 止盈 / 挂单线改价；**国际品种（`XAUUSD`）以美元 / 盎司计价、国内品种（中国期货）以人民币 / 手计价**（初始资金 100,000、杠杆 1:100），图表持仓/挂单价位线、成交标记与统计金额同步按币种显示；所有操作以 K 线时间为锚点写入浏览器 `localStorage` 并**按品种隔离**（`gold-pa-replay-trading-v2:{SYMBOL}`，旧全局键自动迁移到 `XAUUSD`），按回放游标确定性重算，刷新页面或前后拖动进度都会还原到该时点的持仓、挂单、成交与统计；支持导出已平仓交易 CSV（表头携带币种与数量单位）。
- **手动画线（v0.11.0）**：图表上方画线工具条（光标 + 8 种工具 + 颜色/线宽 + 清空）支持趋势线、射线、水平线、垂直线、平行通道、矩形、斐波那契回撤与文字标注；可选中、整体拖动、拖动控制点修改、Delete 删除、Esc 取消；按品种持久化到 `localStorage`，受「手动画线」图层开关控制；在回放、时段筛选与切换品种时仍可正常显示与绘制（锚点不在当前可见 K 线范围内时跳过绘制）。
- **中国期货界面适配（v0.12.0）**：`PriceHeader` 显示品种代码、名称、交易所与来源徽章（「TradingVue 期货」/「东方财富期货」/「新浪期货」）；来源 chip 为「TradingVue 期货 · 代码」/「东方财富期货 · 代码」/「新浪期货 · 代码（备用源）」；TradingVue 期货失败回退东方财富、TradingVue 与东财均失败回退新浪、或东财主源失败回退新浪时顶部横幅分级说明原因与回退动作；空态文案、刷新按钮 title、品种菜单底部说明（「期货数据源：TradingVue 期货 / 东方财富期货 / 新浪期货（自动回退，本地累积）」）与页脚来源均按实际来源动态显示；时段条为 全部/日盘/夜盘；期货同样渲染模拟交易底栏与交易图例（人民币 / 手计价），并保留逐根回放、画线与规则标注复盘。
- 点击标注或 K 线：右侧显示详情；点击 K 线记录为手动新增时的信号 K 线。
- 空状态：无数据时显示抓取/演示入口；错误状态可重试。

### F3 规则分析与标注（P0）
- 直接运行 `pa_analyzer.py v2.0`，提供分析器版本号 `pa_analyzer_v2.0`；工作台响应额外输出 `context_v2`（Always In、更高周期趋势、日类型、交易区间、关键位、形态、情景概率、执行方式与 Brooks 文字复盘）。
- 自动生成 `H{n}`/`L{n}`/`WEDGE_BOTTOM`/`WEDGE_TOP` 标注（H/L 直接采用 v2.0 状态机给出的入场/止损/1R·2R 目标；楔形仅在动量衰减、收敛且反转确认后标注）；同品种内同信号同方向同结构唯一（key 含 `symbol`，跨品种互不冲突，v0.12.0）。
- 触发模拟按 6.3 节；输出 `entry_bar_ts`、`entry_price`、`outcome`、`r_multiple`。
- 重新分析不覆盖 `human_touched=1` 的标注；清理当前窗口外、未被人处理的旧自动标注。

### F4 人工审核与管理（P0）
- 审核队列：待审核/已确认/已驳回/已过期数量；按待审核优先、信号时间倒序。
- 确认/驳回一键操作；修改方向、结构、触发、止损、T1、T2、复盘备注；保存前校验价格与 0.01 精度。
- **手动新增**：以选中 K 线（或最后一根完整 K 线）为信号 K 线创建标注；默认触发/止损/目标按方向给出建议。
- 所有确认/驳回/修改/手动新增写 `review_events`（action、before、after、时间）。
- 修改后的标注 `human_touched=1`；重新分析不覆盖。

### F5 统计与复盘（P0 最小版）
- 统计卡：已确认、待审核、已驳回、已过期；已触发/持有中/已过期确认；胜率（赢/（赢+损））、平均 R、结构分布。
- 样本量提示：3 个交易日样本小，仅供复盘参考。
- 仅统计 `confirmed` 且 `outcome in {win, loss}` 的标注。

### F6 导出（P0）
- `GET /api/export?format=json|csv`；文件包含数据摘要、规则配置、全部标注与审核状态、统计摘要。
- JSON 为 UTF-8；CSV 为 UTF-8 BOM，每条标注一行；文件名为 `xauusd_5m_<start>_<end>_annotations.<ext>`。

### F7 诊断（P0 最小）
- `/api/health` 返回应用版本、数据库状态、数据状态与数据源。
- 规则参数（触发窗口、T1/T2 R 倍数、窗口天数）以配置展示；修改 UI 设置列为 P1。

---

## 8. 数据模型（SQLite）

`data/workbench.sqlite`，不入 Git。

- `fetch_runs(id, started_at, finished_at, status, source, symbol, interval, sessions_json, bar_count, gap_count, intraday_gap_count, incomplete_count, data_hash, error_message, from_cache, range_start_utc, range_end_utc, range_days)`（后三列 v0.10.0 新增，启动时对旧库自动 `ALTER TABLE` 迁移）
- `bars(symbol, interval, ts_utc, session_date, open, high, low, close, volume, source, fetched_at, is_complete, PRIMARY KEY(symbol, interval, ts_utc))`
- `annotations(id, key UNIQUE, symbol, interval, origin, setup_code, direction, session_date, signal_bar_ts, entry_bar_ts, entry_trigger, entry_price, stop_price, target_1, target_2, market_cycle, rationale, invalidation, rule_strength, status, outcome, r_multiple, review_note, human_touched, data_hash, analyzer_version, created_at, updated_at, confirmed_at)`
- `review_events(id, annotation_id, action, before_json, after_json, created_at)`

状态机：`pending` / `confirmed` / `rejected` / `expired`；`outcome`：`pending_trigger` / `open` / `win` / `loss` / `expired`。

---

## 9. API 设计

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查、数据状态（含 `default_instrument`、`instruments` 数量） |
| GET | `/api/instruments?symbol=` | 品种目录：`active`、`default`、`instruments`（代码、名称、市场、市场标签、交易所、provider、时段模式、价格精度、tick、是否自定义）、`active_detail` |
| POST | `/api/data/fetch` | 手动刷新：`{symbol?, days?: 3, force_refresh?: false}` 本地优先增量抓取并自动分析；或 `{symbol?, start, end, force_refresh?}`（北京时间 `YYYY-MM-DDTHH:mm`，同时提供，最长 31 天）按区间抓取；`ingest` 返回 `cache_reason`、`meta.sync_mode`、`meta.bars_added`、`meta.delta_requested` 等；区间错误码 `INVALID_RANGE` / `DATA_EMPTY_RANGE` / `DATA_RANGE_FETCH_FAILED` / `DATA_RANGE_UNAVAILABLE`；未知品种 `UNKNOWN_INSTRUMENT` |
| POST | `/api/data/demo` | 加载合成演示数据并分析（`source=demo`，仅黄金；期货 `DEMO_UNAVAILABLE`） |
| GET | `/api/workbench?symbol=` | 汇总：summary（含 `symbol_name`、`market`、`exchange`、`provider_label` 等）、bars、ema、swing、wedges、annotations、stats、config（含 `gold_sessions` 与 `instrument`） |
| GET | `/api/bars?symbol=` | K 线明细（调试/图表备用） |
| GET | `/api/annotations?symbol=&status=&direction=&setup_code=` | 标注列表 |
| POST | `/api/annotations` | 手动新增标注（body 可带 `symbol`） |
| PATCH | `/api/annotations/{id}` | 审核或修改标注 |
| GET | `/api/annotations/{id}/events` | 审计日志 |
| GET | `/api/stats?symbol=` | 统计摘要 |
| GET | `/api/export?symbol=&format=json|csv` | 导出（文件名含品种代码） |

统一错误：`{"error": {"code": "...", "message": "...", "details": {...}}}`。时间使用 ISO 8601 UTC；价格保留 2 位小数；服务默认监听 `127.0.0.1:8000`。已移除 AI 点评与任务相关接口。

---

## 10. 技术方案与仓库结构

- 后端：Python 3.11+、FastAPI、Pydantic v2、httpx、SQLite（标准库 `sqlite3`）。**规则分析器为纯 Python，无 pandas/numpy 依赖**。
- 前端：React 18 + Vite + TypeScript + `lightweight-charts@4.2.x`；无重型 UI 框架，纯 CSS 定制。
- 无任何大模型 SDK、Key 或提示词文件。

```text
.
├── docs/PRD.md
├── backend/
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── instruments.py       # 品种目录（XAUUSD + 79 个中国期货主连 + 自定义）
│   │   ├── db.py
│   │   ├── providers/eastmoney.py
│   │   ├── providers/cn_futures.py   # TradingVue 期货主源 + 东方财富期货 + 新浪期货备用 + 本地累积 + 区间切片
│   │   └── services/
│   │       ├── sessions.py
│   │       ├── legacy_analyzer.py
│   │       ├── annotation_engine.py
│   │       ├── data_service.py
│   │       ├── demo_data.py
│   │       ├── workbench_service.py
│   │       ├── stats.py
│   │       └── export.py
│   └── tests/
├── frontend/
│   ├── package.json
│   ├── vite.config.ts
│   ├── index.html
│   └── src/
├── data/            # gitignored
├── exports/         # gitignored
├── .env.example
├── .gitignore
└── README.md
```

关键实现原则：
- 规则分析器与 `pa_analyzer.py` 保持公式/阈值/计数顺序一致，单测锁定。
- 数据源、分析、标注、导出分层，便于替换和测试。
- 数据源接口不可达时不让应用崩溃；明确错误并提供缓存/演示入口。
- 前端与后端均无自动轮询；刷新只由用户操作触发。

---

## 11. 非功能与验收

| 编号 | 验收标准 |
| --- | --- |
| AC-01 | TradingVue 抓取成功并标记 `source=tradingvue`，或不可达时依次回退东方财富 / CNBC 并标记实际来源、或正确回退本地库；返回最近 3 个 `session_date`；无重复、升序、OHLC 合法；全部来源均失败有可读错误 |
| AC-02 | `session_date` 按北京时间自然日切分（16:00 UTC 为次日 00:00 边界）；缺口分为 `session_break` / `intraday_gap`；未完成 K 线不参与分析 |
| AC-03 | 规则分析器单测：K 线分类阈值、EMA20、H/L 计数顺序、摆动点、楔形识别、市场周期均与 `pa_analyzer.py` 逻辑一致 |
| AC-04 | 规则标注含正确信号/入场/触发/止损/T1/T2；Hn/Ln 标注由 `h_setup/l_setup` 生成；楔形标注使用确认 K 线，无未来数据 |
| AC-05 | 触发模拟：窗口内未触发 expired；跳空触发用实际成交价；同 K 线止损与 T1 同时触及按止损；open 不计胜率 |
| AC-06 | 图表渲染蜡烛、交易日分隔、EMA20、摆动点、楔形线、标注标记；筛选、选中显示价位线与风险收益带可用 |
| AC-07 | 确认/驳回/修改/备注持久化；刷新页面保留；审计日志记录前后值；重新分析不覆盖人工处理过的标注 |
| AC-08 | 手动新增标注校验方向与价格逻辑；保存后出现在图上和队列 |
| AC-09 | 工作台无任何大模型入口；`/api/health` 与工作台响应不包含 LLM 字段；AI 相关接口不存在 |
| AC-10 | 导出 JSON/CSV 与数据库、统计一致；CSV 可被 Excel 打开；Git 中无 `.env`、SQLite、缓存、`node_modules` |
| AC-11 | 演示数据可一键加载并明确标注 `source=demo`；页面在 1280×720 以上可用 |
| AC-12 | 工作台顶部与图表操作区均有手动刷新入口，点击后重新抓取并分析；页面静置期间不产生自动请求 |
| AC-13 | 亚盘固定北京时间 09:00–15:00，美盘为美东 RTH 09:30–16:00（夏令时对应北京 21:30–次日 04:00，冬令时对应北京 22:30–次日 05:00）；每根 K 线与标注带 `gold_session`，`config.gold_sessions` 透出当前口径；选择仅亚盘/仅美盘时图表与队列同步只显示对应时段，统计仍为全量，点击/标注交互正常 |
| AC-14 | 逐根回放每步仅推进 1 根 5 分钟 K 线，支持播放/暂停/单步/首尾/调速/拖动与 `←/→/空格/Esc` 快捷键；推进时保持当前视图缩放与平移，不重置视野，仅在新一根超出右侧时平移最小距离使其可见；点击图表任意 K 线保留此前所有 K 线并从该根开始逐根回放（未进入回放时展示“从 `<时间>` 回放」按钮；**回放中点击 K 线仅作选择、不会切换起点，必须先退出回放才能重新选择起点**，防误触），支持 `?replay=1&bar=<索引>` 指定起始根；回放中图表、价格头、EMA/摆动点/楔形/标注与审核队列均按游标截断不显示未来信息，统计仍为全量；切时段从首根重来、刷新数据退出回放；`?replay=1` 可与 `?session=` 组合直达 |
| AC-15 | 回放模拟交易完全仿 TradingView且全品种可用：底部交易条常驻并可用（数量 1/10/50/100、止损/止盈、挂单、SELL/BUY 一键市价），未回放时点市价按钮自动从选中 K 线或第一根进入回放；**国际品种美元/盎司、国内品种人民币/手计价**（初始资金 100,000、杠杆 1:100），图表盈亏标签、账户净值与统计金额、CSV 表头均按币种显示；持仓 / 订单 / 账户 / 统计四个 tab 与止损止盈、挂单弹层完整可用；支持市价开平仓、加仓均价、平半、反手、限价/止损挂单、括号止损止盈、跳空按开盘价成交、同根按 OHLC 路径保守撮合（先止损后止盈），统计包含净盈亏、胜率、利润因子、盈亏比、平均每笔、最大回撤、多空与时段分项、已实现资金曲线与 CSV 导出；图表可拖动止损/止盈/挂单线改价，挂单标签可取消，成交与平仓有箭头/圆圈标记；所有操作以 K 线时间为锚点保存在浏览器 `localStorage` 并按品种隔离（`gold-pa-replay-trading-v2:{SYMBOL}`，切换品种互不串账），前后拖动回放游标、刷新（`bar` 参数）或退出回放后结果确定性一致，不入库、不入 Git |
| AC-16 | 可选择抓取时间范围：`days` 1–30（>5 天按北京时间自然日区间回溯）与自定义 `start`/`end`（北京时间，最长 31 天）；自定义区间向 TradingVue `begin`/`end` 请求并含 1 天预热前缀，但入库展示、标注与审核队列只包含所选 UTC 区间内的 K 线（如 `09:00–15:00` 得 73 根）；顶部显示「自定义区间 · N 个交易日」，刷新后选择保持；非法范围返回 `422 INVALID_RANGE`，无数据/失败返回 502 且不清空已有 K 线；备用源覆盖不到区间时提示 `DATA_RANGE_UNAVAILABLE` |
| AC-17 | 图表 9 类标记（EMA20、规则标注标记、选中标注价位线、摆动点、楔形连线、交易日分隔线、手动画线、模拟成交标记、持仓/挂单线与标签）均可独立显示/隐藏：「显示」弹层逐项勾选生效，隐藏后对应 canvas 标记/线段/画线、DOM 色带/分隔线/交易标签同步消失，底部图例同步变化，支持全部显示与恢复默认，选择刷新后保留（`localStorage`） |
| AC-18 | 中国期货 5 分钟源：`GET /api/instruments` 返回 80 个内置品种（上期所 20、上期能源 5、大商所 23、郑商所 27、中金所 4 + 黄金）与自定义合约支持，70 个上期所/大商所/郑商所品种为 `provider=tradingvue_futures` / `provider_label=TradingVue 期货` / `tradingvue_exchange` / `tradingvue_symbol`（如 `AU0→shfe/au666`、`SA0→zce/SA666`），9 个上期能源/中金所品种为 `provider=eastmoney_futures`，均带 `eastmoney_secid` 与 `sina_symbol`；切换品种后 URL `?symbol=`、K 线、标注、统计、导出、手动画线完全隔离；`POST /api/data/fetch` 以 `symbol` 按 **TradingVue 期货（`begin=-4000`，字段 `date,open,high,low,close,volume,tradeDay`，解析校验/去重/过滤未来行）→ 东方财富期货 `kline/get`（约 4000 根，字段 `时间,开,收,高,低,量`）→ 新浪期货 `getFewMinLine` → 本地累积库 `cn_futures_{SYMBOL}_5m_local.json`（`bars_added`/`bars_updated`、旧 `sina_futures_*` 库自动迁移删除）** 逐级回退；TradingVue 失败自动回退东方财富或新浪（`fallback_used=true`、`meta.primary_source` / `fallback_source` / `primary_error`、`summary.provider_label` 与界面横幅同步）；上期能源/中金所品种跳过 TradingVue 走东财主源；东财失败回退新浪；全部失败回退本地库（`local_only`）；跨品种相同信号 K 线不冲突（标注 key 含 `symbol`，旧非手动 key 启动自动迁移）；期货时段 `gold_session=day|night`、界面「全部/日盘/夜盘」筛选与计数正确；区间抓取传 `begin`/`end`（TradingVue 墙钟）或 `beg`/`end`（东财），支持 1 天预热并能提示 `DATA_RANGE_UNAVAILABLE` 可用范围；无映射自定义代码走新浪回退；未知品种 422 `UNKNOWN_INSTRUMENT`，期货演示数据 422 `DEMO_UNAVAILABLE`；`/api/data/fetch`、`workbench`、`bars`、`annotations`、`stats`、`export` 均支持 `symbol` 参数且黄金数据不受影响 |
| AC-19 | 手动画线（参照 TradingView）：工具条提供光标、趋势线、射线、水平线、垂直线、平行通道、矩形、斐波那契回撤、文字标注与 6 色 / 3 档线宽；各工具按 1/2/3 次点击创建并带实时预览，文字标注输入后 Enter 提交；创建后自动回到光标模式并选中；光标模式可拖动整体平移、拖动控制点修改（含通道宽度），Delete/Backspace 删除，Esc 取消，点击空白取消选中；画线按 K 线时间戳 + 价格锚定，缩放/平移/刷新/回放/切换品种后位置保持；按品种存入 `localStorage`（`gold-pa-drawings-v1:{SYMBOL}`），关闭「手动画线」图层后画布清空且不可编辑，重新开启恢复；工具条清空仅影响当前品种；`chartDrawings.ts` 8 项单测覆盖斐波那契价位、通道偏移、数据校验与存储键 |
| AC-20 | TradingVue 期货主源（v0.12.0）：70 个上期所/大商所/郑商所主连可经 `mkt.tradingvue.com/v1/{shfe|dce|zce}/other/spechisperiodkline` 抓取 5 分钟 K 线（主连 `{代码}666`、具体月份 `rb2705`/`SA2705`）；全量 `begin=-4000` 与区间 `begin`/`end`（北京时间墙钟）均解析为 UTC，过滤未来行/非法 OHLC/重复行；默认 3 日窗口展示最近 2–3 个交易日且本地累积库持续增长；`/api/health` 返回 `futures_sources=["tradingvue_futures","eastmoney_futures","sina_futures"]`；`/api/instruments` 80 项且自定义 `RB2705`/`SA2705` 同时带 `tradingvue_*` 与 `eastmoney_secid`；跨品种相同形态信号标注不冲突 |
| AC-21 | 模拟交易多币种与回放防误触（v0.13.0）：期货品种（含主连与自定义合约）渲染与黄金一致的回放模拟交易条与图表交易标记；`XAUUSD` 显示 `$` 与「盎司」、中国期货显示 `¥` 与「手」，初始资金均为 100,000、杠杆 1:100；交易命令按品种存入 `gold-pa-replay-trading-v2:{SYMBOL}`（旧全局键迁移到 `XAUUSD`），切换品种后账户/持仓/挂单/统计互不串账；CSV 导出表头为 `数量(手)`/`盈亏(CNY)` 或 `数量(盎司)`/`盈亏(USD)`；回放中点击 K 线不切换回放起点（仅选择），必须点「退出」或 `Esc` 后才能重新选择起点 |
| AC-22 | K 线窗口最大化（v0.14.0）：点击图表操作区四角图标按钮进入最大化，顶栏/页脚/右侧栏隐藏，`.chart-card` 铺满视口（1600×897 视口下宽高等于视口），图表 canvas 随容器重绘，全部 K 线 `fitContent` 铺满宽度；按钮高亮并变为「还原 K 线窗口」；再次点击或按 `Esc` 还原为常规布局与最近约 112 根视图；不产生控制台错误 |

---

## 12. 里程碑

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| M0 | PRD v0.1、仓库初始化 | 已完成 |
| M1 | 后端数据层、规则分析器移植、触发模拟、单测 | 已完成 |
| M2 | 后端 API、SQLite 持久化、审核/统计/导出 | 已完成 |
| M3 | 前端图表、标注层、审核栏、统计、空/错状态 | 已完成 |
| M4 | 联调、演示数据、构建验证、README、Git 提交 | 已完成（v0.2） |
| M5 | v0.3：北京时间自然日、移除大模型、手动刷新按钮 | 已完成 |
| M6 | v0.5.0：黄金亚/欧/美盘时段判定（冬夏令时自动切换）、时段选择与图表/队列联动过滤 | 已完成 |
| M7 | v0.6.0 / v0.6.1 / v0.6.2：K 线逐根回放（播放/暂停/单步/调速/进度拖动/快捷键），图表与队列按游标截断，单步推进保持视图不重置，点击任意 K 线从该根开始回放 | 已完成 |
| M8 | v0.7.0：直接运行 `pa_analyzer.py v2.0` 完整框架（Phase 0/1/2），适配层映射 H/L 状态机与因果摆动/楔形，输出 `context_v2` 与「框架复盘」面板 | 已完成 |
| M9 | v0.8.0：回放中模拟多空交易（可设止损/止盈/手动平仓）、图表价位与盈亏标记、「模拟交易」统计面板与 CSV 导出 | 已完成（v0.9.0 已由 TradingView 式面板取代） |
| M10 | v0.9.0：按 TradingView 回放模拟交易重做——底部常驻交易条 + 持仓/订单/账户/统计展开面板、限价/止损挂单、括号止损止盈、图表拖动改价、净额账户与确定性事件溯源、CSV 导出，替换旧弹窗与侧栏面板 | 已完成 |
| M11 | v0.10.0：可按最近 1–30 天或任意北京时间区间（最长 31 天）抓取/回溯 K 线并通过 TradingVue `begin`/`end` 拉取历史数据；图表 8 类标记可分组逐项显示/隐藏并持久化 | 已完成 |
| M12 | v0.11.0：新增中国期货 5 分钟数据源（新浪期货，38 个主连 + 自定义合约，本地累积 / 区间预热 / 日盘夜盘时段）与多品种切换；新增 TradingView 风格手动画线工具（趋势线/射线/水平线/垂直线/平行通道/矩形/斐波那契/文字，选中拖动/改点/删除/图层开关/按品种持久化） | 已完成 |
| M13 | v0.11.1：中国期货数据源切换为东方财富期货 5 分钟 `kline/get` 主源（按品种生成 `secid`，约 4000 根 / 支持 `beg`/`end` 区间，校验未来行与非法 OHLC），新浪期货降为自动备用源；本地累积库改为 `cn_futures_{SYMBOL}_5m_local.json` 并自动迁移删除旧 `sina_futures_*`；`summary.provider_label` / 来源 chip / 徽章 / 页脚按实际来源动态显示，回退时顶部横幅提示主源错误；品种菜单与文档示例更新为 `RB2705`/`SA2705` | 已完成 |
| M14 | v0.12.0：接入 TradingVue 期货数据源（`mkt.tradingvue.com/v1/{shfe|dce|zce}/other/spechisperiodkline`，主连 `{代码}666`、约 4000 根 / 区间 `begin`+`end`）并扩展中国期货目录至 79 个主连（上期所 20 + 上期能源 5 + 大商所 23 + 郑商所 27 + 中金所 4；70 个 TradingVue 主源 + 9 个东方财富主源，统一三级回退 TradingVue 期货→东方财富期货→新浪期货→本地库）；修复跨品种自动标注 key 冲突并自动迁移旧 key；前端来源标签/回退横幅/品种菜单/空态文案/测试与文档同步至 v0.12.0 | 已完成 |
| M15 | v0.13.0：期货品种启用回放模拟交易（国际品种 USD/盎司、国内品种 CNY/手，图表持仓/成交标记与统计按币种显示，交易命令按品种隔离存储并迁移旧全局键）；回放中禁止直接切换起点（点击 K 线仅选择，需先退出回放防误触）；前端单测 31 项，版本统一 v0.13.0 | 已完成 |
| M16 | v0.14.0：图表四角图标按钮改为 K 线窗口最大化开关（隐藏顶栏/页脚/侧栏、卡片铺满视口、ResizeObserver 重绘、fitContent 全部 K 线；再点或 Esc 还原并恢复最近 112 根视图），版本统一 v0.14.0 | 已完成 |

---

## 13. 风险与待定

| 风险 | 应对 |
| --- | --- |
| 行情源为非官方公开接口，可能限流、改参数或不可达 | TradingVue 为主源，首次抓取后落本地库并仅增量请求；失败退避并返回本地库；TradingVue 无本地数据时回退东方财富（IPv4 直连 + 分时聚合兜底）与 CNBC 现货黄金（`XAU=`）；界面/导出标注实际来源；可读错误；演示数据；刷新接口加线程锁串行化，连续/并发点击同一时刻只产生一次网络探测 |
| 源时间戳是 K 线开始还是结束 | 按 K 线开始时间解释，并用 `ts+5m <= now` 判断未完成 |
| `pa_analyzer.py` 原逻辑针对日线，5 分钟噪声下信号可能偏多 | 保持原逻辑不改阈值；界面筛选、人工审核；后续再做参数化 |
| 摆动点/楔形依赖右侧确认 | 楔形信号取确认 K 线；摆动点只用于展示与上下文，不用于已确认前的前瞻交易 |
| 北京时间自然日与市场休市日不完全一致 | 以自然日展示；休市缺口记为 `session_break`，盘内异常缺口单独提示；另提供亚盘/欧盘/美盘时段筛选，可只看活跃时段并压缩隐藏时段空白 |
| 各平台对亚盘/美盘边界的定义不完全一致 | 按用户口径：亚盘固定北京时间 09:00–15:00，美盘为美东 RTH 09:30–16:00（随美东 DST 换算到北京时间），并在界面展示当前口径与时间范围 |
| 数据不实时 | 界面明确提示手动刷新；用户点击刷新时重新抓取，避免误以为是实时行情 |
| 交易样本少 | 统计只作复盘；显式样本量提示；不展示收益承诺 |
| 中国期货 TradingVue 期货公开接口、东方财富接口（约 15 分钟频控空响应窗口）与非官方新浪期货备用接口（滚动窗口仅约 1023 根且末尾可能带未来占位行）均可能限流/变更/不可达；TradingVue 未覆盖上期能源与中金所 | TradingVue 期货作为上期所/大商所/郑商所 70 个品种主源（全量 `begin=-4000` 并落本地累积库），失败回退东方财富期货（IPv4 直连助手、空响应即停止重试）再回退新浪期货并过滤 `d > now + 5 分钟` 占位行；上期能源/中金所 9 个品种以东方财富期货为主源并回退新浪；每次刷新都合并到 `cn_futures_{SYMBOL}_5m_local.json` 保留跨源历史，全部失败回退本地库；界面显式提示实际来源与分级回退原因；区间覆盖不足时报 `DATA_RANGE_UNAVAILABLE`；模拟交易按品种区分 USD/CNY 计价并隔离存储，不混淆口径 |
| 手动画线只保存在浏览器 `localStorage` | 界面注明按品种保存在本机；不参与后端导出；清理浏览器数据会丢失；数据结构带版本前缀 `gold-pa-drawings-v1:`，读取时校验非法项 |

待定但不阻塞实现：
1. 是否把默认展示改成只看已确认；当前保留待审核 + 已确认。
2. 是否把楔形标注的确认 K 线改为第三推后的第一根反转 K 线；当前按右侧 3 根确认。

---

## 14. 变更记录

| 版本 | 日期 | 变更 |
| --- | --- | --- |
| v0.1 | 2026-12-21 | 初稿：确认 XAUUSD、东方财富、本地 Web、LLM 辅助 |
| v0.2 | 2026-12-21 | 按 `pa_analyzer.py` 重写分析逻辑：规则分析为核心；大模型改为可选点评；补充 H/L 计数、楔形确认、触发模拟、手动新增与演示数据 |
| v0.3 | 2026-12-21 | 交易日改为北京时间自然日；移除大模型点评与相关接口/字段/界面；新增手动刷新按钮，明确不自动更新；保留手动新增标注 |
| v0.3.1 | 2026-12-21 | 主源东方财富在本机网络被重置时自动回退 CNBC 现货黄金（`XAU=`）5 分钟数据（`source=cnbc`），界面与导出标注实际来源；主备源均失败才报错 |
| v0.3.3 | 2026-12-21 | 东方财富数据源改为本地优先的增量同步：首次抓取全量保存到 `eastmoney_122_XAU_5m_local.json`，之后只请求缺失的最新 K 线并合并；未收盘/无变化/失败时退避且不发请求，失败直接返回本地库而不再重复抓全量或切 CNBC |
| v0.3.4 | 2026-12-21 | 刷新接口并发串行化：`/api/data/fetch` 加线程锁，连续/并发点击同一时刻只允许一次抓取流程访问东方财富；实测东财频控空响应持续 15 分钟以上，失败退避调整为 180/600/900/1200/1800 秒，退避期内直接返回本地数据 |
| v0.3.2 | 2026-12-21 | 确认东方财富现货黄金 5 分钟接口 `kline/get?secid=122.XAU&klt=5`；修复 IPv4/SNI 直连与逗号查询串；接口被频控时改用东方财富 `trends2` 1 分钟分时聚合成 5 分钟并本地保存；CNBC 仅作最后备用 |
| v0.4.0 | 2026-12-23 | 新增 TradingVue 数据源并升为主源：`mkt.tradingvue.com/v1/X/other/spechisperiodkline?code=GOLD&period=5&type=min`，交易所时区 `Europe/Athens` 转北京时间，本地库 `tradingvue_X_GOLD_5m_local.json` 本地优先 + 增量同步；调度顺序改为 TradingVue → 东方财富 → CNBC，界面/导出标注实际来源 |
| v0.5.0 | 2026-12-23 | 新增黄金交易时段判断（亚盘/欧盘/美盘，按美国冬夏令时自动切换北京时间窗口）；每根 K 线与标注输出 `gold_session`，`config.gold_sessions` 透出当前时段口径；工作台新增时段选择，仅显示亚盘或美盘 K 线并压缩隐藏时段空白，图表叠加层与审核队列联动过滤；支持 `?session=` URL 参数 |
| v0.5.1 | 2026-12-23 | 按用户口径修正时段：亚盘固定北京时间 09:00–15:00；美盘为美东 RTH 09:30–16:00（夏令时北京 21:30–次日 04:00，冬令时北京 22:30–次日 05:00）；欧盘填补其间的 15:00–21:30 / 15:00–22:30 |
| v0.6.0 | 2026-12-23 | 新增 K 线逐根回放：图表下方回放条支持播放/暂停/上一根/下一根/首尾跳转/0.5×–8× 调速/进度拖动与 `←/→/空格/Esc` 快捷键；回放时 K 线、价格头、EMA20、摆动点、楔形、标注与审核队列按游标截断不剧透未来，统计保持全量；支持 `?replay=1` 与 `?session=` 组合 |
| v0.6.1 | 2026-12-23 | 回放单步/播放推进时不再重置视图缩放与平移，保持当前可视逻辑区间，仅在新一根超出右侧可视范围时平移最小距离使其可见；进入回放或拖动进度跳转时重新定位视图 |
| v0.6.2 | 2026-12-23 | 新增 TradingView 风格任意起点回放：点击图表任意 K 线保留此前所有 K 线并把游标定位到该根，从该根开始逐根自动回放；未进入回放时显示“从 `<时间>` 回放”按钮，回放中可再次点击已显示 K 线切换起点；支持 `?replay=1&bar=<索引>` 指定起始根 |
| v0.7.0 | 2026-12-26 | 分析引擎升级为直接运行更新版 `pa_analyzer.py v2.0`：新增 `pa_analyzer_v2.py` 与适配层 `pa_v2_adapter.py`，把工作台 K 线转 DataFrame 喂入 `AlBrooksPAAnalyzer`；H/L 入场/止损/1R·2R 目标直接采用 v2.0 状态机输出，因果摆动点（confirm_index）与三推楔形（动量衰减+收敛+确认）映射回图表与标注；`context_v2` 透出 Always In、更高周期趋势、日类型、交易区间、关键位、形态、情景概率、执行方式与 Brooks 文字复盘，前端新增「框架复盘」面板；`requirements.txt` 增加 pandas/numpy；版本号 `pa_analyzer_v2.0` |
| v0.8.0 | 2026-12-26 | 在 K 线回放中新增模拟多空交易：回放条增加「做多 / 做空」与实时盈亏浮标，`TradeModal` 按 ATR 建议入场/止损/止盈并支持 1R/2R/3R 快捷与手动改价；`replayTrade.ts` 按回放游标确定性重算订单（下一根起按高/低价触发止损/止盈，同根先止损，支持手动平仓），统计胜率、累计盈亏（R 与点）、平均 R、盈亏比、利润因子、最大回撤及多空/时段分项，订单保存在浏览器 `localStorage`；`ChartPanel` 叠加价位线与入场/出场盈亏 R 标记，新增「模拟交易」侧栏面板（明细、删除、清空、CSV 导出）；新增 9 项前端逻辑单测，统一盈亏配色为盈红亏绿；修订：做多/做空按钮在**未进入回放时也常驻显示**，点击自动开启逐根回放（优先从已选中的 K 线）再打开下单弹窗，SPA 首页响应加 `Cache-Control: no-cache` 防止旧构建被缓存 |
| v0.8.1 | 2026-12-26 | 修复浏览器长期缓存旧 `index.html` 导致页面停留在旧版本（如 v0.6.2）看不到新功能：SPA 首页 `index.html` 返回 `Cache-Control: no-cache, must-revalidate`（重启服务后生效），前后端与文档版本统一为 v0.8.1 便于确认；支持用 `/?v=0.8.1` 等带参数链接直接绕过已缓存页面 |
| v0.9.0 | 2026-12-26 | 按 TradingView 回放模拟交易重做并替换旧 `TradeModal` / `TradePanel` / 右侧「模拟交易」侧栏：新增 `replayTrading.ts` 净额账户撮合引擎（初始 $100,000、杠杆 1:100、数量单位盎司；市价 / 限价 / 止损挂单、括号止损止盈、加仓加权均价、平半、反手；命令以 K 线时间锚定并事件溯源重算；阳线先低后高 / 阴线先高后低的 OHLC 路径，跳空按开盘价成交并给限价单价格改善，同价 挂单→止损→止盈；含保证金、净值、已实现资金曲线与完整统计、CSV 导出）；新增底部常驻交易条与可展开 `TradeDock`（持仓 / 订单 / 账户 / 统计 + 止损止盈与挂单弹层）；`ChartPanel` 支持叠加持仓色带、均价 / 止损 / 止盈 / 挂单价格线与可拖动标签、挂单标签取消、成交与平仓标记；`ReplayBar` 移除旧做多/做空按钮；未回放时点 `BUY/SELL` 自动从选中 K 线（否则第一根）进入回放；回放游标同步写入 URL `bar` 参数使刷新后交易状态一致；`localStorage` 换用 `gold-pa-replay-trading-v2`（旧 v1 数据不再使用）；前端引擎单测 21 项；前后端与文档版本统一为 v0.9.0 |
| v0.10.0 | 2026-12-26 | 新增自定义抓取时间范围：`/api/data/fetch` 支持 `days` 1–30（>5 天按北京时间自然日区间回溯）与自定义 `start`/`end`（北京时间，最长 31 天，校验 422 `INVALID_RANGE`，无数据/失败 502 且保留旧 K 线）；TradingVue 新增 `begin`/`end` 墙钟区间抓取（额外 1 天预热前缀、合并本地库、无库时新建 `range_only`、失败回退本地同区间缓存），备用源按区间切片或报 `DATA_RANGE_UNAVAILABLE`；`fetch_runs` 新增 `range_start_utc` / `range_end_utc` / `range_days` 并自动迁移旧库，`summary` 输出 `range_mode` / `range_start_utc` / `range_end_utc` / `requested_days`，工作台与标注按精确 UTC 区间过滤；顶栏新增「时间范围」弹层（`FetchRangeMenu`、`fetchRange.ts`，含最近 N 天与自定义北京时间起止、快捷范围、校验与 `localStorage` 持久化），刷新/空态文案随范围变化；新增图表「显示」弹层（`LayersMenu`、`chartLayers.ts`），EMA20、规则标注标记、选中标注价位线、摆动点、楔形连线、交易日分隔线、模拟成交标记、持仓/挂单线与标签 8 类标记可独立显隐并持久化，`ChartPanel` 全图层受控，图例联动；后端测试 59 项；前后端与文档版本统一为 v0.10.0 |

| v0.11.0 | 2026-12-26 | 新增中国期货 5 分钟数据源与多品种切换：`instruments.py` 品种目录（现货黄金 + 上期所/上期能源/大商所/郑商所/中金所 38 个主连 + 自定义期货合约正则校验，`config.get_settings(symbol)` 多品种配置，`/api/instruments`、`UNKNOWN_INSTRUMENT` 422）；`providers/cn_futures.py` 接入新浪期货 `getFewMinLine`（JSONP、北京时间墙钟、过滤未来占位行、`sina_futures_{SYMBOL}_5m_local.json` 本地累积合并与失败回退、区间 1 天预热与 `DATA_RANGE_UNAVAILABLE` 可用范围提示）；期货时段 `day 09:00–15:15 / night 21:00–次日 03:00`（`gold_session=day|night`，界面全部/日盘/夜盘），`workbench/bars/annotations/stats/export/fetch` 全部按 `symbol` 隔离，导出文件名含品种代码，`/api/data/demo` 期货 422 `DEMO_UNAVAILABLE`；前端新增 `InstrumentMenu` 品种菜单（搜索/分组/自定义合约）、URL `?symbol=` 同步、期货头部/来源 chip/时段条/空态/页脚适配，期货暂隐藏模拟交易条改为说明提示；新增 TradingView 风格手动画线：`chartDrawings.ts` 数据模型与按品种 `localStorage` 持久化、`DrawingToolbar` 工具条（光标/趋势线/射线/水平线/垂直线/平行通道/矩形/斐波那契回撤/文字标注 + 6 色 + 3 线宽 + 清空）、`ChartPanel` 高 DPI 画布叠加层（实时预览、选中高亮与控制点、整体拖动、控制点/通道宽度拖动、Delete 删除、Esc 取消、图层开关控制）与 `drawings` 图层（共 9 类），文字标注内联输入；新增前端画线单测 8 项（共 29 项）、后端测试 67 项（含期货解析/合并/回退/区间、品种隔离、期货时段）；前后端与文档版本统一为 v0.11.0 |
| v0.11.1 | 2026-12-26 | 中国期货数据源切换到更稳定的东方财富期货 5 分钟 `kline/get` 主源并保留新浪期货自动备用：`instruments.py` 新增 `_FUTURES_PRODUCTS` 与 `futures_eastmoney_secid`（上期所/上期能源/大商所/郑商所/中金所 38 个主连 → `113.aum`、`142.scm`、`115.SAM`、`220.IFM` 等；具体月份如 `RB2705` → `113.rb2705`、`SA2705` → `115.SA705`；无映射自定义代码回退新浪），`Instrument` 与 `Settings` 增加 `eastmoney_secid`，`provider` 改为 `eastmoney_futures` / `provider_label=东方财富期货`；`providers/cn_futures.py` 重写为东财主源（`ut/klt=5/fqt=1/beg/end/lmt`，全量约 4000 根、区间 `lmt=10000`，解析 `时间,开,收,高,低,量` 并校验 OHLC/去重/过滤未来行，复用 IPv4 直连助手）+ 新浪备用（原 JSONP 解析与占位行过滤）+ 本地库 `cn_futures_{SYMBOL}_5m_local.json`（自动迁移删除旧 `sina_futures_{SYMBOL}_5m_local.json`），统一 `meta`（`fetch_mode`/`sync_mode`/`fallback_used`/`primary_error`/`store_migrated`）；`market_data.py` 不再覆盖来源，回退时输出 `fallback=true` 与 `primary_errors`；`workbench_service.py` 按实际来源输出 `summary.provider_label`；前端来源 chip / 期货徽章 / 页脚 / 刷新按钮 title / 空态文案 / 品种菜单改为东方财富期货主源 + 新浪期货备用，回退时顶部横幅说明主源错误并 toast 提示；后端测试重写期货用例并新增映射、东财解析、参数校验、区间、旧库迁移、无 secid 回退等共 73 项；前后端与文档版本统一为 v0.11.1 |
| v0.12.0 | 2026-12-26 | 接入 TradingVue 期货数据源并扩展中国期货目录：`instruments.py` 扩充为 `_FUTURES_PRODUCTS` 79 个主连（上期所 20、上期能源 5、大商所 23、郑商所 27、中金所 4），新增 `tradingvue_exchange/tradingvue_symbol` 与 `futures_tradingvue_code`（主连 `{代码}666`，郑商所大写；具体月份 `RB2705`→`rb2705`、`SA2705`→`SA2705`），70 个上期所/大商所/郑商所品种 `provider=tradingvue_futures`、9 个上期能源/中金所品种 `provider=eastmoney_futures`，`/api/instruments` 共 80 项；`config.py` 增加 `tradingvue_exchange/tradingvue_symbol`；`providers/cn_futures.py` 重写为 TradingVue 期货（`spechisperiodkline`，`select/period=5/code/type=min/exempt=0/dtbeocflag=open`，全量 `begin=-4000`、区间北京时间墙钟 `begin`/`end`，解析 `date,open,high,low,close,volume,tradeDay`、过滤未来/非法 OHLC/去重）→ 东方财富期货 → 新浪期货 → 本地累积库三级回退，输出 `primary_source/fallback_source/primary_error/sync_mode` 等；`market_data.py` 输出实际来源 `tradingvue_futures`/`eastmoney_futures`/`sina_futures` 与 `fallback`、`primary_errors`；`main.py` 版本 v0.12.0，`/api/health` 增 `futures_sources`；修复跨品种自动标注 `annotations.key` 冲突：`annotation_engine._make_key` 纳入 `symbol`（`sha1(symbol|origin|signal_ts|setup_code|direction|salt)`），`db._migrate_annotation_keys` 启动时迁移非手动旧 key；`workbench_service` 来源标签表 `TradingVue 期货/东方财富期货/新浪期货` 与 `instrument` 字段透传；前端 `App.tsx` 来源动态标签、分级回退横幅、空态/页脚/刷新 title、来源 chip，`InstrumentMenu` 分组与自定义合约文案，types 增字段；后端测试 79 项（新增 TradingVue 解析/参数/区间、三级回退、INE/CFFEX 东财主源、自定义回退、key 迁移与碰撞回归）、前端 29 项通过；README 与 PRD 同步 v0.12.0 |
| v0.13.0 | 2026-12-26 | 期货品种启用回放模拟交易并支持多币种账户：`replayTrading.ts` 增加 `PaperCurrency` 与 `paperCurrencyFor`/`qtyUnitFor`（`xauusd`→USD/盎司、`cn_futures`→CNY/手），`evaluateTrading` 接受 `currency` 选项写入 `account.currency`，`tradesToCsv` 按币种/单位生成表头；交易命令按品种隔离存储 `gold-pa-replay-trading-v2:{SYMBOL}`（旧全局键一次性迁移到 `XAUUSD`）；`format.ts` 新增 `fmtMoney`/`signedMoney`；`TradeDock` 增加 `currency`/`qtyUnit` 属性并全品种渲染（移除期货说明提示条），`ChartPanel` 持仓/挂单/成交金额按账户币种显示，`App.tsx` 切换品种时保存/加载该品种交易命令、toast 数量单位随品种；回放防误触：`replayFromBar` 在回放中直接忽略、`handleBarClick` 点击 K 线仅选择不再切换回放起点，`ReplayBar`/`ChartPanel` 提示文案同步（需先退出回放再重新选择起点）；前端单测新增 2 项共 31 项（币种/CSV 表头），`npm run build` 通过；前后端与文档版本统一 v0.13.0 |
| v0.14.0 | 2026-12-26 | K 线窗口最大化：`App.tsx` 新增 `chartMaximized` 状态与 `toggleChartMaximized`（隐藏页面 chrome，布局完成后重拟合），`.app-shell.chart-maximized` 样式让 `chart-card` 铺满视口并隐藏顶栏/页脚/侧栏，图表操作区四角图标按钮改为最大化/还原切换（高亮态 + 收拢图标 + 文案 `aria-label`/`title`/`aria-pressed`），支持 `Esc` 还原并恢复最近 112 根；`ChartPanel` 的 `viewRequest=all` 在下一帧补一次 `fitContent` 保证全窗口铺满；版本号、README、PRD 同步 v0.14.0 |

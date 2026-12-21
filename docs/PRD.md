# 黄金 5 分钟价格行为标注工作台 PRD

| 字段 | 内容 |
| --- | --- |
| 文档版本 | v0.2（按 `pa_analyzer.py` 更新，进入实现） |
| 日期 | 2026-12-21 |
| 项目代号 | Gold Brooks Workbench |
| 产品形态 | 本地 Web 应用（单人使用） |
| 标的与周期 | XAUUSD 现货黄金，5 分钟 K 线 |
| 数据源 | 东方财富（`secid=122.XAU`，黄金/美元） |
| 分析核心 | 移植 `pa_analyzer.py` 的 `AlBrooksPAAnalyzer` 规则逻辑 |
| 辅助能力 | 大模型可选点评 + 人工确认/修改/手动新增 |
| 版本管理 | Git 管理代码、文档、提示词与测试；行情、SQLite、密钥不入库 |
| 状态 | v0.1 初稿已被本版取代；本版作为实现基线 |

> 风险提示：本项目是图表学习与复盘工具，输出仅为规则分析结果与 AI 参考意见，不构成投资建议，不保证任何交易结果。

---

## 1. 一页摘要

做一个运行在本机的 Web 工作台：一键抓取 XAUUSD 最近 3 个交易日的 5 分钟 K 线，使用 `pa_analyzer.py` 的 Al Brooks 分析逻辑识别 H1/H2、L1/L2、楔形底/顶、摆动高低点与市场周期，并在蜡烛图上标出信号 K 线、入场触发价、止损价和目标价。

标注来源以**确定性规则分析**为主：图上的 H/L、楔形、EMA20、市场周期必须能由 `pa_analyzer.py` 的同一套逻辑复现。大模型是可选增强：对指定标注做上下文点评、置信度与风险提示，不替代规则信号，也不直接改写人工结论。用户可以在图上确认、驳回、修改或手动新增标注。

**MVP 不做什么：** 不接实盘下单、不做实时行情推送、不做多品种/多周期、不做移动端、不做多用户与云端部署、不承诺盈利。

---

## 2. 背景与分析逻辑来源

### 2.1 背景

Al Brooks 的 5 分钟价格行为方法通过趋势/区间/突破的上下文，结合 H1/H2、L1/L2、楔形等结构，在信号 K 线之后用停止单入场，并把止损放在信号 K 线另一侧。工作台要解决三件事：数据自动抓取、结构识别可复现、人工复盘可沉淀。

### 2.2 `pa_analyzer.py` 的核心逻辑（必须保留）

参考文件：`/home/lxf/Downloads/pa_analyzer.py` 中的 `AlBrooksPAAnalyzer`。本项目的规则分析器逐项移植以下逻辑，不自行替换为其他 Al Brooks 规则：

| 模块 | 原始逻辑 | 说明 |
| --- | --- | --- |
| 预处理 | `ema20 = close.ewm(span=20, adjust=False).mean()`；`range = high - low`（0 替换为 0.0001）；`body = abs(close-open)`；`body_pct = body/range`；上下影线 | 保留公式与阈值 |
| K 线分类 | `body_pct >= 0.45`：收涨为 `Bull Trend`，收跌为 `Bear Trend`；`body_pct < 0.25`：`Doji`；其余 `Trading Range` | 保留阈值 |
| 均线背景 | 收盘价 > EMA20 为多头背景，< EMA20 为空头背景，相等为中性 | 保留 |
| H/L 计数 | 多头背景下：先在新高重置计数；出现更低高点后进入回调；随后高点突破前一根高点时计数 +1，标记 `h_setup`；空头背景镜像标记 `l_setup` | 逐行移植，计数可到 H3/H4… |
| 摆动点 | `window=3`，左右各 3 根 K 线的局部最高/最低点 | 保留；时序上需右侧 3 根确认 |
| 楔形 | 连续 3 个摆动低点依次降低、跨度 `< 40` 根 → `Wedge Bottom`；连续 3 个摆动高点依次升高、跨度 `< 40` 根 → `Wedge Top` | 保留条件；标注使用确认 K 线避免未来函数 |
| 市场周期 | 最近 15 根 K 线中收盘价高于 EMA20 的数量：`>= 11` 为 `Bull Channel / Bull Trend`，`<= 4` 为 `Bear Channel / Bear Trend`，其余 `Trading Range` | 最新值；工作台同时计算逐根滚动值 |

### 2.3 从日线股票到 5 分钟黄金的适配

| 差异 | 原始脚本 | 工作台适配 |
| --- | --- | --- |
| 市场与代码 | A 股日线，`secid` 按 6 位代码映射 | 固定 `secid=122.XAU`、`klt=5`、`fqt=0`，保留可配置 |
| 分析窗口 | 240 天日线 | 最近 3 个交易日 5 分钟；额外抓取预热数据不足时用已有数据 |
| 成交量 | 参与读取 | 现货黄金 volume 恒为 0，不参与特征和展示 |
| `h_setup/l_setup` 含义 | `h_setup[i]` 标在第 i 根，表示当根高点突破前高 | 原始事件保留在当根 i；生成标注时：信号 K 线 = `i-1`，入场 K 线 = `i`，触发价 = `high[i-1] + 0.01`（空头镜像） |
| 摆动点/楔形 | 使用右侧 3 根 K 线确认，属于事后识别 | 保留识别结果；楔形标注的信号 K 线取第三推摆动点之后第 3 根确认 K 线（`third_idx + 3`），避免未来函数 |
| 入场/止损/目标 | 原脚本不输出 | 新增：止损放在信号 K 线外侧（楔形放在结构外侧），T1=1R、T2=2R，详见第 6.3 节 |
| 结果评估 | 无 | 新增独立的触发模拟：信号后 3 根内触发，先止损后目标保守处理；仅用于复盘统计 |
| 大模型 | 无 | 可选：对规则标注做点评、置信度和风险提示；不改变规则信号是否出现 |
| 多空方向 | 由 `h_setup`/`l_setup` 决定 | H1/H2/Hn 为多，L1/L2/Ln 为空，Wedge Bottom 为多，Wedge Top 为空 |

### 2.4 整体分层

1. **数据层**：抓取、时区、交易日、缺口检测、缓存、数据指纹。
2. **规则分析层（核心）**：`pa_analyzer.py` 移植逻辑 → 规则信号 → 入场/止损/目标 → 触发模拟。**不需要 LLM Key 即可工作。**
3. **AI 辅助层（可选）**：只使用截至信号 K 线收盘的数据，为单条标注生成点评/置信度/风险提示/失效条件；结果写入标注的 AI 字段，供人工参考。
4. **人工审核层**：确认、驳回、修改、备注、手动新增；所有人工操作写审计日志；供统计与导出。

---

## 3. 已确认决策与默认假设

| 项目 | 决策 | 说明 |
| --- | --- | --- |
| 交易品种 | XAUUSD 现货黄金 | 东方财富“黄金/美元”，`secid=122.XAU` |
| K 线周期 | 5 分钟 | `klt=5` |
| 数据源 | 东方财富历史 K 线接口 | 非官方接口；适配器 + 缓存 + 重试；不依赖成交量 |
| 分析逻辑 | `pa_analyzer.py` 的规则逻辑 | H/L 计数、K 线分类、摆动点、楔形、EMA20、市场周期 |
| 产品形态 | 本地 Web 应用 | FastAPI + React + TypeScript + Lightweight Charts |
| 标注来源 | 规则分析为主；LLM 可选点评；人工审核 | 规则标注无需 Key；手动新增保留为 P0 |
| 默认交易日 | 纽约时间 17:00 切日 | 最近 3 个有数据的 `session_date`，含当前进行中的交易日 |
| 默认时间显示 | 北京时间（UTC+8） | 后端同时保存 UTC 与 `session_date` |
| 默认配色 | 涨红跌绿 | 做多红色系，做空绿色系；待审核用琥珀色 |
| 默认图面筛选 | 待审核 + 已确认 | 已驳回、已过期默认不显示在图上，可在筛选打开 |
| LLM 接入 | OpenAI 兼容接口，可选 | `.env` 配置；不配置不影响规则分析与审核；具体服务商待定 |
| 演示数据 | 提供“加载演示数据”按钮 | 数据源不可用或离线评审时使用合成数据；来源标记 `demo`，界面明示 |
| Git 边界 | 代码/文档/提示词/测试入库 | `.env`、SQLite、缓存、构建产物不入库 |

> 原 v0.1 的待确认项（交易日口径、LLM 服务商、置信度阈值、手动新增）在 v0.2 中按上表默认值进入实现；后续可配置调整。

---

## 4. 用户与使用场景

- **用户**：熟悉 Al Brooks 基础概念的个人交易者/学习者，关注黄金 5 分钟图，能本地启动应用。
- **主流程**：打开工作台 → 点击“抓取数据” → 规则分析自动生成标注 → 在图上查看并逐条审核 → 需要时点击“AI 点评” → 确认/驳回/修改/备注 → 查看统计 → 导出 JSON/CSV。
- **无 Key 时**：抓取、规则标注、图表、审核、统计、导出全部可用；AI 按钮禁用并说明原因。
- **数据源失败时**：提示错误与重试；已有缓存时使用缓存并标记；可手动加载演示数据继续体验。
- **手动补标**：点击某根 K 线后点“新增标注”，由用户填写方向、结构、触发/止损/目标，系统校验并保存。

---

## 5. 数据需求

### 5.1 抓取

- `GET https://push2his.eastmoney.com/api/qt/stock/kline/get`
- 参数：`secid=122.XAU`、`ut=fa5fd1943c7b386f172d6893dbfba10b`、`klt=5`、`fqt=0`、`lmt=2000`、`end=20500101`、`fields1=f1,f2,f3,f4,f5,f6`、`fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61`。
- 返回顺序：`时间, 开盘, 收盘, 最高, 最低, 成交量, 成交额, 振幅, 涨跌幅, 涨跌额, 换手率`。**开盘后是收盘，不是最高。**
- 请求头带浏览器 UA 和 Referer；超时 15 秒；最多重试 3 次；空响应/非 JSON/`rc != 0`/`data=null` 分别报错。
- 成功后把原始响应缓存到 `data/cache/eastmoney_122_XAU_5m.json`；抓取失败时若缓存存在则用缓存并标记 `from_cache=true`。
- 缓存/失败信息写入 `fetch_runs`，并返回用户可读错误。

### 5.2 归一化与校验

- 源时间按 `Asia/Shanghai` 解释，转 UTC 保存；另存 `session_date`。
- `session_date`：把时间转 `America/New_York`，取“纽约墙上时间 + 7 小时”的日期（CME 交易日口径，自动处理夏令时）。
- OHLC 为浮点数，价格保留 2 位小数；校验 `low <= min(open, close)`、`high >= max(open, close)`、`low <= high`、价格 > 0。
- 按 `ts_utc` 排序；重复时间戳保留最后一条并记录去重数；不做插值补 K 线。
- 缺口：相邻 K 线间隔 > 5 分钟即记录；若 `session_date` 变化则为 `session_break`（日切/周末），否则为 `intraday_gap`（异常缺口，界面提示）。
- 未完成 K 线：`timestamp + 5 分钟 > 当前时间` 时标记 `is_complete=false`；只展示，不参与规则分析与统计。
- 成交量：保留原值但恒为 0；展示与分析不使用。
- 数据指纹：对展示区间内 `(ts_utc, open, high, low, close)` 计算 SHA-256 前 16 位（完整值存库），写入摘要与标注。

### 5.3 交易日与展示窗口

- 取数据中最近的 3 个 `session_date`（升序）作为展示和分析窗口；当前交易日只有部分 K 线属于正常情况。
- 分析器在全部可用完整 K 线上运行，使 EMA20、H/L 计数、市场周期有预热；只把信号 K 线落在展示窗口内的标注返回给界面。
- 图表只展示最近 3 个交易日的 K 线；摆动点、楔形线、EMA20 同样裁剪到展示区间。指数计算已使用更早数据，效果更稳定。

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
- 规则标注 `origin` 为 `legacy`（H/L）或 `wedge`；`confidence` 为空，AI 置信度另存 `ai_confidence`。
- 规则理由由模板生成并带具体数值：例如 `EMA20 上方多头背景，回调后当根高点突破前一根高点，H2 计数成立；触发价=前高+0.01，止损=信号K线低点-0.01`。楔形理由写明三推价格与确认 K 线。
- `key` 唯一标识：`sha1(origin|signal_bar_ts|setup_code|direction)`；重新分析时同一 key 不重复创建。
- 人工已确认/已驳回/已修改的标注（`human_touched=1`）在重新分析时保留字段、状态和备注，只允许刷新行情相关的 `outcome` 为空时不覆盖；未被人工处理的规则标注可更新。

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

- **K 线**：涨红跌绿；5 分钟周期；底部北京时间；每个交易日边界画竖线并标注 `session_date`。
- **EMA20**：金色细线，可开关；**摆动点**：小圆点（高点上/低点下），可开关。
- **楔形**：连接三个摆动点的金色虚线；可开关。
- **规则标注**：
  - 信号 K 线：多头下方 / 空头上方的三角或箭头标记；短标签 `H2 多`、`L1 空`、`楔形底`、`楔形顶`。
  - 待审核：琥珀色；已确认：多头红 / 空头绿；已驳回：灰色（默认隐藏）；已过期：浅灰（默认隐藏）。
  - 选中：显示入场标记（带 `入场 3648.50` 标签）、入场/止损/T1/T2 水平线，以及入场—止损、入场—T1 的淡色风险/收益带。
- **默认筛选**：图中显示 `pending` + `confirmed`（未过期的）；队列可按状态、方向、结构筛选。
- **标签避让**：按“已确认 > 待审核 > 时间更近”优先，重叠时只显示优先标记；选中项总是显示。

---

## 7. 功能需求

### F1 数据（P0）
- 一键抓取最近 3 个交易日，返回交易日、K 线数、缺口、未完成数、来源、缓存状态、数据指纹。
- 抓取成功自动入库、自动运行规则分析、自动更新待审核标注。
- 失败可读报错；有缓存则回退缓存；提供“加载演示数据”（合成数据，界面明确标注 `demo`）。
- 数据状态条始终可见：来源、日期范围、K 线数、异常缺口、指纹、抓取时间。

### F2 图表工作台（P0）
- 蜡烛图、EMA20、成交量不展示；缩放/平移/十字光标/OHLC 提示；交易日分隔；2 位小数价格；北京时间。
- 规则标注、摆动点、楔形线、选中标注的价位线与风险收益带。
- 筛选：状态（待审核/已确认/已驳回/已过期）、方向、结构；显示/隐藏 EMA、摆动点、楔形、标记。
- 点击标注或 K 线：右侧显示详情/该 K 线信息。
- 空状态：无数据时显示抓取/演示入口；错误状态可重试。

### F3 规则分析与标注（P0）
- 完整移植 6.1 节逻辑；提供分析器版本号 `pa_analyzer_port_v1`。
- 自动生成 `H{n}`/`L{n}`/`WEDGE_BOTTOM`/`WEDGE_TOP` 标注；去重、限流（同信号同方向同结构唯一）。
- 触发模拟按 6.3 节；输出 `entry_bar_ts`、`entry_price`、`outcome`、`r_multiple`。
- 重新分析不覆盖 `human_touched=1` 的标注；清理当前窗口外、未被人处理的旧自动标注。

### F4 人工审核与管理（P0）
- 审核队列：待审核/已确认/已驳回/已过期数量；按待审核优先、信号时间倒序。
- 确认/驳回一键操作；修改方向、结构、触发、止损、T1、T2、复盘备注；保存前校验价格与 0.01 精度。
- 手动新增：以选中 K 线（或最后一根完整 K 线）为信号 K 线创建标注；默认触发/止损/目标按方向给出建议。
- 所有确认/驳回/修改写 `review_events`（action、before、after、时间）。
- 修改后的标注 `human_touched=1`；重新分析不覆盖。

### F5 统计与复盘（P0 最小版）
- 统计卡：已确认、待审核、已驳回、已过期；已触发/未触发；胜率（赢/（赢+损））、平均 R、结构分布。
- 样本量提示：3 个交易日样本小，仅供复盘参考。
- 仅统计 `confirmed` 且 `outcome in {win, loss}` 的标注。

### F6 导出（P0）
- `GET /api/export?format=json|csv`；文件包含数据摘要、规则版本、提示词版本（若有 AI）、全部标注与审核状态、统计摘要。
- JSON 为 UTF-8；CSV 为 UTF-8 BOM，每条标注一行；文件名为 `xauusd_5m_<start>_<end>_annotations.<ext>`。

### F7 设置与诊断（P1/P0 最小）
- `/api/health` 返回应用、数据库、数据、LLM 配置状态。
- 首页显示 LLM 是否已配置（模型名，不回显 Key）。
- 规则参数（触发窗口、T1/T2 R 倍数）以常量/配置展示；修改 UI 设置列为 P1。

### F8 大模型辅助点评（P1，接口预留但可用）
- `.env` 配置 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL`；OpenAI 兼容 `/chat/completions`。
- 单条 AI 点评：读取截至信号 K 线收盘的最多 60 根 K 线、规则事件、EMA、swing 摘要；输出 JSON：
  `decision`（accept/reject）、`confidence`（0–1）、`rationale`（≤180 字）、`invalidation`（≤80 字）、`risk_flags`（数组）。
- 严格校验 JSON、字段范围和证据时点；失败不覆盖已有规则标注和人工状态，只记录错误摘要。
- AI 结果写入 `ai_decision`、`ai_confidence`、`ai_rationale`、`ai_invalidation`、`ai_risk_flags`、`ai_model`、`ai_reviewed_at`、`ai_status`；界面显示为“AI 点评”，不改变标注的 `status`。
- 批量 AI 点评（P1）：后台任务 + 进度查询；MVP 先实现单条与顺序批量（接口可用即可）。
- 提示词版本：`backend/app/prompts/brooks_review_v1.md`；输入哈希缓存可选。

---

## 8. 数据模型（SQLite）

`data/workbench.sqlite`，不入 Git。

- `fetch_runs(id, started_at, finished_at, status, source, symbol, interval, sessions_json, bar_count, gap_count, incomplete_count, data_hash, error_message, from_cache)`
- `bars(symbol, interval, ts_utc, session_date, open, high, low, close, volume, source, fetched_at, is_complete, PRIMARY KEY(symbol, interval, ts_utc))`
- `annotations(id, key UNIQUE, symbol, interval, origin, setup_code, direction, session_date, signal_bar_ts, entry_bar_ts, entry_trigger, entry_price, stop_price, target_1, target_2, market_cycle, rationale, invalidation, rule_strength, status, outcome, r_multiple, review_note, human_touched, data_hash, analyzer_version, ai_decision, ai_confidence, ai_rationale, ai_invalidation, ai_risk_flags, ai_model, ai_status, ai_reviewed_at, ai_error, created_at, updated_at, confirmed_at)`
- `review_events(id, annotation_id, action, before_json, after_json, created_at)`
- `ai_jobs(id, status, total, completed, failed, current_annotation_id, error_message, started_at, finished_at)`

状态机：`pending` / `confirmed` / `rejected` / `expired`；`outcome`：`pending_trigger` / `open` / `win` / `loss` / `expired`。

---

## 9. API 设计

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查、数据与 LLM 状态 |
| POST | `/api/data/fetch` | `{days?: 3, force_refresh?: false}` 抓取并自动分析 |
| POST | `/api/data/demo` | 加载合成演示数据并分析（`source=demo`） |
| GET | `/api/workbench` | 汇总：summary、bars、ema、swing、wedges、annotations、stats、ai_status |
| GET | `/api/bars` | K 线明细（调试/图表备用） |
| GET | `/api/annotations?status=&direction=&setup_code=` | 标注列表 |
| POST | `/api/annotations` | 手动新增标注 |
| PATCH | `/api/annotations/{id}` | 审核或修改标注 |
| GET | `/api/annotations/{id}/events` | 审计日志 |
| POST | `/api/annotations/{id}/ai-review` | 单条 AI 点评；未配置返回 409 `LLM_NOT_CONFIGURED` |
| POST | `/api/ai/jobs` | 创建批量 AI 点评任务（默认所有待审核） |
| GET | `/api/ai/jobs/{id}` | 任务进度 |
| GET | `/api/stats` | 统计摘要 |
| GET | `/api/export?format=json|csv` | 导出 |

统一错误：`{"error": {"code": "...", "message": "...", "details": {...}}}`。时间使用 ISO 8601 UTC；价格保留 2 位小数；服务默认监听 `127.0.0.1:8000`。

---

## 10. 技术方案与仓库结构

- 后端：Python 3.11+、FastAPI、Pydantic v2、httpx、SQLite（标准库 `sqlite3`）。**规则分析器为纯 Python，无 pandas/numpy 依赖**。
- 前端：React 18 + Vite + TypeScript + `lightweight-charts@4.2.x`；无重型 UI 框架，纯 CSS 定制。
- LLM：`httpx` 调 OpenAI 兼容 `/chat/completions`，JSON 输出；无 Key 时禁用入口。
- 测试：pytest + FastAPI TestClient；前端 `npm run build` 验证类型与构建。

```text
.
├── docs/PRD.md
├── backend/
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── schemas.py
│   │   ├── providers/eastmoney.py
│   │   ├── services/
│   │   │   ├── sessions.py
│   │   │   ├── legacy_analyzer.py
│   │   │   ├── annotation_engine.py
│   │   │   ├── scoring.py
│   │   │   ├── demo_data.py
│   │   │   ├── llm_client.py
│   │   │   ├── export.py
│   │   │   └── stats.py
│   │   └── prompts/brooks_review_v1.md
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
- 数据源、分析、标注、AI 客户端、导出分层，便于替换和测试。
- 前端不接触 API Key；所有密钥仅在本地后端环境变量。
- 数据源接口不可达时不让应用崩溃；明确错误并提供缓存/演示入口。

---

## 11. 非功能与验收

| 编号 | 验收标准 |
| --- | --- |
| AC-01 | 东方财富抓取成功或正确回退缓存；返回最近 3 个 `session_date`；无重复、升序、OHLC 合法；失败有可读错误 |
| AC-02 | 交易日切分在冬令时/夏令时切换附近正确；缺口分为 `session_break` / `intraday_gap`；未完成 K 线不参与分析 |
| AC-03 | 规则分析器单测：K 线分类阈值、EMA20、H/L 计数顺序、摆动点、楔形识别、市场周期均与 `pa_analyzer.py` 逻辑一致 |
| AC-04 | 规则标注含正确信号/入场/触发/止损/T1/T2；Hn/Ln 标注由 `h_setup/l_setup` 生成；楔形标注使用确认 K 线，无未来数据 |
| AC-05 | 触发模拟：窗口内未触发 expired；跳空触发用实际成交价；同 K 线止损与 T1 同时触及按止损；open 不计胜率 |
| AC-06 | 图表渲染蜡烛、交易日分隔、EMA20、摆动点、楔形线、标注标记；筛选、选中显示价位线与风险收益带可用 |
| AC-07 | 确认/驳回/修改/备注持久化；刷新页面保留；审计日志记录前后值；重新分析不覆盖人工处理过的标注 |
| AC-08 | 手动新增标注校验方向与价格逻辑；保存后出现在图上和队列 |
| AC-09 | 未配置 LLM 时全部规则/审核功能正常；AI 按钮禁用并解释；配置后可对单条标注生成并展示 AI 点评；非法 JSON 不污染标注 |
| AC-10 | 导出 JSON/CSV 与数据库、统计一致；CSV 可被 Excel 打开；Git 中无 `.env`、SQLite、缓存、`node_modules` |
| AC-11 | 演示数据可一键加载并明确标注 `source=demo`；页面在 1280×720 以上可用 |

---

## 12. 里程碑

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| M0 | PRD v0.1、仓库初始化 | 已完成 |
| M0.5 | PRD v0.2（纳入 `pa_analyzer.py`） | 当前 |
| M1 | 后端数据层、规则分析器移植、触发模拟、单测 | 实现中 |
| M2 | 后端 API、SQLite 持久化、审核/统计/导出、LLM 点评 | 实现中 |
| M3 | 前端图表、标注层、审核栏、统计、空/错状态 | 实现中 |
| M4 | 联调、演示数据、构建验证、README、Git 提交 | 待完成 |

---

## 13. 风险与待定

| 风险 | 应对 |
| --- | --- |
| 东方财富非官方接口在本机网络可能被重置/限流 | 适配器重试、缓存回退、可读错误；演示数据；用户网络正常时直接抓取 |
| 源时间戳是 K 线开始还是结束 | 按 K 线开始时间解释，并用 `ts+5m <= now` 判断未完成；M1 用实时响应核验，记录在 `docs/DATA_NOTES.md` |
| `pa_analyzer.py` 原逻辑针对日线，5 分钟噪声下信号可能偏多 | 保持原逻辑不改阈值；界面筛选、人工审核；后续再做参数化 |
| 摆动点/楔形依赖右侧确认 | 楔形信号取确认 K 线；摆动点只用于展示与上下文，不用于已确认前的前瞻交易 |
| LLM 幻觉/成本/不可用 | LLM 为可选点评；严格 JSON 校验；不改变规则信号与人工状态；无 Key 不影响主流程 |
| 交易样本少 | 统计只作复盘；显式样本量提示；不展示收益承诺 |

待定但不阻塞实现：
1. LLM 服务商、模型与 Key（后续写入 `.env`）。
2. 是否把默认展示改成只看已确认；当前保留待审核 + 已确认。
3. 是否把楔形标注的确认 K 线改为第三推后的第一根反转 K 线；当前按右侧 3 根确认。

---

## 14. 变更记录

| 版本 | 日期 | 变更 |
| --- | --- | --- |
| v0.1 | 2026-12-21 | 初稿：确认 XAUUSD、东方财富、本地 Web、LLM 辅助 |
| v0.2 | 2026-12-21 | 按 `pa_analyzer.py` 重写分析逻辑：规则分析为核心；大模型改为可选点评；补充 H/L 计数、楔形确认、触发模拟、手动新增与演示数据 |

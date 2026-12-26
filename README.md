# Gold Brooks Workbench

XAUUSD 5 分钟 K 线 + Al Brooks 价格行为标注工作台（v0.8.0）。

手动抓取最近 3 个**北京时间自然日**的现货黄金 5 分钟 K 线，按照 **`pa_analyzer.py` 的 Al Brooks 分析逻辑**识别 H/L 回调入场、楔形反转、摆动点与市场周期，自动补全触发价、止损、T1/T2 目标并模拟触发结果；支持人工确认 / 驳回 / 修改 / 手动新增、审计日志、统计与 JSON / CSV 导出。不做大模型点评，也不做实时推送或自动轮询。

## 核心特性

- **数据源（本地优先 + 增量同步）**：优先 **TradingVue `X:GOLD`（黄金现货/美元）** 公开图表接口 `mkt.tradingvue.com/v1/X/other/spechisperiodkline?period=5&code=GOLD&type=min&begin=-N`，其时间为交易所时区 `Europe/Athens`，程序转成北京时间后沿用统一口径；首次抓取最近 1500 根保存到 `data/cache/tradingvue_X_GOLD_5m_local.json`（原始响应在 `tradingvue_X_GOLD_5m_last_response.json`），之后刷新只请求缺失的最新 K 线（`begin=-(缺失+3)`，最少 6 根、最多 288 根）并合并；最新 K 线未收盘、无新数据或处于退避期时不发网络请求。TradingVue 没有本地库且请求失败时，回退东方财富 `122.XAU`（`kline/get?klt=5`，失败再用分时 `trends2` 聚合成 5 分钟，本地库 `eastmoney_122_XAU_5m_local.json`），最后回退 **CNBC 现货黄金 `XAU=`**（`source=cnbc`）。入库数据保存在 `data/workbench.sqlite`。
- **交易日口径**：**北京时间自然日**（`Asia/Shanghai` 00:00–24:00），界面显示北京时间。
- **交易时段筛选**：支持 `全部 / 亚盘 / 欧盘 / 美盘`。亚盘固定北京时间 `09:00–15:00`；美盘为美东 RTH `09:30–16:00`（夏令时对应北京 `21:30–次日 04:00`，冬令时对应北京 `22:30–次日 05:00`）；欧盘为两者之间的窗口。选择仅亚盘或仅美盘时，图表只显示该时段 K 线并压缩隐藏时段空白，审核队列同步过滤（复盘统计仍为全量）；可用 `?session=asian` / `?session=us` 直达。
- **逐根回放 / 任意起点回放**：图表下方提供回放条，一根一根推进 5 分钟 K 线；支持播放/暂停、上一根/下一根、跳到首尾、`0.5×–8×` 调速、进度拖动及 `←/→`（单步）、`空格`（播放/暂停）、`Esc`（退出）快捷键。**点击图表任意 K 线即可保留此前所有 K 线，并从该根开始逐根自动回放**（类似 TradingView Bar Replay）：未进入回放时点击 K 线会显示“从 `<时间>` 回放”按钮，回放中可再次点击已显示的 K 线即时切换起点。回放时只显示游标及之前的 K 线、EMA20、摆动点、楔形、标注与审核队列，价格头同步显示当时收盘价与市场周期，不剧透未来；推进下一根时保持当前视图的缩放与平移（不重置视野），仅在新一根超出右侧时平滑跟随。可与 `?session=asian` / `?session=us` 组合使用 `?replay=1` 直达，也可用 `?replay=1&bar=<索引>` 指定起始根。
- **回放模拟交易（多空 + 止损止盈 + 统计）**：点击回放栏常驻的 **做多 / 做空**（未进入回放时会先自动开启逐根回放，优先从已选中的 K 线开始），按 ATR 自动给出默认入场（当前 K 线收盘）、止损与 1R/2R/3R 止盈价，均可手动修改并填写备注；从下一根 K 线起按高/低价判断是否触及止损或止盈，同根同时触及按止损先成交（不计滑点与点差），也可按当前回放收盘价手动平仓。图表叠加开仓/止损/止盈价格线（持仓中与选中交易）及入场/出场盈亏 R 标记；右侧「模拟交易」面板统计交易笔数、胜率、累计盈亏（R 与点）、平均 R、盈亏比、利润因子、最大回撤、多空分项与时段分项，可查看明细、删除、清空或导出 CSV。订单按回放游标确定性重算，前后拖动进度结果同步，保存在本机浏览器 `localStorage`（不入库、不入 Git）。
- **手动刷新**：工作台顶部与图表操作区都有“刷新数据 / 手动刷新”按钮；只有点击时才以本地库为起点增量抓取缺失 K 线并重跑规则分析，不自动轮询、不做实时推送。
- **并发保护**：手动刷新接口在服务端串行化；连续快速点击或并发请求时，同一时刻只有一次抓取流程会访问行情源，失败后进入退避并直接返回本地已保存数据。
- **规则核心（v2.0）**：直接运行更新版 `pa_analyzer.py v2.0`（`backend/app/services/pa_analyzer_v2.py`）的 `AlBrooksPAAnalyzer`，通过 `pa_v2_adapter.py` 把本地 K 线转 DataFrame 喂入并映射回工作台，因果无未来函数：
  - Phase 0：统一阈值 K 线分类、因果摆动点（`confirm_index = i+3` + ATR 显著性 + 去重）、重写 H/L 点数入场状态机（背景 + 回调腿 + 尝试计数 + 结构失效）、三推楔形（前置趋势 + 动量衰减 + 收敛 + 确认）、`always_in` 与 `higher_tf_trend` 双层市场状态与区间过滤
  - Phase 1：交易区间、缺口、突破/失败突破、关键位/磁点、第二腿与测量移动、日类型、情景概率
  - Phase 2：双顶/双底、MTR、高潮/抛物线、三角形、头肩、开盘反转、趋势性区间、紧凑通道、执行方式
  - 工作台右侧「框架复盘」面板展示 Always In、更高周期背景、日类型、交易区间、情景概率、关键位、形态、执行方式与 Brooks 文字复盘
- **交易计划**：H/L 入场/止损与 1R·2R 目标直接采用 v2.0 状态机输出；楔形仅在动量衰减、收敛且反转确认后标注；信号后 3 根内未触发则过期。
- **触发模拟**：跳空按 `max(trigger, open)` / `min(trigger, open)` 处理；同一根 K 线同时触及止损与目标时按先止损保守处理；持有 24 根或到交易日结束仍未出结果记为持有中。
- **人工审核**：确认、驳回、修改方向/结构/价格/备注；手动新增标注；人工处理过的标注在重新抓取分析时不会被覆盖；所有改动写入审计日志。
- **导出**：JSON（含数据摘要、配置、统计与标注）与 CSV（UTF-8 BOM）。

## 技术栈

- 后端：Python 3.11+、FastAPI、SQLite、httpx、pydantic、pandas、numpy
- 前端：React 18、TypeScript、Vite、Lightweight Charts 4.2

## 目录结构

```text
.
├── docs/PRD.md                  # 产品需求文档（v0.8）
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口与 API 路由
│   │   ├── config.py            # 配置加载（.env）
│   │   ├── db.py                # SQLite 初始化
│   │   ├── providers/           # TradingVue / 东方财富 / CNBC 数据适配
│   │   └── services/            # pa_analyzer_v2.py 分析引擎、适配层、标注引擎、统计与导出等
│   ├── tests/                   # pytest 测试（56 项）
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── App.tsx              # 工作台主界面
│   │   ├── components/          # 图表、审核队列、标注详情、统计、规则说明
│   │   ├── lib/                 # API 客户端与格式化工具
│   │   └── styles.css
│   ├── package.json
│   └── vite.config.ts
├── .env.example
└── README.md
```

## 快速开始

> 本地运行需要 Python 3.11+ 与 Node.js 18+。行情缓存、SQLite 与构建产物不入 Git。

### 1. 安装后端依赖

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 配置环境变量（可选）

```bash
cd ..
cp .env.example .env
```

不创建 `.env` 也可以运行：默认优先抓取 TradingVue `X:GOLD` 的 5 分钟 K 线，不可达时依次回退东方财富 `122.XAU` 与 CNBC `XAU=`。本项目不接入大模型，无需任何 API Key。若从 v0.2 升级，建议删除旧的 `data/workbench.sqlite` 后重新加载演示数据或抓取（旧库不会影响新代码运行，但保留旧的 `session_date` 与无用 AI 列）。

### 3. 启动后端

```bash
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

或在项目根目录执行：

```bash
uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

### 4. 启动前端

开发模式（热更新，Vite 代理 `/api` 到 `127.0.0.1:8000`）：

```bash
cd frontend
npm install
npm run dev
# 打开 http://127.0.0.1:5173
```

或者构建后由后端单端口托管：

```bash
cd frontend
npm install
npm run build
# 重新访问 http://127.0.0.1:8000
```

### 5. 加载与刷新数据

- 首次打开点击 **抓取数据**：优先请求 TradingVue `X:GOLD`，不可达时依次回退东方财富 `122.XAU`、CNBC `XAU=`，抓取最近 3 个北京时间自然日并自动分析标注。
- 已有数据后，点击顶部 **刷新数据** 或图表右上角 **手动刷新**，才会重新抓取最新 K 线并重新分析。
- 页面不会自动刷新或轮询；5 分钟 K 线不是实时行情。
- 需要按时间顺序复盘时，点击图表下方 **逐根回放**（从第一根开始），或直接**点击图表上任意一根 K 线 →「从 `<时间>` 回放」**，即可保留此前所有 K 线并从该根一根一根推进；可暂停、单步、调速或拖动进度，回放中再次点击已显示 K 线可切换起点。切换到「亚盘 / 美盘」后再进入回放，即可只逐根复盘该时段的 K 线。再次点击 **退出**（或按 `Esc`）恢复完整视图。
- 回放中可点 **做多 / 做空** 模拟开仓：设置止损与止盈后继续推进 K 线，触及即自动结算；右侧切到 **模拟交易** 查看胜率、累计 R、多空分项与逐笔明细（也可导出 CSV）。拖动回放进度可回看任意时点的持仓与统计。
- 若 TradingVue 不可达，会按顺序自动回退东方财富或 CNBC，页面顶部提示实际来源，来源标签显示对应数据源。
- 仅当主源与备用源都失败时才提示错误；此时可点击 **加载演示数据** 体验完整流程。演示数据 `source=demo`，界面会明确标记为合成数据。
- 每个源成功后都会把原始响应缓存到 `data/cache/`，对应接口失败时回退到该源缓存并标记 `from_cache=true`。

## 数据与规则口径

- **交易日**：按北京时间自然日切分，`session_date = ts 转 Asia/Shanghai 后的日期`。
- **时区**：东方财富返回的 5 分钟时间为北京时间，CNBC 备用源由毫秒时间戳换算为北京时间并对齐到 5 分钟桶起点，入库统一转换为 UTC；显示默认 `Asia/Shanghai`。备用源会剔除周末（北京时间）记录，确保最近 3 个“交易日”落在工作日。
- **成交量**：现货黄金接口 `volume`/`amount` 恒为 0，分析不依赖成交量。
- **单根 K 线**：`open`、`close`、`high`、`low` 严格按接口字段顺序 `时间, 开盘, 收盘, 最高, 最低, ...` 解析。
- **未完成 K 线**：`ts + 5m > now` 的 K 线不参与分析。
- **缺口**：不插值；若相邻 K 线 `session_date` 变化记为 `session_break`，否则记为 `intraday_gap`。
- **统计口径**：规则标注的胜率与平均 R 只统计 `status=confirmed` 且已出结果（`outcome in {win, loss}`）的标注，样本量小会给出提示。「模拟交易」面板的统计独立于规则标注，按回放中的练习订单计算：入场取所选 K 线收盘（可调），下一根起按高/低价触发止损或止盈，同根同时触及先止损，不计滑点与点差；持仓浮动盈亏按当前回放收盘价计入累计盈亏，胜率/盈亏比/最大回撤只按已平仓订单计算。

## API 摘要

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/health` | 健康检查、数据状态 |
| POST | `/api/data/fetch` | 手动刷新：抓取数据并重新分析；优先 TradingVue，失败依次回退东方财富、CNBC（body 可传 `days`、`force_refresh`） |
| POST | `/api/data/demo` | 生成并加载合成演示数据 |
| GET | `/api/workbench` | 一次性获取汇总、K 线（含 `gold_session`）、摆动点、楔形、标注、统计与配置（含 `gold_sessions` 时段口径） |
| GET | `/api/bars` | K 线列表（含 `gold_session` 交易时段） |
| GET | `/api/annotations` | 标注列表（支持状态、方向、结构等筛选） |
| POST | `/api/annotations` | 手动新增标注 |
| GET | `/api/annotations/{id}` | 单条标注 |
| PATCH | `/api/annotations/{id}` | 确认 / 驳回 / 修改标注 |
| GET | `/api/annotations/{id}/events` | 审核审计日志 |
| GET | `/api/stats` | 复盘统计 |
| GET | `/api/export?format=json\|csv` | 导出标注与摘要 |

## 测试与构建

```bash
# 后端测试（56 项）
cd backend && python -m pytest -q

# 前端回放模拟交易核心逻辑测试（9 项）
cd frontend && node --test tests/replayTrade.test.ts

# 前端类型检查 + 生产构建
cd frontend && npm run build
```

## 当前限制

- 公开行情接口可能因网络环境、频率限制或接口变更而失败；TradingVue 不可达时依次回退东方财富、CNBC，均失败时使用本地缓存或演示数据。
- 规则信号仅用于学习与复盘，不构成投资建议，不保证任何交易结果。
- 当前只适配 5 分钟周期与 `122.XAU`，如需其他品种或周期请修改 `.env` 并确认规则适配。
- 不包含实时行情推送、自动轮询与大模型点评。

## 版本管理

- Git 管理代码、PRD、测试与文档。
- `.env`、`data/`（SQLite 与行情缓存）、`exports/`、`node_modules/`、`dist/`、`.workbuddy/` 均已在 `.gitignore` 中忽略。

## 声明

本项目仅供学习与复盘，不构成投资建议，不保证任何交易结果。

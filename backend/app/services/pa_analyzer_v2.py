#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Al Brooks Price Action Analyzer (v2.0)

基于近一年（2025-12-22 ~ 2026-12-21）Al Brooks E-mini 5 分钟复盘归纳的
“背景 -> 结构 -> 信号 -> 入场/止损/目标 -> 情景概率”完整流水线。

相对 v1.0 的修复与新增：
  Phase 0（正确性）
    - find_swing_points: 去除未来函数，带 confirm_index、严格去重、最小间隔与 ATR 显著性
    - classify_bars: 统一 body_pct / close_pos 阈值，参数化
    - count_pullback_setups: 重写 H1/H2/L1/L2 状态机（回调腿 + 尝试计数 + 信号bar + 入场/止损/目标/失效）
    - detect_wedges: 前置趋势 + 三推 + 动量衰减 + 收敛 + 确认，区分 forming/confirmed 与 minor/major
    - market_cycle: 拆分为 higher_tf_trend 与 always_in，加入区间过滤
  Phase 1（核心 Brooks 结构）
    - detect_trading_range, detect_gap, detect_breakout/failed_breakout
    - compute_key_levels/磁点, detect_second_leg/measured_move
    - classify_day_type, build_scenarios
  Phase 2（形态扩展）
    - double top/bottom, MTR, climax/parabolic, triangle, head&shoulders
    - opening reversal / opening range, trending TR, tight channel, execution_style
  Phase 3（数据层）
    - 5/15/30/60 分钟与日线支持，SQLite bars 增量落库，多周期背景，Brooks 风格文字复盘

免责声明：本模块为启发式（heuristic）研究工具，输出不构成投资建议；
阈值需按品种/周期用样本外数据校准。
"""

import os
import sys
import json
import argparse
import sqlite3
import re
import math
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import numpy as np

try:
    from loguru import logger
except ImportError:  # pragma: no cover
    import logging
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logger = logging.getLogger(__name__)

try:
    import requests  # only used by EastMoneyFetcher / CLI, not by the workbench adapter
except ImportError:  # pragma: no cover
    requests = None  # type: ignore[assignment]


# ======================================================================
# 配置
# ======================================================================
@dataclass
class PAConfig:
    """所有阈值集中管理，便于按品种/周期做 walk-forward 校准。"""

    # K 线分类
    trend_body_pct: float = 0.50
    trend_close_pos: float = 0.70
    doji_body_pct: float = 0.25
    ema_fast: int = 20
    ema_slow: int = 50
    atr_period: int = 14

    # Swing 因果确认
    swing_window: int = 3
    min_swing_separation: int = 2
    min_swing_prominence_atr: float = 0.30

    # 交易区间 / 日类型
    tr_window: int = 20
    tr_min_overlap: float = 0.45
    tr_max_width_atr: float = 3.0
    tr_max_ema_slope_atr: float = 0.80
    tr_tight_width_atr: float = 1.50
    tr_require_failed_bo: bool = True

    # 形态容差
    double_top_tolerance_atr: float = 0.30
    wedge_min_pushes: int = 3
    wedge_max_span: int = 40
    wedge_min_convergence: float = 0.02

    # H/L 点数入场
    max_hl_attempts: int = 4
    hl_follow_through_bars: int = 3
    target_scalp_r: float = 1.0
    target_swing_r: float = 2.0

    # 关键位 / 磁点
    round_number_step: Optional[float] = None   # None = 自适应
    key_level_tolerance_atr: float = 0.25
    max_key_levels: int = 16
    pattern_lookback: int = 160

    # 执行
    tick_size: Optional[float] = None           # None = 按价格自适应
    session: str = "RTH"                        # RTH / ETH / ALL / A_SHARE

    # 数据层
    request_sleep: float = 0.30
    use_env_proxy: bool = True

    def effective_tick(self, price: float) -> float:
        if self.tick_size is not None:
            return float(self.tick_size)
        if price >= 1000:       # ES 等股指期货
            return 0.25
        if price >= 100:
            return 0.05
        return 0.01

    def effective_round_step(self, price: float) -> float:
        if self.round_number_step is not None:
            return float(self.round_number_step)
        if price >= 1000:
            return 50.0
        if price >= 100:
            return 10.0
        if price >= 10:
            return 1.0
        return 0.5


# ======================================================================
# 数据层：东方财富（日线 + 分钟线 + 常见标的映射）与本地 SQLite
# ======================================================================
class EastMoneyFetcher:
    KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    UT = "fa5fd1943c7b386f172d6893dbfba10b"

    # 东方财富 klt 代码
    KLT_MAP = {
        "1": "1", "3": "3", "5": "5", "15": "15", "30": "30", "60": "60",
        "101": "101", "102": "102", "103": "103",
        "daily": "101", "weekly": "102", "monthly": "103",
    }

    @staticmethod
    def _secid(ticker: str) -> str:
        """A 股 / ETF / 指数 / 北交所 / 港股 / 美股代码映射。

        兼容旧版纯 6 位代码：6/9 开头 -> 1.（沪），其余 -> 0.（深/北）。
        带后缀的代码（600519.SH / 000001.SZ / 430047.BJ / 00700.HK / AAPL.US）
        走精确映射。期货连续合约（如 ES）需外部数据源，这里给出明确提示。
        """
        t = ticker.strip().upper()
        if "." in t:
            code, suffix = t.rsplit(".", 1)
            if suffix in ("SH", "SSE"):
                return f"1.{code}"
            if suffix in ("SZ", "SZE", "BJ", "BSE"):
                return f"0.{code}"
            if suffix == "HK":
                return f"116.{code}"
            if suffix == "US":
                # 美股需要单独的市场代码，东方财富此接口不直接支持，明确告知
                raise ValueError(f"美股 {ticker} 不支持东方财富 A 股 K 线接口，请接入外部数据源")
        if t.startswith(("ES", "NQ", "CL", "GC")):
            raise ValueError(f"期货 {ticker} 不支持东方财富 A 股 K 线接口，请接入 CME/券商 5 分钟数据")
        if t.startswith(("6", "9")):
            return f"1.{t}"
        if t.startswith(("0", "3", "4", "8")):
            return f"0.{t}"
        return f"0.{t}"

    @classmethod
    def fetch_kline(
        cls,
        ticker: str,
        start_date: str,
        end_date: str,
        timeframe: str = "101",
        sleep_sec: float = 0.30,
        use_env_proxy: bool = True,
        max_retries: int = 3,
    ) -> pd.DataFrame:
        """拉取日线或分钟线；返回列 date/open/close/high/low/volume/change_pct。"""
        klt = cls.KLT_MAP.get(str(timeframe))
        if klt is None:
            raise ValueError(f"不支持的 timeframe: {timeframe}，可选 {sorted(cls.KLT_MAP)}")
        secid = cls._secid(ticker)
        params = {
            "secid": secid,
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            "klt": klt,
            "fqt": "1" if klt == "101" else "0",   # 分钟线通常不复权
            "beg": start_date,
            "end": end_date,
            "lmt": "100000" if klt != "101" else "1000",
            "ut": cls.UT,
        }
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Referer": "https://quote.eastmoney.com/",
        }
        proxies = None if use_env_proxy else {"http": None, "https": None}
        if sleep_sec > 0:
            time.sleep(sleep_sec)

        for attempt in range(max_retries):
            try:
                logger.info(f"Fetching {ticker} {timeframe} {start_date}~{end_date} (attempt {attempt+1})")
                resp = requests.get(cls.KLINE_URL, params=params, headers=headers,
                                    proxies=proxies, timeout=20)
                resp.raise_for_status()
                payload = resp.json().get("data")
                if not payload or not payload.get("klines"):
                    logger.warning(f"No kline data for {ticker} ({timeframe})")
                    return pd.DataFrame()
                rows = [k.split(",") for k in payload["klines"]]
                df = pd.DataFrame(rows, columns=[
                    "date", "open", "close", "high", "low", "volume",
                    "amount", "amplitude", "change_pct", "change_amt", "turnover",
                ])
                for col in ["open", "close", "high", "low", "volume", "change_pct"]:
                    df[col] = pd.to_numeric(df[col], errors="coerce")
                df["date"] = pd.to_datetime(df["date"]).dt.strftime(
                    "%Y-%m-%d %H:%M" if klt in ("1", "3", "5", "15", "30", "60") else "%Y-%m-%d"
                )
                return df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)
            except Exception as e:
                logger.warning(f"EastMoney attempt {attempt+1} failed: {e}")
                time.sleep(1.0 + attempt)
        logger.error(f"All {max_retries} attempts failed for {ticker}")
        return pd.DataFrame()

    @classmethod
    def fetch_daily_kline(cls, ticker: str, start_date: str, end_date: str, **kwargs) -> pd.DataFrame:
        return cls.fetch_kline(ticker, start_date, end_date, timeframe="101", **kwargs)


class BarStore:
    """统一 bars 表增量落库，供离线回测与分钟线缓存。"""

    @staticmethod
    def upsert(db_path: str, symbol: str, timeframe: str, df: pd.DataFrame,
               session_col: Optional[str] = None) -> int:
        if df.empty:
            return 0
        os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS bars (
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    datetime TEXT NOT NULL,
                    open REAL, high REAL, low REAL, close REAL, volume REAL,
                    session TEXT,
                    PRIMARY KEY (symbol, timeframe, datetime)
                )
            """)
            rows = []
            for _, r in df.iterrows():
                rows.append((
                    symbol, str(timeframe), str(r["date"]),
                    float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                    float(r.get("volume", 0) or 0),
                    str(r.get("session", session_col or "")),
                ))
            conn.executemany("""
                INSERT OR REPLACE INTO bars
                (symbol,timeframe,datetime,open,high,low,close,volume,session)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, rows)
            conn.commit()
            return len(rows)
        finally:
            conn.close()

    @staticmethod
    def load(db_path: str, symbol: str, timeframe: str,
             start_date: str = "", end_date: str = "") -> pd.DataFrame:
        if not os.path.exists(db_path):
            return pd.DataFrame()
        conn = sqlite3.connect(db_path)
        try:
            q = "SELECT datetime AS date,open,high,low,close,volume FROM bars WHERE symbol=? AND timeframe=?"
            args: List[Any] = [symbol, str(timeframe)]
            if start_date:
                q += " AND datetime>=?"
                args.append(start_date)
            if end_date:
                q += " AND datetime<=?"
                args.append(end_date)
            q += " ORDER BY datetime ASC"
            return pd.read_sql_query(q, conn, params=args)
        except Exception as e:
            logger.warning(f"BarStore.load failed: {e}")
            return pd.DataFrame()
        finally:
            conn.close()


def fetch_from_local_db(db_path: str, ticker: str, start_date: str, end_date: str,
                        timeframe: str = "101") -> pd.DataFrame:
    """兼容旧 stock_prices 表，并支持新 bars 表与分钟周期。"""
    if not os.path.exists(db_path):
        return pd.DataFrame()
    start_fmt = datetime.strptime(start_date, "%Y%m%d").strftime("%Y-%m-%d")
    end_fmt = datetime.strptime(end_date, "%Y%m%d").strftime("%Y-%m-%d")

    # 优先新 bars 表
    df = BarStore.load(db_path, ticker, timeframe, start_fmt, end_fmt + " 23:59:59")
    if not df.empty:
        logger.info(f"Loaded {len(df)} bars from bars table ({ticker},{timeframe})")
        return df

    # 回退旧 stock_prices 表（仅日线）
    try:
        conn = sqlite3.connect(db_path)
        query = """
            SELECT date, open, close, high, low, volume, change_pct
            FROM stock_prices
            WHERE ticker = ? AND date >= ? AND date <= ?
            ORDER BY date ASC
        """
        df = pd.read_sql_query(query, conn, params=(ticker, start_fmt, end_fmt))
        conn.close()
        if not df.empty:
            logger.info(f"Loaded {len(df)} rows from stock_prices for {ticker}")
        return df
    except Exception as e:
        logger.debug(f"stock_prices fallback skipped: {e}")
        return pd.DataFrame()


# ======================================================================
# 通用工具
# ======================================================================
def _f(x: Any, nd: int = 4) -> Optional[float]:
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return None
    try:
        return round(float(x), nd)
    except (TypeError, ValueError):
        return None


def _overlap_ratio(h1: np.ndarray, l1: np.ndarray, h2: np.ndarray, l2: np.ndarray) -> np.ndarray:
    ov = np.minimum(h1, h2) - np.maximum(l1, l2)
    denom = np.minimum(h1 - l1, h2 - l2)
    denom = np.where(denom <= 0, 1e-9, denom)
    return np.clip(ov / denom, 0.0, 1.0)


def _linreg_slope(vals: np.ndarray, x: Optional[np.ndarray] = None) -> float:
    """线性回归斜率；x 给定时以实际 bar 索引为横轴（单位：价格/bar）。"""
    if len(vals) < 2:
        return 0.0
    x = np.asarray(x, dtype=float) if x is not None else np.arange(len(vals), dtype=float)
    xm, ym = x.mean(), vals.mean()
    denom = ((x - xm) ** 2).sum()
    if denom <= 0:
        return 0.0
    return float(((x - xm) * (vals - ym)).sum() / denom)


def _session_of(dt_str: str, session_mode: str = "RTH") -> str:
    """粗略标记交易时段：A 股 / ES RTH。"""
    s = str(dt_str)
    if " " not in s:
        return "DAILY"
    hhmm = s.split(" ", 1)[1][:5]
    if session_mode == "A_SHARE":
        if "09:30" <= hhmm <= "11:30" or "13:00" <= hhmm <= "15:00":
            return "RTH"
        return "OTHER"
    if "09:30" <= hhmm <= "16:00":
        return "RTH"
    return "ETH"


# ======================================================================
# 主分析器
# ======================================================================
class AlBrooksPAAnalyzer:
    def __init__(self, df: pd.DataFrame, config: Optional[PAConfig] = None,
                 higher_tf_df: Optional[pd.DataFrame] = None):
        self.cfg = config or PAConfig()
        self.df = df.copy()
        if not self.df.empty:
            self.df = self.df.sort_values("date").reset_index(drop=True)
            self.df["session"] = self.df["date"].apply(
                lambda d: _session_of(d, self.cfg.session)
            )
            self._preprocess()
        else:
            self.higher_tf_trend = {"state": "unknown", "source": "none", "reason": "empty data"}
        self.higher_tf_df = higher_tf_df
        self._init_state()

    def _init_state(self):
        self.swing_highs: List[Dict[str, Any]] = []
        self.swing_lows: List[Dict[str, Any]] = []
        self.pending_swing_highs: List[Dict[str, Any]] = []
        self.pending_swing_lows: List[Dict[str, Any]] = []
        self.wedges: List[Dict[str, Any]] = []
        self.patterns: List[Dict[str, Any]] = []
        self.setups: List[Dict[str, Any]] = []
        self.breakouts: List[Dict[str, Any]] = []
        self.gaps: List[Dict[str, Any]] = []
        self.measured_moves: List[Dict[str, Any]] = []
        self.key_levels: List[Dict[str, Any]] = []
        self.trading_range: Dict[str, Any] = {}
        self.always_in_series: List[str] = []
        self.always_in: Dict[str, Any] = {}
        self.market_cycle: str = "Trading Range"
        self.day_type: Dict[str, Any] = {}
        self.scenarios: List[Dict[str, Any]] = []
        self.execution_style: Dict[str, Any] = {}
        self.warnings: List[str] = []

    # ------------------------------------------------------------------
    # 预处理
    # ------------------------------------------------------------------
    def _preprocess(self):
        c = self.cfg
        close = self.df["close"].astype(float)
        high = self.df["high"].astype(float)
        low = self.df["low"].astype(float)
        op = self.df["open"].astype(float)

        self.df["ema20"] = close.ewm(span=c.ema_fast, adjust=False).mean()
        self.df["ema50"] = close.ewm(span=c.ema_slow, adjust=False).mean()

        prev_close = close.shift(1)
        tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
        self.df["tr"] = tr
        self.df["atr"] = tr.ewm(alpha=1.0 / c.atr_period, adjust=False).mean().fillna(high - low)

        rng = (high - low).replace(0, 1e-9)
        self.df["range"] = high - low
        self.df["body"] = (close - op).abs()
        self.df["body_pct"] = self.df["body"] / rng
        self.df["close_pos"] = (close - low) / rng
        self.df["upper_tail"] = high - pd.concat([op, close], axis=1).max(axis=1)
        self.df["lower_tail"] = pd.concat([op, close], axis=1).min(axis=1) - low

        h, l = high.values, low.values
        ov = np.zeros(len(self.df))
        if len(self.df) > 1:
            ov[1:] = _overlap_ratio(h[1:], l[1:], h[:-1], l[:-1])
        self.df["overlap_ratio"] = ov
        self.df["overlap_ma"] = pd.Series(ov).rolling(c.tr_window, min_periods=3).mean().values

    # ------------------------------------------------------------------
    # Phase 0 ① K 线分类（阈值统一 + close_pos）
    # ------------------------------------------------------------------
    def classify_bars(self) -> pd.DataFrame:
        c = self.cfg
        types, descs = [], []
        for _, row in self.df.iterrows():
            bp = float(row["body_pct"])
            cp = float(row["close_pos"])
            bull = row["close"] > row["open"]
            if bp >= c.trend_body_pct and cp >= c.trend_close_pos and bull:
                t, d = "Bull Trend Bar", "Strong Buyers / Close near high"
            elif bp >= c.trend_body_pct and cp <= (1.0 - c.trend_close_pos) and not bull:
                t, d = "Bear Trend Bar", "Strong Sellers / Close near low"
            elif bp <= c.doji_body_pct:
                t, d = "Doji", "Indecision / Small body"
            else:
                t, d = "Trading Range Bar", "Two-sided / Neutral"
            types.append(t)
            descs.append(d)
        self.df["bar_type"] = types
        self.df["bar_desc"] = descs
        self.df["trend_bar_dir"] = np.where(
            self.df["bar_type"] == "Bull Trend Bar", 1,
            np.where(self.df["bar_type"] == "Bear Trend Bar", -1, 0)
        )
        return self.df[["date", "bar_type", "bar_desc"]]

    # ------------------------------------------------------------------
    # Phase 0 ② 因果 Swing 点（无未来函数 + 平台去重 + 显著性）
    # ------------------------------------------------------------------
    def find_swing_points(
        self,
        window: Optional[int] = None,
        min_separation: Optional[int] = None,
        min_prominence_atr: Optional[float] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """严格因果分形：

        候选 Swing High(i) = high[i] 严格大于左侧 window 根、且 >= 右侧 window 根。
        其 `confirm_index = i + window`（需等右侧 window 根走完才能确认）。
        输出 `confirmed` 列表仅包含 confirm_index <= 最后一根 bar 的点；
        未确认的放在 `pending_*`，实盘可用，回测不会偷看未来。
        """
        w = int(window or self.cfg.swing_window)
        sep = int(min_separation or self.cfg.min_swing_separation)
        prom = float(min_prominence_atr if min_prominence_atr is not None
                     else self.cfg.min_swing_prominence_atr)
        highs = self.df["high"].astype(float).values
        lows = self.df["low"].astype(float).values
        dates = self.df["date"].values
        atr = self.df["atr"].astype(float).values
        n = len(self.df)
        last = n - 1

        raw_h, raw_l = [], []
        for i in range(w, n - w):
            left_h = highs[i - w:i]
            right_h = highs[i + 1:i + w + 1]
            if np.all(highs[i] > left_h) and np.all(highs[i] >= right_h):
                left_min = lows[max(0, i - w):i + 1].min()
                right_min = lows[i:min(n, i + w + 1)].min()
                prominence = highs[i] - min(left_min, right_min)
                if prominence >= prom * atr[i]:
                    raw_h.append({"index": i, "date": str(dates[i]), "price": float(highs[i]),
                                  "confirm_index": i + w, "confirm_date": str(dates[min(last, i + w)]),
                                  "prominence": float(prominence)})
            left_l = lows[i - w:i]
            right_l = lows[i + 1:i + w + 1]
            if np.all(lows[i] < left_l) and np.all(lows[i] <= right_l):
                left_max = highs[max(0, i - w):i + 1].max()
                right_max = highs[i:min(n, i + w + 1)].max()
                prominence = max(left_max, right_max) - lows[i]
                if prominence >= prom * atr[i]:
                    raw_l.append({"index": i, "date": str(dates[i]), "price": float(lows[i]),
                                  "confirm_index": i + w, "confirm_date": str(dates[min(last, i + w)]),
                                  "prominence": float(prominence)})

        def _dedup(points: List[Dict[str, Any]], is_high: bool) -> List[Dict[str, Any]]:
            # 按 index 排序，合并同价平台与过近点，保留更极端者
            out: List[Dict[str, Any]] = []
            for p in sorted(points, key=lambda x: (x["index"], x["price"])):
                if out and (p["index"] - out[-1]["index"]) < sep:
                    better = (p["price"] > out[-1]["price"]) if is_high else (p["price"] < out[-1]["price"])
                    if better:
                        out[-1] = p
                    continue
                out.append(p)
            return out

        all_h = _dedup(raw_h, True)
        all_l = _dedup(raw_l, False)
        self.swing_highs = [p for p in all_h if p["confirm_index"] <= last]
        self.swing_lows = [p for p in all_l if p["confirm_index"] <= last]
        self.pending_swing_highs = [p for p in all_h if p["confirm_index"] > last]
        self.pending_swing_lows = [p for p in all_l if p["confirm_index"] > last]
        return self.swing_highs, self.swing_lows

    def _swing_structure(self, upto: int) -> Dict[str, Any]:
        """仅用 confirm_index <= upto 的 swing 推导结构。"""
        sh = [p for p in self.swing_highs if p["confirm_index"] <= upto]
        sl = [p for p in self.swing_lows if p["confirm_index"] <= upto]
        hh = len(sh) >= 2 and sh[-1]["price"] > sh[-2]["price"]
        hl = len(sl) >= 2 and sl[-1]["price"] > sl[-2]["price"]
        lh = len(sh) >= 2 and sh[-1]["price"] < sh[-2]["price"]
        ll = len(sl) >= 2 and sl[-1]["price"] < sl[-2]["price"]
        return {"hh": hh, "hl": hl, "lh": lh, "ll": ll,
                "swing_highs": sh, "swing_lows": sl}

    # ------------------------------------------------------------------
    # Phase 0 ③ H1/H2/L1/L2 状态机（重写）
    # ------------------------------------------------------------------
    def count_pullback_setups(self) -> List[Dict[str, Any]]:
        """Brooks 点数入场状态机（因果、无未来函数）。

        多头：
          - 背景：Always In Long / higher_tf bull，或 close > EMA20 且未破坏主要结构；
          - 回调开始：出现 lower high 或收盘跌破 EMA20，记录 pullback_low；
          - 回调延伸中允许持续创新低（不误判为失效）；
          - 尝试：回调未破坏前一个主要 swing low 时，向上突破前一根 bar 高点 = 一次尝试
            （H1/H2/H3/H4）；signal bar = i-1，buy stop = high[i-1]+tick，
            stop = max(low[i-1]-tick, pullback_low-tick)，目标 1R / 2R；
          - 失效：已有尝试后跌破此前回调低点 / 跌破前一个主要 swing low /
            连续两根强反向趋势 bar；价格创新高则结束回调并清零计数；
          - 不用 EMA 穿越清零。
        空头完全对称。
        """
        if self.df.empty:
            return []
        c = self.cfg
        df = self.df
        high, low, close = df["high"].values, df["low"].values, df["close"].values
        ema = df["ema20"].values
        atr = df["atr"].values
        dates = df["date"].values
        tdir = df["trend_bar_dir"].values
        bppct = df["body_pct"].values
        n = len(df)
        tick = c.effective_tick(float(close[-1]))

        h_sig = [0] * n
        l_sig = [0] * n
        setups: List[Dict[str, Any]] = []

        for side in ("long", "short"):
            is_long = side == "long"
            sign = 1 if is_long else -1
            attempt = 0
            in_pullback = False
            pullback_extreme = None
            trend_extreme = None
            active: Optional[Dict[str, Any]] = None
            last_attempt_bar = -10 ** 6
            last_failed = False
            major_swing_level = None

            for i in range(1, n):
                st = self._swing_structure(i)
                slist = st["swing_lows"] if is_long else st["swing_highs"]
                if len(slist) >= 2:
                    major_swing_level = slist[-2]["price"]   # 前一个主要 swing
                elif slist:
                    major_swing_level = slist[-1]["price"]

                # 趋势背景：Always In / 更高周期 / EMA 任一成立即可，EMA 不做唯一开关
                ai_now = self.always_in_series[i] if i < len(self.always_in_series) else "Neutral"
                htf_state = self.higher_tf_trend.get("state", "unknown")
                bias = (ai_now == ("Long" if is_long else "Short")
                        or htf_state == ("bull_trend" if is_long else "bear_trend")
                        or (close[i] > ema[i] if is_long else close[i] < ema[i]))
                broken_major = (major_swing_level is not None and
                                (low[i] < major_swing_level if is_long else high[i] > major_swing_level))
                if not bias or (broken_major and active is not None):
                    in_pullback, attempt, active = False, 0, None
                    pullback_extreme, last_failed = None, False
                    continue

                prev_extreme = pullback_extreme
                # 趋势极值：用最近 30 根滚动极值初始化，避免背景短暂失效时丢失趋势高点
                win = slice(max(0, i - 30), i + 1)
                if trend_extreme is None:
                    trend_extreme = float(high[win].max()) if is_long else float(low[win].min())
                new_trend_extreme = (high[i] > trend_extreme) if is_long else (low[i] < trend_extreme)
                if new_trend_extreme:
                    trend_extreme = high[i] if is_long else low[i]
                    if in_pullback:
                        # 创新高/新低 = 回调结束，趋势恢复（重置计数，进入新趋势腿）
                        in_pullback, attempt, active = False, 0, None
                        pullback_extreme, last_failed = None, False
                    else:
                        attempt, active = 0, None
                    continue

                # 回调开始
                if not in_pullback and (
                    (high[i] < high[i - 1] or close[i] < ema[i]) if is_long
                    else (low[i] > low[i - 1] or close[i] > ema[i])
                ):
                    in_pullback = True
                    pullback_extreme = low[i] if is_long else high[i]
                    attempt, active = 0, None

                # 回调延伸：更新极值，但不因延伸本身失效
                if in_pullback:
                    pullback_extreme = (min(pullback_extreme, low[i]) if is_long
                                        else max(pullback_extreme, high[i]))

                # 失效：已有尝试后跌破此前回调极值，或连续两根强反向趋势 bar
                breakdown_after_attempt = (
                    active is not None and prev_extreme is not None and
                    (low[i] < prev_extreme - 0.1 * atr[i] if is_long
                     else high[i] > prev_extreme + 0.1 * atr[i])
                )
                reverse_dir = -sign
                strong_reverse = (tdir[i] == reverse_dir and bppct[i] >= 0.70 and
                                  i > 0 and tdir[i - 1] == reverse_dir and bppct[i - 1] >= 0.60)
                if in_pullback and (breakdown_after_attempt or (active is not None and strong_reverse)):
                    in_pullback, attempt, active = False, 0, None
                    pullback_extreme, trend_extreme, last_failed = None, None, False
                    continue

                # 尝试突破前一根 bar 高点/低点
                attempt_ok = ((high[i] > high[i - 1] and close[i] >= close[i - 1]) if is_long
                              else (low[i] < low[i - 1] and close[i] <= close[i - 1]))
                if in_pullback and attempt_ok and attempt < c.max_hl_attempts \
                        and (i - last_attempt_bar) >= 2:
                    attempt += 1
                    last_attempt_bar = i
                    sig_idx = i - 1
                    if is_long:
                        entry = high[sig_idx] + tick
                        stop = min(max(low[sig_idx] - tick,
                                       (pullback_extreme - tick) if pullback_extreme else 0.0),
                                   entry - tick)
                        risk = max(entry - stop, tick)
                        inval = min(pullback_extreme if pullback_extreme else stop,
                                    major_swing_level if major_swing_level else 1e18)
                        targets = [
                            {"type": f"scalp_{c.target_scalp_r:g}R", "price": _f(entry + c.target_scalp_r * risk)},
                            {"type": f"swing_{c.target_swing_r:g}R", "price": _f(entry + c.target_swing_r * risk)},
                        ]
                    else:
                        entry = low[sig_idx] - tick
                        stop = max(min(high[sig_idx] + tick,
                                       (pullback_extreme + tick) if pullback_extreme else 1e18),
                                   entry + tick)
                        risk = max(stop - entry, tick)
                        inval = max(pullback_extreme if pullback_extreme else stop,
                                    major_swing_level if major_swing_level else -1e18)
                        targets = [
                            {"type": f"scalp_{c.target_scalp_r:g}R", "price": _f(entry - c.target_scalp_r * risk)},
                            {"type": f"swing_{c.target_swing_r:g}R", "price": _f(entry - c.target_swing_r * risk)},
                        ]
                    prev_failed = last_failed
                    last_failed = False
                    rec = {
                        "name": (f"H{attempt}" if is_long else f"L{attempt}"), "side": side,
                        "context": ("bull_trend_pullback" if is_long else "bear_trend_pullback"),
                        "signal_bar": sig_idx, "signal_date": str(dates[sig_idx]),
                        "trigger_bar": i, "trigger_date": str(dates[i]),
                        "entry_trigger": _f(entry), "stop": _f(stop), "risk": _f(risk),
                        ("pullback_low" if is_long else "pullback_high"): _f(pullback_extreme),
                        "invalidation": _f(inval),
                        "targets": targets, "rr": _f(c.target_swing_r),
                        "second_entry": prev_failed and attempt == 2,
                        "status": "pending",
                    }
                    setups.append(rec)
                    active = rec
                    (h_sig if is_long else l_sig)[i] = attempt

                # 跟进 active 状态
                if active:
                    entry = active["entry_trigger"]
                    stop = active["stop"]
                    hit = (high[i] >= entry if is_long else low[i] <= entry)
                    failed = (close[i] < stop if is_long else close[i] > stop)
                    if hit:
                        active["status"] = "triggered"
                        active["triggered_bar"] = i
                        scalp = entry + sign * c.target_scalp_r * risk if is_long else entry - c.target_scalp_r * risk
                        if (high[i] >= scalp) if is_long else (low[i] <= scalp):
                            active["status"] = "hit_scalp"
                        if i - active["trigger_bar"] > c.hl_follow_through_bars:
                            active = None
                    elif failed:
                        active["status"] = "failed"
                        last_failed = True
                        active = None

        df["h_setup"] = h_sig
        df["l_setup"] = l_sig
        self.setups = setups
        return setups

    # ------------------------------------------------------------------
    # Phase 1 ① 交易区间
    # ------------------------------------------------------------------
    def detect_trading_range(self, window: Optional[int] = None) -> Dict[str, Any]:
        c = self.cfg
        N = int(window or c.tr_window)
        if len(self.df) < max(8, N // 2):
            self.trading_range = {"is_trading_range": False, "reason": "insufficient_bars"}
            return self.trading_range
        df = self.df.tail(N)
        high, low = df["high"].values, df["low"].values
        atr = float(df["atr"].iloc[-1]) or 1e-9
        overlap = float(df["overlap_ratio"].iloc[1:].mean()) if len(df) > 1 else 0.0
        rh, rl = float(high.max()), float(low.min())
        width_atr = (rh - rl) / atr
        ema_slope_atr = (float(df["ema20"].iloc[-1]) - float(df["ema20"].iloc[0])) / atr

        # 区间内失败突破次数
        failed_bo = 0
        prior_h, prior_l = float(high[:max(3, N // 2)].max()), float(low[:max(3, N // 2)].min())
        in_range = True
        for k in range(max(3, N // 2), len(df)):
            cl = float(df["close"].iloc[k])
            if cl > prior_h + 0.1 * atr:
                in_range = False
            elif cl < prior_l - 0.1 * atr:
                in_range = False
            elif not in_range:
                # 1~3 根内收回区间 -> failed breakout
                if prior_l <= cl <= prior_h:
                    failed_bo += 1
                    in_range = True
                prior_h, prior_l = float(high[:k + 1].max()), float(low[:k + 1].min())
            else:
                prior_h, prior_l = max(prior_h, float(high[k])), min(prior_l, float(low[k]))

        tr_ok = (overlap >= c.tr_min_overlap and width_atr <= c.tr_max_width_atr
                 and abs(ema_slope_atr) <= c.tr_max_ema_slope_atr
                 and (failed_bo >= 1 or not c.tr_require_failed_bo or overlap >= 0.60))
        self.trading_range = {
            "is_trading_range": bool(tr_ok),
            "range_high": _f(rh), "range_low": _f(rl),
            "width": _f(rh - rl), "width_atr": _f(width_atr),
            "overlap_ratio": _f(overlap), "ema_slope_atr": _f(ema_slope_atr),
            "failed_breakouts": failed_bo,
            "style": "tight" if width_atr <= c.tr_tight_width_atr else "broad",
            "limit_order_bias": bool(tr_ok),
            "window": N,
            "reason": ("overlap=%.2f,width=%.2fATR,slope=%.2fATR,failed_bo=%d"
                       % (overlap, width_atr, ema_slope_atr, failed_bo)),
        }
        return self.trading_range

    # ------------------------------------------------------------------
    # Phase 1 ② 缺口
    # ------------------------------------------------------------------
    def detect_gaps(self) -> List[Dict[str, Any]]:
        if self.df.empty:
            return []
        df = self.df
        gaps: List[Dict[str, Any]] = []
        prev_h = prev_l = prev_c = None
        prev_date = ""
        for i in range(1, len(df)):
            row = df.iloc[i]
            cur_date = str(row["date"])[:10]
            new_session_day = cur_date != prev_date
            if new_session_day and prev_h is not None:
                gap_pct = row["open"] / prev_c - 1.0 if prev_c else 0.0
                true_up = row["open"] > prev_h
                true_down = row["open"] < prev_l
                if abs(gap_pct) >= 0.001 or true_up or true_down:
                    # 回补状态：后续是否触及前一日区间/前收
                    fill_idx = None
                    target = prev_c
                    for j in range(i, min(len(df), i + 20)):
                        r = df.iloc[j]
                        if (true_up or gap_pct > 0) and r["low"] <= target:
                            fill_idx = j
                            break
                        if (true_down or gap_pct < 0) and r["high"] >= target:
                            fill_idx = j
                            break
                    gaps.append({
                        "index": i, "date": str(row["date"]),
                        "direction": "gap_up" if gap_pct > 0 else "gap_down",
                        "type": "true_gap" if (true_up or true_down) else "small_gap",
                        "gap_pct": _f(gap_pct, 5),
                        "prev_close": _f(prev_c), "prev_high": _f(prev_h), "prev_low": _f(prev_l),
                        "open": _f(row["open"]),
                        "gap_edge": _f(prev_h if true_up else prev_l if true_down else prev_c),
                        "filled": fill_idx is not None,
                        "fill_index": fill_idx,
                        "status": "confirmed" if fill_idx is not None or i < len(df) - 3 else "open",
                    })
            elif not new_session_day and prev_c is not None:
                # 5 分钟连续 K 线之间的未回补价格空白
                if row["low"] > prev_h + 1e-6 or row["high"] < prev_l - 1e-6:
                    gaps.append({
                        "index": i, "date": str(row["date"]),
                        "direction": "gap_up" if row["low"] > prev_h else "gap_down",
                        "type": "intrabar_gap",
                        "gap_pct": _f(row["open"] / prev_c - 1.0, 5) if prev_c else None,
                        "prev_close": _f(prev_c), "prev_high": _f(prev_h), "prev_low": _f(prev_l),
                        "open": _f(row["open"]),
                        "gap_edge": _f(prev_h if row["low"] > prev_h else prev_l),
                        "filled": False, "fill_index": None, "status": "open",
                    })
            prev_h, prev_l, prev_c, prev_date = float(row["high"]), float(row["low"]), float(row["close"]), cur_date
        self.gaps = gaps
        return gaps

    # ------------------------------------------------------------------
    # Phase 1 ③ 突破 / 失败突破 / 陷阱
    # ------------------------------------------------------------------
    def detect_breakouts(self, lookback: int = 20) -> List[Dict[str, Any]]:
        if len(self.df) < lookback + 5:
            self.breakouts = []
            return []
        df = self.df
        high, low, close = df["high"].values, df["low"].values, df["close"].values
        atr = df["atr"].values
        breaks: List[Dict[str, Any]] = []
        for i in range(lookback, len(df)):
            base_h = float(high[i - lookback:i].max())
            base_l = float(low[i - lookback:i].min())
            side = None
            level = None
            if close[i] > base_h + 0.05 * atr[i]:
                side, level = "up", base_h
            elif close[i] < base_l - 0.05 * atr[i]:
                side, level = "down", base_l
            if side is None:
                continue
            # 已有未完结的同向突破不重复记录
            if breaks and breaks[-1]["status"] in ("confirmed", "failed_breakout", "pending") \
                    and breaks[-1]["side"] == side and (i - breaks[-1]["index"]) <= 5:
                continue
            rec: Dict[str, Any] = {
                "index": i, "date": str(df["date"].iloc[i]),
                "side": side, "level": _f(level), "close": _f(close[i]),
                "breakout_bar": i, "confirm_index": i + 1,
                "status": "pending", "follow_through": False,
                "failed_breakout": False, "trap": False,
            }
            # 下一根跟随 bar
            if i + 1 < len(df):
                follow = (close[i + 1] > close[i] if side == "up" else close[i + 1] < close[i])
                rec["follow_through"] = bool(follow)
                if follow:
                    rec["status"] = "confirmed"
                    rec["confirm_index"] = i + 1
            # 1~3 根内收回 -> 失败突破 / 多头陷阱或空头陷阱
            for k in range(i + 1, min(len(df), i + 4)):
                back = (close[k] < level if side == "up" else close[k] > level)
                if back:
                    rec["failed_breakout"] = True
                    rec["trap"] = True
                    rec["trap_type"] = "bull_trap" if side == "up" else "bear_trap"
                    rec["status"] = "failed_breakout"
                    rec["confirm_index"] = k
                    break
            breaks.append(rec)
        # 因果输出：已确认事件才进正式列表
        last = len(df) - 1
        self.breakouts = [b for b in breaks if b["confirm_index"] <= last]
        return self.breakouts

    # ------------------------------------------------------------------
    # Phase 0 ④ Always In 与两层市场状态
    # ------------------------------------------------------------------
    def compute_always_in(self) -> Dict[str, Any]:
        """bar-by-bar Always In（Long/Short/Neutral），与 higher_tf_trend 分离。"""
        c = self.cfg
        n = len(self.df)
        if n == 0:
            self.always_in_series = []
            self.always_in = {"state": "Neutral", "reason": "empty"}
            return self.always_in
        close = self.df["close"].values
        ema = self.df["ema20"].values
        series: List[str] = []
        for i in range(n):
            st = self._swing_structure(i)
            win = self.df.iloc[max(0, i - c.tr_window + 1): i + 1]
            ov = float(win["overlap_ratio"].iloc[1:].mean()) if len(win) > 1 else 0.0
            atr_i = float(self.df["atr"].iloc[i]) or 1e-9
            width_atr = (float(win["high"].max()) - float(win["low"].min())) / atr_i
            in_range = ov >= c.tr_min_overlap and width_atr <= c.tr_max_width_atr

            if in_range:
                state = "Neutral"
            elif (st["hh"] and st["hl"]) or (close[i] > ema[i] and not (st["lh"] and st["ll"])):
                state = "Long"
            elif (st["lh"] and st["ll"]) or (close[i] < ema[i] and not (st["hh"] and st["hl"])):
                state = "Short"
            else:
                state = "Neutral"
            series.append(state)
        self.always_in_series = series
        last = n - 1
        cur = series[last]
        since = last
        while since > 0 and series[since - 1] == cur:
            since -= 1
        st = self._swing_structure(last)
        tr = self.trading_range or {}
        self.always_in = {
            "state": cur,
            "since_bar": since,
            "since_date": str(self.df["date"].iloc[since]),
            "bars_in_state": last - since + 1,
            "reason": ("overlap=%.2f,width=%.2fATR,HH=%s,HL=%s,LH=%s,LL=%s,close_vs_ema20=%+.2fATR"
                       % (tr.get("overlap_ratio", 0), tr.get("width_atr", 0),
                          st["hh"], st["hl"], st["lh"], st["ll"],
                          (close[last] - ema[last]) / (float(self.df["atr"].iloc[last]) or 1e-9))),
            "trading_range_filter": bool(tr.get("is_trading_range", False)),
        }
        self.df["always_in"] = series
        return self.always_in

    def compute_higher_tf_trend(self) -> Dict[str, Any]:
        """更高周期趋势：优先使用传入的 higher_tf_df，否则用当前周期长窗代理。"""
        if self.higher_tf_df is not None and not self.higher_tf_df.empty:
            htf = AlBrooksPAAnalyzer(self.higher_tf_df.copy(),
                                     PAConfig(**{**asdict(self.cfg)}))
            htf.find_swing_points()
            htf.detect_trading_range(window=min(20, max(8, len(htf.df) // 4)))
            htf.compute_always_in()
            state = htf.always_in["state"]
            self.higher_tf_trend = {
                "state": {"Long": "bull_trend", "Short": "bear_trend", "Neutral": "trading_range"}.get(state, "unknown"),
                "source": "higher_tf_df", "detail": htf.always_in["reason"],
            }
            return self.higher_tf_trend

        # 同周期长窗代理（明确标注）
        n = len(self.df)
        if n < 30:
            self.higher_tf_trend = {"state": "unknown", "source": "same_tf_proxy", "reason": "insufficient_bars"}
            return self.higher_tf_trend
        long_w = min(n, 60)
        win = self.df.tail(long_w)
        slope = (float(win["ema50"].iloc[-1]) - float(win["ema50"].iloc[0])) / (float(win["atr"].iloc[-1]) or 1e-9)
        if slope > 0.6:
            state = "bull_trend"
        elif slope < -0.6:
            state = "bear_trend"
        else:
            state = "trading_range"
        self.higher_tf_trend = {
            "state": state, "source": "same_tf_proxy",
            "ema50_slope_atr": _f(slope),
            "reason": "无更高周期数据，用最近 %d 根 EMA50 斜率代理" % long_w,
        }
        return self.higher_tf_trend

    def compute_market_cycle(self) -> str:
        """兼容 v1.0 的 market_cycle 字符串，但由两层状态 + 区间过滤推导。"""
        ai = self.always_in.get("state", "Neutral")
        tr = self.trading_range or {}
        if tr.get("is_trading_range"):
            self.market_cycle = "Trading Range"
        elif ai == "Long":
            self.market_cycle = "Bull Channel / Bull Trend"
        elif ai == "Short":
            self.market_cycle = "Bear Channel / Bear Trend"
        else:
            self.market_cycle = "Trading Range"
        return self.market_cycle

    # ------------------------------------------------------------------
    # Phase 0 ⑤ 楔形（前置趋势 + 三推 + 动量衰减 + 收敛 + 确认）
    # ------------------------------------------------------------------
    def detect_wedges(self, swing_highs=None, swing_lows=None) -> List[Dict[str, Any]]:
        """Brooks 三推楔形（3 pushes + 前置趋势 + 动量衰减 + 收敛 + 反转确认）。

        Wedge Top: 前置上升 + 3 个递升 swing high + 后段涨幅 <= 前段 + 下沿抬升快于上沿
                   + 收盘跌破下方 swing low 且出现 Bear Trend Bar 才算 confirmed。
        Wedge Bottom 对称。
        强趋势中的楔形默认 minor_reversal，不直接给反向 entry。
        """
        c = self.cfg
        sh = swing_highs if swing_highs is not None else self.swing_highs
        sl = swing_lows if swing_lows is not None else self.swing_lows
        last = len(self.df) - 1
        atr = float(self.df["atr"].iloc[-1]) or 1e-9
        close = float(self.df["close"].iloc[-1])
        ema = float(self.df["ema20"].iloc[-1])
        wedges: List[Dict[str, Any]] = []

        # --- Wedge Bottom：前置下降 + 3 个递降低点 ---
        if len(sl) >= 3:
            for i in range(len(sl) - 2):
                p1, p2, p3 = sl[i], sl[i + 1], sl[i + 2]
                if not (p1["price"] > p2["price"] > p3["price"]):
                    continue
                span = p3["index"] - p1["index"]
                if span <= 0 or span > c.wedge_max_span or p3["confirm_index"] > last:
                    continue
                # 前置下降趋势
                prior_down = (i >= 1 and sl[i - 1]["price"] > p1["price"]) or (
                    p1["index"] >= 15 and
                    float(self.df["ema50"].iloc[p1["index"]]) < float(self.df["ema50"].iloc[max(0, p1["index"] - 15)])
                )
                if not prior_down:
                    continue
                d1, d2 = p1["price"] - p2["price"], p2["price"] - p3["price"]
                momentum_decay = (d1 > 0.2 * atr and d2 <= d1 * 1.05 and d2 > 0)
                highs_between = [h for h in sh if p1["index"] <= h["index"] <= p3["index"]]
                if len(highs_between) < 2:
                    continue
                slope_highs = _linreg_slope(np.array([h["price"] for h in highs_between]),
                                            np.array([h["index"] for h in highs_between]))
                slope_lows = _linreg_slope(np.array([p["price"] for p in [p1, p2, p3]]),
                                           np.array([p["index"] for p in [p1, p2, p3]]))
                eps = c.wedge_min_convergence * atr / max(1, span)
                converging = (slope_lows < 0 and slope_highs < 0 and
                              slope_highs >= slope_lows - eps)
                recent_sh = [h for h in sh if h["confirm_index"] <= p3["confirm_index"]]
                trigger = recent_sh[-1]["price"] if recent_sh else p1["price"]
                confirmed = (close > trigger and self.df["trend_bar_dir"].iloc[-1] == 1)
                strong_bull = self.higher_tf_trend.get("state") == "bull_trend"
                wedges.append({
                    "type": "Wedge Bottom (Bullish Reversal)",
                    "direction": "bullish",
                    "points": [p1, p2, p3],
                    "trigger_index": p3["index"], "trigger_date": p3["date"],
                    "confirm_index": last if confirmed else p3["confirm_index"],
                    "status": "confirmed" if confirmed else "forming",
                    "severity": "minor_reversal" if strong_bull else "major_reversal_candidate",
                    "momentum_decay": bool(momentum_decay),
                    "converging": bool(converging),
                    "prior_trend": "down",
                    "invalidation": _f(min(p["price"] for p in [p1, p2, p3]) - 0.1 * atr),
                    "trigger_level": _f(trigger),
                })

        # --- Wedge Top：前置上升 + 3 个递升高点 ---
        if len(sh) >= 3:
            for i in range(len(sh) - 2):
                p1, p2, p3 = sh[i], sh[i + 1], sh[i + 2]
                if not (p1["price"] < p2["price"] < p3["price"]):
                    continue
                span = p3["index"] - p1["index"]
                if span <= 0 or span > c.wedge_max_span or p3["confirm_index"] > last:
                    continue
                prior_up = (i >= 1 and sh[i - 1]["price"] < p1["price"]) or (
                    p1["index"] >= 15 and
                    float(self.df["ema50"].iloc[p1["index"]]) > float(self.df["ema50"].iloc[max(0, p1["index"] - 15)])
                )
                if not prior_up:
                    continue
                d1, d2 = p2["price"] - p1["price"], p3["price"] - p2["price"]
                momentum_decay = (d1 > 0.2 * atr and d2 <= d1 * 1.05 and d2 > 0)
                lows_between = [l for l in sl if p1["index"] <= l["index"] <= p3["index"]]
                if len(lows_between) < 2:
                    continue
                slope_highs = _linreg_slope(np.array([p["price"] for p in [p1, p2, p3]]),
                                            np.array([p["index"] for p in [p1, p2, p3]]))
                slope_lows = _linreg_slope(np.array([l["price"] for l in lows_between]),
                                           np.array([l["index"] for l in lows_between]))
                eps = c.wedge_min_convergence * atr / max(1, span)
                converging = (slope_highs > 0 and slope_lows > 0 and
                              slope_lows >= slope_highs - eps)
                recent_sl = [l for l in sl if l["confirm_index"] <= p3["confirm_index"]]
                trigger = recent_sl[-1]["price"] if recent_sl else p1["price"]
                confirmed = (close < trigger and self.df["trend_bar_dir"].iloc[-1] == -1)
                strong_bear = self.higher_tf_trend.get("state") == "bear_trend"
                parabolic = (abs(close - ema) > 2.5 * atr and
                             float(self.df["body_pct"].tail(5).mean()) >= 0.60)
                wedges.append({
                    "type": "Parabolic Wedge Top" if parabolic else "Wedge Top (Bearish Reversal)",
                    "direction": "bearish",
                    "parabolic": bool(parabolic),
                    "points": [p1, p2, p3],
                    "trigger_index": p3["index"], "trigger_date": p3["date"],
                    "confirm_index": last if confirmed else p3["confirm_index"],
                    "status": "confirmed" if confirmed else "forming",
                    "severity": "minor_reversal" if strong_bear else "major_reversal_candidate",
                    "momentum_decay": bool(momentum_decay),
                    "converging": bool(converging),
                    "prior_trend": "up",
                    "invalidation": _f(max(p["price"] for p in [p1, p2, p3]) + 0.1 * atr),
                    "trigger_level": _f(trigger),
                })

        # 过滤：必须同时满足动量衰减与收敛
        wedges = [w for w in wedges if w["momentum_decay"] and w["converging"]]
        self.wedges = wedges
        return wedges

    # ------------------------------------------------------------------
    # Phase 1 ④ 关键位 / 磁点 / 整数关口
    # ------------------------------------------------------------------
    def compute_key_levels(self) -> List[Dict[str, Any]]:
        c = self.cfg
        if self.df.empty:
            return []
        df = self.df
        last = len(df) - 1
        price = float(df["close"].iloc[last])
        atr = float(df["atr"].iloc[last]) or 1e-9
        step = c.effective_round_step(price)
        tol = c.key_level_tolerance_atr * atr

        raw: List[Tuple[float, str, int, str]] = []  # (price, type, base_strength, source)

        # 1) 前一日 / 前一周高低收
        days = sorted(set(str(d)[:10] for d in df["date"]))
        for d in days[-5:]:
            sub = df[df["date"].astype(str).str.startswith(d)]
            if sub.empty:
                continue
            tag = "prev_day" if d != days[-1] else "today"
            w = 3 if tag == "prev_day" else 2
            raw.append((float(sub["high"].max()), "previous_high", w, tag))
            raw.append((float(sub["low"].min()), "previous_low", w, tag))
            raw.append((float(sub["close"].iloc[-1]), "previous_close", 3, tag))
            raw.append((float(sub["open"].iloc[0]), "session_open", 3, tag))
        if len(days) >= 5:
            wk = df[df["date"].astype(str).str.startswith(tuple(days[-5:]))]
            raw.append((float(wk["high"].max()), "previous_week_high", 3, "prev_week"))
            raw.append((float(wk["low"].min()), "previous_week_low", 3, "prev_week"))

        # 2) 已确认 swing 高低
        for p in self.swing_highs[-8:]:
            raw.append((p["price"], "swing_high", 2, "confirmed_swing"))
        for p in self.swing_lows[-8:]:
            raw.append((p["price"], "swing_low", 2, "confirmed_swing"))

        # 3) EMA20 / EMA50
        raw.append((float(df["ema20"].iloc[last]), "ema20", 2, "moving_average"))
        raw.append((float(df["ema50"].iloc[last]), "ema50", 2, "moving_average"))

        # 4) 缺口边 / 开盘区间
        for g in self.gaps[-4:]:
            if g.get("gap_edge") is not None:
                raw.append((float(g["gap_edge"]), "gap_edge", 3, "gap"))
        if self.day_type.get("opening_range_high") is not None:
            raw.append((float(self.day_type["opening_range_high"]), "opening_range_high", 2, "opening_range"))
            raw.append((float(self.day_type["opening_range_low"]), "opening_range_low", 2, "opening_range"))

        # 5) 区间上下沿
        if self.trading_range.get("is_trading_range"):
            raw.append((float(self.trading_range["range_high"]), "range_high", 3, "trading_range"))
            raw.append((float(self.trading_range["range_low"]), "range_low", 3, "trading_range"))

        # 6) 测量移动目标
        for mm in self.measured_moves[-6:]:
            if mm.get("target") is not None:
                raw.append((float(mm["target"]), "measured_move", 3, mm.get("type", "mm")))

        # 7) 整数关口 / 磁点（自动网格，仅保留价格附近合理范围）
        lo, hi = float(df["low"].tail(60).min()), float(df["high"].tail(60).max())
        pad = 2 * atr
        k0 = math.floor((lo - pad) / step)
        k1 = math.ceil((hi + pad) / step)
        for k in range(k0, k1 + 1):
            raw.append((k * step, "round_number", 1, "magnet"))

        # 8) 按容差聚合并按汇合度打分
        clusters: List[Dict[str, Any]] = []
        for p, typ, base, src in sorted(raw, key=lambda x: x[0]):
            if clusters and abs(p - clusters[-1]["anchor"]) <= tol:
                cl = clusters[-1]
                cl["members"].append((p, typ, base, src))
                cl["anchor"] = float(np.mean([m[0] for m in cl["members"]]))
                cl["strength"] = max(cl["strength"], base)
            else:
                clusters.append({"anchor": p, "strength": base,
                                 "members": [(p, typ, base, src)]})

        # 触及次数与最近触及 bar
        highs, lows = df["high"].values, df["low"].values
        closes = df["close"].values
        levels: List[Dict[str, Any]] = []
        for cl in clusters:
            lvl = cl["anchor"]
            touches = int(((np.abs(highs - lvl) <= tol) | (np.abs(lows - lvl) <= tol)).sum())
            last_touch = int(np.where((np.abs(highs - lvl) <= tol) | (np.abs(lows - lvl) <= tol))[0].max()) \
                if touches else -1
            distinct = len({m[1] for m in cl["members"]})
            magnet = min(5, cl["strength"]
                         + (1 if distinct >= 2 else 0)
                         + (1 if touches >= 4 else 0)
                         + (1 if distinct >= 2 and abs(lvl - price) <= 2 * atr else 0))
            levels.append({
                "price": _f(lvl), "types": sorted(set(m[1] for m in cl["members"])),
                "sources": sorted(set(m[3] for m in cl["members"])),
                "strength": int(min(5, magnet)),
                "touches": touches,
                "last_touch_bar": last_touch,
                "distance_atr": _f((lvl - price) / atr, 2),
                "magnet_score": int(min(5, magnet)),
                "side": "resistance" if lvl > price else ("support" if lvl < price else "at_price"),
            })
        levels.sort(key=lambda x: (-x["magnet_score"], abs(x["distance_atr"] or 0)))
        self.key_levels = levels[:c.max_key_levels]
        return self.key_levels

    # ------------------------------------------------------------------
    # Phase 1 ⑤ 第二腿 / 测量移动
    # ------------------------------------------------------------------
    def detect_second_leg_and_mm(self) -> List[Dict[str, Any]]:
        c = self.cfg
        sh, sl = self.swing_highs, self.swing_lows
        last = len(self.df) - 1
        atr = float(self.df["atr"].iloc[-1]) or 1e-9
        mm: List[Dict[str, Any]] = []

        # 基于最近两个 swing low / high 的腿长投影
        # 多头第一腿：最近一对「先低后高」确认 swing；回调参考点为其后的 swing low
        for k in range(len(sl) - 1, -1, -1):
            after_h = [h for h in sh if h["index"] > sl[k]["index"]]
            if not after_h:
                continue
            leg_low, leg_high = sl[k], after_h[0]
            leg_len = leg_high["price"] - leg_low["price"]
            if leg_len <= 0.5 * atr:
                continue
            pulls = [x for x in sl if x["index"] > leg_high["index"]]
            pull = pulls[-1] if pulls else leg_high
            mm.append({
                "type": "bull_leg1_eq_leg2", "direction": "bullish",
                "leg1_low": _f(leg_low["price"]), "leg1_high": _f(leg_high["price"]),
                "leg1": _f(leg_len), "pullback_ref": _f(pull["price"]),
                "target": _f(pull["price"] + leg_len),
                "projection": "第二腿目标 = 回调低点 + 第一腿长度",
                "status": "reached" if float(self.df["high"].iloc[-1]) >= pull["price"] + leg_len else "projected",
                "confirm_index": pull["confirm_index"],
            })
            break
        # 空头第一腿：最近一对「先高后低」确认 swing
        for k in range(len(sh) - 1, -1, -1):
            after_l = [l for l in sl if l["index"] > sh[k]["index"]]
            if not after_l:
                continue
            leg_high, leg_low = sh[k], after_l[0]
            leg_len = leg_high["price"] - leg_low["price"]
            if leg_len <= 0.5 * atr:
                continue
            pulls = [x for x in sh if x["index"] > leg_low["index"]]
            pull = pulls[-1] if pulls else leg_low
            mm.append({
                "type": "bear_leg1_eq_leg2", "direction": "bearish",
                "leg1_high": _f(leg_high["price"]), "leg1_low": _f(leg_low["price"]),
                "leg1": _f(leg_len), "pullback_ref": _f(pull["price"]),
                "target": _f(pull["price"] - leg_len),
                "projection": "第二腿目标 = 回调高点 - 第一腿长度",
                "status": "reached" if float(self.df["low"].iloc[-1]) <= pull["price"] - leg_len else "projected",
                "confirm_index": pull["confirm_index"],
            })
            break

        # 双顶 / 双底与头肩的测量目标由 Phase 2 形态给出
        for p in self.patterns:
            if p.get("measured_target") is not None and p.get("status") == "confirmed":
                mm.append({
                    "type": p["name"] + "_mm", "direction": p["direction"],
                    "target": _f(p["measured_target"]),
                    "projection": p.get("mm_note", "形态高度投影"),
                    "status": "projected",
                    "confirm_index": p.get("confirm_index", last),
                })
        self.measured_moves = [m for m in mm if (m.get("confirm_index") or 0) <= last]
        return self.measured_moves

    # ------------------------------------------------------------------
    # Phase 2 ① 双顶 / 双底 / 三角形 / 头肩 / MTR / 高潮
    # ------------------------------------------------------------------
    def detect_double_tops_bottom(self) -> List[Dict[str, Any]]:
        c = self.cfg
        sh, sl = self.swing_highs, self.swing_lows
        atr = float(self.df["atr"].iloc[-1]) or 1e-9
        last = len(self.df) - 1
        out: List[Dict[str, Any]] = []
        tol = c.double_top_tolerance_atr * atr

        for i in range(len(sh) - 1):
            a, b = sh[i], sh[i + 1]
            if abs(a["price"] - b["price"]) > tol:
                continue
            neck = [l for l in sl if a["index"] < l["index"] < b["index"]]
            if not neck:
                continue
            neckline = min(x["price"] for x in neck)
            height = min(a["price"], b["price"]) - neckline
            if height < 0.5 * atr:
                continue
            after = self.df.iloc[b["confirm_index"]:]
            confirmed = False
            ci = b["confirm_index"]
            for k in range(len(after)):
                if float(after["close"].iloc[k]) < neckline:
                    confirmed = True
                    ci = b["confirm_index"] + k
                    break
            out.append({
                "name": "Double Top", "direction": "bearish",
                "points": [a, b], "neckline": _f(neckline),
                "measured_target": _f(neckline - height),
                "mm_note": "颈线 - 双顶高度",
                "status": "confirmed" if confirmed else "forming",
                "confirm_index": ci if confirmed else None,
                "invalidation": _f(max(a["price"], b["price"]) + 0.1 * atr),
            })
        for i in range(len(sl) - 1):
            a, b = sl[i], sl[i + 1]
            if abs(a["price"] - b["price"]) > tol:
                continue
            neck = [h for h in sh if a["index"] < h["index"] < b["index"]]
            if not neck:
                continue
            neckline = max(x["price"] for x in neck)
            height = neckline - max(a["price"], b["price"])
            if height < 0.5 * atr:
                continue
            after = self.df.iloc[b["confirm_index"]:]
            confirmed = False
            ci = b["confirm_index"]
            for k in range(len(after)):
                if float(after["close"].iloc[k]) > neckline:
                    confirmed = True
                    ci = b["confirm_index"] + k
                    break
            out.append({
                "name": "Double Bottom", "direction": "bullish",
                "points": [a, b], "neckline": _f(neckline),
                "measured_target": _f(neckline + height),
                "mm_note": "颈线 + 双底高度",
                "status": "confirmed" if confirmed else "forming",
                "confirm_index": ci if confirmed else None,
                "invalidation": _f(min(a["price"], b["price"]) - 0.1 * atr),
            })
        return out

    def detect_head_shoulders(self) -> List[Dict[str, Any]]:
        sh, sl = self.swing_highs, self.swing_lows
        atr = float(self.df["atr"].iloc[-1]) or 1e-9
        out: List[Dict[str, Any]] = []
        # 头肩顶：三顶，中间最高，两肩接近
        for i in range(len(sh) - 2):
            ls, head, rs = sh[i], sh[i + 1], sh[i + 2]
            if not (head["price"] > ls["price"] and head["price"] > rs["price"]):
                continue
            if abs(ls["price"] - rs["price"]) > 0.6 * atr:
                continue
            necks = [l for l in sl if ls["index"] < l["index"] < rs["index"]]
            if len(necks) < 2:
                continue
            neckline = min(x["price"] for x in necks)
            height = head["price"] - neckline
            if height < 0.8 * atr:
                continue
            after = self.df.iloc[rs["confirm_index"]:]
            confirmed = any(float(r["close"]) < neckline for _, r in after.iterrows())
            out.append({
                "name": "Head & Shoulders Top", "direction": "bearish",
                "neckline": _f(neckline), "measured_target": _f(neckline - height),
                "mm_note": "颈线 - 头顶到颈线高度",
                "status": "confirmed" if confirmed else "forming",
                "confirm_index": (rs["confirm_index"] if confirmed else None),
                "invalidation": _f(head["price"] + 0.1 * atr),
            })
        # 头肩底
        for i in range(len(sl) - 2):
            ls, head, rs = sl[i], sl[i + 1], sl[i + 2]
            if not (head["price"] < ls["price"] and head["price"] < rs["price"]):
                continue
            if abs(ls["price"] - rs["price"]) > 0.6 * atr:
                continue
            necks = [h for h in sh if ls["index"] < h["index"] < rs["index"]]
            if len(necks) < 2:
                continue
            neckline = max(x["price"] for x in necks)
            height = neckline - head["price"]
            if height < 0.8 * atr:
                continue
            after = self.df.iloc[rs["confirm_index"]:]
            confirmed = any(float(r["close"]) > neckline for _, r in after.iterrows())
            out.append({
                "name": "Head & Shoulders Bottom", "direction": "bullish",
                "neckline": _f(neckline), "measured_target": _f(neckline + height),
                "mm_note": "颈线 + 头底到颈线高度",
                "status": "confirmed" if confirmed else "forming",
                "confirm_index": (rs["confirm_index"] if confirmed else None),
                "invalidation": _f(head["price"] - 0.1 * atr),
            })
        return out

    def detect_triangles(self) -> List[Dict[str, Any]]:
        sh, sl = self.swing_highs, self.swing_lows
        atr = float(self.df["atr"].iloc[-1]) or 1e-9
        out: List[Dict[str, Any]] = []
        for i in range(max(0, len(sh) - 8), len(sh) - 1):
            for j in range(max(0, len(sl) - 8), len(sl) - 1):
                h1, h2 = sh[i], sh[i + 1]
                l1, l2 = sl[j], sl[j + 1]
                # 同步性：上下沿两对摆动点应大致处于同一时间窗
                if abs(h1["index"] - l1["index"]) > 6 or abs(h2["index"] - l2["index"]) > 6:
                    continue
                if not (h2["price"] < h1["price"] and l2["price"] > l1["price"]):
                    continue
                w1, w2 = h1["price"] - l1["price"], h2["price"] - l2["price"]
                if w1 <= 0.5 * atr or w2 <= 0.2 * atr or w2 > w1 * 0.95:
                    continue
                if h2["price"] <= l2["price"] + 0.2 * atr:
                    continue
                ci = max(h2["confirm_index"], l2["confirm_index"])
                break_dir, break_bar = None, None
                for k in range(ci, min(len(self.df), ci + 4)):
                    cl = float(self.df["close"].iloc[k])
                    if cl > h2["price"]:
                        break_dir, break_bar = "up", k
                        break
                    if cl < l2["price"]:
                        break_dir, break_bar = "down", k
                        break
                out.append({
                    "name": "Triangle / Wedge Consolidation", "direction": "neutral",
                    "upper": [h1, h2], "lower": [l1, l2],
                    "width_shrink": _f(1 - w2 / w1, 3),
                    "status": "confirmed" if break_dir else "forming",
                    "breakout": break_dir,
                    "confirm_index": break_bar,
                    "invalidation": _f(l2["price"] if break_dir == "up" else h2["price"]),
                })
        conf = [x for x in out if x["status"] == "confirmed"]
        form = [x for x in out if x["status"] == "forming"]
        return conf[-3:] + form[-1:]

    def detect_mtr(self) -> List[Dict[str, Any]]:
        """主要趋势反转（MTR）：前置趋势 + 趋势线破 + 更低高点/更高低点 + 反向确认。"""
        sh, sl = self.swing_highs, self.swing_lows
        last = len(self.df) - 1
        atr = float(self.df["atr"].iloc[-1]) or 1e-9
        out: List[Dict[str, Any]] = []
        if self.higher_tf_trend.get("state") == "bull_trend" and len(sh) >= 3 and len(sl) >= 2:
            # 牛市中的 MTR：跌破前一个上升趋势线（以最近低点连线外推）+ 出现 lower high
            h0, h1, h2 = sh[-3], sh[-2], sh[-1]
            if h0["price"] < h1["price"] and h2["price"] < h1["price"]:
                trendline_break = float(self.df["low"].iloc[-1]) < sl[-1]["price"] - 0.1 * atr
                confirmed = trendline_break and self.df["trend_bar_dir"].iloc[-1] == -1
                out.append({
                    "name": "Major Trend Reversal (Bear MTR)", "direction": "bearish",
                    "lower_high": _f(h2["price"]), "trendline_level": _f(sl[-1]["price"]),
                    "status": "confirmed" if confirmed else "forming",
                    "confirm_index": last if confirmed else None,
                    "invalidation": _f(h1["price"] + 0.1 * atr),
                    "note": "牛市中的更低高点 + 趋势线破；若假突破则回归 Always In Long",
                })
        if self.higher_tf_trend.get("state") == "bear_trend" and len(sl) >= 3 and len(sh) >= 2:
            l0, l1, l2 = sl[-3], sl[-2], sl[-1]
            if l0["price"] > l1["price"] and l2["price"] > l1["price"]:
                trendline_break = float(self.df["high"].iloc[-1]) > sh[-1]["price"] + 0.1 * atr
                confirmed = trendline_break and self.df["trend_bar_dir"].iloc[-1] == 1
                out.append({
                    "name": "Major Trend Reversal (Bull MTR)", "direction": "bullish",
                    "higher_low": _f(l2["price"]), "trendline_level": _f(sh[-1]["price"]),
                    "status": "confirmed" if confirmed else "forming",
                    "confirm_index": last if confirmed else None,
                    "invalidation": _f(l1["price"] - 0.1 * atr),
                    "note": "熊市中的更高低点 + 趋势线破",
                })
        return out

    def detect_climax_parabolic(self) -> List[Dict[str, Any]]:
        df = self.df
        if len(df) < 8:
            return []
        atr = float(df["atr"].iloc[-1]) or 1e-9
        ema = float(df["ema20"].iloc[-1])
        close = float(df["close"].iloc[-1])
        tail = df.tail(6)
        dirs = tail["trend_bar_dir"].values
        consec = 0
        for d in dirs[::-1]:
            if d == 0:
                break
            if consec == 0 or d == dirs[::-1][consec - 1]:
                consec += 1
            else:
                break
        body_avg = float(tail["body_pct"].mean())
        dist_ema = abs(close - ema) / atr
        # 加速：后半段实体均值 > 前半段
        accel = float(tail["body_pct"].iloc[-3:].mean()) > float(tail["body_pct"].iloc[:3].mean()) * 1.15
        score = (consec / 4.0) * 0.4 + min(1.0, body_avg) * 0.3 + min(1.0, dist_ema / 3.0) * 0.3
        if consec < 3 and not (dist_ema >= 2.5 and body_avg >= 0.55):
            return []
        risk = "high" if score >= 0.75 else ("medium" if score >= 0.55 else "low")
        return [{
            "name": "Climax / Parabolic Risk",
            "direction": "bullish" if close >= ema else "bearish",
            "consecutive_trend_bars": consec,
            "avg_body_pct": _f(body_avg, 3),
            "distance_from_ema20_atr": _f(dist_ema, 2),
            "accelerating": bool(accel),
            "risk_level": risk,
            "score": _f(score, 3),
            "note": "高潮是风险提示而非直接反向信号；等待反转确认",
        }]

    def detect_opening(self) -> Dict[str, Any]:
        """开盘区间与开盘反转。"""
        df = self.df
        if df.empty:
            return {}
        day = str(df["date"].iloc[-1])[:10]
        sub = df[df["date"].astype(str).str.startswith(day)]
        if len(sub) < 4:
            return {"opening_range_high": None, "opening_range_low": None,
                    "opening_reversal": None, "reason": "insufficient_session_bars"}
        n_open = min(3, len(sub) // 2)
        first = sub.iloc[:n_open]
        rest = sub.iloc[n_open:]
        or_h, or_l = float(first["high"].max()), float(first["low"].min())
        open_p, close_p = float(first["open"].iloc[0]), float(sub["close"].iloc[-1])
        first_dir = 1 if float(first["close"].iloc[-1]) > open_p else (-1 if float(first["close"].iloc[-1]) < open_p else 0)
        reversal = None
        if first_dir != 0:
            # 前 3 根急涨/急跌后反向收回开盘区间并收在另一侧
            retrace = (first_dir == 1 and close_p < open_p and float(rest["low"].min()) <= or_l) or \
                      (first_dir == -1 and close_p > open_p and float(rest["high"].max()) >= or_h)
            if retrace:
                reversal = "bearish_opening_reversal" if first_dir == 1 else "bullish_opening_reversal"
        return {
            "session_date": day,
            "opening_range_high": _f(or_h), "opening_range_low": _f(or_l),
            "opening_range_width": _f(or_h - or_l),
            "opening_bars": n_open,
            "opening_direction": "up" if first_dir > 0 else ("down" if first_dir < 0 else "flat"),
            "opening_reversal": reversal,
            "status": "confirmed" if reversal else "none",
        }

    def detect_trending_tr(self) -> Optional[Dict[str, Any]]:
        """趋势性交易区间：最近两个先后抬升/下移且不重叠的窄区间（TR1 -> 突破 -> TR2）。"""
        df = self.df
        if len(df) < 30:
            return None
        w = min(20, len(df) // 4)
        a, b = df.iloc[-2 * w:-w], df.iloc[-w:]
        atr = float(df["atr"].iloc[-1]) or 1e-9
        ov_a = float(a["overlap_ratio"].iloc[1:].mean())
        ov_b = float(b["overlap_ratio"].iloc[1:].mean())
        ah, al = float(a["high"].max()), float(a["low"].min())
        bh, bl = float(b["high"].max()), float(b["low"].min())
        if ov_a < 0.42 or ov_b < 0.42:
            return None
        if (ah - al) > 3.5 * atr or (bh - bl) > 3.5 * atr:
            return None
        c1, c2 = (ah + al) / 2, (bh + bl) / 2
        if abs(c2 - c1) < 0.8 * atr:
            return None
        # 台阶式：两个区间无价格重叠（抬升：bl > ah；下移：bh < al）
        if not (bl > ah or bh < al):
            return None
        return {
            "name": "Trending Trading Range",
            "direction": "up" if c2 > c1 else "down",
            "tr1_center": _f(c1), "tr2_center": _f(c2),
            "step_atr": _f((c2 - c1) / atr, 2),
            "status": "confirmed",
        }

    def detect_tight_channel(self) -> Optional[Dict[str, Any]]:
        df = self.df.tail(self.cfg.tr_window)
        if len(df) < 8:
            return None
        close = df["close"].values
        ema = df["ema20"].values
        atr = float(df["atr"].iloc[-1]) or 1e-9
        side = 1 if close[-1] > ema[-1] else -1
        on_right = float((side * (close - ema) >= -0.2 * atr).mean())
        pullback_max = float((side * (ema - df["low"].values)).max()) / atr
        if on_right >= 0.80 and pullback_max <= 1.5 and float(df["overlap_ratio"].mean()) < 0.55:
            return {
                "name": "Tight Bull Channel" if side > 0 else "Tight Bear Channel",
                "direction": "bullish" if side > 0 else "bearish",
                "bars_on_correct_side_pct": _f(on_right, 3),
                "max_pullback_atr": _f(pullback_max, 2),
                "note": "浅回撤、沿 EMA 推进；不逆势做反转",
            }
        return None

    # ------------------------------------------------------------------
    # Phase 1 ⑥ 日类型分类
    # ------------------------------------------------------------------
    def classify_day_type(self) -> Dict[str, Any]:
        df = self.df
        if df.empty:
            return {"type": "unknown", "confidence": 0.0}
        day = str(df["date"].iloc[-1])[:10]
        is_daily = " " not in str(df["date"].iloc[-1])
        sub = df[df["date"].astype(str).str.startswith(day)]
        if len(sub) < 6:
            sub = df.tail(min(len(df), 20))
            mode = "daily_proxy" if is_daily else "insufficient_session_bars"
        else:
            mode = "daily_proxy" if is_daily else "intraday_session"
        atr = float(sub["atr"].iloc[-1]) or 1e-9
        op = float(sub["open"].iloc[0])
        cl = float(sub["close"].iloc[-1])
        hi, lo = float(sub["high"].max()), float(sub["low"].min())
        n0 = min(6, max(3, len(sub) // 4))
        first = sub.iloc[:n0]
        spike_move = abs(float(first["close"].iloc[-1]) - op) / atr
        spike_dir = 1 if float(first["close"].iloc[-1]) > op else -1
        body_first = float(first["body_pct"].mean())
        net_move = (cl - op) / atr
        overlap = float(sub["overlap_ratio"].iloc[1:].mean())
        width_atr = (hi - lo) / atr
        # 主腿回撤深度
        if spike_dir > 0:
            main_leg = hi - op
            retrace = (hi - lo) / main_leg if main_leg > 0 else 1.0
            retrace_from_high = (hi - cl) / main_leg if main_leg > 0 else 1.0
        else:
            main_leg = op - lo
            retrace = (hi - lo) / main_leg if main_leg > 0 else 1.0
            retrace_from_high = (cl - lo) / main_leg if main_leg > 0 else 1.0
        ema_side = float((spike_dir * (sub["close"].values - sub["ema20"].values) >= 0).mean())
        opening = self.detect_opening()

        scores: Dict[str, float] = {
            "trend_day": 0.0, "spike_and_channel": 0.0, "trading_range_day": 0.0,
            "trending_tr": 0.0, "reversal_day": 0.0,
        }
        if spike_move >= 1.5 and body_first >= 0.50:
            scores["trend_day"] += 0.35
            scores["spike_and_channel"] += 0.35
        if abs(net_move) >= 1.5 and np.sign(net_move) == spike_dir:
            scores["trend_day"] += 0.35
            scores["spike_and_channel"] += 0.25
        if retrace_from_high <= 0.35 and ema_side >= 0.70:
            scores["trend_day"] += 0.25
            scores["spike_and_channel"] += 0.30
        if overlap >= 0.45 and width_atr <= 3.0:
            scores["trading_range_day"] += 0.55
        if self.trading_range.get("is_trading_range"):
            scores["trading_range_day"] += 0.30
        if self.detect_trending_tr():
            scores["trending_tr"] += 0.60
        if abs(net_move) >= 1.0 and np.sign(net_move) != spike_dir:
            scores["reversal_day"] += 0.55
        if opening.get("opening_reversal"):
            scores["reversal_day"] += 0.25

        best = max(scores, key=scores.get)
        conf = min(0.95, scores[best] / 1.15) if scores[best] > 0.15 else 0.20
        if best == "trading_range_day" and not (overlap >= 0.40 or self.trading_range.get("is_trading_range")):
            best, conf = "unknown", 0.30
        self.day_type = {
            "type": best, "confidence": _f(conf, 3),
            "session_date": day, "bars": len(sub), "mode": mode,
            "spike_atr": _f(spike_move, 2), "net_move_atr": _f(net_move, 2),
            "overlap_ratio": _f(overlap, 3), "width_atr": _f(width_atr, 2),
            "retrace_ratio": _f(retrace, 3), "ema_side_pct": _f(ema_side, 3),
            "scores": {k: _f(v, 3) for k, v in scores.items()},
            "opening_range_high": opening.get("opening_range_high"),
            "opening_range_low": opening.get("opening_range_low"),
            "opening_reversal": opening.get("opening_reversal"),
        }
        return self.day_type

    # ------------------------------------------------------------------
    # Phase 1 ⑦ 情景概率与执行方式
    # ------------------------------------------------------------------
    def build_scenarios(self) -> List[Dict[str, Any]]:
        tr = self.trading_range or {}
        ai = self.always_in.get("state", "Neutral")
        dt = self.day_type.get("type", "unknown")
        lvl = self.key_levels
        price = float(self.df["close"].iloc[-1]) if not self.df.empty else 0.0
        atr = float(self.df["atr"].iloc[-1]) if not self.df.empty else 1.0
        rh = tr.get("range_high") if tr.get("is_trading_range") else None
        rl = tr.get("range_low") if tr.get("is_trading_range") else None
        rh = rh if rh is not None else price + atr
        rl = rl if rl is not None else price - atr
        res = next((x["price"] for x in lvl if x["side"] == "resistance"), price + atr)
        sup = next((x["price"] for x in lvl if x["side"] == "support"), price - atr)

        if tr.get("is_trading_range") or dt == "trading_range_day":
            raw = [
                {"case": "primary", "probability": 0.55,
                 "thesis": "区间内限价单剥头皮；边界附近用 stop order 容易被扫",
                 "trigger": "触及区间上沿出现反向信号 bar 做空 / 下沿做多",
                 "invalid": "收盘突破区间边界并出现跟随 bar",
                 "target": rl if price > (rh + rl) / 2 else rh},
                {"case": "alternative", "probability": 0.30,
                 "thesis": "区间沿突破后走第二腿 / 测量移动",
                 "trigger": "收盘突破 %s 且跟随" % rh,
                 "invalid": "1~3 根内跌回区间（失败突破）",
                 "target": _f(float(rh) + (float(rh) - float(rl))) if rh and rl else _f(price + 2 * atr)},
                {"case": "tail", "probability": 0.15,
                 "thesis": "假突破陷阱后反向测试区间另一端",
                 "trigger": "突破后 1~3 根收盘跌回区间内",
                 "invalid": "突破后保持在区间外",
                 "target": rl if rh and rl else _f(price - 2 * atr)},
            ]
        elif ai == "Long" or self.higher_tf_trend.get("state") == "bull_trend":
            raw = [
                {"case": "primary", "probability": 0.50,
                 "thesis": "Always In Long，顺势回调买入 / 突破跟随",
                 "trigger": "回调后 H1/H2 突破 signal bar 高点",
                 "invalid": "跌破前一个主要 swing low 或出现 MTR 确认",
                 "target": res},
                {"case": "alternative", "probability": 0.30,
                 "thesis": "突破后进入第二腿 / 测量移动",
                 "trigger": "收盘突破 %s + 跟随" % res,
                 "invalid": "失败突破收回 %s 下方" % res,
                 "target": _f(float(res) + atr) if isinstance(res, (int, float)) else _f(price + 2 * atr)},
                {"case": "tail", "probability": 0.20,
                 "thesis": "高潮/楔形后的主要趋势反转",
                 "trigger": "趋势线破 + 更低高点 + 强空头趋势 bar",
                 "invalid": "重新站上趋势高点",
                 "target": sup},
            ]
        elif ai == "Short" or self.higher_tf_trend.get("state") == "bear_trend":
            raw = [
                {"case": "primary", "probability": 0.50,
                 "thesis": "Always In Short，顺势反弹做空 / 破位跟随",
                 "trigger": "反弹后 L1/L2 跌破 signal bar 低点",
                 "invalid": "站上前一个主要 swing high 或出现 Bull MTR",
                 "target": sup},
                {"case": "alternative", "probability": 0.30,
                 "thesis": "向下突破后第二腿 / 测量移动",
                 "trigger": "收盘跌破 %s + 跟随" % sup,
                 "invalid": "失败跌破收回 %s 上方" % sup,
                 "target": _f(float(sup) - atr) if isinstance(sup, (int, float)) else _f(price - 2 * atr)},
                {"case": "tail", "probability": 0.20,
                 "thesis": "空头高潮 / 楔形底反转",
                 "trigger": "趋势线破 + 更高低点 + 强多头趋势 bar",
                 "invalid": "再创新低并跟随",
                 "target": res},
            ]
        else:
            raw = [
                {"case": "primary", "probability": 0.45,
                 "thesis": "方向未定，先等 Always In 明确；区间内仅限价单",
                 "trigger": "关键位 %s / %s 出现拒绝 bar" % (res, sup),
                 "invalid": "收盘突破并跟随",
                 "target": sup if abs((sup or 0) - price) > abs((res or 0) - price) else res},
                {"case": "alternative", "probability": 0.35,
                 "thesis": "向上突破打开多头情景",
                 "trigger": "收盘站上 %s" % res,
                 "invalid": "失败突破回到区间",
                 "target": _f(float(res) + atr) if isinstance(res, (int, float)) else None},
                {"case": "tail", "probability": 0.20,
                 "thesis": "向下破位打开空头情景",
                 "trigger": "收盘跌破 %s" % sup,
                 "invalid": "失败跌破回到区间",
                 "target": _f(float(sup) - atr) if isinstance(sup, (int, float)) else None},
            ]
        total = sum(x["probability"] for x in raw)
        for x in raw:
            x["probability"] = round(x["probability"] / total, 3)
        self.scenarios = raw
        return raw

    def resolve_execution_style(self) -> Dict[str, Any]:
        tr = self.trading_range or {}
        dt = self.day_type.get("type", "unknown")
        climax = [p for p in self.patterns if p["name"].startswith("Climax") and p["risk_level"] == "high"]
        warnings: List[str] = []
        if self.cfg.session == "A_SHARE":
            warnings.append("A 股 T+1 与涨跌停限制：5 分钟日内止损/限价单不可直接照搬 ES")
        if dt == "trading_range_day" or tr.get("is_trading_range"):
            style, why = "limit_order_in_range", "区间日：边界限价单为主，突破需跟随确认"
            warnings.append("swing stop orders likely to fail inside range（区间内止损单易被扫）")
        elif climax:
            style, why = "scalp_only_or_wait", "高潮/抛物线风险高：不做逆势，等待确认或仅顺势剥头皮"
            warnings.append("climax risk high: avoid counter-trend entries without confirmation")
        elif self.always_in.get("state") in ("Long", "Short"):
            style, why = "stop_order_with_follow_through", "趋势/Always In 明确：H1/H2 或 L1/L2 突破入场 + 跟随"
        else:
            style, why = "wait_for_confirmation", "方向未定：等待关键位拒绝或突破确认"
        if self.detect_trending_tr():
            warnings.append("trending trading range: 节奏为区间，别按单边趋势持有")
        self.execution_style = {"style": style, "reason": why, "warnings": warnings}
        self.warnings = warnings
        return self.execution_style

    # ------------------------------------------------------------------
    # Brooks 风格文字复盘
    # ------------------------------------------------------------------
    def render_report(self, ticker: str = "") -> str:
        if self.df.empty:
            return "无数据可生成复盘。"
        last = self.df.iloc[-1]
        lines = [
            f"# Brooks 风格复盘摘要 — {ticker or '未指定标的'} ({last['date']})",
            "",
            f"- **更高周期背景**：{self.higher_tf_trend.get('state', 'unknown')} "
            f"（来源：{self.higher_tf_trend.get('source', 'none')}）",
            f"- **Always In（当前周期）**：{self.always_in.get('state', 'Neutral')} "
            f"（已持续 {self.always_in.get('bars_in_state', 0)} 根；{self.always_in.get('reason', '')}）",
            f"- **日类型**：{self.day_type.get('type', 'unknown')} "
            f"（置信度 {self.day_type.get('confidence', 0)}，"
            f"开盘冲动 {self.day_type.get('spike_atr', 0)} ATR，净位移 {self.day_type.get('net_move_atr', 0)} ATR，"
            f"重叠率 {self.day_type.get('overlap_ratio', 0)}）",
            f"- **交易区间**：{'是' if self.trading_range.get('is_trading_range') else '否'}"
            + (f"，{self.trading_range.get('range_low')} ~ {self.trading_range.get('range_high')}"
               f"（{self.trading_range.get('width_atr')} ATR，{self.trading_range.get('style')}）"
               if self.trading_range.get('is_trading_range') else ""),
            "",
            "## 关键位 / 磁点（按汇合度排序）",
        ]
        for lv in self.key_levels[:8]:
            lines.append(f"- {lv['price']} — {', '.join(lv['types'])} "
                         f"（{lv['side']}，强度 {lv['strength']}/5，触及 {lv['touches']} 次）")
        lines.append("")
        lines.append("## 形态与结构")
        confirmed = [p for p in self.patterns if p.get("status") == "confirmed"]
        forming = [p for p in self.patterns if p.get("status") == "forming"]
        def _uniq_recent(items, limit=3):
            seen, out = set(), []
            for p in reversed(items):
                if p["name"] not in seen:
                    seen.add(p["name"])
                    out.append(p["name"])
                    if len(out) >= limit:
                        break
            return "、".join(reversed(out)) or "无"
        lines.append("- 已确认（最近）：" + _uniq_recent(confirmed))
        lines.append("- 形成中（最近）：" + _uniq_recent(forming))
        w_c = [w for w in self.wedges if w["status"] == "confirmed"]
        w_f = [w for w in self.wedges if w["status"] == "forming"]
        lines.append(f"- 楔形：已确认 {len(w_c)} 个，形成中 {len(w_f)} 个"
                     + (f"（{w_c[0]['severity']}）" if w_c else ""))
        near_setups = [s for s in self.setups if s["trigger_bar"] >= len(self.df) - 5]
        lines.append("- 近期 H/L 点数入场：" + (
            "、".join(f"{s['name']}@{s['entry_trigger']} 止损 {s['stop']}" for s in near_setups[-4:])
            if near_setups else "无"))
        lines.append("")
        lines.append("## 情景（heuristic，非统计校准）")
        for sc in self.scenarios:
            lines.append(f"- **{sc['case']} ({sc['probability']:.0%})**：{sc['thesis']}；"
                         f"触发：{sc['trigger']}；失效：{sc['invalid']}；目标：{sc['target']}")
        lines.append("")
        lines.append(f"## 执行方式\n- {self.execution_style.get('style')}：{self.execution_style.get('reason')}")
        for w in self.warnings:
            lines.append(f"- ⚠ {w}")
        lines.append("\n> 免责声明：以上为启发式规则输出，仅供研究，不构成投资建议。")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 总入口
    # ------------------------------------------------------------------
    def run_analysis(self, include_preview: bool = True) -> dict:
        if self.df.empty:
            return {"error": "Empty dataframe"}

        # Phase 0
        self.classify_bars()
        self.find_swing_points()
        self.compute_higher_tf_trend()
        self.detect_trading_range()
        self.compute_always_in()
        self.compute_market_cycle()
        self.detect_wedges()

        # Phase 2 形态（measured_move 依赖 patterns，故先于 key_levels）
        self.detect_opening()
        lookback = max(60, len(self.df) - getattr(self.cfg, "pattern_lookback", 160))
        _sh_all, _sl_all = self.swing_highs, self.swing_lows
        self.swing_highs = [p for p in _sh_all if p["index"] >= lookback]
        self.swing_lows = [p for p in _sl_all if p["index"] >= lookback]
        self.patterns = []
        self.patterns += self.detect_double_tops_bottom()
        self.patterns += self.detect_head_shoulders()
        self.patterns += self.detect_triangles()
        self.patterns += self.detect_mtr()
        self.patterns += self.detect_climax_parabolic()
        ttr = self.detect_trending_tr()
        if ttr:
            self.patterns.append(ttr)
        tc = self.detect_tight_channel()
        if tc:
            self.patterns.append(tc)
        self.swing_highs, self.swing_lows = _sh_all, _sl_all
        self.patterns = [p for p in self.patterns
                         if p.get("confirm_index") is None or p["confirm_index"] <= len(self.df) - 1]

        # Phase 1 结构
        self.count_pullback_setups()
        self.detect_gaps()
        self.detect_breakouts()
        self.detect_second_leg_and_mm()
        self.classify_day_type()
        self.compute_key_levels()
        self.build_scenarios()
        self.resolve_execution_style()

        last_idx = len(self.df) - 1
        last_row = self.df.iloc[last_idx]
        active_setups = []
        for offset in range(3):
            idx = last_idx - offset
            if idx < 0:
                continue
            row = self.df.iloc[idx]
            if row["h_setup"] > 0:
                active_setups.append({"date": str(row["date"]), "bar_index": int(idx),
                                      "setup": f"H{int(row['h_setup'])}",
                                      "description": "Bull trend pullback entry trigger"})
            if row["l_setup"] > 0:
                active_setups.append({"date": str(row["date"]), "bar_index": int(idx),
                                      "setup": f"L{int(row['l_setup'])}",
                                      "description": "Bear trend pullback entry trigger"})

        preview_cols = ["date", "open", "high", "low", "close", "ema20", "atr",
                        "body_pct", "close_pos", "overlap_ratio", "bar_type",
                        "always_in", "h_setup", "l_setup"]
        result = {
            "version": "2.0",
            "ticker": "",
            "analysis_date": datetime.now().strftime("%Y-%m-%d"),
            # 向后兼容字段
            "market_cycle": self.market_cycle,
            "latest_price": {
                "date": str(last_row["date"]),
                "open": _f(last_row["open"]), "high": _f(last_row["high"]),
                "low": _f(last_row["low"]), "close": _f(last_row["close"]),
                "volume": _f(last_row.get("volume", 0)), "ema20": _f(last_row["ema20"]),
            },
            "active_setups": active_setups,
            "swing_highs": self.swing_highs[-10:],
            "swing_lows": self.swing_lows[-10:],
            "pending_swing_highs": self.pending_swing_highs[-3:],
            "pending_swing_lows": self.pending_swing_lows[-3:],
            "wedges": self.wedges[-5:],
            # v2.0 新增
            "context": {
                "higher_tf_trend": self.higher_tf_trend,
                "always_in": self.always_in,
                "day_type": self.day_type,
                "market_cycle": self.market_cycle,
                "timeframe": getattr(self, "timeframe", "unknown"),
            },
            "higher_tf_trend": self.higher_tf_trend,
            "always_in": self.always_in,
            "day_type": self.day_type,
            "trading_range": self.trading_range,
            "key_levels": self.key_levels,
            "gaps": self.gaps[-12:],
            "breakouts": self.breakouts[-20:],
            "measured_moves": self.measured_moves[-12:],
            "patterns": sorted(
                self.patterns,
                key=lambda p: (p.get("status") == "confirmed",
                               p.get("confirm_index") or -1,
                               p["name"].startswith("Triangle")),
                reverse=True,
            )[:15],
            "setups": self.setups[-20:],
            "scenarios": self.scenarios,
            "execution_style": self.execution_style,
            "warnings": self.warnings,
            "heuristic_note": "heuristic, not statistical calibration; 仅供研究，不构成投资建议",
            "config": asdict(self.cfg),
            "report_text": self.render_report(),
        }
        if include_preview:
            result["data_preview"] = self.df[preview_cols].tail(120).to_dict("records")
        return result


# ======================================================================
# CLI
# ======================================================================
def main():
    parser = argparse.ArgumentParser(description="Al Brooks Price Action Analyzer v2.0")
    parser.add_argument("--ticker", type=str, required=True, help="标的代码，如 600519 / 510300 / 000001.SZ")
    parser.add_argument("--timeframe", type=str, default="101",
                        help="K 线周期：101=日线, 5/15/30/60=分钟")
    parser.add_argument("--start-date", type=str, default="", help="开始日期 YYYYMMDD（默认近 240 天）")
    parser.add_argument("--end-date", type=str, default="", help="结束日期 YYYYMMDD（默认今天）")
    parser.add_argument("--db-path", type=str, default="data/signal_flux.db", help="本地 SQLite 路径")
    parser.add_argument("--cache", action="store_true", help="把拉取的数据增量写入 bars 表")
    parser.add_argument("--no-fetch", action="store_true", help="只从本地数据库读取")
    parser.add_argument("--higher-tf", action="store_true", help="同时拉取日线作为更高周期背景（仅分钟线有效）")
    parser.add_argument("--session", type=str, default="RTH", help="RTH / ETH / A_SHARE")
    parser.add_argument("--report", type=str, default="", help="额外导出 Brooks 风格文字复盘 .md")
    parser.add_argument("--output", type=str, default="scratch/pa_result.json", help="输出 JSON 路径")
    args = parser.parse_args()

    end_dt = datetime.now()
    end_str = args.end_date or end_dt.strftime("%Y%m%d")
    start_str = args.start_date or (end_dt - timedelta(
        days=240 if args.timeframe == "101" else 30)).strftime("%Y%m%d")

    ticker = args.ticker.strip()
    clean_ticker = re.sub(r"\.(SH|SZ|HK|US|BJ)$", "", ticker, flags=re.IGNORECASE)
    cfg = PAConfig(session=args.session)
    fetch_kwargs = dict(sleep_sec=cfg.request_sleep, use_env_proxy=cfg.use_env_proxy)
    htf_df = None

    if args.no_fetch:
        df = fetch_from_local_db(args.db_path, ticker, start_str, end_str, args.timeframe)
        if df.empty:
            df = fetch_from_local_db(args.db_path, clean_ticker, start_str, end_str, args.timeframe)
        if args.higher_tf:
            htf_df = fetch_from_local_db(args.db_path, ticker, start_str, end_str, "101")
    else:
        try:
            df = EastMoneyFetcher.fetch_kline(ticker, start_str, end_str, args.timeframe, **fetch_kwargs)
        except ValueError as e:
            logger.warning(str(e))
            df = pd.DataFrame()
        if df.empty:
            df = fetch_from_local_db(args.db_path, ticker, start_str, end_str, args.timeframe)
        if args.cache and not df.empty:
            BarStore.upsert(args.db_path, ticker, args.timeframe, df)
        if args.higher_tf and args.timeframe != "101":
            try:
                htf_df = EastMoneyFetcher.fetch_daily_kline(ticker, start_str, end_str, **fetch_kwargs)
                if args.cache and not htf_df.empty:
                    BarStore.upsert(args.db_path, ticker, "101", htf_df)
            except ValueError:
                htf_df = None

    if df.empty:
        logger.error(f"Failed to fetch any price history for ticker: {ticker}")
        sys.exit(1)

    analyzer = AlBrooksPAAnalyzer(df, config=cfg, higher_tf_df=htf_df)
    analyzer.timeframe = args.timeframe
    result = analyzer.run_analysis()
    result["ticker"] = ticker

    out_dir = os.path.dirname(os.path.abspath(args.output))
    os.makedirs(out_dir, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            f.write(result["report_text"])
    logger.info(f"Analyzed {ticker} ({args.timeframe}, {len(df)} bars) -> {args.output}")


if __name__ == "__main__":
    main()

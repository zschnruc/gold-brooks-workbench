import {
  PauseIcon,
  PlayIcon,
  SkipBackIcon,
  SkipForwardIcon,
  StepBackIcon,
  StepForwardIcon,
} from "./Icons";
import { fmtClock, fmtPercent, fmtPrice, fmtShort } from "../lib/format";
import type { ReplayTradeSummary, TradeDirection } from "../lib/replayTrade";
import type { Bar } from "../types";

const SPEEDS = [0.5, 1, 2, 4, 8];

interface Props {
  active: boolean;
  playing: boolean;
  index: number;
  total: number;
  speed: number;
  currentBar: Bar | null;
  prevBar: Bar | null;
  clickedBar: Bar | null;
  tradeSummary?: ReplayTradeSummary | null;
  onStart: () => void;
  onStartFromBar: () => void;
  onExit: () => void;
  onTogglePlay: () => void;
  onStep: (delta: number) => void;
  onSeek: (index: number) => void;
  onSpeed: (speed: number) => void;
  onOpenTrade: (direction: TradeDirection) => void;
}

export default function ReplayBar({
  active,
  playing,
  index,
  total,
  speed,
  currentBar,
  prevBar,
  clickedBar,
  tradeSummary,
  onStart,
  onStartFromBar,
  onExit,
  onTogglePlay,
  onStep,
  onSeek,
  onSpeed,
  onOpenTrade,
}: Props) {
  if (!active) {
    return (
      <div className="replay-bar replay-idle">
        <button type="button" className="replay-start" onClick={onStart} disabled={total === 0} title="从第一根 K 线开始逐根回放">
          <PlayIcon size={13} /> 逐根回放
        </button>
        {clickedBar && (
          <button
            type="button"
            className="replay-start replay-from-bar"
            onClick={onStartFromBar}
            title="保留此前所有 K 线，从点击选中的这根开始逐根回放"
          >
            <PlayIcon size={12} /> 从 {fmtShort(clickedBar.ts)} 回放
          </button>
        )}
        <span className="replay-idle-divider" />
        <div className="replay-trade-actions" role="group" aria-label="模拟开仓">
          <button
            type="button"
            className="replay-trade-btn long"
            onClick={() => onOpenTrade("long")}
            disabled={total === 0}
            title="模拟做多：自动开启逐根回放（优先从选中的 K 线），并设定止损与止盈"
          >
            做多
          </button>
          <button
            type="button"
            className="replay-trade-btn short"
            onClick={() => onOpenTrade("short")}
            disabled={total === 0}
            title="模拟做空：自动开启逐根回放（优先从选中的 K 线），并设定止损与止盈"
          >
            做空
          </button>
        </div>
        <span className="replay-idle-hint">
          点击图表任意 K 线可从该根开始逐根回放；点「做多 / 做空」自动进入回放并模拟开仓、设止损止盈 · ← / → 单步，空格播放/暂停
        </span>
      </div>
    );
  }

  const atEnd = total > 0 && index >= total - 1;
  const pct = total > 1 ? (index / (total - 1)) * 100 : 100;
  const delta = currentBar && prevBar ? currentBar.close - prevBar.close : null;
  const pctChange = delta !== null && prevBar && prevBar.close > 0 ? delta / prevBar.close : null;
  const up = (delta ?? 0) >= 0;

  return (
    <div className="replay-bar replay-active">
      <span className="replay-tag" title="点击图表任意 K 线可从该根开始逐根回放，保留此前所有 K 线">
        <i /> 回放中
      </span>
      <div className="replay-trade-actions" role="group" aria-label="模拟开仓">
        <button
          type="button"
          className="replay-trade-btn long"
          onClick={() => onOpenTrade("long")}
          disabled={!currentBar}
          title="在当前回放 K 线模拟做多，可设止损与止盈"
        >
          做多
        </button>
        <button
          type="button"
          className="replay-trade-btn short"
          onClick={() => onOpenTrade("short")}
          disabled={!currentBar}
          title="在当前回放 K 线模拟做空，可设止损与止盈"
        >
          做空
        </button>
      </div>
      {tradeSummary && tradeSummary.total > 0 && (
        <span
          className={`replay-trade-pnl ${tradeSummary.total_pnl_r >= 0 ? "up" : "down"}`}
          title={`模拟交易 ${tradeSummary.total} 笔 · 已平仓 ${tradeSummary.closed} 笔 · 持仓 ${tradeSummary.open} 笔 · 胜率 ${tradeSummary.win_rate === null ? "—" : fmtPercent(tradeSummary.win_rate)} · 详见右侧「模拟交易」`}
        >
          {tradeSummary.total_pnl_r >= 0 ? "+" : ""}
          {tradeSummary.total_pnl_r.toFixed(2)}R
          {tradeSummary.open > 0 ? ` · ${tradeSummary.open} 持仓` : ""}
        </span>
      )}
      <div className="replay-transport" role="group" aria-label="回放控制">
        <button type="button" className="replay-btn" onClick={() => onSeek(0)} disabled={index <= 0} title="回到第一根">
          <SkipBackIcon size={14} />
        </button>
        <button type="button" className="replay-btn" onClick={() => onStep(-1)} disabled={index <= 0} title="上一根（←）">
          <StepBackIcon size={14} />
        </button>
        <button
          type="button"
          className="replay-btn replay-play"
          onClick={onTogglePlay}
          title={playing ? "暂停（空格）" : atEnd ? "从头重播（空格）" : "播放（空格）"}
        >
          {playing ? <PauseIcon size={15} /> : <PlayIcon size={15} />}
        </button>
        <button type="button" className="replay-btn" onClick={() => onStep(1)} disabled={atEnd} title="下一根（→）">
          <StepForwardIcon size={14} />
        </button>
        <button type="button" className="replay-btn" onClick={() => onSeek(total - 1)} disabled={atEnd} title="跳到最后一根">
          <SkipForwardIcon size={14} />
        </button>
      </div>

      <label className="replay-speed" title="回放速度（每根间隔 = 600ms / 速度）">
        <span>速度</span>
        <select value={speed} onChange={(e) => onSpeed(Number(e.target.value))}>
          {SPEEDS.map((s) => (
            <option key={s} value={s}>
              {s}×
            </option>
          ))}
        </select>
      </label>

      <div className="replay-scrub">
        <input
          type="range"
          min={0}
          max={Math.max(0, total - 1)}
          value={index}
          onChange={(e) => onSeek(Number(e.target.value))}
          aria-label="回放进度"
          style={{ background: `linear-gradient(to right, var(--gold) ${pct}%, var(--surface-3) ${pct}%)` }}
        />
      </div>

      <div className="replay-readout">
        <span className="replay-pos">
          <b>{total ? index + 1 : 0}</b> / {total}
        </span>
        {currentBar && (
          <span className="replay-bar-info">
            <b>{fmtShort(currentBar.ts)}</b> {fmtClock(currentBar.ts)}
            <span> · 收 </span>
            <b className={up ? "up" : "down"}>{fmtPrice(currentBar.close)}</b>
            {delta !== null && pctChange !== null && (
              <span className={`replay-delta ${up ? "up" : "down"}`}>
                {delta >= 0 ? "+" : ""}
                {delta.toFixed(2)} ({fmtPercent(pctChange, 2)})
              </span>
            )}
          </span>
        )}
      </div>

      <button type="button" className="replay-exit" onClick={onExit} title="退出回放，恢复全部 K 线（Esc）">
        退出
      </button>
    </div>
  );
}

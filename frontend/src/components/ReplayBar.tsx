import {
  PauseIcon,
  PlayIcon,
  SkipBackIcon,
  SkipForwardIcon,
  StepBackIcon,
  StepForwardIcon,
} from "./Icons";
import { fmtClock, fmtPercent, fmtPrice, fmtShort } from "../lib/format";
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
  onStart: () => void;
  onStartFromBar: () => void;
  onExit: () => void;
  onTogglePlay: () => void;
  onStep: (delta: number) => void;
  onSeek: (index: number) => void;
  onSpeed: (speed: number) => void;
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
  onStart,
  onStartFromBar,
  onExit,
  onTogglePlay,
  onStep,
  onSeek,
  onSpeed,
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
        <span className="replay-idle-hint">
          点击图表任意 K 线可从该根开始逐根回放（保留此前所有 K 线）；回放中需先「退出」才能重新选择起点，避免误触。在底部「模拟交易」面板用 BUY / SELL 市价开仓、挂单、设置止损止盈 · ← / → 单步，空格播放/暂停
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
      <span className="replay-tag" title="回放中不能切换起点：请先点击「退出」，再点击任意 K 线重新开始（避免误触）">
        <i /> 回放中
      </span>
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

import {
  DRAWING_COLORS,
  DRAWING_LINE_WIDTHS,
  DRAWING_TOOLS,
  DRAWING_TOOL_META,
  type DrawingTool,
} from "../lib/chartDrawings";

interface Props {
  activeTool: DrawingTool;
  onToolChange: (tool: DrawingTool) => void;
  color: string;
  onColorChange: (color: string) => void;
  lineWidth: number;
  onLineWidthChange: (width: number) => void;
  count: number;
  onClear: () => void;
}

function ToolIcon({ tool }: { tool: DrawingTool }) {
  const common = {
    width: 17,
    height: 17,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.7,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
  };
  switch (tool) {
    case "cursor":
      return (
        <svg {...common}>
          <path d="M5 3l13.5 8.2-6 1.5-2.6 5.8L5 3z" />
        </svg>
      );
    case "trendline":
      return (
        <svg {...common}>
          <path d="M5 18L19 6" />
          <circle cx="5" cy="18" r="2" fill="currentColor" stroke="none" />
          <circle cx="19" cy="6" r="2" fill="currentColor" stroke="none" />
        </svg>
      );
    case "ray":
      return (
        <svg {...common}>
          <path d="M4 18L20 6" />
          <path d="M16.5 6H20v3.5" />
          <circle cx="4" cy="18" r="2" fill="currentColor" stroke="none" />
        </svg>
      );
    case "hline":
      return (
        <svg {...common}>
          <path d="M3 12h18" />
          <circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
        </svg>
      );
    case "vline":
      return (
        <svg {...common}>
          <path d="M12 3v18" />
          <circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none" />
        </svg>
      );
    case "channel":
      return (
        <svg {...common}>
          <path d="M4 15L15 4" />
          <path d="M9 20L20 9" />
        </svg>
      );
    case "rect":
      return (
        <svg {...common}>
          <rect x="5" y="6" width="14" height="12" rx="1" />
          <circle cx="5" cy="6" r="1.8" fill="currentColor" stroke="none" />
          <circle cx="19" cy="18" r="1.8" fill="currentColor" stroke="none" />
        </svg>
      );
    case "fib":
      return (
        <svg {...common}>
          <path d="M4 6h16M6.5 10h11M4 14h16M8 18h8" />
          <path d="M5 20L19 4" opacity="0.55" />
        </svg>
      );
    case "text":
      return (
        <svg {...common}>
          <path d="M5 6h14M12 6v13" />
          <path d="M9 19h6" />
        </svg>
      );
    default:
      return null;
  }
}

export default function DrawingToolbar({
  activeTool,
  onToolChange,
  color,
  onColorChange,
  lineWidth,
  onLineWidthChange,
  count,
  onClear,
}: Props) {
  const activeLabel = activeTool === "cursor" ? "选择 / 拖动" : DRAWING_TOOL_META[activeTool].label;
  return (
    <div className="drawing-bar" role="toolbar" aria-label="画线工具">
      <div className="drawing-bar-head">
        <span className="drawing-bar-title">画线</span>
        <span className="drawing-bar-current" title="当前工具">
          {activeLabel}
        </span>
      </div>
      <div className="drawing-tools" role="group" aria-label="画线工具选择">
        <button
          type="button"
          className={`drawing-tool-btn ${activeTool === "cursor" ? "active" : ""}`}
          onClick={() => onToolChange("cursor")}
          aria-pressed={activeTool === "cursor"}
          aria-label="选择 / 拖动"
          title="选择 / 拖动：点击选中画线，拖动控制点修改，Delete 删除"
        >
          <ToolIcon tool="cursor" />
        </button>
        {DRAWING_TOOLS.map((t) => (
          <button
            key={t.kind}
            type="button"
            className={`drawing-tool-btn ${activeTool === t.kind ? "active" : ""}`}
            onClick={() => onToolChange(activeTool === t.kind ? "cursor" : t.kind)}
            aria-pressed={activeTool === t.kind}
            aria-label={t.label}
            title={`${t.label}：${t.hint}（Esc 取消）`}
          >
            <ToolIcon tool={t.kind} />
          </button>
        ))}
      </div>
      <div className="drawing-bar-sep" />
      <div className="drawing-colors" role="group" aria-label="画线颜色">
        {DRAWING_COLORS.map((c) => (
          <button
            key={c}
            type="button"
            className={`drawing-color ${color === c ? "active" : ""}`}
            style={{ background: c }}
            onClick={() => onColorChange(c)}
            aria-label={`颜色 ${c}`}
            aria-pressed={color === c}
            title={`画线颜色 ${c}`}
          />
        ))}
      </div>
      <div className="drawing-widths" role="group" aria-label="线宽">
        {DRAWING_LINE_WIDTHS.map((w) => (
          <button
            key={w}
            type="button"
            className={`drawing-width ${lineWidth === w ? "active" : ""}`}
            onClick={() => onLineWidthChange(w)}
            aria-label={`线宽 ${w}`}
            aria-pressed={lineWidth === w}
            title={`线宽 ${w}px`}
          >
            <span style={{ height: `${w}px` }} />
          </button>
        ))}
      </div>
      <div className="drawing-bar-tail">
        <span className="drawing-count" title="当前品种已保存的手动画线数量（按品种独立保存）">
          {count} 条
        </span>
        <button
          type="button"
          className="drawing-clear"
          onClick={onClear}
          disabled={count === 0}
          title="清空当前品种的全部手动画线（不影响其他品种）"
        >
          清空
        </button>
      </div>
    </div>
  );
}

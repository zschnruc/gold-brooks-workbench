import { useEffect, useRef, useState } from "react";
import { CheckIcon, ChevronDownIcon, LayersIcon } from "./Icons";
import {
  CHART_LAYER_GROUPS,
  DEFAULT_CHART_LAYERS,
  type ChartLayers,
  type ChartLayerKey,
} from "../lib/chartLayers";

interface Props {
  value: ChartLayers;
  onChange: (next: ChartLayers) => void;
}

export default function LayersMenu({ value, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (ev: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(ev.target as Node)) setOpen(false);
    };
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        ev.stopPropagation();
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", onDown, true);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("pointerdown", onDown, true);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [open]);

  const toggle = (key: ChartLayerKey) => onChange({ ...value, [key]: !value[key] });
  const allKeys = CHART_LAYER_GROUPS.flatMap((g) => g.items.map((i) => i.key));
  const onKeys = allKeys.filter((k) => value[k]);
  const allOn = onKeys.length === allKeys.length;
  const showAll = () => {
    const next = { ...value };
    for (const k of allKeys) next[k] = true;
    onChange(next);
  };
  const reset = () => onChange({ ...DEFAULT_CHART_LAYERS });

  return (
    <div className="layers-menu" ref={rootRef}>
      <button
        type="button"
        className={`toggle layers-trigger ${open ? "active" : ""}`}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="dialog"
        aria-expanded={open}
        title="选择图表上各类标记的显示与隐藏"
      >
        <LayersIcon size={14} />
        显示
        <span className="layers-count" aria-label={`已显示 ${onKeys.length} / ${allKeys.length} 类标记`}>
          {onKeys.length}/{allKeys.length}
        </span>
        <ChevronDownIcon size={12} className={`range-chev ${open ? "open" : ""}`} />
      </button>
      {open && (
        <div className="layers-pop" role="dialog" aria-label="图表标记显示设置">
          <div className="layers-pop-head">
            <b>图表标记显示</b>
            <span>勾选要在图上显示的标记类别</span>
          </div>
          <div className="layers-list">
            {CHART_LAYER_GROUPS.map((group) => (
              <div className="layers-group" key={group.title}>
                <div className="layers-group-title">{group.title}</div>
                {group.items.map((item) => {
                  const on = value[item.key];
                  return (
                    <button
                      key={item.key}
                      type="button"
                      role="checkbox"
                      aria-checked={on}
                      aria-label={item.label}
                      className={`layers-item ${on ? "on" : ""}`}
                      onClick={() => toggle(item.key)}
                    >
                      <span className="layers-check">{on && <CheckIcon size={11} />}</span>
                      <span className="layers-item-text">
                        <b>{item.label}</b>
                        <span>{item.hint}</span>
                      </span>
                    </button>
                  );
                })}
              </div>
            ))}
          </div>
          <div className="layers-pop-actions">
            <button type="button" className="btn btn-ghost btn-sm" onClick={showAll} disabled={allOn}>
              全部显示
            </button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={reset}>
              恢复默认
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => setOpen(false)}>
              完成
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * Fetch time-range helpers shared by the picker and App.
 *
 *  - "days" mode keeps the original "last N Beijing natural days" request.
 *  - "custom" mode sends Beijing wall-clock strings ("YYYY-MM-DDTHH:mm") to the
 *    backend, which converts them to UTC itself (no browser-timezone guessing).
 */
export type FetchRange =
  | { mode: "days"; days: number }
  | { mode: "custom"; start: string; end: string };

export const FETCH_RANGE_KEY = "gold-pa-fetch-range-v1";
export const MAX_DAYS = 30;
export const MAX_CUSTOM_SPAN_DAYS = 31;
export const DAYS_PRESETS = [1, 3, 5, 7, 14, 30];

const BJ_OFFSET_MS = 8 * 3600 * 1000;
const MINUTE_MS = 60 * 1000;
const DAY_MS = 24 * 3600 * 1000;

function pad(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

/** Epoch ms -> Beijing wall-clock "YYYY-MM-DDTHH:mm" for <input type="datetime-local">. */
export function utcMsToBeijingInput(ms: number, roundTo5Min = false): string {
  const aligned = roundTo5Min ? Math.floor(ms / (5 * MINUTE_MS)) * (5 * MINUTE_MS) : ms;
  const d = new Date(aligned + BJ_OFFSET_MS);
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
}

export function beijingNowInput(nowMs: number = Date.now()): string {
  return utcMsToBeijingInput(nowMs, true);
}

/** Start (00:00) of a Beijing natural day offset by `daysAgo` days from today. */
export function beijingDayStartInput(daysAgo = 0, nowMs: number = Date.now()): string {
  const bj = new Date(nowMs + BJ_OFFSET_MS);
  const midnightUtc = Date.UTC(bj.getUTCFullYear(), bj.getUTCMonth(), bj.getUTCDate()) - BJ_OFFSET_MS;
  return utcMsToBeijingInput(midnightUtc - daysAgo * DAY_MS);
}

/** End (23:55, last complete 5-minute bar) of a past Beijing natural day. */
export function beijingDayEndInput(daysAgo = 0, nowMs: number = Date.now()): string {
  const bj = new Date(nowMs + BJ_OFFSET_MS);
  const midnightUtc = Date.UTC(bj.getUTCFullYear(), bj.getUTCMonth(), bj.getUTCDate()) - BJ_OFFSET_MS;
  return utcMsToBeijingInput(midnightUtc - daysAgo * DAY_MS + DAY_MS - 5 * MINUTE_MS);
}

export function beijingInputToMs(value: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value.trim());
  if (!m) return null;
  const [, y, mo, d, h, mi] = m;
  const ms = Date.parse(`${y}-${mo}-${d}T${h}:${mi}:00+08:00`);
  return Number.isFinite(ms) ? ms : null;
}

function shortDate(value: string): string {
  return value.slice(5, 10); // MM-DD
}

function shortTime(value: string): string {
  return value.slice(11, 16); // HH:mm
}

export function rangeLabel(range: FetchRange): string {
  if (range.mode === "days") return `近 ${range.days} 天`;
  const sameDay = range.start.slice(0, 10) === range.end.slice(0, 10);
  if (sameDay) return `${shortDate(range.start)} ${shortTime(range.start)}–${shortTime(range.end)}`;
  return `${shortDate(range.start)} ${shortTime(range.start)} → ${shortDate(range.end)} ${shortTime(range.end)}`;
}

export function validateCustomRange(start: string, end: string, nowMs: number = Date.now()): string | null {
  const startMs = beijingInputToMs(start);
  const endMs = beijingInputToMs(end);
  if (startMs === null || endMs === null) return "请填写完整的开始与结束时间";
  const effectiveEnd = Math.min(endMs, nowMs);
  if (startMs >= nowMs) return "开始时间不能晚于当前时间";
  if (effectiveEnd <= startMs) return "结束时间必须晚于开始时间";
  const span = endMs - startMs;
  if (span < 5 * MINUTE_MS) return "时间范围至少需要 5 分钟";
  if (span > MAX_CUSTOM_SPAN_DAYS * DAY_MS) return `自定义时间范围最长支持 ${MAX_CUSTOM_SPAN_DAYS} 天`;
  return null;
}

export function defaultCustomRange(nowMs: number = Date.now()): { start: string; end: string } {
  return {
    start: beijingDayStartInput(2, nowMs),
    end: beijingNowInput(nowMs),
  };
}

export function loadFetchRange(): FetchRange {
  try {
    const raw = window.localStorage.getItem(FETCH_RANGE_KEY);
    if (!raw) return { mode: "days", days: 3 };
    const parsed = JSON.parse(raw) as Partial<FetchRange> | null;
    if (!parsed || typeof parsed !== "object") return { mode: "days", days: 3 };
    if (parsed.mode === "days") {
      const d = Math.round(Number((parsed as { days?: unknown }).days));
      if (Number.isFinite(d) && d >= 1 && d <= MAX_DAYS) return { mode: "days", days: d };
    }
    if (parsed.mode === "custom") {
      const s = String((parsed as { start?: unknown }).start ?? "");
      const e = String((parsed as { end?: unknown }).end ?? "");
      if (beijingInputToMs(s) !== null && beijingInputToMs(e) !== null) return { mode: "custom", start: s, end: e };
    }
  } catch {
    // ignore broken storage
  }
  return { mode: "days", days: 3 };
}

export function saveFetchRange(range: FetchRange): void {
  try {
    window.localStorage.setItem(FETCH_RANGE_KEY, JSON.stringify(range));
  } catch {
    // ignore storage failures
  }
}

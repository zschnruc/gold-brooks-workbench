const TZ = "Asia/Shanghai";

const partsFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

const weekdayFormatter = new Intl.DateTimeFormat("zh-CN", {
  timeZone: TZ,
  weekday: "short",
});

function parts(ts: string | number | Date) {
  const d = ts instanceof Date ? ts : new Date(ts);
  const arr = partsFormatter.formatToParts(d);
  const get = (type: string) => arr.find((p) => p.type === type)?.value ?? "";
  return { y: get("year"), mo: get("month"), d: get("day"), h: get("hour"), mi: get("minute") };
}

export function beijingParts(ts: string | number | Date) {
  return parts(ts);
}

export function fmtShort(ts: string | null | undefined): string {
  if (!ts) return "—";
  const p = parts(ts);
  return `${p.mo}-${p.d} ${p.h}:${p.mi}`;
}

export function fmtDateTime(ts: string | null | undefined): string {
  if (!ts) return "—";
  const p = parts(ts);
  return `${p.y}-${p.mo}-${p.d} ${p.h}:${p.mi}`;
}

export function fmtClock(ts: string | number | Date): string {
  const p = parts(ts);
  return `${p.h}:${p.mi}`;
}

export function fmtDate(ts: string | number | Date): string {
  const p = parts(ts);
  return `${p.y}-${p.mo}-${p.d}`;
}

export function fmtMonthDay(ts: string | number | Date): string {
  const p = parts(ts);
  return `${p.mo}/${p.d}`;
}

export function fmtYear(ts: string | number | Date): string {
  return parts(ts).y;
}

export function fmtMonth(ts: string | number | Date): string {
  return `${Number(parts(ts).mo)}月`;
}

export function weekdayCN(ts: string | number | Date): string {
  return weekdayFormatter.format(ts instanceof Date ? ts : new Date(ts));
}

export function goldSessionCN(session: string | null | undefined): string {
  if (session === "asian") return "亚盘";
  if (session === "european") return "欧盘";
  if (session === "us") return "美盘";
  if (session === "day") return "日盘";
  if (session === "night") return "夜盘";
  return "盘间休市";
}

export function sessionLabel(sessionDate: string): string {
  // sessionDate is YYYY-MM-DD; show as 12/21 周一 without timezone surprises.
  const [y, m, d] = sessionDate.split("-").map(Number);
  const dt = new Date(Date.UTC(y, (m || 1) - 1, d || 1, 4, 0, 0));
  return `${String(m).padStart(2, "0")}/${String(d).padStart(2, "0")} ${weekdayCN(dt)}`;
}

export function fmtPrice(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function fmtPlainPrice(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "";
  return Number(n).toFixed(2);
}

export function fmtPercent(n: number | null | undefined, digits = 1): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return `${(n * 100).toFixed(digits)}%`;
}

export function fmtSigned(n: number | null | undefined, digits = 2): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(digits)}`;
}

export function barTimeSec(ts: string): number {
  return Math.floor(new Date(ts).getTime() / 1000);
}

export function setupShort(code: string): string {
  if (code === "WEDGE_BOTTOM") return "楔形底";
  if (code === "WEDGE_TOP") return "楔形顶";
  if (code === "DB") return "双底";
  if (code === "DT") return "双顶";
  if (code === "OTHER") return "其他";
  return code;
}

export function setupLabel(code: string): string {
  const h = /^H(\d+)$/.exec(code);
  if (h) return `H${h[1]} · 多头第 ${h[1]} 次入场`;
  const l = /^L(\d+)$/.exec(code);
  if (l) return `L${l[1]} · 空头第 ${l[1]} 次入场`;
  if (code === "WEDGE_BOTTOM") return "楔形底 · 三推下跌反转";
  if (code === "WEDGE_TOP") return "楔形顶 · 三推上涨反转";
  if (code === "DB") return "双底";
  if (code === "DT") return "双顶";
  if (code === "OTHER") return "其他结构";
  return code;
}

export function directionCN(d: string): string {
  return d === "long" ? "做多" : "做空";
}

export function statusCN(s: string): string {
  switch (s) {
    case "pending":
      return "待审核";
    case "confirmed":
      return "已确认";
    case "rejected":
      return "已驳回";
    case "expired":
      return "已过期";
    default:
      return s;
  }
}

export function outcomeCN(o: string): string {
  switch (o) {
    case "pending_trigger":
      return "等待触发";
    case "open":
      return "持有中";
    case "win":
      return "目标1达标";
    case "loss":
      return "触发止损";
    case "expired":
      return "未触发过期";
    default:
      return o;
  }
}

export function cycleShort(cycle: string | null | undefined): string {
  if (!cycle) return "—";
  if (cycle.startsWith("Bull")) return "多头趋势";
  if (cycle.startsWith("Bear")) return "空头趋势";
  return "震荡区间";
}

export function cycleClass(cycle: string | null | undefined): "bull" | "bear" | "range" {
  if (cycle?.startsWith("Bull")) return "bull";
  if (cycle?.startsWith("Bear")) return "bear";
  return "range";
}

export function originCN(origin: string): string {
  if (origin === "legacy") return "H/L 规则";
  if (origin === "wedge") return "楔形规则";
  if (origin === "manual") return "手动新增";
  return origin;
}

export function rMultipleText(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(2)}R`;
}

export function fmtQty(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  if (Number.isInteger(n)) return n.toLocaleString("en-US");
  return String(Math.round(n * 10000) / 10000);
}

export type MoneyCurrency = "USD" | "CNY";

const CURRENCY_SIGN: Record<MoneyCurrency, string> = { USD: "$", CNY: "¥" };

export function fmtMoney(n: number | null | undefined, currency: MoneyCurrency = "USD", digits = 2): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  const sign = n < 0 ? "-" : "";
  return `${sign}${CURRENCY_SIGN[currency]}${Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
}

export function signedMoney(n: number | null | undefined, currency: MoneyCurrency = "USD"): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  return `${n >= 0 ? "+" : "-"}${CURRENCY_SIGN[currency]}${Math.abs(n).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function fmtUsd(n: number | null | undefined, digits = 2): string {
  return fmtMoney(n, "USD", digits);
}

export function signedUsd(n: number | null | undefined): string {
  return signedMoney(n, "USD");
}

export function signedPct(n: number | null | undefined, digits = 2): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "—";
  return `${n >= 0 ? "+" : "-"}${Math.abs(n).toFixed(digits)}%`;
}

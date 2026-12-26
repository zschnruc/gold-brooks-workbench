import type { Annotation, InstrumentsResponse, Workbench } from "../types";

export class ApiError extends Error {
  code: string;
  status: number;
  details?: unknown;
  constructor(message: string, code = "API_ERROR", status = 0, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

async function parseError(res: Response): Promise<ApiError> {
  let body: any = null;
  try {
    body = await res.json();
  } catch {
    // ignore non-JSON
  }
  const err = body?.error;
  if (err && typeof err === "object") {
    return new ApiError(err.message || "请求失败", err.code || "API_ERROR", res.status, err.details);
  }
  return new ApiError(`请求失败（HTTP ${res.status}）`, "HTTP_ERROR", res.status);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      ...init,
      headers: {
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(init?.headers || {}),
      },
    });
  } catch {
    throw new ApiError("无法连接本地后端服务，请确认 uvicorn 已启动（默认 127.0.0.1:8000）。", "NETWORK_ERROR", 0);
  }
  if (!res.ok) throw await parseError(res);
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) return (await res.json()) as T;
  return (await res.text()) as unknown as T;
}

let activeSymbol = "XAUUSD";

/** Which instrument every subsequent API call should target (XAUUSD / AU0 / ...). */
export function setActiveSymbol(symbol: string): void {
  activeSymbol = symbol;
}

export function getActiveSymbol(): string {
  return activeSymbol;
}

function withSymbol(path: string): string {
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}symbol=${encodeURIComponent(activeSymbol)}`;
}

export const api = {
  instruments: () => request<InstrumentsResponse>("/api/instruments"),
  workbench: () => request<Workbench>(withSymbol("/api/workbench")),
  fetchData: (days = 3, forceRefresh = false) =>
    request<Workbench>("/api/data/fetch", {
      method: "POST",
      body: JSON.stringify({ symbol: activeSymbol, days, force_refresh: forceRefresh }),
    }),
  fetchRange: (start: string, end: string, forceRefresh = false) =>
    request<Workbench>("/api/data/fetch", {
      method: "POST",
      body: JSON.stringify({ symbol: activeSymbol, start, end, force_refresh: forceRefresh }),
    }),
  loadDemo: () => request<Workbench>(withSymbol("/api/data/demo"), { method: "POST" }),
  patchAnnotation: (id: number, payload: Record<string, unknown>) =>
    request<Annotation>(`/api/annotations/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  createAnnotation: (payload: Record<string, unknown>) =>
    request<Annotation>("/api/annotations", {
      method: "POST",
      body: JSON.stringify({ ...payload, symbol: activeSymbol }),
    }),
};

export function exportUrl(format: "json" | "csv"): string {
  return withSymbol(`/api/export?format=${format}`);
}

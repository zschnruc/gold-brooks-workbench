export type Direction = "long" | "short";
export type AnnotationStatus = "pending" | "confirmed" | "rejected" | "expired";

export interface Bar {
  ts: string;
  session_date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  is_complete: boolean;
  ema20: number | null;
  bar_type: string | null;
  bar_type_zh: string | null;
  market_cycle: string | null;
}

export interface SwingPoint {
  index: number;
  ts: string;
  session_date: string;
  price: number;
}

export interface Wedge {
  type: "WEDGE_BOTTOM" | "WEDGE_TOP";
  label: string;
  points: SwingPoint[];
  third_index: number;
  confirmed_index: number;
  confirmed_ts: string;
}

export interface Annotation {
  id: number;
  key: string;
  symbol: string;
  interval: string;
  origin: "legacy" | "wedge" | "manual" | string;
  setup_code: string;
  direction: Direction;
  session_date: string;
  signal_bar_ts: string;
  entry_bar_ts: string | null;
  entry_trigger: number;
  entry_price: number | null;
  stop_price: number;
  target_1: number;
  target_2: number;
  market_cycle: string | null;
  rationale: string;
  invalidation: string;
  rule_strength: number | null;
  status: AnnotationStatus;
  outcome: "pending_trigger" | "open" | "win" | "loss" | "expired" | string;
  r_multiple: number | null;
  review_note: string;
  human_touched: boolean;
  data_hash: string | null;
  analyzer_version: string | null;
  ai_decision: "accept" | "reject" | null;
  ai_confidence: number | null;
  ai_rationale: string | null;
  ai_invalidation: string | null;
  ai_risk_flags: string[];
  ai_model: string | null;
  ai_status: "ok" | "error" | null;
  ai_error: string | null;
  ai_reviewed_at: string | null;
  created_at: string;
  updated_at: string;
  confirmed_at: string | null;
}

export interface SessionMeta {
  session_date: string;
  bar_count: number;
  first_ts: string | null;
  last_ts: string | null;
}

export interface Gap {
  from_ts: string;
  to_ts: string;
  minutes: number;
  kind: "session_break" | "intraday_gap";
}

export interface Summary {
  symbol: string;
  interval: string;
  source: string | null;
  is_demo: boolean;
  sessions: string[];
  session_meta?: SessionMeta[];
  bar_count: number;
  complete_bar_count?: number;
  first_ts?: string;
  last_ts?: string;
  last_price?: number;
  fetched_at: string | null;
  from_cache: boolean;
  data_hash: string | null;
  data_hash_short: string | null;
  gap_count: number;
  intraday_gap_count: number;
  incomplete_count: number;
  latest_market_cycle?: string;
  analyzer_version?: string;
  gaps?: Gap[];
  error?: string;
}

export interface SetupStat {
  setup_code: string;
  total: number;
  confirmed: number;
  wins: number;
  losses: number;
  win_rate: number | null;
}

export interface Stats {
  total: number;
  pending: number;
  confirmed: number;
  rejected: number;
  expired: number;
  triggered: number;
  confirmed_closed: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  avg_r: number | null;
  open: number;
  expired_confirmed: number;
  by_setup: SetupStat[];
  ai_reviewed: number;
  sample_note: string;
}

export interface AiStatus {
  configured: boolean;
  model: string | null;
  base_url_host: string | null;
}

export interface PublicConfig {
  entry_valid_bars: number;
  horizon_bars: number;
  tick_size: number;
  target_r: number;
  target2_r: number;
  default_days: number;
  display_timezone: string;
  analyzer_version: string;
}

export interface Workbench {
  has_data: boolean;
  summary: Summary;
  bars: Bar[];
  swing_highs: SwingPoint[];
  swing_lows: SwingPoint[];
  wedges: Wedge[];
  annotations: Annotation[];
  stats: Stats;
  ai: AiStatus;
  config: PublicConfig;
  sessions: SessionMeta[];
  ingest?: {
    source: string;
    from_cache: boolean;
    sessions: string[];
    bar_count: number;
    warnings: string[];
    fetch_errors: string[];
    generated_annotations: number;
  };
}

export interface AiJob {
  id: number;
  status: "queued" | "running" | "completed" | "partial_failed" | "failed" | string;
  total: number;
  completed: number;
  failed: number;
  current_annotation_id: number | null;
  error_message: string | null;
  started_at: string;
  finished_at: string | null;
}

export type StatusFilter = "active" | "pending" | "confirmed" | "rejected" | "expired" | "all";
export type DirectionFilter = "all" | "long" | "short";

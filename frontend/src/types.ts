export type Direction = "long" | "short";
export type AnnotationStatus = "pending" | "confirmed" | "rejected" | "expired";
export type GoldSession = "asian" | "european" | "us" | null;
export type SessionFilter = "all" | "asian" | "european" | "us";

export interface GoldSessionWindow {
  start: number;
  end: number;
  text: string;
}

export interface GoldSessionConfig {
  season: "summer" | "winter";
  dst: boolean;
  label: string;
  timezone: string;
  windows: Record<"asian" | "european" | "us", GoldSessionWindow>;
}

export interface Bar {
  ts: string;
  session_date: string;
  gold_session?: GoldSession;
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
  gold_session?: GoldSession;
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
  sample_note: string;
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
  gold_sessions?: GoldSessionConfig;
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
  config: PublicConfig;
  sessions: SessionMeta[];
  ingest?: {
    source: string;
    from_cache: boolean;
    cache_reason?: string | null;
    sessions: string[];
    bar_count: number;
    warnings: string[];
    fetch_errors: string[];
    meta?: Record<string, unknown>;
    generated_annotations: number;
  };
}

export type StatusFilter = "active" | "pending" | "confirmed" | "rejected" | "expired" | "all";
export type DirectionFilter = "all" | "long" | "short";

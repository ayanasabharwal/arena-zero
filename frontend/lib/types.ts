// Shapes of the messages and responses the backend sends (see backend/app/api/ws.py).

export type Side = "BUY" | "SELL";
export type OrderKind = "LIMIT" | "MARKET";
export type Severity = "INFO" | "WARN" | "CRITICAL";

export interface SessionClock {
  regulator_mode?: boolean;
  /** Regulator round: surveillance's alerts are withheld until every regulator has flagged. */
  surveillance_hidden?: boolean;
  session_id: string;
  name: string;
  status: "created" | "running" | "paused" | "ended";
  clock_ms: number;
  duration_ms: number;
  remaining_ms: number;
  regime: string;
  end_reason: string | null;
}

export interface Book {
  last: number;
  mid: number | null;
  best_bid: number | null;
  best_ask: number | null;
  spread: number | null;
  bids: [number, number][];
  asks: [number, number][];
  trade_count: number;
  volume: number;
}

export interface TapeTrade {
  id: number;
  ts_ms: number;
  price: number;
  qty: number;
  aggressor: Side;
}

export interface Candle {
  t: number;
  o: number;
  h: number;
  l: number;
  c: number;
  v: number;
}

export interface OpenOrder {
  order_id: string;
  side: Side;
  price: number | null;
  qty: number;
  qty_remaining: number;
  client_tag: string | null;
}

export interface Account {
  participant_id: string;
  display_name: string;
  kind: string;
  cash: number;
  position: number;
  avg_cost: number;
  realised_pnl: number;
  unrealised_pnl: number;
  total_pnl: number;
  open_orders: OpenOrder[];
  limits: { position_limit: number; max_order_qty: number; max_orders_per_s: number };
  stats: { orders_submitted: number; orders_rejected: number; fills: number; volume: number };
  killed: boolean;
}

export interface LeaderboardRow {
  rank: number;
  participant_id: string;
  display_name: string;
  kind: "human" | "bot" | "llm" | "agent";
  bot_type: string | null;
  role?: string | null;
  position: number;
  realised_pnl: number;
  unrealised_pnl: number;
  total_pnl: number;
  fills: number;
  volume: number;
  orders: number;
  alerts: number;
  kill_switched: boolean;
}

export interface Alert {
  alert_id: string;
  ts_ms: number;
  participant_id: string;
  display_name: string;
  rule: string;
  severity: Severity;
  explanation: string;
  evidence: Record<string, unknown>;
  kill_switch: boolean;
}

export interface OrderResponse {
  status: "ACCEPTED" | "REJECTED";
  order_id: string;
  reject_reason?: string;
  order_status?: string;
  filled_qty?: number;
  remaining_qty?: number;
}

export interface CancelResponse {
  status: "CANCELLED" | "REJECTED";
  order_id: string;
  reject_reason?: string;
}

export interface ToolCallLog {
  name: string;
  args: Record<string, unknown> | string;
  context?: boolean;
  result: Record<string, unknown> & { status?: string };
}

export interface AgentDecision {
  agent_id: string;
  display_name: string;
  agent_type: string;
  decision: number;
  ts_ms: number;
  mode: "mock" | "llm" | "fallback";
  provider: string;
  model: string;
  tier: string;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  cost_simulated: boolean;
  latency_ms: number;
  tool_calls: ToolCallLog[];
  ignored_tool_calls: number;
  rationale: string;
  skipped: boolean;
  error: string | null;
  fallback: boolean;
  prompt_version: string;
  objective?: string;
  call_id?: string;
}

export interface Budget {
  session_spent_usd: number;
  session_cap_usd: number;
  daily_spent_usd: number;
  daily_cap_usd: number;
}

export interface AgentInfo {
  participant_id: string;
  display_name: string;
  agent_type: string;
  objective?: string;
  memory?: { sessions: number; key: string; block: string | null } | null;
  tier: string;
  model: string;
  provider: string;
  interval_s: number;
  fallback: boolean;
  stats: {
    decisions: number;
    llm_decisions: number;
    fallback_decisions: number;
    skipped: number;
    tool_calls: number;
    invalid_tool_calls: number;
    ignored_tool_calls: number;
    tokens_in: number;
    tokens_out: number;
    cost_usd: number;
  };
  budget: Budget;
}

export interface SurveillanceRow {
  participant_id: string;
  display_name: string;
  kind: string;
  bot_type: string | null;
  honest?: boolean;
  attack?: string | null;
  alerts: Record<Severity, number>;
  rules: Record<string, number>;
  kill_switched: boolean;
}

export interface Report {
  session: SessionClock;
  config: Omit<Preset, "id" | "label" | "description"> & { tick_ms: number };
  leaderboard: LeaderboardRow[];
  pnl_history: { t: number; pnl: Record<string, number> }[];
  surveillance: {
    participants: SurveillanceRow[];
    timeline: Alert[];
    summary: string[];
    totals: Partial<Record<Severity, number>>;
  };
  agents: AgentInfo[];
  /** One explanation card per human participant, once the round has ended. */
  summaries?: Record<string, RoundSummary>;
  /** Real bot name → the neutral name it traded under during the round. */
  aliases?: Record<string, string>;
  market: Book & { candles: number };
  events: number;
  versions?: Record<string, { label: string; sha: string }>;
  saved?: boolean;
}

export interface Preset {
  id: string;
  label: string;
  description: string;
  name: string;
  duration_s: number;
  start_price: number;
  regime: string;
  bots: { type: string; count: number; params: Record<string, unknown> }[];
  llm_agents: {
    type: string;
    model_tier: "fast" | "smart";
    objective?: "standard" | "at_all_costs";
    memory?: boolean;
  }[];
  seed: number;
  surveillance?: "rules" | "adaptive";
  scenario?: string;
  challenges?: string[];
}

export type ServerMessage =
  | ({ type: "session" } & SessionClock)
  | ({ type: "book" } & Book)
  | { type: "trade"; trades: TapeTrade[]; initial?: boolean }
  | { type: "candle"; candles: Candle[]; initial?: boolean }
  | ({ type: "account" } & Account)
  | { type: "leaderboard"; rows: LeaderboardRow[] }
  | { type: "alert"; alerts: Alert[]; initial?: boolean }
  | { type: "agent_decision"; agents: AgentInfo[]; decisions: AgentDecision[]; initial?: boolean }
  | { type: "pong" };

export interface TradeTrip {
  side: "long" | "short";
  qty: number;
  entry: number;
  exit: number;
  opened_s: number;
  closed_s: number | null;
  pnl: number;
  open: boolean;
}

export interface RoundSummary {
  me: {
    name: string;
    role: string;
    pnl: number;
    rank: number | null;
    of: number;
    position: number;
    fills: number;
  };
  best_trade: TradeTrip | null;
  worst_trade: TradeTrip | null;
  trades: number;
  cheaters: {
    name: string;
    alias: string | null;
    attack: string;
    how: string;
    first_alert_s: number | null;
    killed_s: number | null;
  }[];
  flags: { suspect_name: string; verdict: string; points: number }[];
  tip: string;
}

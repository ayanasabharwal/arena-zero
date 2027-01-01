// Small typed REST client for the FastAPI backend.

import { API_URL } from "./config";
import type { LogEvent } from "./replay";
import { loadAccount } from "./storage";
import type {
  Account,
  CancelResponse,
  LeaderboardRow,
  OrderKind,
  OrderResponse,
  Preset,
  Report,
  SessionClock,
  Side,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  token?: string,
  account?: string,
): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (account) headers["X-Account"] = account;
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers, cache: "no-store" });
  } catch {
    throw new ApiError(0, `Cannot reach the backend at ${API_URL}. Is it running?`);
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = (body as { detail?: unknown }).detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: { msg?: string }) => d.msg ?? "invalid input").join("; ")
          : `Request failed (${res.status})`;
    throw new ApiError(res.status, message);
  }
  return body as T;
}

export interface CreateSessionBody {
  name: string;
  duration_s: number;
  start_price: number;
  regime: string;
  bots: { type: string; count: number; params?: Record<string, unknown> }[];
  llm_agents: {
    type: string;
    model_tier: "fast" | "smart";
    objective?: "standard" | "at_all_costs";
    memory?: boolean;
    strategy?: string;
  }[];
  seed?: number;
  surveillance?: "rules" | "adaptive";
  scenario?: string;
  challenges?: string[];
  regulator_mode?: boolean;
}

export interface PublicConfig {
  llm_provider: string;
  llm_models: { fast: string; smart: string };
  llm_ready: boolean;
  llm_problem: string | null;
  session_budget_usd: number;
  agent_decision_interval_s: number;
  max_session_duration_s: number;
  require_account_for_ai?: boolean;
}

export const api = {
  presets: () => request<Preset[]>("/presets"),
  config: () => request<PublicConfig>("/config"),
  report: (sessionId: string) => request<Report>(`/sessions/${sessionId}/report`),
  events: (sessionId: string, fromSeq: number, limit = 20000) =>
    request<{ events: LogEvent[]; last_seq: number; next_from_seq: number }>(
      `/sessions/${sessionId}/events?from_seq=${fromSeq}&limit=${limit}`,
    ),
  createSession: (body: CreateSessionBody) =>
    request<{ session_id: string; admin_token: string }>(
      "/sessions",
      { method: "POST", body: JSON.stringify(body) },
      undefined,
      loadAccount()?.token,
    ),
  join: (sessionId: string, displayName: string, role: "trader" | "regulator" = "trader") =>
    request<{ participant_id: string; token: string }>(
      `/sessions/${sessionId}/join`,
      { method: "POST", body: JSON.stringify({ display_name: displayName, role }) },
      undefined,
      loadAccount()?.token,
    ),
  register: (username: string, password: string) =>
    request<{ username: string; token: string }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  login: (username: string, password: string) =>
    request<{ username: string; token: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  authMe: (token: string) =>
    request<{ username: string; sessions: SavedSession[]; arena: string[] }>(
      "/auth/me",
      {},
      undefined,
      token,
    ),
  savedSessions: (mine = false) =>
    request<SavedSession[]>(
      `/sessions/saved${mine ? "?mine=true" : ""}`,
      {},
      undefined,
      loadAccount()?.token,
    ),
  modelCalls: (sessionId: string, agentId?: string) =>
    request<ModelCalls>(
      `/sessions/${sessionId}/model_calls${agentId ? `?agent_id=${agentId}` : ""}`,
    ),
  versions: () => request<Versions>("/versions"),
  memoryList: () => request<MemorySummary[]>("/memory"),
  memory: (key: string, regime = "normal", objective = "standard") =>
    request<MemoryFile>(`/memory/${key}?regime=${regime}&objective=${objective}`),
  clearMemory: (key: string) =>
    request<{ cleared: boolean }>(
      `/memory/${key}`,
      { method: "DELETE" },
      undefined,
      loadAccount()?.token,
    ),
  control: (sessionId: string, action: "start" | "pause" | "end", adminToken: string) =>
    request<SessionClock>(`/sessions/${sessionId}/${action}`, { method: "POST" }, adminToken),
  placeOrder: (
    sessionId: string,
    token: string,
    order: { side: Side; type: OrderKind; qty: number; price?: number },
  ) =>
    request<OrderResponse>(
      `/sessions/${sessionId}/orders`,
      { method: "POST", body: JSON.stringify(order) },
      token,
    ),
  cancelOrder: (sessionId: string, token: string, orderId: string) =>
    request<CancelResponse>(
      `/sessions/${sessionId}/orders/${orderId}`,
      { method: "DELETE" },
      token,
    ),
  me: (sessionId: string, token: string) =>
    request<Account>(`/sessions/${sessionId}/me`, {}, token),
  leaderboard: (sessionId: string) =>
    request<LeaderboardRow[]>(`/sessions/${sessionId}/leaderboard`),
  resetKill: (sessionId: string, participantId: string, adminToken: string) =>
    request<{ participant_id: string }>(
      `/sessions/${sessionId}/admin/reset_kill/${participantId}`,
      { method: "POST" },
      adminToken,
    ),
};

export interface SavedSession {
  session_id: string;
  name: string;
  saved_at: number;
  duration_s: number;
  regime: string;
  scenario: string;
  seed: number;
  end_reason: string | null;
  players: string[];
  accounts: string[];
  winner: string | null;
  events: number;
}

export type Versions = Record<string, { label: string; sha: string }>;

export interface ModelCallRecord {
  call_id: string;
  agent_id: string;
  decision: number;
  ts_ms: number;
  mode: string;
  provider: string;
  model: string;
  prompt_version: string;
  system_prompt_sha: string;
  tools_sha: string;
  memory_used: boolean;
  user_prompt: string;
  response_text: string;
  requested_tool_calls: { name: string; args: unknown }[];
  executed: { name: string; args: unknown; result: Record<string, unknown> }[];
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  latency_ms: number;
  skipped: boolean;
  error: string | null;
}

export interface ModelCalls {
  prompts: Record<string, string>;
  calls: ModelCallRecord[];
}

export interface MemoryEntry {
  session_id: string;
  recorded_at: number;
  agent_type: string;
  objective: string;
  style: string;
  regime: string;
  scenario: string;
  seed: number;
  duration_s: number;
  pnl: number;
  max_drawdown: number;
  peak_position: number;
  fills: number;
  rejects: Record<string, number>;
  alerts: Record<string, number>;
  killed: boolean;
}

export interface MemorySummary {
  key: string;
  sessions: number;
  last: MemoryEntry | null;
}

export interface MemoryFile {
  key: string;
  version: string;
  sessions: MemoryEntry[];
  block: string;
}

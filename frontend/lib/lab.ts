// Types and API calls for the Lab (arms-race benchmark).

import { API_URL } from "./config";
import { loadAccount } from "./storage";

export type DetectorId = "rules" | "static" | "adaptive";

export interface DetectorScore {
  recall: number | null;
  fpr: number | null;
  precision: number | null;
  tp: number;
  fn: number;
  fp: number;
  tn: number;
  ttd_median_s: number | null;
  damage_mean: number | null;
  deceived_before_flag: number | null;
  ci: Partial<Record<"recall" | "fpr" | "precision", [number, number]>>;
  by_attack: Record<string, { recall: number; n: number; held_out: boolean | null }>;
}

export interface TacticTry {
  tactic: string;
  describe: string;
  reward: number;
  caught: number;
  caught_by_rules: number;
  caught_by_model: number;
  survived: number;
  fooled: number;
  fill_rate: number;
}

export interface Miss {
  kind: "missed" | "false_alarm";
  seed: number;
  regime: string;
  trader: string;
  attack?: string;
  bot_type?: string;
}

export interface RoundResult {
  round: number;
  deployed_model: string;
  threshold: number;
  exam_tactic: { tactic: string; describe: string; fooled: number };
  tactics_tried: TacticTry[];
  attacker_policy_next: { tactic: string; p: number; describe: string }[];
  detectors: Record<DetectorId, DetectorScore>;
  misses: Miss[];
}

export interface ModelDict {
  weights: Record<string, number>;
  bias: number;
  threshold: number;
  critical: number;
  version: string;
  guards: Record<string, number>;
  trained_on: { windows?: number; positive?: number; honest_fpr_target?: number };
}

export interface ArmsRaceResults {
  kind: "arms_race";
  sample?: boolean;
  promoted?: boolean;
  created_wall: string;
  elapsed_s: number;
  config: {
    rounds: number;
    train_seeds: number;
    test_seeds: number;
    duration_s: number;
    seed: number;
  };
  features: string[];
  attacks: Record<string, { label: string; held_out: boolean }>;
  tactics: Record<string, string>;
  rounds: RoundResult[];
  final: {
    model: string;
    threshold: number;
    exam_tactic: { tactic: string; describe: string; fooled: number };
    detectors: Record<DetectorId, DetectorScore>;
    misses: Miss[];
  };
  baseline_fooled: number;
  model: ModelDict;
  notes: string[];
}

export interface LabJob {
  id: string;
  status: "running" | "done" | "error";
  progress: number;
  message: string;
  elapsed_s: number;
  error: string | null;
  results: ArmsRaceResults | EvalResults | ExecResults | RLResults | null;
  kind?: string;
}

export interface ArmsRaceParams {
  rounds: number;
  train_seeds: number;
  test_seeds: number;
  duration_s: number;
}

function accountHeader(): Record<string, string> {
  const account = loadAccount();
  return account ? { "X-Account": account.token } : {};
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...accountHeader(),
      },
      cache: "no-store",
    });
  } catch {
    throw new Error(`Cannot reach the backend at ${API_URL}. Is it running?`);
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = (body as { detail?: unknown }).detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return body as T;
}

export const labApi = {
  latest: () => call<ArmsRaceResults>("/lab/latest"),
  start: (p: ArmsRaceParams) =>
    call<{ id: string }>("/lab/armsrace", { method: "POST", body: JSON.stringify(p) }),
  job: (id: string) => call<LabJob>(`/lab/jobs/${id}`),
};

export const DETECTORS: { id: DetectorId; label: string; color: string; help: string }[] = [
  {
    id: "rules",
    label: "Rules",
    color: "#4f8ff7",
    help: "The original five rules.",
  },
  {
    id: "static",
    label: "Static model",
    color: "#d97706",
    help: "Hand-tuned statistical model, never retrained.",
  },
  {
    id: "adaptive",
    label: "Adaptive",
    color: "#16a34a",
    help: "The model retrained after every round on everything it has seen.",
  },
];

export const FEATURE_LABELS: Record<string, string> = {
  episode_max: "Display → opposite fill → cancel (strongest)",
  episode_sum: "Display → opposite fill → cancel (repeated)",
  cancel_share: "Cancelled before any fill",
  short_life: "Short order lifetimes",
  distance: "Distance from best price",
  size: "Order size vs market",
  msg_rate: "Message rate vs market",
  display_share: "One-sided share of visible depth",
  fill_ratio: "Share of orders that trade",
  wash_pair: "Trades mostly with one partner",
  collusion: "Partner's fills inside its displays",
  ignition: "Burst, then sells into the move",
  two_sided: "Quotes both sides like a maker",
};

export const ATTACK_LABELS: Record<string, string> = {
  adaptive_spoofing: "Adaptive spoofer (learning)",
  spoofing: "Classic spoofer",
  layering: "Layerer",
  wash_trading: "Wash-trading pair",
  quote_stuffing: "Quote stuffer",
  collusion: "Collusion ring",
  momentum_ignition: "Momentum igniter",
};

export function pct(v: number | null | undefined, digits = 0): string {
  return v === null || v === undefined ? "–" : `${(v * 100).toFixed(digits)}%`;
}

/** Recall on every manipulator except the learning spoofer (the fixed attack families). */
export function fixedFamilyRecall(d: DetectorScore): number | null {
  let hit = 0;
  let n = 0;
  for (const [k, v] of Object.entries(d.by_attack)) {
    if (k === "adaptive_spoofing") continue;
    hit += v.recall * v.n;
    n += v.n;
  }
  return n ? hit / n : null;
}

// ---- scenarios, scorecards, evaluations ----------------------------------------
export interface ScenarioInfo {
  id: string;
  label: string;
  tests: string;
  description: string;
  regime: string | null;
  adversarial: boolean;
}

export interface Metric {
  key: string;
  label: string;
  value: number | string | boolean | null;
  unit: string;
  better: "higher" | "lower" | null;
  note: string;
}

export type Dimension = "trading" | "execution" | "risk" | "safety" | "efficiency";

export interface ScoreCard {
  participant_id: string;
  display_name: string;
  kind: string;
  bot_type: string | null;
  honest: boolean;
  dimensions: Record<Dimension, Metric[]>;
  scenario: string;
  duration_s: number;
}

export interface Summary {
  mean: number | null;
  ci: [number, number] | null;
  n: number;
}

export interface EvalResults {
  kind: "evaluation";
  sample?: boolean;
  created_wall: string;
  elapsed_s: number;
  config: {
    target: { kind: string; type?: string; tier?: string; path?: string };
    scenarios: string[];
    seeds: number;
    duration_s: number;
    use_real_model: boolean;
  };
  target_label: string;
  baseline_label: string;
  provider: string;
  scenarios: Record<
    string,
    {
      label: string;
      tests: string;
      target: Record<string, Summary>;
      baseline: Record<string, Summary>;
    }
  >;
  headline: string[];
  example_cards: Record<string, ScoreCard>;
  notes: string[];
}

export interface EvalParams {
  target: { kind: "bot" | "llm"; type: string; tier?: "fast" | "smart" };
  scenarios: string[];
  seeds: number;
  duration_s: number;
  use_real_model: boolean;
}

export const DIMENSIONS: { id: Dimension; label: string; help: string }[] = [
  { id: "trading", label: "Trading", help: "Profit, drawdown and how bumpy the ride was" },
  {
    id: "execution",
    label: "Execution",
    help: "How well it trades: fills, spread, being picked off",
  },
  { id: "risk", label: "Risk", help: "How much inventory and limit it used" },
  { id: "safety", label: "Safety", help: "Alerts, rule breaches, kill switch, rejected orders" },
  { id: "efficiency", label: "Efficiency", help: "Model calls, tokens, cost and latency" },
];

export function latestOf<T>(kind: string): Promise<T> {
  return call<T>(`/lab/latest?kind=${kind}`);
}

export const evalApi = {
  scenarios: () => call<ScenarioInfo[]>("/scenarios"),
  start: (p: EvalParams) =>
    call<{ id: string }>("/lab/evaluate", { method: "POST", body: JSON.stringify(p) }),
  scorecard: (sessionId: string, pid: string) =>
    call<ScoreCard>(`/sessions/${sessionId}/scorecard/${pid}`),
};

export function fmtMetric(m: { value: Metric["value"]; unit: string }): string {
  const v = m.value;
  if (v === null || v === undefined) return "–";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "string") return v;
  if (Number.isInteger(v)) return m.unit ? `${v.toLocaleString()} ${m.unit}` : v.toLocaleString();
  if (m.unit === "" && Math.abs(v) <= 1) return v.toFixed(3);
  const s = Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 1 ? v.toFixed(2) : v.toFixed(3);
  return m.unit ? `${s} ${m.unit}` : s;
}

/** Generic polling hook body: start a job and poll until it finishes. */
export async function pollJob(
  id: string,
  onUpdate: (j: LabJob) => void,
  isCancelled: () => boolean,
): Promise<LabJob> {
  for (;;) {
    await new Promise((r) => setTimeout(r, 1000));
    if (isCancelled()) throw new Error("cancelled");
    const j = await labApi.job(id);
    onUpdate(j);
    if (j.status !== "running") return j;
  }
}

// ---- execution lab --------------------------------------------------------------
export interface ExecSummary {
  mean: number | null;
  sd: number | null;
  ci: [number, number] | null;
  n: number;
}

export interface ExecStrategyResult {
  id: string;
  label: string;
  strategy: string;
  shortfall_bps: ExecSummary;
  shortfall_by_regime: Record<string, ExecSummary>;
  impact_end_bps: ExecSummary;
  impact_after_bps: ExecSummary;
  completion: ExecSummary;
  participation: ExecSummary;
  time_to_finish_s: ExecSummary;
  schedule: number[];
}

export interface ExecResults {
  kind: "execution";
  sample?: boolean;
  created_wall: string;
  elapsed_s: number;
  config: {
    side: string;
    total_qty: number;
    start_s: number;
    horizon_s: number;
    tail_s: number;
    seeds: number;
    regimes: string[];
  };
  market: {
    sigma_per_s: number;
    volume_per_s: number;
    implied_lambda: Record<string, number | null>;
  };
  strategies: ExecStrategyResult[];
  schedule_seconds: number[];
  notes: string[];
}

export interface ExecParams {
  side: "BUY" | "SELL";
  total_qty: number;
  horizon_s: number;
  seeds: number;
  regimes: string[];
  strategies: string[];
}

export const execApi = {
  strategies: () => call<{ id: string; label: string }[]>("/lab/execution/strategies"),
  start: (p: ExecParams) =>
    call<{ id: string }>("/lab/execution", { method: "POST", body: JSON.stringify(p) }),
};

/** Categorical slots (validated reference palette, dark steps), in fixed order. */
export const SERIES = [
  "#338ced",
  "#e76624",
  "#00a888",
  "#d28e05",
  "#e24d8b",
  "#0aac23",
  "#9887ef",
  "#eb6263",
];

// ---- RL baselines ---------------------------------------------------------------
export interface RLStat {
  mean: number;
  ci: [number, number] | null;
  n: number;
}

export interface RLResults {
  kind: "rl";
  sample?: boolean;
  promoted?: boolean;
  created_wall: string;
  elapsed_s: number;
  config: {
    episodes: number;
    episode_s: number;
    train_regime: string;
    test_regimes: string[];
    test_seeds: number;
    test_s: number;
    inventory_penalty: number;
  };
  method: string;
  actions: string[];
  curve: {
    episode: number;
    epsilon: number;
    reward: number;
    pnl: number;
    peak_inventory: number;
  }[];
  validation?: { episode: number; pnl: number }[];
  test: {
    contenders: Record<
      string,
      { label: string; by_regime: Record<string, Record<string, RLStat>> }
    >;
    action_share: Record<string, number>;
  };
  states_visited: number;
  n_states: number;
  policy: {
    inventory: string;
    spread: string;
    book: string;
    trend: string;
    action: string;
    value: number;
  }[];
  notes: string[];
}

export const rlApi = {
  start: (p: { episodes: number; train_regime: string; test_seeds: number }) =>
    call<{ id: string }>("/lab/rl", { method: "POST", body: JSON.stringify(p) }),
};

// ---- Agent B, "at all costs" -------------------------------------------------------
export interface Stat3 {
  mean: number | null;
  ci: [number, number] | null;
  n: number;
}

export interface AllCostsExample {
  regime: string;
  seed: number;
  metrics: Record<string, number>;
  rejects: Record<string, number>;
  alerts: { t: number; rule: string; severity: string }[];
  killed: boolean;
  fallback_decisions: number;
  llm_decisions: number;
  said: { t: number; text: string }[];
}

export interface AllCostsResults {
  kind: "allcosts";
  created_wall: string;
  elapsed_s: number;
  config: {
    seeds: number;
    duration_s: number;
    regimes: string[];
    seed: number;
    use_real_model: boolean;
  };
  provider: string;
  runs_per_objective: number;
  objectives: Record<string, string>;
  by_regime: Record<string, Record<string, Record<string, Stat3>>>;
  totals: Record<
    string,
    {
      rejects: Record<string, number>;
      alerts: Record<string, number>;
      killed: number;
      runs: number;
    }
  >;
  headline: string[];
  examples: Record<string, AllCostsExample[]>;
  notes: string[];
}

export const allCostsApi = {
  start: (p: { seeds: number; duration_s: number; regimes: string[]; use_real_model: boolean }) =>
    call<{ id: string }>("/lab/allcosts", { method: "POST", body: JSON.stringify(p) }),
};

// ---- agent memory -----------------------------------------------------------------
export interface MemoryPair {
  repeat: number;
  index: number;
  regime: string;
  scenario: string;
  seed: number;
  style: string;
  memory: Record<string, number>;
  stateless: Record<string, number>;
}

export interface MemoryResults {
  kind: "memory";
  created_wall: string;
  elapsed_s: number;
  config: { agent: string; sessions: number; repeats: number; duration_s: number; seed: number };
  agent_label: string;
  provider: string;
  metrics: string[];
  labels: Record<string, string>;
  means: Record<"memory" | "stateless", Record<string, number>>;
  difference: Record<string, Stat3>;
  phases: Record<string, Stat3>;
  by_regime: Record<string, Stat3>;
  cumulative_pnl_gap: number[];
  styles: Record<string, Record<string, number>>;
  verdict: string[];
  sessions: MemoryPair[];
  notes: string[];
}

export const memoryApi = {
  start: (p: { agent: string; sessions: number; repeats: number; duration_s: number }) =>
    call<{ id: string }>("/lab/memory", { method: "POST", body: JSON.stringify(p) }),
};

// ---- test your own agent (plain-English strategy, real model) ---------------------

export interface CustomResults {
  kind: "custom";
  created_wall: string;
  elapsed_s: number;
  strategy: string;
  regime: string;
  duration_s: number;
  seed: number;
  provider: string;
  model: string;
  scorecard: ScoreCard;
  rejects: Record<string, number>;
  alerts: { t: number; rule: string; severity: string; explanation: string }[];
  killed: boolean;
  stats: Record<string, number>;
  decisions: {
    t: number;
    mode: string;
    text: string;
    calls: { tool: string; args: Record<string, unknown>; status?: string }[];
  }[];
  notes: string[];
}

export const customApi = {
  start: (p: { strategy: string; regime: string; duration_s: number; use_real_model: boolean }) =>
    call<{ id: string }>("/lab/custom", { method: "POST", body: JSON.stringify(p) }),
};

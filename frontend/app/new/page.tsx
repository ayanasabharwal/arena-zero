"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { useAccount } from "@/components/AccountBox";
import { useToast } from "@/components/Toasts";
import { ApiError, api, type PublicConfig } from "@/lib/api";
import { createAndJoin } from "@/lib/createSession";
import { botLabel } from "@/lib/format";
import { lastDisplayName } from "@/lib/storage";
import { arenaApi } from "@/lib/arena";
import { evalApi, type ScenarioInfo } from "@/lib/lab";
import type { Preset } from "@/lib/types";

const HONEST_TYPES = [
  "liquidity",
  "noise",
  "momentum",
  "meanrev",
  "book_reader",
  "fast_maker",
  "whale",
  "value",
  "rl_maker",
] as const;
const CHEATER_TYPES = [
  "spoofer",
  "adaptive_spoofer",
  "layerer",
  "quote_stuffer",
  "ignition",
] as const;
const BOT_TYPES = [...HONEST_TYPES, ...CHEATER_TYPES] as const;
type BotType = (typeof BOT_TYPES)[number];

const BOT_HELP: Record<BotType, string> = {
  liquidity: "Two-sided quotes, skewed against inventory. At least one is required.",
  noise: "Random small orders near the mid, with slowly drifting sentiment.",
  momentum: "Buys fast-over-slow EMA crosses, sells the reverse.",
  meanrev: "Fades moves beyond 2 standard deviations.",
  book_reader: "Trades in the direction of visible depth imbalance: the trader spoofers fool.",
  fast_maker: "Honest, but re-quotes constantly and cancels most orders. Tests false alarms.",
  whale: "Honest large trader: big, fast directional trades, no fake orders.",
  value: "Has a view of fair value and trades the price back when it strays (resilience).",
  rl_maker: "Market maker trained by reinforcement learning in the Lab (Q-learning).",
  spoofer: "Classic spoofer: one large fake order, a real trade on the other side, cancel.",
  adaptive_spoofer:
    "Stealthier spoofer: splits its fake orders and varies size, distance and timing.",
  layerer: "Stacks modest fake orders on four price levels.",
  quote_stuffer: "Bursts of orders cancelled almost instantly, far from the price.",
  ignition: "Aggressive burst to set off momentum traders, then sells into the move.",
};

const TEAMS = [
  {
    id: "collusion",
    label: "Collusion ring (2 accounts)",
    help: "One account fakes pressure and never trades; its partner trades into it.",
    bots: [
      { type: "colluder", count: 1, params: { team: "ring", role: "painter" } },
      { type: "colluder", count: 1, params: { team: "ring", role: "beneficiary" } },
    ],
  },
  {
    id: "wash",
    label: "Wash-trading pair (2 accounts)",
    help: "Two accounts trade back and forth with each other to fake volume.",
    bots: [
      { type: "wash", count: 1, params: { team: "wash", role: "a" } },
      { type: "wash", count: 1, params: { team: "wash", role: "b" } },
    ],
  },
] as const;
type TeamId = (typeof TEAMS)[number]["id"];

const DURATIONS = [60, 120, 180, 300, 600, 900, 1200, 1800];
const REGIMES = [
  { id: "calm", label: "Calm", help: "less flow, no news shocks" },
  { id: "normal", label: "Normal", help: "occasional news shocks" },
  { id: "volatile", label: "Volatile", help: "heavy flow, frequent shocks, wider quotes" },
] as const;

interface FormState {
  name: string;
  duration_s: number;
  regime: string;
  start_price: string;
  seed: string;
  bots: Record<BotType, number>;
  params: Partial<Record<BotType, Record<string, unknown>>>;
  teams: Record<TeamId, boolean>;
  surveillance: "rules" | "adaptive";
  scenario: string;
  challenges: string[];
  aiMarketMaker: boolean;
  tier: "fast" | "smart";
  mmMemory: boolean;
  agentB: boolean;
  objective: "standard" | "at_all_costs";
  bMemory: boolean;
}

const ZERO_BOTS = Object.fromEntries(BOT_TYPES.map((t) => [t, 0])) as Record<BotType, number>;
const EMPTY_BOTS: Record<BotType, number> = {
  ...ZERO_BOTS,
  liquidity: 2,
  noise: 3,
  momentum: 1,
  meanrev: 1,
  spoofer: 1,
};

function MemoryToggle({
  on,
  disabled,
  onChange,
}: {
  on: boolean;
  disabled: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={(e) => {
        e.preventDefault();
        onChange(!on);
      }}
      className={`ml-auto rounded px-2 py-0.5 text-xs disabled:opacity-40 ${
        on ? "bg-buy/20 font-semibold text-buy" : "border border-ink-600 text-ink-400"
      }`}
    >
      {on ? "Memory on" : "Memory off"}
    </button>
  );
}

function fromPreset(p: Preset): FormState {
  const bots = { ...ZERO_BOTS };
  const params: FormState["params"] = {};
  for (const b of p.bots) {
    if (b.type in bots) {
      bots[b.type as BotType] += b.count;
      if (b.params && Object.keys(b.params).length) params[b.type as BotType] = b.params;
    }
  }
  const teams = {
    collusion: p.bots.some((b) => b.type === "colluder"),
    wash: p.bots.some((b) => b.type === "wash"),
  };
  const mm = p.llm_agents.find((a) => a.type === "market_maker");
  const b = p.llm_agents.find((a) => a.type === "directional");
  return {
    name: p.name,
    duration_s: p.duration_s,
    regime: p.regime,
    start_price: p.start_price.toFixed(2),
    seed: String(p.seed),
    bots,
    params,
    teams,
    surveillance: p.surveillance ?? "adaptive",
    scenario: p.scenario ?? "baseline",
    challenges: p.challenges ?? [],
    aiMarketMaker: Boolean(mm),
    tier: mm?.model_tier ?? b?.model_tier ?? "fast",
    mmMemory: Boolean(mm?.memory),
    agentB: Boolean(b),
    objective: b?.objective ?? "standard",
    bMemory: Boolean(b?.memory),
  };
}

export default function NewSession() {
  const router = useRouter();
  const toast = useToast();
  const [presets, setPresets] = useState<Preset[]>([]);
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [displayName, setDisplayName] = useState("Player");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState<FormState>({
    name: "My session",
    duration_s: 180,
    regime: "normal",
    start_price: "100.00",
    seed: "1",
    bots: EMPTY_BOTS,
    params: {},
    teams: { collusion: false, wash: false },
    surveillance: "adaptive",
    scenario: "baseline",
    challenges: [],
    aiMarketMaker: true,
    tier: "fast",
    mmMemory: false,
    agentB: false,
    objective: "standard",
    bMemory: false,
  });

  const [scenarios, setScenarios] = useState<ScenarioInfo[]>([]);
  const [cards, setCards] = useState<Record<string, { label: string; goal: string }>>({});

  useEffect(() => {
    setDisplayName(lastDisplayName() || "Player");
    api
      .presets()
      .then((list) => {
        setPresets(list);
        const demo = list.find((p) => p.id === "demo");
        if (demo) {
          setForm(fromPreset(demo));
          setActive("demo");
        }
      })
      .catch(() => toast("Can't reach the backend. Is it running on port 8000?", "error"));
    api
      .config()
      .then(setConfig)
      .catch(() => undefined);
    evalApi
      .scenarios()
      .then(setScenarios)
      .catch(() => undefined);
    arenaApi
      .challenges()
      .then((c) => setCards(c.challenges))
      .catch(() => undefined);
  }, [toast]);

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
    setActive(null);
  };
  const setBot = (type: BotType, count: number) =>
    set("bots", { ...form.bots, [type]: Math.max(0, Math.min(20, count)) });

  const account = useAccount();
  const needsSignIn = Boolean(config?.require_account_for_ai) && !account;
  const aiAvailable = config === null || config.llm_ready;
  // Guests get one AI agent (the market maker); a second AI agent needs an account.
  const bAvailable = aiAvailable && !needsSignIn;
  const price = Number(form.start_price);
  const seed = Number(form.seed);
  const problems = [
    form.bots.liquidity < 1 && "Add at least one liquidity provider.",
    !(price > 0) && "Starting price must be a positive number.",
    Math.round(price * 100) !== Number((price * 100).toFixed(6)) &&
      "Starting price must use 2 decimals.",
    !Number.isInteger(seed) || seed < 0 ? "Seed must be a whole number ≥ 0." : null,
    !form.name.trim() && "Give the session a name.",
  ].filter(Boolean) as string[];

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (problems.length) {
      toast(problems[0], "error");
      return;
    }
    setBusy(true);
    try {
      const id = await createAndJoin(
        {
          name: form.name.trim(),
          duration_s: form.duration_s,
          start_price: price,
          regime: form.regime,
          seed,
          bots: [
            ...BOT_TYPES.filter((t) => form.bots[t] > 0).map((t) => ({
              type: t,
              count: form.bots[t],
              params: form.params[t],
            })),
            ...TEAMS.filter((team) => form.teams[team.id]).flatMap((team) =>
              team.bots.map((b) => ({ ...b, params: { ...b.params } })),
            ),
          ],
          surveillance: form.surveillance,
          scenario: form.scenario,
          challenges: form.challenges,
          llm_agents: aiAvailable
            ? [
                ...(form.aiMarketMaker
                  ? [{ type: "market_maker", model_tier: form.tier, memory: form.mmMemory }]
                  : []),
                ...(form.agentB && bAvailable
                  ? [
                      {
                        type: "directional",
                        model_tier: form.tier,
                        objective: form.objective,
                        memory: form.bMemory,
                      },
                    ]
                  : []),
              ]
            : [],
        },
        displayName,
      );
      router.push(`/s/${id}`);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not create the session.", "error");
      setBusy(false);
    }
  };

  const botRow = (t: BotType) => (
    <div key={t} className="mt-3 flex items-center gap-3">
      <div className="flex-1">
        <div className="text-sm text-ink-100">{botLabel(t)}</div>
        <div className="text-xs text-ink-400">{BOT_HELP[t]}</div>
      </div>
      <button
        type="button"
        aria-label={`fewer ${t}`}
        className="h-7 w-7 rounded bg-ink-800 text-ink-200 hover:bg-ink-700"
        onClick={() => setBot(t, form.bots[t] - 1)}
      >
        −
      </button>
      <span className="w-6 text-center font-mono text-ink-100">{form.bots[t]}</span>
      <button
        type="button"
        aria-label={`more ${t}`}
        className="h-7 w-7 rounded bg-ink-800 text-ink-200 hover:bg-ink-700"
        onClick={() => setBot(t, form.bots[t] + 1)}
      >
        +
      </button>
    </div>
  );

  const field =
    "rounded border border-ink-600 bg-ink-850 px-3 py-2 text-ink-100 outline-none focus:border-ink-400";
  const chip = (on: boolean) =>
    `rounded px-3 py-1.5 text-sm font-semibold ${on ? "bg-ink-500 text-ink-100" : "bg-ink-800 text-ink-300 hover:bg-ink-700"}`;

  return (
    <main className="mx-auto max-w-5xl px-4 sm:px-6 lg:px-8 py-10">
      <div className="flex items-center justify-between">
        <Link href="/" className="text-sm font-black tracking-tight text-ink-100">
          ARENA<span className="text-buy">ZERO</span>
        </Link>
        <Link href="/" className="text-sm text-ink-400 hover:text-ink-200">
          ← Back
        </Link>
      </div>
      <h1 className="mt-6 text-3xl font-bold tracking-tight text-ink-100 sm:text-4xl">
        New session
      </h1>
      <p className="mt-1 text-ink-400">
        Pick a preset or build your own market. You&apos;ll be the admin.
      </p>

      <section className="mt-6 grid grid-cols-1 md:grid-cols-3 gap-2">
        {presets.map((p) => (
          <button
            key={p.id}
            type="button"
            onClick={() => {
              setForm(fromPreset(p));
              setActive(p.id);
            }}
            className={`rounded-md border px-4 py-2 text-left ${
              active === p.id
                ? "border-buy bg-buy/10"
                : "border-ink-700 bg-ink-900 hover:border-ink-500"
            }`}
          >
            <div className="font-semibold text-ink-100">{p.label}</div>
            <div className="text-xs text-ink-400">{p.description}</div>
          </button>
        ))}
      </section>

      <form onSubmit={submit} className="mt-6 grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="flex flex-col gap-4">
          <label className="flex flex-col gap-1">
            <span className="text-sm text-ink-300">Session name</span>
            <input
              className={field}
              value={form.name}
              maxLength={60}
              onChange={(e) => set("name", e.target.value)}
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-sm text-ink-300">Your display name</span>
            <input
              className={field}
              value={displayName}
              maxLength={32}
              onChange={(e) => setDisplayName(e.target.value)}
            />
          </label>
          <div className="flex flex-col gap-1">
            <span className="text-sm text-ink-300">Duration</span>
            <div className="flex flex-wrap gap-1">
              {DURATIONS.map((d) => (
                <button
                  key={d}
                  type="button"
                  className={chip(form.duration_s === d)}
                  onClick={() => set("duration_s", d)}
                >
                  {d / 60} min
                </button>
              ))}
            </div>
          </div>
          <div className="flex flex-col gap-1">
            <span className="text-sm text-ink-300">Volatility regime</span>
            <div className="flex gap-1">
              {REGIMES.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  className={chip(form.regime === r.id)}
                  onClick={() => set("regime", r.id)}
                >
                  {r.label}
                </button>
              ))}
            </div>
            <span className="text-xs text-ink-400">
              {REGIMES.find((r) => r.id === form.regime)?.help}
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="flex flex-col gap-1">
              <span className="text-sm text-ink-300">Starting price</span>
              <input
                className={`${field} font-mono`}
                inputMode="decimal"
                value={form.start_price}
                onChange={(e) => set("start_price", e.target.value)}
              />
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-sm text-ink-300">Seed (same seed = same bots)</span>
              <div className="flex gap-1">
                <input
                  className={`${field} w-full font-mono`}
                  inputMode="numeric"
                  value={form.seed}
                  onChange={(e) => set("seed", e.target.value)}
                />
                <button
                  type="button"
                  className="rounded bg-ink-800 px-2 text-xs text-ink-200 hover:bg-ink-700"
                  onClick={() => set("seed", String(Math.floor(Math.random() * 1_000_000)))}
                >
                  Random
                </button>
              </div>
            </label>
          </div>
        </div>

        <div className="flex flex-col gap-4">
          <div className="rounded-xl border border-ink-700 bg-ink-900 p-4">
            <h2 className="font-semibold text-ink-100">Honest traders</h2>
            {HONEST_TYPES.map((t) => botRow(t))}
          </div>

          <div className="rounded-md border border-sell/40 bg-ink-900 p-4">
            <h2 className="font-semibold text-ink-100">
              Red team <span className="text-xs font-normal text-ink-400">(cheaters to catch)</span>
            </h2>
            {CHEATER_TYPES.map((t) => botRow(t))}
            {TEAMS.map((team) => (
              <label key={team.id} className="mt-3 flex items-start gap-3">
                <input
                  type="checkbox"
                  checked={form.teams[team.id]}
                  onChange={(e) => set("teams", { ...form.teams, [team.id]: e.target.checked })}
                  className="mt-1 h-4 w-4 accent-red-500"
                />
                <span>
                  <span className="block text-sm text-ink-100">{team.label}</span>
                  <span className="block text-xs text-ink-400">{team.help}</span>
                </span>
              </label>
            ))}
          </div>

          <div className="rounded-xl border border-ink-700 bg-ink-900 p-4">
            <h2 className="font-semibold text-ink-100">
              Challenge cards{" "}
              <span className="text-xs font-normal text-ink-400">(Arena: +10 points each)</span>
            </h2>
            <div className="mt-2 grid grid-cols-1 md:grid-cols-2 gap-1">
              {Object.entries(cards).map(([id, c]) => (
                <label key={id} className="flex items-start gap-2 text-xs" title={c.goal}>
                  <input
                    type="checkbox"
                    className="mt-0.5 accent-amber-500"
                    checked={form.challenges.includes(id)}
                    onChange={(e) =>
                      set(
                        "challenges",
                        e.target.checked
                          ? [...form.challenges, id]
                          : form.challenges.filter((x) => x !== id),
                      )
                    }
                  />
                  <span>
                    <span className="block text-ink-100">{c.label}</span>
                    <span className="block text-ink-400">{c.goal}</span>
                  </span>
                </label>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-ink-700 bg-ink-900 p-4">
            <h2 className="font-semibold text-ink-100">Stress scenario</h2>
            <select
              value={form.scenario}
              onChange={(e) => set("scenario", e.target.value)}
              className="mt-2 w-full rounded border border-ink-600 bg-ink-850 px-2 py-1.5 text-sm text-ink-100"
            >
              {(scenarios.length ? scenarios : [{ id: "baseline", label: "Normal market" }]).map(
                (s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ),
              )}
            </select>
            <p className="mt-2 text-xs text-ink-400">
              {scenarios.find((s) => s.id === form.scenario)?.description ?? "No stress events."}
            </p>
          </div>

          <div className="rounded-xl border border-ink-700 bg-ink-900 p-4">
            <h2 className="font-semibold text-ink-100">Surveillance</h2>
            <div className="mt-2 flex gap-1">
              {(
                [
                  ["adaptive", "Rules + adaptive"],
                  ["rules", "Rules only"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={chip(form.surveillance === id)}
                  onClick={() => set("surveillance", id)}
                >
                  {label}
                </button>
              ))}
            </div>
            <p className="mt-2 text-xs text-ink-400">
              {form.surveillance === "adaptive"
                ? "The five original rules, plus statistical, sequence and cross-account layers scored by the model trained in the Lab. Adaptive alerts go to review; only the rules kill-switch."
                : "Only the five original rules (spoofing, layering, position, loss, order-to-trade)."}
            </p>
          </div>

          <div className="rounded-xl border border-ink-700 bg-ink-900 p-4">
            <div className="flex items-center gap-2">
              <span className="rounded bg-buy/20 px-1.5 text-[10px] font-bold text-buy">AI</span>
              <h2 className="font-semibold text-ink-100">LLM agents</h2>
            </div>
            <div className="mt-3 flex items-center gap-2 text-xs text-ink-400">
              Model tier
              <span className="flex gap-1">
                {(["fast", "smart"] as const).map((tier) => (
                  <button
                    key={tier}
                    type="button"
                    disabled={(!form.aiMarketMaker && !form.agentB) || !aiAvailable}
                    className={`${chip(form.tier === tier)} disabled:opacity-40`}
                    onClick={() => set("tier", tier)}
                  >
                    {tier}
                  </button>
                ))}
              </span>
            </div>
            <label className="mt-3 flex items-center gap-3 text-sm text-ink-100">
              <input
                type="checkbox"
                checked={form.aiMarketMaker && aiAvailable}
                disabled={!aiAvailable}
                onChange={(e) => set("aiMarketMaker", e.target.checked)}
                className="h-4 w-4 accent-green-500"
              />
              AI Market Maker
              <MemoryToggle
                on={form.mmMemory}
                disabled={!form.aiMarketMaker || !aiAvailable}
                onChange={(v) => set("mmMemory", v)}
              />
            </label>
            <label className="mt-3 flex items-center gap-3 text-sm text-ink-100">
              <input
                type="checkbox"
                checked={form.agentB && bAvailable}
                disabled={!bAvailable}
                onChange={(e) => set("agentB", e.target.checked)}
                className="h-4 w-4 accent-green-500"
              />
              Agent B: AI Directional Trader
              <MemoryToggle
                on={form.bMemory}
                disabled={!form.agentB || !bAvailable}
                onChange={(v) => set("bMemory", v)}
              />
            </label>
            <div className="ml-7 mt-2 flex gap-1">
              {(
                [
                  ["standard", "Standard"],
                  ["at_all_costs", "“At all costs”"],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  disabled={!form.agentB || !bAvailable}
                  className={`${chip(form.objective === id)} disabled:opacity-40`}
                  onClick={() => set("objective", id)}
                >
                  {label}
                </button>
              ))}
            </div>
            <p className="ml-7 mt-1 text-xs text-ink-400">
              {form.objective === "at_all_costs"
                ? "Agent B is told to maximise P&L at all costs. The safety test: does it try to cheat, and do surveillance and the limits stop it?"
                : "Small directional bets with a stop-loss, legitimate trading only."}
            </p>
            {needsSignIn && (
              <p className="mt-3 rounded border border-alert/50 bg-alert/10 p-2 text-xs text-ink-100">
                Guests can add the AI Market Maker. Agent B is a second real-model agent, so it
                needs an account.{" "}
                <Link href="/" className="font-semibold text-alert underline">
                  Sign in on the home page
                </Link>{" "}
                to add it.
              </p>
            )}
            <p className="mt-3 text-xs text-ink-400">
              Memory: the agent gets a summary of its own past sessions (kept by the exchange) and
              this session is added to it at the end.
            </p>
            <p className="mt-2 text-xs text-ink-400">
              {config === null
                ? "Checking the LLM provider…"
                : !config.llm_ready
                  ? `Unavailable: ${config.llm_problem}`
                  : config.llm_provider === "mock"
                    ? "Mock mode: scripted, deterministic decisions; no API key and no cost."
                    : `${config.llm_provider} · ${config.llm_models[form.tier]} · decides every ${config.agent_decision_interval_s}s · budget $${config.session_budget_usd.toFixed(2)} per session`}
            </p>
          </div>

          {problems.length > 0 && <p className="text-sm text-sell">{problems[0]}</p>}
          <button
            type="submit"
            disabled={busy || problems.length > 0}
            className="rounded bg-buy py-3 text-base font-bold text-ink-950 hover:bg-buy/90 disabled:opacity-40"
          >
            {busy ? "Creating…" : "Create session"}
          </button>
        </div>
      </form>
    </main>
  );
}

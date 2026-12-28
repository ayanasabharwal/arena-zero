"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";

import { AccountBox, useAccount } from "@/components/AccountBox";
import { useToast } from "@/components/Toasts";
import { ApiError, api, type SavedSession } from "@/lib/api";
import { createAndJoin } from "@/lib/createSession";
import { lastDisplayName, rememberDisplayName, saveCreds } from "@/lib/storage";
import type { Preset } from "@/lib/types";

const EXPLAINER = [
  {
    title: "A real exchange",
    body: "One asset, ZERO, on a central limit order book with price-time priority. Every order, human or machine, goes through the same matching engine and the same risk checks.",
  },
  {
    title: "Humans vs machines",
    body: "Trade against an LLM market-making agent that acts through tool calls, plus market makers, momentum and mean-reversion bots, noise traders and a spoofer. Click-to-trade, live P&L, live leaderboard.",
  },
  {
    title: "Surveillance that bites",
    body: "Five rules plus an adaptive layer that reads order sequences and links between accounts. It catches spoofing, layering, wash trading, collusion and order spam, with evidence for every alert.",
  },
];

export default function Landing() {
  const router = useRouter();
  const toast = useToast();
  const [presets, setPresets] = useState<Preset[]>([]);
  const [name, setName] = useState("");
  const [joinId, setJoinId] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [backendDown, setBackendDown] = useState(false);
  const account = useAccount();

  useEffect(() => {
    setName(lastDisplayName() || "Trader");
    api
      .presets()
      .then(setPresets)
      .catch(() => setBackendDown(true));
  }, []);

  const displayName = () => account?.username ?? (name.trim().slice(0, 32) || "Trader");

  const quickDemo = async () => {
    const demo = presets.find((p) => p.id === "demo");
    if (!demo) return;
    setBusy("demo");
    try {
      const id = await createAndJoin(
        {
          name: demo.name,
          duration_s: demo.duration_s,
          start_price: demo.start_price,
          regime: demo.regime,
          bots: demo.bots.map((b) => ({ type: b.type, count: b.count, params: b.params })),
          surveillance: demo.surveillance,
          scenario: demo.scenario,
          llm_agents: demo.llm_agents,
          seed: demo.seed,
        },
        displayName(),
      );
      router.push(`/s/${id}`);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not create the session.", "error");
      setBusy(null);
    }
  };

  const join = async (e: FormEvent) => {
    e.preventDefault();
    const id = joinId.trim();
    if (!id) return;
    setBusy("join");
    try {
      const joined = await api.join(id, displayName());
      rememberDisplayName(displayName());
      saveCreds(id, {
        token: joined.token,
        participantId: joined.participant_id,
        displayName: displayName(),
      });
      router.push(`/s/${id}`);
    } catch (err) {
      toast(err instanceof ApiError ? err.message : "Could not join.", "error");
      setBusy(null);
    }
  };

  return (
    <div className="relative overflow-hidden">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-x-0 top-0 h-[560px] hero-grid"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -left-40 -top-40 h-[480px] w-[480px] animate-glow rounded-full bg-buy/20 blur-3xl"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -right-32 top-24 h-[360px] w-[360px] animate-glow rounded-full bg-alert/10 blur-3xl [animation-delay:-4s]"
      />
      <main className="relative mx-auto flex min-h-screen max-w-6xl flex-col px-4 py-10 sm:px-6 md:py-16 lg:px-8">
        <div className="stagger">
          <p className="inline-flex w-fit items-center gap-2 rounded-full border border-buy/30 bg-buy/10 px-3 py-1 text-xs font-semibold text-buy">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-buy" />
            Live AI agents · real surveillance
          </p>
          <h1 className="mt-5 text-5xl font-bold tracking-tight text-ink-100 sm:text-6xl md:text-7xl">
            ARENA<span className="text-buy">ZERO</span>
          </h1>
          <p className="mt-5 max-w-3xl text-lg text-ink-200 sm:text-xl">
            A live trading floor where AI agents and humans compete, and a surveillance agent
            catches the ones that cheat.
          </p>
          <p className="mt-2 max-w-3xl text-ink-400">
            Play it as a game, or use it as a lab for testing whether trading agents are safe before
            they touch real markets.
          </p>
        </div>

        <section className="stagger mt-10 grid grid-cols-1 gap-4 md:grid-cols-2">
          <Link
            href="/arena"
            className="lift group flex flex-col rounded-xl border border-alert/40 bg-alert/5 p-6 hover:border-alert/70 hover:bg-alert/10"
          >
            <span className="text-xs font-black tracking-widest text-alert">ARENA ZERO · PLAY</span>
            <span className="mt-2 font-display text-xl font-semibold text-ink-100">
              Rooms, the weekly market and the league
            </span>
            <span className="mt-1 flex-1 text-sm text-ink-300">
              Trade against friends, bots and AI agents, or play Regulator and catch the cheaters
              before surveillance does. Challenge cards, achievements and a weekly league.
            </span>
            <span className="mt-4 text-sm font-semibold text-alert">
              Play{" "}
              <span className="inline-block transition-transform group-hover:translate-x-1">→</span>
            </span>
          </Link>
          <Link
            href="/lab"
            className="lift group flex flex-col rounded-xl border border-buy/40 bg-buy/5 p-6 hover:border-buy/70 hover:bg-buy/10"
          >
            <span className="text-xs font-black tracking-widest text-buy">ARENA ZERO · LABS</span>
            <span className="mt-2 font-display text-xl font-semibold text-ink-100">
              Benchmarks for trading agents
            </span>
            <span className="mt-1 flex-1 text-sm text-ink-300">
              The surveillance arms race, stress-test report cards, the execution lab, an RL market
              maker, Agent B told to win &ldquo;at all costs&rdquo;, and whether memory makes agents
              better or riskier.
            </span>
            <span className="mt-4 text-sm font-semibold text-buy">
              Open Labs{" "}
              <span className="inline-block transition-transform group-hover:translate-x-1">→</span>
            </span>
          </Link>
        </section>

        <section className="stagger mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
          {EXPLAINER.map((item, i) => (
            <div
              key={item.title}
              className="lift rounded-xl border border-ink-700 bg-ink-900/80 p-5 backdrop-blur hover:border-ink-500"
            >
              <div className="text-xs font-bold text-ink-400">0{i + 1}</div>
              <h2 className="mt-1 font-semibold text-ink-100">{item.title}</h2>
              <p className="mt-1 text-sm text-ink-300">{item.body}</p>
            </div>
          ))}
        </section>

        {backendDown && (
          <p className="mt-8 rounded border border-sell/60 bg-sell/10 p-3 text-sm text-ink-100">
            Can&apos;t reach the trading server right now. It may be waking up: refresh in a few
            seconds.
          </p>
        )}

        <section className="mt-10 grid animate-fade-up grid-cols-1 gap-6 [animation-delay:200ms] lg:grid-cols-[1fr_320px]">
          <div className="flex flex-col gap-6">
            <div className="flex flex-col justify-center gap-3 rounded-xl border border-ink-700 bg-ink-900/80 p-6 backdrop-blur">
              <h2 className="text-lg font-semibold text-ink-100">Start a market</h2>
              <p className="text-sm text-ink-300">
                Choose the duration, volatility, bot mix and AI agents, or use a preset. You&apos;ll
                be the session admin.
              </p>
              <div className="mt-2 flex flex-col gap-3 sm:flex-row">
                <Link
                  href="/new"
                  className="rounded-lg bg-buy px-6 py-3 text-center text-sm font-bold text-ink-950 shadow-[0_0_24px_-6px_rgb(34_197_94/0.6)] hover:bg-buy/90 hover:shadow-[0_0_32px_-4px_rgb(34_197_94/0.8)]"
                >
                  Create session
                </Link>
                <button
                  type="button"
                  disabled={busy !== null || !presets.some((p) => p.id === "demo")}
                  onClick={quickDemo}
                  className="rounded-lg border border-buy/60 px-6 py-3 text-sm font-semibold text-buy hover:bg-buy/10 disabled:opacity-40"
                >
                  {busy === "demo" ? "Creating…" : "Quick start: Demo, catch the spoofer"}
                </button>
              </div>
              <p className="text-xs text-ink-400">
                Demo: 3 minutes, seed 1, an AI market maker, two rule-based market makers, mixed
                traders and one spoofer.
              </p>
            </div>
            <SavedSessions />
          </div>

          <div className="flex flex-col gap-4">
            <AccountBox />
            {!account && (
              <label className="block">
                <span className="text-sm font-semibold text-ink-100">Guest display name</span>
                <input
                  value={name}
                  maxLength={32}
                  onChange={(e) => setName(e.target.value)}
                  className="mt-1 w-full rounded border border-ink-600 bg-ink-850 px-3 py-2 text-ink-100 outline-none focus:border-ink-400"
                />
              </label>
            )}
            <form onSubmit={join} className="rounded-md border border-ink-700 bg-ink-900 p-4">
              <h2 className="font-semibold text-ink-100">Join session</h2>
              <p className="mt-1 text-sm text-ink-400">Paste a session id from the host.</p>
              <input
                value={joinId}
                placeholder="e.g. 3f9a1c2b7d"
                onChange={(e) => setJoinId(e.target.value)}
                className="mt-2 w-full rounded border border-ink-600 bg-ink-850 px-3 py-2 font-mono text-ink-100 outline-none focus:border-ink-400"
              />
              <button
                type="submit"
                disabled={busy !== null || !joinId.trim()}
                className="mt-3 w-full rounded bg-ink-600 py-2 text-sm font-bold text-ink-100 hover:bg-ink-500 disabled:opacity-40"
              >
                {busy === "join" ? "Joining…" : "Join"}
              </button>
            </form>
          </div>
        </section>
      </main>
    </div>
  );
}

/** Finished sessions saved on this computer (yours first if you're signed in). */
function SavedSessions() {
  const account = useAccount();
  const [rows, setRows] = useState<SavedSession[] | null>(null);
  const [mine, setMine] = useState(false);
  useEffect(() => {
    api
      .savedSessions(mine && !!account)
      .then(setRows)
      .catch(() => setRows([]));
  }, [mine, account]);
  if (!rows) return null;
  return (
    <div className="rounded-md border border-ink-700 bg-ink-900 p-6">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold text-ink-100">Saved sessions</h2>
        {account && (
          <div className="flex gap-3 text-xs">
            {[false, true].map((m) => (
              <button
                key={String(m)}
                type="button"
                onClick={() => setMine(m)}
                className={mine === m ? "font-semibold text-ink-100" : "text-ink-400"}
              >
                {m ? "Mine" : "All"}
              </button>
            ))}
          </div>
        )}
      </div>
      {rows.length === 0 ? (
        <p className="mt-2 text-sm text-ink-400">
          Finished sessions are saved here, so you can open their results and replay them after a
          restart.
        </p>
      ) : (
        <table className="mt-3 w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-ink-400">
              <th className="pb-2 font-normal">Session</th>
              <th className="pb-2 font-normal">Market</th>
              <th className="pb-2 font-normal">Players</th>
              <th className="pb-2 font-normal">Winner</th>
              <th className="pb-2 font-normal">Saved</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, 8).map((r) => (
              <tr key={r.session_id} className="border-t border-ink-800">
                <td className="py-2 text-ink-100">{r.name}</td>
                <td className="py-2 text-ink-300">
                  {r.regime}
                  {r.scenario !== "baseline" ? ` · ${r.scenario.replace(/_/g, " ")}` : ""}
                </td>
                <td className="py-2 text-ink-300">{r.players.join(", ") || "bots only"}</td>
                <td className="py-2 text-ink-300">{r.winner ?? "–"}</td>
                <td className="py-2 text-ink-400">
                  {new Date(r.saved_at * 1000).toLocaleString([], {
                    month: "short",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </td>
                <td className="py-2 text-right">
                  <Link
                    href={`/s/${r.session_id}/results`}
                    className="text-xs font-semibold text-buy"
                  >
                    Results
                  </Link>{" "}
                  <Link
                    href={`/s/${r.session_id}/replay`}
                    className="ml-2 text-xs font-semibold text-ink-300"
                  >
                    Replay
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

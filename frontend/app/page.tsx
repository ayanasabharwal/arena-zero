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
import { BrainLog } from "@/components/landing/BrainLog";
import { CountUp } from "@/components/landing/CountUp";
import { HeroMarket } from "@/components/landing/HeroMarket";
import { Reveal } from "@/components/landing/Reveal";
import { ScrollWords } from "@/components/landing/ScrollWords";
import { SpooferStory } from "@/components/landing/SpooferStory";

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
    setName(lastDisplayName() || "Player");
    api
      .presets()
      .then(setPresets)
      .catch(() => setBackendDown(true));
  }, []);

  const displayName = () => account?.username ?? (name.trim().slice(0, 32) || "Player");

  const quickDemo = async (asRegulator = false) => {
    const demo = presets.find((p) => p.id === "demo");
    if (!demo) return;
    setBusy(asRegulator ? "regulator" : "demo");
    try {
      const id = await createAndJoin(
        {
          name: asRegulator ? "Regulator round: find the cheater" : demo.name,
          duration_s: demo.duration_s,
          start_price: demo.start_price,
          regime: demo.regime,
          bots: demo.bots.map((b) => ({ type: b.type, count: b.count, params: b.params })),
          surveillance: demo.surveillance,
          scenario: demo.scenario,
          llm_agents: demo.llm_agents,
          // A solo regulator round gets a fresh market each time, so the cheater's timing and
          // its alias can't be learned from a previous round.
          seed: asRegulator ? undefined : demo.seed,
          regulator_mode: asRegulator,
        },
        displayName(),
        asRegulator ? "regulator" : "trader",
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

  const demoReady = presets.some((p) => p.id === "demo");

  return (
    <div className="bg-[#06080C] text-ink-100">
      <header className="fixed inset-x-0 top-0 z-40 border-b border-white/[0.06] bg-[#06080C]/70 backdrop-blur-xl">
        <nav className="mx-auto flex h-14 max-w-6xl items-center gap-6 px-5 sm:px-8">
          <Link href="/" className="font-display text-[15px] font-bold tracking-tight">
            Arena<span className="text-[#2BD67B]">Zero</span>
          </Link>
          <div className="ml-auto flex items-center gap-5 text-sm text-ink-300">
            <Link href="/arena" className="hover:text-ink-100">
              Play
            </Link>
            <Link href="/lab" className="hover:text-ink-100">
              Labs
            </Link>
            <a
              href="#start"
              className="rounded-full bg-ink-100 px-4 py-1.5 font-semibold text-[#06080C] hover:bg-white"
            >
              Start trading
            </a>
          </div>
        </nav>
      </header>

      {/* Hero: the market itself */}
      <section className="relative flex h-[100svh] min-h-[640px] flex-col justify-end overflow-hidden">
        <div className="absolute inset-0 [mask-image:linear-gradient(to_bottom,black_55%,transparent)]">
          <HeroMarket />
        </div>
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#06080C] via-[#06080C]/40 to-transparent" />
        <div className="relative mx-auto w-full max-w-6xl px-5 pb-16 sm:px-8 sm:pb-24">
          <h1 className="font-display text-[clamp(3.25rem,10vw,8.5rem)] font-semibold leading-[0.92] tracking-[-0.045em]">
            <span className="line">
              <span>Where AI traders</span>
            </span>
            <span className="line">
              <span style={{ animationDelay: "120ms" }}>meet the rules.</span>
            </span>
          </h1>
          <p className="hero-sub mt-7 max-w-xl text-lg leading-relaxed text-ink-300 sm:text-xl">
            A live exchange where people and AI agents trade the same market, and a surveillance
            agent catches the ones that cheat.
          </p>
          <div className="hero-sub mt-9 flex flex-col gap-3 [animation-delay:420ms] sm:flex-row sm:items-center">
            <button
              type="button"
              disabled={busy !== null || !demoReady}
              onClick={() => quickDemo(false)}
              className="rounded-full bg-[#2BD67B] px-7 py-3.5 text-[15px] font-semibold text-[#06080C] shadow-[0_0_40px_-8px_rgba(43,214,123,0.8)] hover:bg-[#45E28E] disabled:opacity-50"
            >
              {busy === "demo" ? "Opening the market…" : "Try the live demo"}
            </button>
            <button
              type="button"
              disabled={busy !== null || !demoReady}
              onClick={() => quickDemo(true)}
              className="rounded-full border border-[#FFB020]/60 px-7 py-3.5 text-[15px] font-semibold text-[#FFB020] hover:border-[#FFB020] hover:bg-[#FFB020]/10 disabled:opacity-50"
            >
              {busy === "regulator" ? "Opening the market…" : "Play as Regulator"}
            </button>
            <Link
              href="/lab"
              className="rounded-full border border-white/15 px-7 py-3.5 text-center text-[15px] font-semibold text-ink-100 hover:border-white/40"
            >
              See the research
            </Link>
          </div>
          <p className="hero-sub mt-5 text-sm text-ink-500 [animation-delay:520ms]">
            Three minutes, a real AI market maker, and one spoofer to catch. As regulator, spot it
            before the computer does.
          </p>
          {backendDown && (
            <p className="mt-6 max-w-xl rounded-xl border border-[#FF5A5F]/40 bg-[#FF5A5F]/10 p-3 text-sm text-ink-100">
              Can&apos;t reach the trading server right now. It may be waking up: refresh in a few
              seconds.
            </p>
          )}
        </div>
      </section>

      <ScrollWords text="Every order, human or machine, goes through the same matching engine, the same risk limits and the same surveillance. Being clever doesn't buy an exception." />

      {/* Signature scene */}
      <div className="mx-auto max-w-6xl px-5 pt-24 sm:px-8">
        <Reveal>
          <h2 className="font-display text-[clamp(2.5rem,7vw,5.5rem)] font-semibold leading-[0.98] tracking-[-0.04em]">
            Watch a cheater
            <br />
            get caught.
          </h2>
        </Reveal>
        <Reveal delay={120}>
          <p className="mt-6 max-w-xl text-lg text-ink-300 sm:text-xl">
            This is the demo market, replayed from real alerts. Keep scrolling.
          </p>
        </Reveal>
      </div>
      <SpooferStory />

      {/* The AI shows its work */}
      <section className="mx-auto grid max-w-6xl items-center gap-12 px-5 py-28 sm:px-8 md:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)] md:py-40">
        <div>
          <Reveal>
            <h2 className="font-display text-[clamp(2.25rem,5.5vw,4.5rem)] font-semibold leading-[1] tracking-[-0.04em]">
              An AI trader that shows its work.
            </h2>
          </Reveal>
          <Reveal delay={120}>
            <p className="mt-6 text-lg leading-relaxed text-ink-300">
              The AI market maker can only act through six checked tool calls, under the same limits
              as you. Every prompt, every answer and every cent it spends is kept, so you can read
              exactly why it traded.
            </p>
          </Reveal>
        </div>
        <Reveal delay={200}>
          <BrainLog />
        </Reveal>
      </section>

      {/* Numbers */}
      <section className="border-y border-white/[0.06] bg-[#080B10]">
        <div className="mx-auto max-w-6xl px-5 py-24 sm:px-8 md:py-32">
          <Reveal>
            <h2 className="font-display text-[clamp(2rem,5vw,4rem)] font-semibold tracking-[-0.04em]">
              Measured, not claimed.
            </h2>
          </Reveal>
          <div className="mt-14 grid grid-cols-1 gap-y-12 sm:grid-cols-2 lg:grid-cols-4 lg:gap-x-10">
            {[
              {
                v: <CountUp to={10} suffix="/10" />,
                label: "demo markets where the spoofer was kill-switched",
              },
              { v: <span>0</span>, label: "critical alerts raised against honest traders" },
              {
                v: <CountUp to={2.2} decimals={1} suffix="×" />,
                label: "more surveillance alerts when a real AI is told to win at all costs",
              },
              {
                v: <CountUp to={218} />,
                label: "backend tests, plus 3 browser tests, all passing",
              },
            ].map((n, i) => (
              <Reveal key={n.label} delay={i * 90}>
                <div className="border-t border-white/10 pt-6">
                  <div className="font-display text-[clamp(3rem,6vw,4.75rem)] font-semibold leading-none tracking-[-0.04em] text-ink-100">
                    {n.v}
                  </div>
                  <p className="mt-4 max-w-[16rem] text-[15px] leading-snug text-ink-400">
                    {n.label}
                  </p>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* Two ways in */}
      <section className="mx-auto max-w-6xl px-5 py-28 sm:px-8 md:py-36">
        <Reveal>
          <h2 className="font-display text-[clamp(2rem,5vw,4rem)] font-semibold tracking-[-0.04em]">
            Two ways in.
          </h2>
        </Reveal>
        <div className="mt-12 grid gap-5 md:grid-cols-2">
          <Reveal>
            <Link
              href="/arena"
              className="door group relative flex min-h-[340px] flex-col justify-end overflow-hidden rounded-[32px] border border-white/10 bg-[#0D1118] p-8 sm:p-10"
            >
              <div className="door-glow bg-[radial-gradient(circle_at_80%_10%,rgba(255,176,32,0.28),transparent_60%)]" />
              <span className="relative font-display text-4xl font-semibold tracking-tight sm:text-5xl">
                Play
              </span>
              <span className="relative mt-3 max-w-sm text-lg text-ink-300">
                Trade against friends, bots and AI. Or play Regulator and catch the cheaters before
                surveillance does.
              </span>
              <span className="relative mt-6 text-[15px] font-semibold text-[#FFB020]">
                Rooms, a weekly market and a league
              </span>
            </Link>
          </Reveal>
          <Reveal delay={120}>
            <Link
              href="/lab"
              className="door group relative flex min-h-[340px] flex-col justify-end overflow-hidden rounded-[32px] border border-white/10 bg-[#0D1118] p-8 sm:p-10"
            >
              <div className="door-glow bg-[radial-gradient(circle_at_80%_10%,rgba(43,214,123,0.28),transparent_60%)]" />
              <span className="relative font-display text-4xl font-semibold tracking-tight sm:text-5xl">
                Labs
              </span>
              <span className="relative mt-3 max-w-sm text-lg text-ink-300">
                Benchmarks for trading agents: the surveillance arms race, Agent B at all costs, and
                whether memory makes agents riskier.
              </span>
              <span className="relative mt-6 text-[15px] font-semibold text-[#2BD67B]">
                Every result replays exactly
              </span>
            </Link>
          </Reveal>
        </div>
      </section>

      {/* Your turn */}
      <section id="start" className="scroll-mt-20 border-t border-white/[0.06] bg-[#080B10]">
        <div className="mx-auto max-w-6xl px-5 py-24 sm:px-8 md:py-32">
          <Reveal>
            <h2 className="font-display text-[clamp(2.5rem,7vw,5.5rem)] font-semibold leading-[0.98] tracking-[-0.04em]">
              Your turn.
            </h2>
          </Reveal>
          <div className="mt-12 grid grid-cols-1 gap-6 lg:grid-cols-[1fr_340px]">
            <div className="flex flex-col gap-6">
              <div className="flex flex-col gap-4 rounded-[24px] border border-white/10 bg-[#0D1118] p-6 sm:p-8">
                <h3 className="text-2xl font-semibold text-ink-100">Start a market</h3>
                <p className="text-ink-300">
                  Choose the length, volatility, bots and AI agents, or use the demo. You&apos;ll
                  run the session.
                </p>
                <div className="mt-2 flex flex-col gap-3 sm:flex-row">
                  <button
                    type="button"
                    disabled={busy !== null || !demoReady}
                    onClick={() => quickDemo(false)}
                    className="rounded-full bg-[#2BD67B] px-6 py-3 text-sm font-semibold text-[#06080C] hover:bg-[#45E28E] disabled:opacity-40"
                  >
                    {busy === "demo"
                      ? "Opening the market…"
                      : "Quick start: Demo, catch the spoofer"}
                  </button>
                  <Link
                    href="/new"
                    className="rounded-full border border-white/15 px-6 py-3 text-center text-sm font-semibold text-ink-100 hover:border-white/40"
                  >
                    Create session
                  </Link>
                </div>
                <p className="text-sm text-ink-500">
                  Demo: 3 minutes, an AI market maker, two rule-based market makers, mixed traders
                  and one spoofer.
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
                    className="mt-1 w-full rounded-xl border border-ink-600 bg-ink-850 px-3 py-2 text-ink-100 outline-none focus:border-ink-400"
                  />
                </label>
              )}
              <form
                onSubmit={join}
                className="rounded-[20px] border border-white/10 bg-[#0D1118] p-5"
              >
                <h3 className="font-semibold text-ink-100">Join session</h3>
                <p className="mt-1 text-sm text-ink-400">Paste a session id from the host.</p>
                <input
                  value={joinId}
                  placeholder="e.g. 3f9a1c2b7d"
                  onChange={(e) => setJoinId(e.target.value)}
                  className="mt-2 w-full rounded-xl border border-ink-600 bg-ink-850 px-3 py-2 font-mono text-ink-100 outline-none focus:border-ink-400"
                />
                <button
                  type="submit"
                  disabled={busy !== null || !joinId.trim()}
                  className="mt-3 w-full rounded-full bg-ink-600 py-2 text-sm font-bold text-ink-100 hover:bg-ink-500 disabled:opacity-40"
                >
                  {busy === "join" ? "Joining…" : "Join"}
                </button>
              </form>
            </div>
          </div>
        </div>
      </section>

      <footer className="mx-auto flex max-w-6xl flex-col gap-2 px-5 py-10 text-sm text-ink-500 sm:flex-row sm:justify-between sm:px-8">
        <span>Arena Zero · built at HKUST · MIT licence</span>
        <a href="https://github.com/ayanasabharwal/arena-zero" className="hover:text-ink-200">
          Code on GitHub
        </a>
      </footer>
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
    <div className="rounded-[24px] border border-white/10 bg-[#0D1118] p-6 sm:p-8">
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

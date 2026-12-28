"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { AgentBrain } from "@/components/AgentBrain";
import { AlertsFeed } from "@/components/AlertsFeed";
import { KillBanner } from "@/components/KillBanner";
import { Leaderboard } from "@/components/Leaderboard";
import { OrderBook } from "@/components/OrderBook";
import { PriceChart } from "@/components/PriceChart";
import { TradeTape } from "@/components/TradeTape";
import { ApiError, api } from "@/lib/api";
import { fmtClock } from "@/lib/format";
import { advance, stateAt, type LogEvent, type ReplayState } from "@/lib/replay";

type Tab = "leaderboard" | "surveillance" | "brain";
const TAB_LABEL: Record<Tab, string> = {
  leaderboard: "Leaderboard",
  surveillance: "Surveillance",
  brain: "Agent Brain",
};
const SPEEDS = [1, 2, 5, 10];
const FRAME_MS = 100;

async function loadAllEvents(
  sessionId: string,
  onProgress: (n: number) => void,
): Promise<LogEvent[]> {
  const all: LogEvent[] = [];
  let from = 0;
  for (;;) {
    const page = await api.events(sessionId, from);
    all.push(...page.events);
    onProgress(all.length);
    if (page.events.length === 0 || page.next_from_seq >= page.last_seq) break;
    from = page.next_from_seq;
  }
  return all;
}

export default function Replay({ params }: { params: { id: string } }) {
  const sessionId = params.id;
  const [events, setEvents] = useState<LogEvent[] | null>(null);
  const [loaded, setLoaded] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [tab, setTab] = useState<Tab>("leaderboard");
  const [view, setView] = useState<ReturnType<ReplayState["view"]> | null>(null);
  const state = useRef<ReplayState | null>(null);

  useEffect(() => {
    loadAllEvents(sessionId, setLoaded)
      .then((list) => {
        setEvents(list);
        state.current = stateAt(list, 0);
        setView(state.current.view());
      })
      .catch((err) =>
        setError(err instanceof ApiError ? err.message : "Could not load the event log."),
      );
  }, [sessionId]);

  const endMs = useMemo(() => {
    if (!events?.length) return 0;
    return events[events.length - 1].ts_ms;
  }, [events]);

  const seek = useCallback(
    (ms: number) => {
      if (!events) return;
      const target = Math.max(0, Math.min(endMs, ms));
      if (!state.current || target < state.current.clockMs) state.current = stateAt(events, target);
      else advance(state.current, events, target);
      setT(target);
      setView(state.current.view());
    },
    [events, endMs],
  );

  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => {
      setT((prev) => {
        const next = Math.min(endMs, prev + FRAME_MS * speed);
        if (events && state.current) {
          advance(state.current, events, next);
          setView(state.current.view());
        }
        if (next >= endMs) setPlaying(false);
        return next;
      });
    }, FRAME_MS);
    return () => clearInterval(timer);
  }, [playing, speed, endMs, events]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.tagName === "INPUT") return;
      if (e.code === "Space") {
        e.preventDefault();
        setPlaying((p) => !p);
      } else if (e.code === "ArrowRight") seek(t + 5000);
      else if (e.code === "ArrowLeft") seek(t - 5000);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [seek, t]);

  const highlights = useMemo(
    () =>
      (events ?? [])
        .filter(
          (e) =>
            e.type === "alert_raised" &&
            ["WARN", "CRITICAL"].includes(String((e.payload as { severity?: string }).severity)),
        )
        .map((e) => {
          const p = e.payload as {
            display_name: string;
            rule: string;
            severity: string;
            kill_switch: boolean;
          };
          return {
            ts: e.ts_ms,
            label: `${p.severity} ${p.rule.replace(/_/g, " ")}: ${p.display_name}`,
            kill: p.kill_switch,
          };
        }),
    [events],
  );

  if (error) {
    return (
      <main className="flex h-screen flex-col items-center justify-center gap-3 text-ink-200">
        <p>{error}</p>
        <Link href="/" className="rounded bg-ink-700 px-4 py-2 text-sm text-ink-100">
          Back to start
        </Link>
      </main>
    );
  }
  if (!events || !view) {
    return (
      <main className="p-10 text-ink-400">Loading event log… {loaded.toLocaleString()} events</main>
    );
  }

  const btn = "rounded px-3 py-1 text-xs font-semibold";
  return (
    <div className="flex min-h-screen flex-col bg-ink-950 lg:h-screen lg:overflow-hidden">
      <header className="flex h-12 shrink-0 items-center gap-4 border-b border-ink-700 bg-ink-900 px-4">
        <Link href="/" className="text-sm font-black tracking-tight text-ink-100">
          ARENA<span className="text-buy">ZERO</span>
        </Link>
        <span className="truncate text-sm text-ink-200">{view.session.name}</span>
        <span className="rounded bg-alert/20 px-2 py-0.5 text-[11px] font-bold uppercase text-alert">
          Replay
        </span>
        <span className="text-[11px] uppercase text-ink-400">regime · {view.session.regime}</span>
        <div className="ml-auto flex items-center gap-3">
          <span className="font-mono text-lg tabular-nums text-ink-100">
            {fmtClock(t)} <span className="text-sm text-ink-400">/ {fmtClock(endMs)}</span>
          </span>
          <Link href={`/s/${sessionId}/results`} className={`${btn} bg-ink-700 text-ink-100`}>
            Results
          </Link>
        </div>
      </header>
      <KillBanner alerts={view.alerts} meKilled={false} nowMs={t} />
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-2 p-2 md:grid-cols-[260px_1fr] lg:grid-cols-[280px_1fr_300px] lg:grid-rows-[minmax(0,1fr)]">
        <div className="order-last flex h-[480px] min-h-0 flex-col md:order-none md:h-[560px] lg:h-auto">
          <OrderBook book={view.book} myOrders={[]} onPick={() => undefined} />
        </div>
        <div className="order-first grid h-[440px] min-h-0 grid-cols-1 grid-rows-[minmax(0,1fr)_200px] gap-2 sm:grid-cols-[minmax(0,1fr)_210px] sm:grid-rows-[minmax(0,1fr)] md:col-span-2 lg:order-none lg:col-span-1 lg:h-auto">
          <PriceChart candles={view.candles} version={view.candleVersion} />
          <TradeTape trades={view.trades} />
        </div>
        <section className="flex min-h-0 flex-col gap-3 rounded-md border border-ink-700 bg-ink-900 p-3">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-300">Playback</h2>
          <div className="flex gap-1">
            <button
              type="button"
              onClick={() => {
                if (t >= endMs) seek(0);
                setPlaying((p) => !p);
              }}
              className="flex-1 rounded bg-buy py-2 text-sm font-bold text-ink-950"
            >
              {playing ? "Pause" : t >= endMs ? "Restart" : "Play"}
            </button>
            <button
              type="button"
              onClick={() => {
                setPlaying(false);
                seek(0);
              }}
              className="rounded bg-ink-700 px-3 text-sm text-ink-100"
            >
              ⏮
            </button>
          </div>
          <div className="flex gap-1">
            {SPEEDS.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => setSpeed(s)}
                className={`flex-1 rounded py-1 text-xs font-semibold ${
                  speed === s
                    ? "bg-ink-500 text-ink-100"
                    : "bg-ink-800 text-ink-300 hover:bg-ink-700"
                }`}
              >
                {s}×
              </button>
            ))}
          </div>
          <input
            type="range"
            min={0}
            max={endMs}
            step={100}
            value={t}
            aria-label="Session time"
            onChange={(e) => seek(Number(e.target.value))}
            className="w-full accent-green-500"
          />
          <p className="text-[11px] text-ink-400">Space: play/pause · ←/→: 5 s</p>
          <h3 className="text-[11px] uppercase text-ink-400">Jump to</h3>
          <ul className="min-h-0 flex-1 overflow-y-auto text-[12px]">
            {highlights.length === 0 && (
              <li className="text-ink-500">No warnings in this session.</li>
            )}
            {highlights.map((h, i) => (
              <li key={i}>
                <button
                  type="button"
                  onClick={() => seek(Math.max(0, h.ts - 3000))}
                  className="flex w-full gap-2 rounded px-1 py-0.5 text-left hover:bg-ink-800"
                >
                  <span className="font-mono text-ink-400">{fmtClock(h.ts)}</span>
                  <span className={h.kill ? "font-semibold text-sell" : "text-alert"}>
                    {h.label}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      </div>
      <section className="flex h-[380px] shrink-0 flex-col border-t border-ink-700 bg-ink-900 lg:h-[250px]">
        <nav className="flex gap-1 overflow-x-auto border-b border-ink-700 px-2 pt-1 [scrollbar-width:none]">
          {(["leaderboard", "surveillance", "brain"] as const).map((x) => (
            <button
              key={x}
              type="button"
              onClick={() => setTab(x)}
              className={`shrink-0 whitespace-nowrap rounded-t px-4 py-1.5 text-xs font-semibold uppercase tracking-wider transition-colors ${
                tab === x ? "bg-ink-800 text-ink-100" : "text-ink-400 hover:text-ink-200"
              }`}
            >
              {TAB_LABEL[x]}
            </button>
          ))}
        </nav>
        <div className="min-h-0 flex-1 overflow-y-auto px-3 py-1">
          {tab === "leaderboard" && <Leaderboard rows={view.leaderboard} me={undefined} />}
          {tab === "surveillance" && <AlertsFeed alerts={view.alerts} />}
          {tab === "brain" && (
            <AgentBrain agents={view.agents} decisions={view.decisions} sessionId={sessionId} />
          )}
        </div>
      </section>
    </div>
  );
}

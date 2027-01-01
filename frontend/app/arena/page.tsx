"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { useToast } from "@/components/Toasts";
import { arenaApi, type League, type Room, type Weekly } from "@/lib/arena";
import { createAndJoin } from "@/lib/createSession";
import { fmtClock } from "@/lib/format";
import { lastDisplayName } from "@/lib/storage";

const card = "rounded-xl border border-ink-700 bg-ink-900 p-4";
const h2 = "text-xs font-semibold uppercase tracking-wider text-ink-300";

export default function Arena() {
  const router = useRouter();
  const toast = useToast();
  const [rooms, setRooms] = useState<Room[] | null>(null);
  const [weekly, setWeekly] = useState<Weekly | null>(null);
  const [league, setLeague] = useState<League | null>(null);
  const [season, setSeason] = useState<string | undefined>();
  const [name, setName] = useState("");
  const [mine, setMine] = useState<string[]>([]);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [cardInfo, setCardInfo] = useState<Record<string, { label: string; goal: string }>>({});
  const [busy, setBusy] = useState(false);

  const refreshRooms = useCallback(() => {
    arenaApi
      .rooms()
      .then(setRooms)
      .catch(() => setRooms([]));
  }, []);

  useEffect(() => {
    const n = lastDisplayName();
    setName(n || "Player");
    refreshRooms();
    const t = setInterval(refreshRooms, 3000);
    arenaApi
      .weekly()
      .then(setWeekly)
      .catch(() => undefined);
    arenaApi
      .challenges()
      .then((c) => {
        setLabels(c.achievements);
        setCardInfo(c.challenges);
      })
      .catch(() => undefined);
    if (n)
      arenaApi
        .player(n)
        .then((p) => setMine(p.achievements))
        .catch(() => undefined);
    return () => clearInterval(t);
  }, [refreshRooms]);

  useEffect(() => {
    arenaApi
      .league(season)
      .then(setLeague)
      .catch(() => undefined);
  }, [season]);

  const playWeekly = async () => {
    if (!weekly) return;
    setBusy(true);
    try {
      const id = await createAndJoin(
        {
          name: weekly.name,
          duration_s: weekly.duration_s,
          start_price: 100,
          regime: weekly.regime,
          scenario: weekly.scenario,
          seed: weekly.seed,
          challenges: weekly.challenges,
          bots: weekly.bots,
          llm_agents: weekly.llm_agents,
        },
        name,
      );
      router.push(`/s/${id}`);
    } catch (e) {
      toast((e as Error).message, "error");
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-8">
      <div className="flex items-center justify-between">
        <Link href="/" className="text-sm font-black tracking-tight text-ink-100">
          ARENA<span className="text-buy">ZERO</span>{" "}
          <span className="font-semibold text-ink-400">PLAY</span>
        </Link>
        <div className="flex gap-4 text-sm">
          <Link href="/new" className="text-ink-400 hover:text-ink-200">
            New session
          </Link>
          <Link href="/lab" className="text-ink-400 hover:text-ink-200">
            Lab
          </Link>
          <Link href="/" className="text-ink-400 hover:text-ink-200">
            ← Home
          </Link>
        </div>
      </div>

      <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_380px] gap-6">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-ink-100 sm:text-4xl">Play</h1>
          <p className="mt-2 max-w-3xl text-ink-300">
            Trade against friends, bots and AI agents, or play{" "}
            <b className="text-alert">Regulator</b> and try to catch the cheaters before
            surveillance does. Every finished session with people in it counts towards this
            week&apos;s league. Manipulation never wins: any critical surveillance alert voids your
            result.
          </p>
          <label className="mt-4 flex items-center gap-2 text-sm text-ink-200">
            Your name
            <input
              value={name}
              maxLength={32}
              onChange={(e) => setName(e.target.value)}
              className="w-48 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-ink-100"
            />
          </label>
        </div>
        {weekly && (
          <div className="rounded-md border border-alert/50 bg-alert/5 p-4">
            <h2 className={h2}>This week&apos;s market · {weekly.season}</h2>
            <p className="mt-2 text-sm text-ink-200">
              Same market for everyone this week (seed {weekly.seed}), so scores are directly
              comparable.
            </p>
            <ul className="mt-2 space-y-1 text-xs text-ink-300">
              <li>
                Scenario: <b className="text-ink-100">{weekly.scenario.replace(/_/g, " ")}</b> ·{" "}
                {weekly.duration_s / 60} min · with the AI market maker
              </li>
              {weekly.challenges.map((c) => (
                <li key={c}>
                  <span className="text-alert">◆</span> {cardInfo[c]?.label ?? c}:{" "}
                  {cardInfo[c]?.goal}
                </li>
              ))}
            </ul>
            <button
              type="button"
              onClick={playWeekly}
              disabled={busy}
              className="mt-3 w-full rounded bg-alert py-2 text-sm font-bold text-ink-950 disabled:opacity-40"
            >
              {busy ? "Opening…" : "Play this week's market"}
            </button>
          </div>
        )}
      </section>

      <section className={`${card} mt-6`}>
        <div className="flex items-center justify-between">
          <h2 className={h2}>Live rooms</h2>
          <Link href="/new" className="text-xs font-semibold text-buy">
            + Open a room
          </Link>
        </div>
        {rooms === null && <p className="mt-2 text-sm text-ink-400">Loading…</p>}
        {rooms?.length === 0 && (
          <p className="mt-2 text-sm text-ink-400">
            No rooms open. Start one from{" "}
            <Link href="/new" className="text-buy">
              New session
            </Link>{" "}
            and share its link: anyone who opens it can join as a trader or a regulator, or just
            watch.
          </p>
        )}
        {rooms && rooms.length > 0 && (
          <table className="mt-2 w-full text-[12px]">
            <thead className="text-[11px] uppercase text-ink-400">
              <tr>
                <th className="py-1 text-left font-normal">Room</th>
                <th className="py-1 text-left font-normal">Status</th>
                <th className="py-1 text-left font-normal">Scenario</th>
                <th className="py-1 text-right font-normal">Traders</th>
                <th className="py-1 text-right font-normal">Regulators</th>
                <th className="py-1 text-right font-normal">AI / agents</th>
                <th className="py-1 text-right font-normal">Left</th>
                <th className="py-1 text-right font-normal" />
              </tr>
            </thead>
            <tbody>
              {rooms.map((r) => (
                <tr key={r.session_id} className="border-t border-ink-800 text-ink-100">
                  <td className="py-1.5">
                    {r.name}
                    <div className="font-mono text-[10px] text-ink-500">{r.session_id}</div>
                  </td>
                  <td className="py-1.5 uppercase text-ink-300">{r.status}</td>
                  <td className="py-1.5 text-ink-300">{r.scenario.replace(/_/g, " ")}</td>
                  <td className="py-1.5 text-right font-mono">{r.traders}</td>
                  <td className="py-1.5 text-right font-mono">{r.regulators}</td>
                  <td className="py-1.5 text-right font-mono">{r.agents}</td>
                  <td className="py-1.5 text-right font-mono">{fmtClock(r.remaining_ms)}</td>
                  <td className="py-1.5 text-right">
                    <span className="inline-flex gap-1">
                      <Link
                        href={`/s/${r.session_id}`}
                        className="rounded bg-buy px-2 py-0.5 text-[11px] font-bold text-ink-950"
                      >
                        Trade
                      </Link>
                      <Link
                        href={`/s/${r.session_id}?role=regulator`}
                        className="rounded bg-alert px-2 py-0.5 text-[11px] font-bold text-ink-950"
                      >
                        Regulate
                      </Link>
                      <Link
                        href={`/s/${r.session_id}?watch=1`}
                        className="rounded bg-ink-700 px-2 py-0.5 text-[11px] text-ink-100"
                      >
                        Watch
                      </Link>
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="mt-6 grid grid-cols-1 lg:grid-cols-[1fr_360px] gap-6">
        <div className={card}>
          <div className="flex items-center justify-between">
            <h2 className={h2}>League · {league?.season ?? "…"}</h2>
            {league && league.seasons.length > 1 && (
              <select
                value={season ?? league.season}
                onChange={(e) => setSeason(e.target.value)}
                className="rounded border border-ink-600 bg-ink-850 px-2 py-0.5 text-xs text-ink-100"
              >
                {league.seasons.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            )}
          </div>
          {league && league.table.length === 0 && (
            <p className="mt-2 text-sm text-ink-400">
              Nobody has finished a session with people in it this week yet. Play the weekly market
              or open a room.
            </p>
          )}
          {league && league.table.length > 0 && (
            <table className="mt-2 w-full text-[12px] tabular-nums">
              <thead className="text-[11px] uppercase text-ink-400">
                <tr>
                  <th className="py-1 text-left font-normal">#</th>
                  <th className="py-1 text-left font-normal">Player</th>
                  <th className="py-1 text-right font-normal">Points</th>
                  <th className="py-1 text-right font-normal">Sessions</th>
                  <th className="py-1 text-right font-normal">Wins</th>
                  <th className="py-1 text-right font-normal">Best</th>
                  <th className="py-1 text-right font-normal">Regulator pts</th>
                  <th className="py-1 text-right font-normal">Voided</th>
                  <th className="py-1 text-left font-normal">&nbsp;&nbsp;Badges</th>
                </tr>
              </thead>
              <tbody>
                {league.table.map((r, i) => (
                  <tr
                    key={r.name}
                    className={`border-t border-ink-800 ${r.name.toLowerCase() === name.toLowerCase() ? "bg-buy/5" : ""}`}
                  >
                    <td className="py-1.5 text-ink-400">{i + 1}</td>
                    <td className="py-1.5 text-ink-100">{r.name}</td>
                    <td className="py-1.5 text-right font-mono font-bold text-ink-100">
                      {r.points}
                    </td>
                    <td className="py-1.5 text-right font-mono">{r.sessions}</td>
                    <td className="py-1.5 text-right font-mono">{r.wins}</td>
                    <td className="py-1.5 text-right font-mono">{r.best_rank ?? "–"}</td>
                    <td className="py-1.5 text-right font-mono">{r.regulator_points}</td>
                    <td
                      className={`py-1.5 text-right font-mono ${r.voided ? "text-sell" : "text-ink-500"}`}
                    >
                      {r.voided}
                    </td>
                    <td className="py-1.5 text-[11px] text-ink-300">
                      &nbsp;&nbsp;{r.achievements.length}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {league && (
            <p className="mt-3 text-[11px] text-ink-400">
              Points: finishing position {league.points.placement.slice(0, 5).join(" / ")}… (F1
              style, ranked against everyone including bots), +{league.points.card} per challenge
              card, regulators +100 for a cheater caught before surveillance, +50 after, −50 for an
              honest trader. A critical surveillance alert voids that session&apos;s points. The
              league lives on this computer (backend/data/arena).
            </p>
          )}
        </div>
        <div className={card}>
          <h2 className={h2}>Achievements{name ? ` · ${name}` : ""}</h2>
          <ul className="mt-2 space-y-1.5 text-[12px]">
            {Object.entries(labels).map(([id, label]) => {
              const got = mine.includes(id);
              const [title, how] = label.split(": ");
              return (
                <li key={id} className={got ? "text-ink-100" : "text-ink-500"}>
                  <span className={got ? "text-alert" : ""}>{got ? "★" : "☆"}</span> <b>{title}</b>
                  <span className="text-ink-400"> · {how}</span>
                </li>
              );
            })}
          </ul>
        </div>
      </section>
    </main>
  );
}

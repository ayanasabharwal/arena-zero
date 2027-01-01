"use client";

import { useEffect, useState } from "react";

import { arenaApi, type Flag } from "@/lib/arena";
import type { LeaderboardRow } from "@/lib/types";

/** Regulator mode: no trading. Watch the market and flag the traders you think are cheating. */
export function RegulatorPanel({
  sessionId,
  token,
  rows,
  me,
  running,
}: {
  sessionId: string;
  token: string;
  rows: LeaderboardRow[];
  me?: string;
  running: boolean;
}) {
  const [flags, setFlags] = useState<Flag[]>([]);
  const [suspect, setSuspect] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    arenaApi
      .myFlags(sessionId, token)
      .then(setFlags)
      .catch(() => undefined);
  }, [sessionId, token]);

  const flagged = new Set(flags.map((f) => f.suspect));
  const candidates = rows.filter(
    (r) => r.participant_id !== me && r.role !== "regulator" && !flagged.has(r.participant_id),
  );

  const submit = async () => {
    if (!suspect) return;
    setError(null);
    try {
      const f = await arenaApi.flag(sessionId, token, suspect, reason);
      setFlags((x) => [...x, f]);
      setSuspect("");
      setReason("");
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const nameOf = (pid: string) => rows.find((r) => r.participant_id === pid)?.display_name ?? pid;

  return (
    <div className="flex min-h-0 flex-1 flex-col rounded-md border border-alert/50 bg-ink-900 p-3">
      <div className="flex items-center gap-2">
        <span className="rounded bg-alert/20 px-1.5 py-0.5 text-[10px] font-black text-alert">
          REGULATOR
        </span>
        <span className="text-xs text-ink-300">You can&apos;t trade. Catch the cheaters.</span>
      </div>
      <p className="mt-2 text-[11px] text-ink-400">
        Watch the order book and the tape. Flag a trader you think is manipulating the market: +100
        if you&apos;re right before surveillance spots them, +50 after, −50 if they were honest. Up
        to 5 flags. Verdicts appear at the end.
      </p>
      <select
        value={suspect}
        onChange={(e) => setSuspect(e.target.value)}
        disabled={!running}
        className="mt-3 rounded border border-ink-600 bg-ink-850 px-2 py-1.5 text-xs text-ink-100"
      >
        <option value="">Choose a trader…</option>
        {candidates.map((r) => (
          <option key={r.participant_id} value={r.participant_id}>
            {r.display_name}
          </option>
        ))}
      </select>
      <input
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        maxLength={120}
        placeholder="Why? e.g. big orders that vanish"
        disabled={!running}
        className="mt-2 rounded border border-ink-600 bg-ink-850 px-2 py-1.5 text-xs text-ink-100"
      />
      <button
        type="button"
        onClick={submit}
        disabled={!running || !suspect || flags.length >= 5}
        className="mt-2 rounded bg-alert py-1.5 text-xs font-bold text-ink-950 disabled:opacity-40"
      >
        Flag as suspicious ({5 - flags.length} left)
      </button>
      {!running && (
        <p className="mt-1 text-[11px] text-ink-500">Flags open while the session is running.</p>
      )}
      {error && <p className="mt-1 text-[11px] text-sell">{error}</p>}
      <div className="mt-3 min-h-0 flex-1 overflow-y-auto">
        <div className="text-[10px] font-semibold uppercase tracking-wider text-ink-400">
          Your flags
        </div>
        {flags.length === 0 && <p className="mt-1 text-[11px] text-ink-500">None yet.</p>}
        {flags.map((f) => (
          <div key={f.suspect} className="mt-1 rounded bg-ink-850 px-2 py-1 text-[11px]">
            <span className="text-ink-100">{nameOf(f.suspect)}</span>{" "}
            <span className="text-ink-500">at {(f.ts_ms / 1000).toFixed(0)}s</span>
            {f.reason && <div className="text-ink-400">{f.reason}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}

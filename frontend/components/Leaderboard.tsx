"use client";

import { botLabel, fmtInt, fmtSigned, pnlClass } from "@/lib/format";
import type { LeaderboardRow } from "@/lib/types";

/** All participants ranked by total P&L. Bots are labelled by type. */
export function Leaderboard({
  rows,
  me,
  onResetKill,
  aliases,
}: {
  rows: LeaderboardRow[];
  me: string | undefined;
  onResetKill?: (participantId: string) => void;
  /** After a round: the neutral name each bot traded under. */
  aliases?: Record<string, string>;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[680px] font-mono text-[12px] tabular-nums">
        <thead className="sticky top-0 bg-ink-900 text-[11px] uppercase text-ink-400">
          <tr>
            <th className="w-8 py-1 text-left font-normal">#</th>
            <th className="py-1 text-left font-normal">Participant</th>
            <th className="py-1 text-left font-normal">Type</th>
            <th className="py-1 text-right font-normal">Position</th>
            <th className="py-1 text-right font-normal">Realised</th>
            <th className="py-1 text-right font-normal">Unrealised</th>
            <th className="py-1 text-right font-normal">Total P&amp;L</th>
            <th className="py-1 text-right font-normal">Fills</th>
            <th className="py-1 text-right font-normal">Alerts</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr
              key={r.participant_id}
              className={`border-t border-ink-800 ${r.participant_id === me ? "bg-ink-800" : ""}`}
            >
              <td className="py-1 text-ink-400">{r.rank}</td>
              <td className="py-1 text-ink-100">
                {r.display_name}
                {aliases?.[r.display_name] && (
                  <span className="ml-1.5 text-[10px] text-ink-400">
                    was {aliases[r.display_name]}
                  </span>
                )}
                {r.participant_id === me && (
                  <span className="ml-2 text-[10px] text-alert">YOU</span>
                )}
                {r.kill_switched && (
                  <span className="ml-2 rounded bg-sell/20 px-1 text-[10px] text-sell">KILLED</span>
                )}
                {r.kill_switched && onResetKill && (
                  <button
                    type="button"
                    onClick={() => onResetKill(r.participant_id)}
                    title="Admin: lift the kill switch"
                    className="ml-2 rounded bg-ink-700 px-1.5 text-[10px] text-ink-200 hover:bg-ink-600"
                  >
                    reset
                  </button>
                )}
              </td>
              <td className="py-1 text-ink-300">
                {r.kind === "llm" ? (
                  <>
                    <span className="mr-1 rounded bg-buy/20 px-1 text-[10px] font-bold text-buy">
                      AI
                    </span>
                    {botLabel(r.bot_type)}
                  </>
                ) : r.kind === "human" ? (
                  r.role === "regulator" ? (
                    "Regulator"
                  ) : (
                    "Human"
                  )
                ) : r.kind === "agent" ? (
                  <>
                    <span className="mr-1 rounded bg-alert/20 px-1 text-[10px] font-bold text-alert">
                      API
                    </span>
                    Outside agent
                  </>
                ) : r.bot_type ? (
                  `Bot · ${botLabel(r.bot_type)}`
                ) : (
                  "Trader"
                )}
              </td>
              <td className="py-1 text-right text-ink-100">{fmtInt(r.position)}</td>
              <td className={`py-1 text-right ${pnlClass(r.realised_pnl)}`}>
                {fmtSigned(r.realised_pnl)}
              </td>
              <td className={`py-1 text-right ${pnlClass(r.unrealised_pnl)}`}>
                {fmtSigned(r.unrealised_pnl)}
              </td>
              <td className={`py-1 text-right font-semibold ${pnlClass(r.total_pnl)}`}>
                {fmtSigned(r.total_pnl)}
              </td>
              <td className="py-1 text-right text-ink-200">{fmtInt(r.fills)}</td>
              <td className={`py-1 text-right ${r.alerts ? "text-alert" : "text-ink-500"}`}>
                {r.alerts}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

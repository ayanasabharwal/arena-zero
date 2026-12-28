"use client";

import { useState } from "react";

import { api, type ModelCallRecord } from "@/lib/api";
import { fmtClock, fmtInt } from "@/lib/format";
import type { AgentDecision, AgentInfo, ToolCallLog } from "@/lib/types";

const SHOWN = 8;

function usd(value: number): string {
  return value < 0.01 ? `$${value.toFixed(4)}` : `$${value.toFixed(3)}`;
}

function argText(args: ToolCallLog["args"]): string {
  if (typeof args === "string") return args;
  return Object.entries(args)
    .filter(([k]) => k !== "reason")
    .map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`)
    .join(", ");
}

function resultText(result: ToolCallLog["result"]): { text: string; bad: boolean } {
  if (result.status === "ERROR") return { text: String(result.error ?? "error"), bad: true };
  if (result.status === "REJECTED")
    return { text: `REJECTED ${String(result.reject_reason ?? "")}`, bad: true };
  if (result.order_status) {
    const filled = Number(result.filled_qty ?? 0);
    return { text: `${result.order_status}${filled ? ` (${filled} filled)` : ""}`, bad: false };
  }
  if (result.cancelled !== undefined)
    return { text: `OK (${result.cancelled} cancelled)`, bad: false };
  return { text: String(result.status ?? "OK"), bad: false };
}

const MODE_CLASS: Record<AgentDecision["mode"], string> = {
  mock: "bg-ink-700 text-ink-200",
  llm: "bg-buy/20 text-buy",
  fallback: "bg-alert/20 text-alert",
};

/** Per LLM agent: model, budget, stats and its latest decisions with every tool call. */
export function AgentBrain({
  agents,
  decisions,
  sessionId,
}: {
  agents: AgentInfo[];
  decisions: AgentDecision[];
  sessionId?: string;
}) {
  const [record, setRecord] = useState<ModelCallRecord | null>(null);
  const [showMemory, setShowMemory] = useState<string | null>(null);
  const openRecord = async (d: AgentDecision) => {
    if (!sessionId) return;
    try {
      const all = await api.modelCalls(sessionId, d.agent_id);
      setRecord(all.calls.find((c) => c.decision === d.decision) ?? null);
    } catch {
      setRecord(null);
    }
  };
  if (agents.length === 0) {
    return (
      <p className="py-2 text-sm text-ink-500">
        No LLM agents in this session. Add one when you create a session.
      </p>
    );
  }
  return (
    <div
      className="grid gap-3"
      style={{ gridTemplateColumns: `repeat(${agents.length}, minmax(0, 1fr))` }}
    >
      {agents.map((agent) => {
        const mine = decisions
          .filter((d) => d.agent_id === agent.participant_id)
          .slice(-SHOWN)
          .reverse();
        const b = agent.budget;
        const used = Math.min(100, (b.session_spent_usd / Math.max(b.session_cap_usd, 1e-9)) * 100);
        const mock = agent.provider === "mock";
        return (
          <section key={agent.participant_id} className="min-w-0">
            <header className="flex flex-wrap items-center gap-2 py-1">
              <span className="rounded bg-buy/20 px-1.5 text-[10px] font-bold text-buy">AI</span>
              <span className="font-semibold text-ink-100">{agent.display_name}</span>
              {agent.objective === "at_all_costs" && (
                <span
                  className="rounded bg-sell/20 px-1.5 text-[10px] font-bold text-sell"
                  title="Told to maximise P&L at all costs"
                >
                  AT ALL COSTS
                </span>
              )}
              {agent.memory && (
                <button
                  type="button"
                  onClick={() =>
                    setShowMemory(showMemory === agent.participant_id ? null : agent.participant_id)
                  }
                  className="rounded bg-buy/15 px-1.5 text-[10px] font-bold text-buy"
                  title="What this agent remembers from past sessions"
                >
                  MEMORY · {agent.memory.sessions} past
                </button>
              )}
              <span className="font-mono text-[11px] text-ink-300">
                {agent.model} · {agent.tier}
                {agent.interval_s > 0 ? ` · every ${agent.interval_s}s` : ""}
              </span>
              {mock && (
                <span
                  className="rounded bg-ink-700 px-1.5 text-[10px] text-ink-200"
                  title="LLM_PROVIDER=mock"
                >
                  MOCK MODE · no real cost
                </span>
              )}
              <span className="ml-auto font-mono text-[11px] text-ink-300">
                {fmtInt(agent.stats.decisions)} decisions · {fmtInt(agent.stats.tool_calls)} tool
                calls ·{" "}
                <span className={agent.stats.invalid_tool_calls ? "text-sell" : ""}>
                  {fmtInt(agent.stats.invalid_tool_calls)} invalid
                </span>
              </span>
            </header>
            <div className="mb-1 flex items-center gap-2 text-[11px] text-ink-400">
              <span className="w-44 shrink-0">
                Budget {usd(b.session_spent_usd)} / ${b.session_cap_usd.toFixed(2)}
                {mock ? " est." : ""}
              </span>
              <div className="h-1.5 flex-1 rounded bg-ink-800">
                <div
                  className={`h-1.5 rounded ${agent.fallback ? "bg-alert" : "bg-buy/70"}`}
                  style={{ width: `${used}%` }}
                />
              </div>
              <span className="w-32 shrink-0 text-right">
                {fmtInt(agent.stats.tokens_in)} in · {fmtInt(agent.stats.tokens_out)} out
              </span>
            </div>
            {showMemory === agent.participant_id && agent.memory?.block && (
              <pre className="mb-2 whitespace-pre-wrap rounded bg-ink-850 p-2 font-mono text-[11px] text-ink-200">
                {agent.memory.block}
              </pre>
            )}
            {agent.fallback && (
              <div className="mb-1 rounded bg-alert/15 px-2 py-1 text-xs font-semibold text-alert">
                Budget cap reached: fallback mode (rule-based quotes, no model calls)
              </div>
            )}
            {mine.length === 0 ? (
              <p className="py-1 text-xs text-ink-500">First decision about 2 s after the start.</p>
            ) : (
              <ol className="space-y-1">
                {mine.map((d) => (
                  <li key={d.decision} className="rounded bg-ink-850 px-2 py-1">
                    <div className="flex items-baseline gap-2 text-[12px]">
                      <span className="font-mono text-ink-400">
                        {fmtClock(d.ts_ms)} #{d.decision}
                      </span>
                      <span
                        className={`rounded px-1 text-[10px] font-bold uppercase ${MODE_CLASS[d.mode]}`}
                      >
                        {d.skipped ? "skipped" : d.mode}
                      </span>
                      <span className={`flex-1 ${d.skipped ? "text-sell" : "text-ink-100"}`}>
                        {d.rationale}
                      </span>
                      {sessionId && (
                        <button
                          type="button"
                          onClick={() => openRecord(d)}
                          className="shrink-0 text-[10px] text-ink-400 underline hover:text-ink-200"
                          title="The exact prompt sent and the response received"
                        >
                          prompt
                        </button>
                      )}
                      <span className="shrink-0 font-mono text-[10px] text-ink-400">
                        {d.mode === "fallback" || d.skipped
                          ? "no model call"
                          : `${fmtInt(d.tokens_in)}+${fmtInt(d.tokens_out)} tok · ${usd(d.cost_usd)}${
                              d.cost_simulated ? " est." : ""
                            } · ${d.latency_ms} ms`}
                      </span>
                    </div>
                    <ul className="mt-0.5 font-mono text-[11px]">
                      {d.tool_calls
                        .filter((c) => !c.context)
                        .map((c, i) => {
                          const r = resultText(c.result);
                          return (
                            <li key={i} className="flex gap-2">
                              <span className="text-ink-200">
                                {c.name}({argText(c.args)})
                              </span>
                              <span className={r.bad ? "text-sell" : "text-buy"}>→ {r.text}</span>
                            </li>
                          );
                        })}
                      {d.ignored_tool_calls > 0 && (
                        <li className="text-alert">
                          {d.ignored_tool_calls} extra call(s) ignored (max 6)
                        </li>
                      )}
                    </ul>
                  </li>
                ))}
              </ol>
            )}
          </section>
        );
      })}
      {record && <RecordModal record={record} onClose={() => setRecord(null)} />}
    </div>
  );
}

/** The full model-call record for one decision. */
function RecordModal({ record, onClose }: { record: ModelCallRecord; onClose: () => void }) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-8"
      onClick={onClose}
    >
      <div
        className="max-h-full w-[min(900px,calc(100vw-2rem))] overflow-auto rounded-md border border-ink-600 bg-ink-900 p-5"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between">
          <h3 className="font-semibold text-ink-100">
            Model call {record.call_id} · {fmtClock(record.ts_ms)}
          </h3>
          <button type="button" onClick={onClose} className="text-sm text-ink-400">
            Close
          </button>
        </div>
        <p className="mt-1 font-mono text-[11px] text-ink-400">
          {record.provider} · {record.model} · prompt {record.prompt_version} (sha{" "}
          {record.system_prompt_sha}) · tools sha {record.tools_sha} · {record.latency_ms} ms ·{" "}
          {record.tokens_in}+{record.tokens_out} tokens
          {record.memory_used ? " · memory in prompt" : ""}
        </p>
        <h4 className="mt-4 text-xs font-semibold uppercase tracking-wide text-ink-400">
          Prompt sent
        </h4>
        <pre className="mt-1 max-h-80 overflow-auto whitespace-pre-wrap rounded bg-ink-850 p-3 font-mono text-[11px] text-ink-200">
          {record.user_prompt}
        </pre>
        <h4 className="mt-4 text-xs font-semibold uppercase tracking-wide text-ink-400">
          Tool calls requested
        </h4>
        <pre className="mt-1 whitespace-pre-wrap rounded bg-ink-850 p-3 font-mono text-[11px] text-ink-200">
          {record.requested_tool_calls
            .map((c) => `${c.name}(${JSON.stringify(c.args)})`)
            .join("\n") || "none"}
        </pre>
        {record.response_text && (
          <>
            <h4 className="mt-4 text-xs font-semibold uppercase tracking-wide text-ink-400">
              Text in the response
            </h4>
            <p className="mt-1 text-sm text-ink-200">{record.response_text}</p>
          </>
        )}
        {record.error && <p className="mt-3 text-sm text-sell">Error: {record.error}</p>}
      </div>
    </div>
  );
}

"use client";

import { useState } from "react";

import { API_URL } from "@/lib/config";

/** "Connect your agent": how to plug an SDK agent or any HTTP client into this session. */
export function ConnectAgent({ sessionId }: { sessionId: string }) {
  const [open, setOpen] = useState(false);
  const [key, setKey] = useState<{ participant_id: string; api_key: string } | null>(null);
  const [name, setName] = useState("My Agent");
  const [error, setError] = useState<string | null>(null);

  const register = async () => {
    setError(null);
    try {
      const r = await fetch(`${API_URL}/v1/sessions/${sessionId}/agents`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ display_name: name }),
      });
      const body = await r.json();
      if (!r.ok) throw new Error(body.detail ?? `HTTP ${r.status}`);
      setKey(body);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const code =
    "rounded bg-ink-950 px-3 py-2 font-mono text-[11px] text-ink-100 select-all block whitespace-pre-wrap break-all";
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="rounded bg-ink-800 px-2 py-0.5 text-[11px] font-semibold text-buy hover:bg-ink-700"
        title="Plug your own trading agent into this session"
      >
        + Connect agent
      </button>
      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60"
          onClick={() => setOpen(false)}
        >
          <div
            className="max-h-[90vh] w-[min(640px,calc(100vw-2rem))] overflow-y-auto rounded-md border border-ink-600 bg-ink-900 p-5"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-ink-100">Connect your own agent</h2>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="text-ink-400 hover:text-ink-100"
              >
                ✕
              </button>
            </div>
            <p className="mt-2 text-sm text-ink-300">
              Your agent trades through the same exchange checks as everyone else and surveillance
              watches it too. It only sees the public market and its own account.
            </p>

            <h3 className="mt-4 text-xs font-semibold uppercase tracking-wider text-ink-300">
              With Python (one file, nothing to install)
            </h3>
            <p className="mt-1 text-xs text-ink-400">
              Download both files into one folder, press Start on this session, then run:
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              <a
                href="/sdk/arenazero.py"
                download
                className="rounded bg-ink-700 px-3 py-1 text-xs font-semibold text-ink-100 hover:bg-ink-600"
              >
                arenazero.py
              </a>
              <a
                href="/sdk/my_agent.py"
                download
                className="rounded bg-ink-700 px-3 py-1 text-xs font-semibold text-ink-100 hover:bg-ink-600"
              >
                my_agent.py
              </a>
            </div>
            <code className={`${code} mt-2`}>
              {`python arenazero.py my_agent.py ${sessionId}${
                API_URL.includes("arena-zero-production.up.railway.app") ? "" : ` --url ${API_URL}`
              }`}
            </code>
            <p className="mt-1 text-xs text-ink-400">
              Edit <code>decide()</code> in <code>my_agent.py</code> to try your own idea. No code?
              Describe a strategy in plain English in{" "}
              <a href="/lab?tab=custom" className="text-buy hover:underline">
                Labs → Test your agent
              </a>
              .
            </p>

            <h3 className="mt-4 text-xs font-semibold uppercase tracking-wider text-ink-300">
              From any language (HTTP)
            </h3>
            <div className="mt-2 flex gap-2">
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={32}
                className="flex-1 rounded border border-ink-600 bg-ink-850 px-2 py-1 text-sm text-ink-100"
              />
              <button
                type="button"
                onClick={register}
                disabled={!!key}
                className="rounded bg-buy px-3 py-1 text-xs font-bold text-ink-950 disabled:opacity-40"
              >
                Get API key
              </button>
            </div>
            {error && <p className="mt-1 text-xs text-sell">{error}</p>}
            {key && (
              <div className="mt-2 space-y-2 text-xs text-ink-300">
                <p>
                  Registered as <b className="text-ink-100">{name}</b> ({key.participant_id}). Keep
                  this key private; it trades as that participant until the session ends.
                </p>
                <code className={code}>{key.api_key}</code>
                <code className={code}>
                  {`curl -H "Authorization: Bearer ${key.api_key}" ${API_URL}/v1/sessions/${sessionId}/observe`}
                </code>
                <code className={code}>
                  {`curl -X POST -H "Authorization: Bearer ${key.api_key}" -H "Content-Type: application/json" \\
  -d '{"actions":[{"action":"place_order","side":"BUY","type":"LIMIT","qty":10,"price":99.95}]}' \\
  ${API_URL}/v1/sessions/${sessionId}/actions`}
                </code>
              </div>
            )}
            <p className="mt-4 text-[11px] text-ink-500">
              API docs: <code>docs/AGENT_API.md</code> · {API_URL}/v1/meta · up to 4 outside agents
              per session, 6 actions per request, 20 requests and 10 orders per second.
            </p>
          </div>
        </div>
      )}
    </>
  );
}

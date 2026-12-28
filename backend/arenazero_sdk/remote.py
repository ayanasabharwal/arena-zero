"""Connect an SDK agent to a live session through the agent gateway.

    python -m arenazero_sdk.remote examples/my_agent.py SESSION_ID
    python -m arenazero_sdk.remote examples/my_agent.py SESSION_ID --url http://localhost:8000

Start the session in the browser first. Your agent appears on the leaderboard under its ``name``.
"""

from __future__ import annotations

import argparse
import time

import httpx

from arenazero_sdk import API_VERSION, Agent, load_agent


class GatewayClient:
    """Thin client for the /v1 agent API."""

    def __init__(self, base_url: str, session_id: str) -> None:
        self.http = httpx.Client(base_url=base_url.rstrip("/"), timeout=10)
        self.session_id = session_id
        self.key: str | None = None
        self.participant_id: str | None = None

    def check_version(self) -> dict:
        meta = self.http.get("/v1/meta").raise_for_status().json()
        if meta["api_version"].split(".")[0] != API_VERSION.split(".")[0]:
            raise RuntimeError(f"Server API {meta['api_version']} vs SDK {API_VERSION}")
        return meta

    def register(self, name: str) -> str:
        r = self.http.post(f"/v1/sessions/{self.session_id}/agents", json={"display_name": name})
        if r.status_code >= 400:
            raise RuntimeError(f"Could not register: {r.json().get('detail', r.text)}")
        body = r.json()
        self.key, self.participant_id = body["api_key"], body["participant_id"]
        return self.participant_id

    @property
    def _auth(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"}

    def observe(self) -> dict:
        return (
            self.http.get(f"/v1/sessions/{self.session_id}/observe", headers=self._auth)
            .raise_for_status()
            .json()
        )

    def act(self, actions: list[dict]) -> list[dict]:
        r = self.http.post(
            f"/v1/sessions/{self.session_id}/actions", json={"actions": actions}, headers=self._auth
        )
        r.raise_for_status()
        return r.json()["results"]


def run_remote(
    agent: Agent, session_id: str, base_url: str = "http://localhost:8000", quiet: bool = False
) -> None:
    """Register, then observe → decide → act every ``agent.interval_s`` until the session ends."""
    client = GatewayClient(base_url, session_id)
    client.check_version()
    pid = client.register(agent.name)
    if not quiet:
        print(f"Connected as {agent.name} ({pid}). Ctrl+C to stop.")
    started = False
    while True:
        obs = client.observe()
        if not started:
            agent.on_start(obs)
            started = True
        if obs["clock"]["status"] == "ended":
            if not quiet:
                print(f"Session ended. Final P&L {obs['me']['total_pnl']:.2f}")
            return
        if obs["me"]["killed"]:
            if not quiet:
                print("Kill-switched by surveillance. Stopping.")
            return
        if obs["clock"]["status"] == "running":
            actions = list(agent.decide(obs) or [])
            results = client.act(actions) if actions else []
            agent.on_result(actions, results)
            for a, r in zip(actions, results, strict=False):
                if r.get("status") in ("REJECTED", "ERROR") and not quiet:
                    why = r.get("reason") or r.get("reject_reason")
                    print(f"  {a.get('action')}: {r.get('status')} {why}")
            if not quiet:
                me = obs["me"]
                print(
                    f"t={obs['clock']['t_ms'] / 1000:6.1f}s  position={me['position']:>5}  "
                    f"P&L={me['total_pnl']:>9.2f}"
                )
        time.sleep(agent.interval_s)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Connect an SDK agent to a live session")
    ap.add_argument("agent", help="path to a Python file defining a arenazero_sdk.Agent")
    ap.add_argument("session_id")
    ap.add_argument("--url", default="http://localhost:8000")
    args = ap.parse_args(argv)
    try:
        run_remote(load_agent(args.agent), args.session_id, args.url)
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

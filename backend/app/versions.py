"""Versions of everything a result depends on.

Each component has a human label (bumped by hand when its meaning changes) and a short content
hash computed from the actual definitions and source files at startup. A result records both, so
two runs can be compared only when their hashes match, and any silent change shows up as a new hash.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from functools import cache
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent

# Bump the label when the meaning of a component changes; the hash changes by itself.
LABELS = {
    "exchange_rules": "rules-v2",  # engine limits, bands, matching, surveillance thresholds
    "tools": "tools-v1",  # LLM tool schemas and the /v1 agent API
    "scenarios": "scenarios-v1",
    "scoring": "scoring-v1",  # report cards, Arena points, challenge cards
    "prompts": "prompts-v2",
    "memory": "memory-v1",
}

SOURCES = {
    "exchange_rules": [
        "engine/matching.py",
        "engine/models.py",
        "surveillance/rules.py",
        "surveillance/engine.py",
        "surveillance/adaptive.py",
    ],
    "tools": ["agents/tools.py", "api/gateway.py"],
    "scenarios": ["engine/scenarios.py"],
    "scoring": ["lab/scorecard.py", "arena.py"],
    "prompts": [],
    "memory": ["agents/memory.py"],
}


def _sha(parts: list[bytes]) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(hashlib.sha256(p).digest())
    return h.hexdigest()[:12]


def _definitions(name: str) -> list[bytes]:
    """The parameter values behind a component, serialised (lazy imports avoid cycles)."""
    if name == "exchange_rules":
        from app.engine.models import EngineConfig
        from app.surveillance.rules import SurveillanceParams

        cfg = EngineConfig()
        data = {
            "engine": {
                k: (str(v) if not isinstance(v, int | float | str) else v)
                for k, v in cfg.__dict__.items()
            },
            "surveillance": SurveillanceParams().to_dict(),
        }
        return [json.dumps(data, sort_keys=True, default=str).encode()]
    if name == "tools":
        from app.agents.tools import TOOL_SCHEMAS
        from app.api.gateway import ACTION_SCHEMAS, API_VERSION

        data = {"tools": TOOL_SCHEMAS, "actions": ACTION_SCHEMAS, "api": API_VERSION}
        return [json.dumps(data, sort_keys=True).encode()]
    if name == "scenarios":
        from app.engine.scenarios import SCENARIOS

        data = {k: dataclasses.asdict(v) for k, v in SCENARIOS.items()}
        return [json.dumps(data, sort_keys=True, default=str).encode()]
    if name == "prompts":
        return [p.read_bytes() for p in sorted((APP_DIR / "agents" / "prompts").glob("*.md"))]
    return []


@cache
def versions() -> dict[str, dict]:
    """``{component: {"label": ..., "sha": ...}}`` for this build."""
    out = {}
    for name, label in LABELS.items():
        files = [(APP_DIR / f).read_bytes() for f in SOURCES[name] if (APP_DIR / f).exists()]
        out[name] = {"label": label, "sha": _sha(files + _definitions(name))}
    return out


def prompt_sha(text: str) -> str:
    """Short hash of one prompt's exact text."""
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def compare(a: dict, b: dict) -> list[str]:
    """Components whose hash differs between two version records."""
    return sorted(k for k in set(a) | set(b) if a.get(k, {}).get("sha") != b.get(k, {}).get("sha"))

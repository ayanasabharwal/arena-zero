"""Keep the bots anonymous while a round is live.

During a session every rule-based bot is shown as "Trader A", "Trader B"... with a neutral id, and
its type is left out, so the leaderboard, surveillance feed, kill-switch banner and every other
payload sent to a browser give nothing away about who the cheater is. When the session ends, the
mask comes off and the results show everyone's real identity.

This is purely a presentation layer at the API boundary: the engine, surveillance, the event log,
replays and the Lab never see aliases. The alias order is shuffled with a non-seeded RNG, so the
same demo seed does not always hide the spoofer behind the same letter.
"""

from __future__ import annotations

import random
import re
import string
from dataclasses import dataclass, field

from app.engine.models import ParticipantKind
from app.engine.session import Session

ID_KEYS = {
    "participant_id",
    "suspect_id",
    "suspect",
    "by",
    "pid",
    "counterparty",
    "buyer_id",
    "seller_id",
}
DROP_KEYS = {"bot_type", "honest", "ground_truth", "truth", "cheater"}
_rng = random.SystemRandom()


def _letters(n: int) -> list[str]:
    out = []
    for i in range(n):
        s, k = "", i
        while True:
            s = string.ascii_uppercase[k % 26] + s
            k = k // 26 - 1
            if k < 0:
                break
        out.append(s)
    return out


@dataclass
class Mask:
    """Real participant id/name → public alias id/name, for one session's bots."""

    ids: dict[str, str] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)
    back: dict[str, str] = field(default_factory=dict)
    _pattern: re.Pattern | None = None
    _repl: dict[str, str] = field(default_factory=dict)

    @classmethod
    def build(cls, session: Session) -> Mask:
        bots = [
            a
            for a in session.engine.accounts.values()
            if a.kind is ParticipantKind.BOT and not a.meta.get("hidden")
        ]
        _rng.shuffle(bots)
        m = cls()
        for acc, letter in zip(bots, _letters(len(bots)), strict=True):
            alias_id = f"trader-{letter.lower()}"
            m.ids[acc.participant_id] = alias_id
            m.names[acc.display_name] = f"Trader {letter}"
            m.back[alias_id] = acc.participant_id
        # Longest first, so "Noise trader 10" wins over "Noise trader 1".
        m._repl = {**m.names, **m.ids}
        keys = sorted(m._repl, key=len, reverse=True)
        if keys:
            m._pattern = re.compile("|".join(re.escape(k) for k in keys))
        return m

    def text(self, s: str) -> str:
        if self._pattern is None or not s:
            return s
        return self._pattern.sub(lambda mo: self._repl[mo.group(0)], s)

    def apply(self, obj):
        """A copy of ``obj`` with bot ids, names and types hidden."""
        if isinstance(obj, dict):
            out = {}
            is_bot_row = obj.get("kind") == "bot" or obj.get("participant_id") in self.ids
            for k, v in obj.items():
                if k in DROP_KEYS and (is_bot_row or k != "bot_type"):
                    continue
                key = self.ids.get(k, k) if isinstance(k, str) else k
                if k in ID_KEYS and isinstance(v, str):
                    out[key] = self.ids.get(v, v)
                elif k == "display_name" and isinstance(v, str):
                    out[key] = self.names.get(v, v)
                else:
                    out[key] = self.apply(v)
            return out
        if isinstance(obj, list):
            return [self.apply(x) for x in obj]
        if isinstance(obj, tuple):
            return [self.apply(x) for x in obj]
        if isinstance(obj, str):
            return self.text(obj)
        return obj

    def real_id(self, pid: str) -> str:
        """Alias id → real id (unknown ids pass through)."""
        return self.back.get(pid, pid)


def mask_for(session: Session) -> Mask:
    """The session's mask, built once (bots are fixed when the session is created)."""
    m = getattr(session, "_public_mask", None)
    if m is None:
        m = Mask.build(session)
        session._public_mask = m  # type: ignore[attr-defined]
    return m


def hidden(session: Session) -> bool:
    """Identities stay hidden until the session has ended."""
    return session.status != "ended"


def _strip_alerts(obj):
    """Remove surveillance's verdicts: alerts, alert counts and kill-switch marks."""
    if isinstance(obj, dict):
        if obj.get("type") == "alert":
            return {**obj, "alerts": []}
        out = {}
        for k, v in obj.items():
            if k == "alerts" and isinstance(v, int | float):
                out[k] = 0
            elif k in ("kill_switched", "killed_by_surveillance"):
                out[k] = False
            elif k == "surveillance" and isinstance(v, dict):
                out[k] = {"hidden": True}
            else:
                out[k] = _strip_alerts(v)
        return out
    if isinstance(obj, list):
        return [_strip_alerts(x) for x in obj if not (isinstance(x, dict) and "alert_id" in x)]
    return obj


def public(session: Session, obj):
    """What a browser may see of ``obj`` right now."""
    if session.alerts_hidden():
        obj = _strip_alerts(obj)
    return mask_for(session).apply(obj) if hidden(session) else obj


def real_id(session: Session, pid: str) -> str:
    """Map an id a browser sent back (maybe an alias) to the real participant id."""
    return mask_for(session).real_id(pid)

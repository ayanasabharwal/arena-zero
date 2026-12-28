"""User accounts: a name you own, your saved sessions and your league record.

Local and simple on purpose: accounts live in ``data/accounts/users.json`` with passwords hashed by
PBKDF2-SHA256 (random salt per user, 200,000 iterations). Signing in returns a signed token that
expires after 30 days. Guests can still play; a guest just can't use a name that belongs to an
account, so league points under a name always belong to that name's owner.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from collections import deque
from pathlib import Path

ACCOUNTS_DIR = Path(__file__).resolve().parents[1] / "data" / "accounts"
USERNAME = re.compile(r"^[A-Za-z0-9_-]{3,24}$")
MIN_PASSWORD = 8
ITERATIONS = 200_000
TOKEN_DAYS = 30
LOGIN_ATTEMPTS = 10  # per username per minute
_lock = threading.Lock()


class AccountError(Exception):
    """A readable problem with a sign-up or sign-in, and the HTTP status to return."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _hash(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations).hex()


class AccountStore:
    """Users, password hashes and signed sign-in tokens."""

    def __init__(self, secret: str, root: Path | None = None) -> None:
        self._root = root
        self._key = hashlib.sha256(("accounts:" + secret).encode()).digest()
        self._attempts: dict[str, deque[float]] = {}

    @property
    def root(self) -> Path:
        """Folder for the users file (read at call time so tests can redirect it)."""
        return self._root or ACCOUNTS_DIR

    @property
    def path(self) -> Path:
        """The users file."""
        return self.root / "users.json"

    def _load(self) -> dict:
        if not self.path.exists():
            return {"users": {}}
        try:
            data = json.loads(self.path.read_text())
            return data if isinstance(data.get("users"), dict) else {"users": {}}
        except ValueError:
            return {"users": {}}

    def _save(self, data: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        tmp.replace(self.path)

    def exists(self, username: str) -> bool:
        """True if an account owns this name (case-insensitive)."""
        return username.strip().lower() in self._load()["users"]

    def canonical(self, username: str) -> str | None:
        """The account's own spelling of a name, or None."""
        user = self._load()["users"].get(username.strip().lower())
        return user["username"] if user else None

    def register(self, username: str, password: str) -> dict:
        """Create an account. Returns ``{username, token}``."""
        username = username.strip()
        if not USERNAME.match(username):
            raise AccountError(422, "Usernames are 3-24 letters, digits, - or _.")
        if len(password) < MIN_PASSWORD:
            raise AccountError(422, f"Passwords need at least {MIN_PASSWORD} characters.")
        with _lock:
            data = self._load()
            key = username.lower()
            if key in data["users"]:
                raise AccountError(409, "That username is taken.")
            salt = secrets.token_bytes(16)
            data["users"][key] = {
                "username": username,
                "salt": salt.hex(),
                "iterations": ITERATIONS,
                "hash": _hash(password, salt, ITERATIONS),
                "created": int(time.time()),
            }
            self._save(data)
        return {"username": username, "token": self.token(username)}

    def login(self, username: str, password: str) -> dict:
        """Check a password. Returns ``{username, token}``; wrong details give one generic error."""
        key = username.strip().lower()
        now = time.monotonic()
        tries = self._attempts.setdefault(key, deque())
        while tries and now - tries[0] > 60:
            tries.popleft()
        if len(tries) >= LOGIN_ATTEMPTS:
            raise AccountError(429, "Too many sign-in attempts. Wait a minute and try again.")
        tries.append(now)
        user = self._load()["users"].get(key)
        if user is None:
            _hash(password, b"0" * 16, ITERATIONS)  # same work either way
            raise AccountError(401, "Wrong username or password.")
        digest = _hash(password, bytes.fromhex(user["salt"]), int(user["iterations"]))
        if not hmac.compare_digest(digest, user["hash"]):
            raise AccountError(401, "Wrong username or password.")
        tries.clear()
        return {"username": user["username"], "token": self.token(user["username"])}

    def token(self, username: str) -> str:
        """A signed token: ``base64(username|expiry).mac``."""
        expiry = int(time.time()) + TOKEN_DAYS * 86400
        body = base64.urlsafe_b64encode(f"{username}|{expiry}".encode()).decode().rstrip("=")
        return f"{body}.{self._mac(body)}"

    def verify(self, token: str | None) -> str | None:
        """The username a valid, unexpired token belongs to, or None."""
        if not token or "." not in token:
            return None
        body, mac = token.rsplit(".", 1)
        if not hmac.compare_digest(mac, self._mac(body)):
            return None
        try:
            raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode()
            username, expiry = raw.rsplit("|", 1)
        except (ValueError, UnicodeDecodeError):
            return None
        if int(expiry) < time.time():
            return None
        return self.canonical(username)

    def _mac(self, body: str) -> str:
        return hmac.new(self._key, body.encode(), hashlib.sha256).hexdigest()[:32]

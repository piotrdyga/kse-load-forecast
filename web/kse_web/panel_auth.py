"""Simple password for the analyst panel (/nadzor): read-only numbers, one user.

- The password is only in the environment (KSE_PANEL_PASSWORD: a Cloud Run variable, locally the
  git-ignored web/.env.panel). Without it the panel is closed, never open.
- After a correct password the browser gets a cookie with an HMAC of a fixed text, keyed by the
  password: nothing to store on the server, and changing the password logs everyone out.
  HttpOnly (no JavaScript), SameSite=Strict, Path=/nadzor, Secure on HTTPS, 30 days.
- Wrong attempts are limited in memory (one instance): 5 per address per 15 minutes and 30 per
  hour in total, so even a short password cannot be guessed by trying.
- The password and the cookie are never logged.
"""

import hashlib
import hmac
import os
import threading
import time
from collections import defaultdict, deque

COOKIE = "kse_panel"
COOKIE_MAX_AGE = 30 * 24 * 3600
PER_IP_FAILS, PER_IP_WINDOW_S = 5, 15 * 60
GLOBAL_FAILS, GLOBAL_WINDOW_S = 30, 3600


def password() -> str | None:
    return os.environ.get("KSE_PANEL_PASSWORD") or None


def _token(pw: str) -> str:
    return hmac.new(pw.encode(), b"kse-panel-v1", hashlib.sha256).hexdigest()


def is_logged_in(cookie: str | None) -> bool:
    pw = password()
    return bool(pw and cookie) and hmac.compare_digest(cookie, _token(pw))


class Guard:
    """Counts failed attempts; blocks an address (and everyone, if too many in total)."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.by_ip: dict[str, deque] = defaultdict(deque)
        self.all: deque = deque()

    def _trim(self, q: deque, window: float, now: float) -> None:
        while q and now - q[0] > window:
            q.popleft()

    def blocked(self, ip: str) -> bool:
        now = self.clock()
        with self.lock:
            self._trim(self.by_ip[ip], PER_IP_WINDOW_S, now)
            self._trim(self.all, GLOBAL_WINDOW_S, now)
            return len(self.by_ip[ip]) >= PER_IP_FAILS or len(self.all) >= GLOBAL_FAILS

    def fail(self, ip: str) -> None:
        now = self.clock()
        with self.lock:
            self.by_ip[ip].append(now)
            self.all.append(now)

    def check(self, ip: str, given: str) -> str | None:
        """The cookie value for a correct password, None otherwise (and the attempt counts)."""
        pw = password()
        if not pw or self.blocked(ip):
            return None
        if hmac.compare_digest(given.encode(), pw.encode()):
            return _token(pw)
        self.fail(ip)
        return None

"""Usage limits of the public assistant: a public AI endpoint costs money per question.

Layers, from the visitor outwards:
1. one question at most MAX_QUESTION_CHARS long (checked in main.py), short answers,
2. per visitor: at most PER_VISITOR_PER_DAY questions a day and one every MIN_SECONDS_BETWEEN,
3. for everybody together: at most GLOBAL_PER_DAY questions a day and an estimated spend of at
   most DAILY_BUDGET_USD a day (from the token counts the API reports, see assistant.py),
4. at most MAX_CONCURRENT questions handled at the same moment,
5. outside this code: the prepaid balance and spend limit of the Anthropic account (the hard
   ceiling: with no credit left the API refuses, it cannot bill more).

Counters live in memory. That is enough because the page runs on at most one Cloud Run instance;
after a restart they start from zero, which is why layer 5 exists. Visitors are told apart by a
hash of their IP address with a salt that changes daily; the address itself is never stored.
"""

import hashlib
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

PER_VISITOR_PER_DAY = int(os.environ.get("KSE_ASSISTANT_PER_VISITOR_PER_DAY", "40"))
MIN_SECONDS_BETWEEN = float(os.environ.get("KSE_ASSISTANT_MIN_SECONDS_BETWEEN", "10"))
GLOBAL_PER_DAY = int(os.environ.get("KSE_ASSISTANT_GLOBAL_PER_DAY", "300"))
DAILY_BUDGET_USD = float(os.environ.get("KSE_ASSISTANT_DAILY_BUDGET_USD", "0.50"))
MAX_CONCURRENT = int(os.environ.get("KSE_ASSISTANT_MAX_CONCURRENT", "2"))
MAX_VISITORS_TRACKED = 20_000  # memory guard


def today_warsaw() -> date:
    return datetime.now(ZoneInfo("Europe/Warsaw")).date()


@dataclass
class Decision:
    allowed: bool
    reason: str = ""  # shown to the visitor when not allowed
    remaining_today: int = 0


@dataclass
class _Day:
    day: date
    salt: str = field(default_factory=lambda: secrets.token_hex(16))
    questions: int = 0
    spent_usd: float = 0.0
    per_visitor: dict[str, int] = field(default_factory=dict)
    last_seen: dict[str, float] = field(default_factory=dict)


class Limiter:
    def __init__(self, per_visitor: int = PER_VISITOR_PER_DAY,
                 min_seconds: float = MIN_SECONDS_BETWEEN, global_per_day: int = GLOBAL_PER_DAY,
                 budget_usd: float = DAILY_BUDGET_USD, max_concurrent: int = MAX_CONCURRENT,
                 clock=time.time, calendar=today_warsaw):
        self.per_visitor, self.min_seconds = per_visitor, min_seconds
        self.global_per_day, self.budget_usd = global_per_day, budget_usd
        self._clock, self._calendar = clock, calendar
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(max_concurrent)
        self._day = _Day(calendar())

    def _current(self) -> _Day:
        today = self._calendar()
        if self._day.day != today:
            self._day = _Day(today)
        return self._day

    def visitor_id(self, ip: str) -> str:
        with self._lock:
            salt = self._current().salt
        return hashlib.sha256(f"{salt}:{ip}".encode()).hexdigest()[:16]

    def check_and_count(self, visitor: str) -> Decision:
        """Decides whether this visitor may ask now; if yes, the question is counted."""
        with self._lock:
            day = self._current()
            used = day.per_visitor.get(visitor, 0)
            if day.questions >= self.global_per_day or day.spent_usd >= self.budget_usd:
                return Decision(False, "Asystent wyczerpał dzienny limit pytań dla wszystkich "
                                       "odwiedzających. Zapraszam jutro.")
            if used >= self.per_visitor:
                return Decision(False, f"Wykorzystano dzienny limit {self.per_visitor} pytań. "
                                       "Zapraszam jutro.")
            if len(day.per_visitor) >= MAX_VISITORS_TRACKED and visitor not in day.per_visitor:
                return Decision(False, "Asystent jest dziś bardzo oblegany. Zapraszam jutro.")
            wait = self.min_seconds - (self._clock() - day.last_seen.get(visitor, 0))
            if wait > 0:
                return Decision(False, f"Proszę odczekać {int(wait) + 1} s przed kolejnym "
                                       "pytaniem.", self.per_visitor - used)
            day.questions += 1
            day.per_visitor[visitor] = used + 1
            day.last_seen[visitor] = self._clock()
            return Decision(True, remaining_today=self.per_visitor - used - 1)

    def remaining(self, visitor: str) -> int:
        """Questions this visitor has left today (0 when the shared daily limit is used up).
        Only looks, counts nothing."""
        with self._lock:
            day = self._current()
            if day.questions >= self.global_per_day or day.spent_usd >= self.budget_usd:
                return 0
            return max(0, self.per_visitor - day.per_visitor.get(visitor, 0))

    def add_cost(self, usd: float) -> None:
        with self._lock:
            self._current().spent_usd += usd

    def try_slot(self) -> bool:
        return self._slots.acquire(blocking=False)

    def release_slot(self) -> None:
        self._slots.release()

    def stats(self) -> dict:
        with self._lock:
            d = self._current()
            return {"day": d.day.isoformat(), "questions": d.questions,
                    "spent_usd": round(d.spent_usd, 4), "visitors": len(d.per_visitor),
                    "global_per_day": self.global_per_day, "budget_usd": self.budget_usd}


def client_ip(headers, fallback: str) -> str:
    """The visitor's address. Behind Cloud Run, Google's front end APPENDS the real address to
    X-Forwarded-For, so the last entry is trustworthy and earlier ones may be made up by the
    visitor (which would let them dodge the per-visitor limit)."""
    forwarded = headers.get("x-forwarded-for", "")
    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    return parts[-1] if parts else fallback

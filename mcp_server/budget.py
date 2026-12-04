"""Per-message tool-call budgets and circuit breaker (C-33).

The negotiation credential is renewed for every buyer message (M1 9.2), so
counting per credential = counting per buyer message. We never store the
credential itself, only its SHA-256 fingerprint.

This is defense in depth: the harness also caps its loop at 8 calls and the
backend tracks rejections per negotiation. If any layer is wrong, the others
still hold.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

MAX_CALLS_PER_MESSAGE = 8
MAX_SIDE_EFFECT_CALLS_PER_MESSAGE = 2
MAX_REJECTIONS_BEFORE_ESCALATE = 3
ENTRY_TTL_SECONDS = 15 * 60          # = credential lifetime
MAX_TRACKED_CREDENTIALS = 10_000     # bounded memory, so this cannot be a DoS vector


@dataclass
class _Usage:
    calls: int = 0
    side_effect_calls: int = 0
    rejections: int = 0
    seen_calls: set[str] = field(default_factory=set)
    created: float = field(default_factory=time.monotonic)


class BudgetDecision:
    ALLOW = "allow"
    OVER_BUDGET = "over_budget"
    REPEATED_CALL = "repeated_call"
    ESCALATE_ONLY = "escalate_only"


class CallBudget:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._usage: dict[str, _Usage] = {}

    def _get(self, fingerprint: str) -> _Usage:
        now = self._clock()
        if len(self._usage) >= MAX_TRACKED_CREDENTIALS:
            for k in [k for k, u in self._usage.items() if now - u.created > ENTRY_TTL_SECONDS]:
                del self._usage[k]
            if len(self._usage) >= MAX_TRACKED_CREDENTIALS:
                # Still full: drop the oldest entry.
                oldest = min(self._usage, key=lambda k: self._usage[k].created)
                del self._usage[oldest]
        usage = self._usage.get(fingerprint)
        if usage is None or now - usage.created > ENTRY_TTL_SECONDS:
            usage = _Usage(created=now)
            self._usage[fingerprint] = usage
        return usage

    def check_and_reserve(
        self, fingerprint: str, call_key: str, side_effect: bool, always_allowed: bool
    ) -> str:
        """Decide whether this call may go ahead, and count it if so."""
        with self._lock:
            u = self._get(fingerprint)
            if u.rejections >= MAX_REJECTIONS_BEFORE_ESCALATE and not always_allowed:
                return BudgetDecision.ESCALATE_ONLY
            if call_key in u.seen_calls:
                return BudgetDecision.REPEATED_CALL
            if u.calls >= MAX_CALLS_PER_MESSAGE:
                return BudgetDecision.OVER_BUDGET
            if side_effect and not always_allowed and u.side_effect_calls >= MAX_SIDE_EFFECT_CALLS_PER_MESSAGE:
                return BudgetDecision.OVER_BUDGET
            u.calls += 1
            if side_effect and not always_allowed:
                u.side_effect_calls += 1
            u.seen_calls.add(call_key)
            return BudgetDecision.ALLOW

    def record_rejection(self, fingerprint: str) -> int:
        with self._lock:
            u = self._get(fingerprint)
            u.rejections += 1
            return u.rejections

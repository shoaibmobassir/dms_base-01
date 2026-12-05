"""Per-deployment token and request budget for model calls in this process (plan 41, X14).

Codex's burst benchmark hit the Flash quota on 364 of 365 turns and Ask fell back to records-only on 83 of 96: every
call went straight to the provider, a 429 was retried at most once, and nothing moved work to the deployment that had
room. Simulated with the deployments' own limits, a shared budget alone made overload worse (turns wait to their
deadline); the turn shape (small calls) plus overflow to Pro completed 100% of turns at 48 turns a minute.

Each call reserves its prompt (estimated from characters) plus ``max_tokens`` — the provider counts the reply it may
write, not only the one it writes — against a GCRA bucket at ``llm_limit_fraction`` of the deployment's limits, with a
ten-second burst like the provider's sub-minute windows. A call that would wait longer than
``llm_overflow_after_seconds`` on the overflow-from deployment goes to the overflow-to deployment when that is sooner.
A call that cannot start within ``llm_queue_deadline_seconds`` raises ``ModelBusy`` (the caller says the model is busy
instead of answering from less). A 429/503 that still happens pushes the bucket back by the provider's Retry-After and
is retried while the deadline allows.

The budget is per process: with several API workers, set ``llm_limit_fraction`` to roughly 0.9 / workers.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)


class ModelBusy(RuntimeError):
    """The model deployments have no room for this call within the queue deadline."""


@dataclass
class _Bucket:
    tokens_per_min: float
    requests_per_min: float
    tat: float = 0.0           # theoretical arrival time, tokens
    rtat: float = 0.0          # theoretical arrival time, requests

    def start_time(self, now: float, cost: float) -> float:
        rate, burst = self.tokens_per_min / 60, self.tokens_per_min / 6
        rrate, rburst = self.requests_per_min / 60, self.requests_per_min / 6
        a = max(self.tat, now) + cost / rate - burst / rate
        b = max(self.rtat, now) + 1 / rrate - rburst / rrate
        return max(now, a, b)

    def take(self, start: float, cost: float) -> None:
        self.tat = max(self.tat, start) + cost / (self.tokens_per_min / 60)
        self.rtat = max(self.rtat, start) + 1 / (self.requests_per_min / 60)

    def push_back(self, until: float) -> None:
        """The provider said wait: nothing else starts on this deployment before ``until``."""
        self.tat = max(self.tat, until + self.tokens_per_min / 6 / (self.tokens_per_min / 60))
        self.rtat = max(self.rtat, until + self.requests_per_min / 6 / (self.requests_per_min / 60))


_lock = threading.Lock()
_buckets: dict[str, _Bucket] = {}
_limits_key = ""


def _parse_limits(spec: str) -> dict[str, tuple[float, float]]:
    out = {}
    for part in (spec or "").split(","):
        if "=" not in part:
            continue
        name, lim = part.split("=", 1)
        tpm, _, rpm = lim.partition("/")
        try:
            out[name.strip()] = (float(tpm), float(rpm or 0) or float(tpm) / 1000)
        except ValueError:
            continue
    return out


def _bucket(model: str) -> _Bucket | None:
    global _limits_key
    key = f"{settings.llm_limits}|{settings.llm_limit_fraction}"
    if key != _limits_key:
        _buckets.clear()
        f = settings.llm_limit_fraction
        for name, (tpm, rpm) in _parse_limits(settings.llm_limits).items():
            _buckets[name] = _Bucket(tpm * f, rpm * f)
        _limits_key = key
    return _buckets.get(model)


def estimate_tokens(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> int:
    chars = sum(len(m.get("content") or "") if isinstance(m.get("content"), str) else len(json.dumps(m.get("content")))
                for m in messages)
    chars += sum(len(json.dumps(m.get("tool_calls"))) for m in messages if m.get("tool_calls"))
    if tools:
        chars += len(json.dumps(tools))
    return int(chars / 3.2) + 8 * len(messages)


def reserve(model: str, prompt_tokens: int, max_tokens: int, deadline: float | None = None) -> tuple[str, float]:
    """Book room for one call: (deployment to call, seconds to wait before sending)."""
    if not settings.llm_scheduler_enabled:
        return model, 0.0
    cost = prompt_tokens + max_tokens
    deadline = deadline if deadline is not None else time.monotonic() + settings.llm_queue_deadline_seconds
    with _lock:
        b = _bucket(model)
        if b is None:
            return model, 0.0
        now = time.monotonic()
        start, chosen = b.start_time(now, cost), model
        if model == settings.llm_overflow_from and start - now > settings.llm_overflow_after_seconds:
            other = _bucket(settings.llm_overflow_to)
            if other is not None:
                alt = other.start_time(now, cost)
                if alt < start:
                    start, chosen, b = alt, settings.llm_overflow_to, other
        if start > deadline:
            raise ModelBusy(f"{model} has no capacity within the queue deadline")
        b.take(start, cost)
    wait = max(0.0, start - time.monotonic())
    if chosen != model or wait > 1:
        logger.info("[llm/capacity] %s: waiting %.1fs%s", model, wait,
                    f", overflow to {chosen}" if chosen != model else "")
    return chosen, wait


def admit(model: str, prompt_tokens: int, max_tokens: int, deadline: float | None = None) -> str:
    """Wait for room (blocking) and return the deployment to call."""
    chosen, wait = reserve(model, prompt_tokens, max_tokens, deadline)
    if wait > 0:
        time.sleep(wait)
    return chosen


def provider_said_wait(model: str, seconds: float) -> None:
    with _lock:
        b = _bucket(model)
        if b is not None:
            b.push_back(time.monotonic() + seconds)


def retry_after_seconds(headers: Any) -> float:
    for header, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        try:
            value = float(headers.get(header, ""))
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value * scale
    return 2.0


def reset() -> None:
    """Forget all reservations (tests)."""
    global _limits_key
    with _lock:
        _buckets.clear()
        _limits_key = ""

"""Measure each assistant request without copying prompt or document text into metrics."""
from contextlib import contextmanager
from time import perf_counter

from app.observability.metrics import CHAT_STAGE_LATENCY
from app.observability.request_id import current_request_id


class TurnTiming:
    def __init__(self, entry: str):
        self.entry = entry
        self.started = perf_counter()
        self.request_id = current_request_id()
        self.ms: dict[str, float] = {}

    def _observe(self, stage: str, start: float) -> None:
        elapsed = perf_counter() - start
        self.ms[f"{stage}_ms"] = round(elapsed * 1000, 2)
        CHAT_STAGE_LATENCY.labels(entry=self.entry, stage=stage).observe(elapsed)

    @contextmanager
    def stage(self, name: str):
        start = perf_counter()
        try:
            yield
        finally:
            self._observe(name, start)

    def answer(self) -> None:
        if "first_answer_ms" not in self.ms:
            self._observe("first_answer", self.started)

    def finish(self, outcome: str, agent: dict | None = None) -> dict:
        self._observe("total", self.started)
        return {"type": "turn_timing", "request_id": self.request_id, "outcome": outcome,
                **self.ms, "agent": agent}

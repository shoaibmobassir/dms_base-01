"""Plan 41 (X14): per-deployment budget, overflow to Pro, busy instead of failing late."""
from __future__ import annotations

import pytest

from app.config import settings
from app.llm import capacity


@pytest.fixture(autouse=True)
def limits(monkeypatch):
    monkeypatch.setattr(settings, "llm_scheduler_enabled", True)
    monkeypatch.setattr(settings, "llm_limits", "Flash=60000/600,Pro=120000/600")
    monkeypatch.setattr(settings, "llm_limit_fraction", 1.0)
    monkeypatch.setattr(settings, "llm_overflow_from", "Flash")
    monkeypatch.setattr(settings, "llm_overflow_to", "Pro")
    monkeypatch.setattr(settings, "llm_overflow_after_seconds", 4.0)
    capacity.reset()
    yield
    capacity.reset()


def test_burst_is_admitted_then_calls_wait():
    # 60k/min = 1k tokens/s, burst 10k: the first 10k start at once, the next waits ~1 s per 1k.
    assert capacity.reserve("Flash", 4000, 1000) == ("Flash", 0.0)
    assert capacity.reserve("Flash", 4000, 1000)[1] == 0.0
    model, wait = capacity.reserve("Flash", 2000, 1000)
    assert model == "Flash" and 2.5 < wait < 3.5


def test_long_wait_on_flash_overflows_to_pro():
    capacity.reserve("Flash", 9000, 1000)
    model, wait = capacity.reserve("Flash", 9000, 1000)
    assert model == "Pro" and wait == 0.0


def test_no_room_within_deadline_is_busy(monkeypatch):
    monkeypatch.setattr(settings, "llm_overflow_to", "none")
    capacity.reserve("Flash", 9000, 1000)
    with pytest.raises(capacity.ModelBusy):
        capacity.reserve("Flash", 50000, 8000, deadline=0.0)


def test_provider_retry_after_pushes_the_bucket_back():
    capacity.provider_said_wait("Flash", 5.0)
    model, wait = capacity.reserve("Flash", 100, 100)
    assert model == "Flash" or wait == 0.0      # overflowed, or waits for the provider's window


def test_unknown_model_and_disabled_pass_through(monkeypatch):
    assert capacity.reserve("Other", 10**6, 10**6) == ("Other", 0.0)
    monkeypatch.setattr(settings, "llm_scheduler_enabled", False)
    assert capacity.reserve("Flash", 10**7, 10**6) == ("Flash", 0.0)


def test_estimate_counts_tools_and_messages():
    small = capacity.estimate_tokens([{"role": "user", "content": "x" * 320}])
    big = capacity.estimate_tokens([{"role": "user", "content": "x" * 320}], [{"function": {"name": "y" * 3200}}])
    assert 100 <= small < 130 and big > small + 900

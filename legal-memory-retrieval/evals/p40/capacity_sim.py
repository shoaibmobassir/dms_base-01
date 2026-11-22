"""X14 — writer capacity: why 83/96 Ask turns fell back to records-only and most chat turns errored (plan 41).

A discrete-event simulation of the two Azure deployments' per-minute token and request limits (read from the
x-ratelimit-* headers on 2026-11-18: Flash 250k TPM / 250 RPM, Pro 600k TPM / 600 RPM), driven by turn shapes
measured in Codex's runs (rounds, prompt size, verifier calls) and in X13 (tokens per case for the new design).

Policies
  C0  today: every call goes straight to the provider; on 429 wait min(retry-after, 20 s) once, then the turn fails
      (Ask shows records-only, chat shows an error).
  C1  one shared admission queue per deployment (a token bucket at 90% of the limit, reserved before sending);
      a turn waits for capacity until its deadline instead of failing.
  C2  C1 + overflow: a writer call that would wait more than 4 s on Flash goes to Pro when Pro is sooner.
  C3  C2 + the X13 design's turn shape (typed route, extraction, compose, code-verified quotes: ~3 small calls,
      no model verifier for quoted claims).

The rate limiter's cost is either the tokens actually used, or prompt + max_tokens (as Azure OpenAI documents for
its estimator); both are reported because the headers did not settle which this deployment uses.

    python -m evals.p40.capacity_sim
"""
from __future__ import annotations

import heapq
import json
import math
import random
from dataclasses import dataclass, field

from evals.p40.common import md_table, write_result

LIMITS = {"flash": (250_000, 250), "pro": (600_000, 600)}       # tokens/min, requests/min
LAT = {"flash": 2.7, "pro": 6.5}                                # mean seconds per call (Codex timings, X13)


@dataclass
class Bucket:
    """GCRA token bucket with a burst of one 10-second window (Azure enforces in sub-minute windows)."""
    per_min: float
    rpm: float
    tat: float = 0.0
    rtat: float = 0.0

    def start_time(self, now: float, cost: float) -> float:
        rate, tau = self.per_min / 60, self.per_min / 6
        rrate, rtau = self.rpm / 60, self.rpm / 6
        a = max(self.tat, now) + cost / rate - tau / rate
        b = max(self.rtat, now) + 1 / rrate - rtau / rrate
        return max(now, a, b)

    def take(self, now: float, cost: float) -> None:
        self.tat = max(self.tat, now) + cost / (self.per_min / 60)
        self.rtat = max(self.rtat, now) + 1 / (self.rpm / 60)


DOC = 500          # document tokens the writer reads; 500 = the benchmark packets, 8000 = a real contract section


def today_chat(rng):
    """Agent loop: ~10k tokens of prompt + tool schemas every round; the document joins the context after the first
    read and stays for later rounds; then the Pro verifier (batches of 6 claims)."""
    rounds = rng.choices([2, 3, 4], [0.6, 0.3, 0.1])[0]
    calls = [("flash", 10_000 + (DOC + 500 * i if i else 0), 500, 8192) for i in range(rounds)]
    calls += [("pro", 2_500, 300, 4000)] * rng.choice([1, 2])
    return calls


def today_ask(rng):
    return [("flash", 6_000 + DOC, 400, 8192), ("pro", 2_000, 200, 4000)]


def new_turn(rng):
    """X13 A5 (measured on dev): route (~450 tokens) -> one writer call over the documents (~800 + documents) ->
    code checks -> a repair call in 18% of turns. No model verifier for quotations (code checks them)."""
    calls = [("flash", 450, 15, 60), ("flash", 800 + DOC, 300, 2000)]
    if rng.random() < 0.18:
        calls.append(("flash", 1_400 + DOC, 300, 2000))
    return calls


@dataclass(order=True)
class Ev:
    t: float
    seq: int
    turn: int = field(compare=False)


def simulate(policy: str, shape: str, arrivals: list[float], cost_mode: str, seed: int = 7,
             deadline: float = 120.0) -> dict:
    rng = random.Random(seed)
    buckets = {k: Bucket(*v) for k, v in LIMITS.items()}
    queue_scale = 0.9 if policy != "C0" else 1.0
    if policy != "C0":
        buckets = {k: Bucket(v[0] * queue_scale, v[1] * queue_scale) for k, v in LIMITS.items()}
    provider = {k: Bucket(*v) for k, v in LIMITS.items()}
    turns = []
    for i, t0 in enumerate(arrivals):
        kind = "chat" if i % 2 == 0 else "ask"
        if policy == "C3":
            calls = new_turn(rng)
        else:
            calls = today_chat(rng) if kind == "chat" else today_ask(rng)
        turns.append({"t0": t0, "calls": calls, "i": 0, "retried": False, "done": None, "failed": False, "kind": kind,
                      "wait": 0.0})
    heap = [Ev(t, i, i) for i, t in enumerate(arrivals)]
    heapq.heapify(heap)
    seq = len(heap)
    n429 = 0
    while heap:
        ev = heapq.heappop(heap)
        tr = turns[ev.turn]
        now = ev.t
        if tr["i"] >= len(tr["calls"]):
            tr["done"] = now
            continue
        model, p, c, mx = tr["calls"][tr["i"]]
        cost = p + (mx if cost_mode == "max_tokens" else c)
        if policy == "C0":
            pb = provider[model]
            if pb.start_time(now, cost) <= now + 1e-9:
                pb.take(now, cost)
                lat = rng.lognormvariate(math.log(LAT[model]), 0.3) * (c / 400) ** 0.5
                tr["i"] += 1
                tr["retried"] = False
                heapq.heappush(heap, Ev(now + lat, seq, ev.turn)); seq += 1
            else:
                n429 += 1
                if tr["retried"]:
                    tr["failed"] = True
                    tr["done"] = now
                    continue
                tr["retried"] = True
                wait = min(pb.start_time(now, cost) - now, 20.0)
                heapq.heappush(heap, Ev(now + wait, seq, ev.turn)); seq += 1
            continue
        start = buckets[model].start_time(now, cost)
        if policy in ("C2", "C3") and model == "flash" and start - now > 4.0:
            alt = buckets["pro"].start_time(now, cost)
            if alt < start:
                model, start = "pro", alt
        if start - tr["t0"] > deadline:
            tr["failed"] = True
            tr["done"] = start
            continue
        buckets[model].take(start, cost)
        tr["wait"] += start - now
        lat = rng.lognormvariate(math.log(LAT[model]), 0.3) * (c / 400) ** 0.5
        tr["i"] += 1
        heapq.heappush(heap, Ev(start + lat, seq, ev.turn)); seq += 1
    ok = [t for t in turns if not t["failed"]]
    lat = sorted(t["done"] - t["t0"] for t in ok)
    q = sorted(t["wait"] for t in ok)

    def pct(v, p):
        return round(v[min(len(v) - 1, int(p * len(v)))], 1) if v else None
    return {"completed %": round(100 * len(ok) / len(turns), 1),
            "ask answered %": round(100 * sum(1 for t in ok if t["kind"] == "ask") /
                                    max(1, sum(1 for t in turns if t["kind"] == "ask")), 1),
            "p50 s": pct(lat, .5), "p95 s": pct(lat, .95), "queue p95 s": pct(q, .95), "429s": n429}


def closed_loop(n_clients: int, total: int, think: float = 1.0) -> list[float]:
    """Arrival times approximating N workers issuing turns back to back (Codex ran 8): first wave at once, then
    a new turn roughly every (turn time / N)."""
    return [(i // n_clients) * think * 15 for i in range(total)]


def poisson(rate_per_min: float, minutes: float, seed: int = 3) -> list[float]:
    rng, t, out = random.Random(seed), 0.0, []
    while t < minutes * 60:
        t += rng.expovariate(rate_per_min / 60)
        out.append(t)
    return out


def main() -> None:
    global DOC
    rows = []
    loads = [("burst: 8 workers x 192 turns (Codex setup)", closed_loop(8, 192)),
             ("burst: 24 at once", [0.0] * 24)] + \
            [(f"steady {r}/min for 10 min", poisson(r, 10)) for r in (4, 12, 24, 48)]
    for doc in (500, 8000):
        DOC = doc
        for cost_mode in ("max_tokens", "used"):
            for load_name, arr in loads:
                for pol in ("C0", "C1", "C2", "C3"):
                    r = simulate(pol, "", arr, cost_mode)
                    rows.append({"doc tokens": doc, "limiter counts": cost_mode, "load": load_name, "turns": len(arr),
                                 "policy": pol, **r})
    cols = list(rows[0].keys())
    md = ("# X14 writer capacity simulation\n\nLimits from the deployments' headers: Flash 250k TPM / 250 RPM, Pro 600k "
          "TPM / 600 RPM. Turn shapes from Codex's recorded timings (today) and X13 (new design). C0 today, C1 shared "
          "queue, C2 + overflow to Pro, C3 + the X13 turn shape.\n\n" + md_table(rows, cols))
    write_result("x14_capacity_sim", {"suite": "X14", "rows": rows}, md)
    print(md)


if __name__ == "__main__":
    main()

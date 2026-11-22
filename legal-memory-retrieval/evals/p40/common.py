"""Shared helpers for plan 40 suites: text normalising, docx mutation, results, paced model calls."""
from __future__ import annotations

import io
import json
import os
import re
import statistics
import threading
import time
from pathlib import Path

import docx

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "evals" / "p40" / "results"
RESULTS.mkdir(parents=True, exist_ok=True)


def norm(text: str) -> str:
    return " ".join((text or "").split())


def all_paragraphs(data: bytes) -> list[str]:
    """Every body paragraph's text in document order, empty ones included (indexes match the editor's pid)."""
    return [p.text for p in docx.Document(io.BytesIO(data)).paragraphs]


def body_text(data: bytes) -> str:
    from evals.p40.corpus import paragraphs

    return "\n".join(paragraphs(data))


def resave(data: bytes) -> bytes:
    """Open and save again (what Word 'Save' does to bytes, not to text)."""
    d = docx.Document(io.BytesIO(data))
    d.core_properties.revision = (d.core_properties.revision or 1) + 1
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def editable_pids(data: bytes, min_words: int = 8) -> list[int]:
    return [i for i, t in enumerate(all_paragraphs(data)) if len(t.split()) >= min_words]


def p_stats(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0}
    xs = sorted(xs)
    return {"n": len(xs), "mean": round(statistics.mean(xs), 3), "p50": round(xs[len(xs) // 2], 3),
            "p95": round(xs[min(len(xs) - 1, int(len(xs) * 0.95))], 3), "max": round(xs[-1], 3)}


def write_result(name: str, payload: dict, md: str) -> Path:
    path = RESULTS / f"{name}.json"
    path.write_text(json.dumps(payload, indent=1, default=str))
    (RESULTS / f"{name}.md").write_text(md)
    return path


def md_table(rows: list[dict], cols: list[str]) -> str:
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in rows:
        out.append("| " + " | ".join(str(r.get(c, "")) for c in cols) + " |")
    return "\n".join(out)


# ── model calls (Azure OpenAI-compatible endpoint), paced and metered ──────────

_lock = threading.Lock()
_window: list[tuple[float, int]] = []  # (time, tokens) over the last minute
TPM = {"DeepSeek-V4-Flash": 220_000, "DeepSeek-V4-Pro": 540_000}  # headers 2026-11-18: 250k / 600k


def _env() -> tuple[str, str]:
    from dotenv import dotenv_values

    main_env = ROOT.parents[1] / "DMS knowledge_base" / "legal-memory-retrieval" / ".env"
    vals = {**dotenv_values(main_env), **{k: v for k, v in os.environ.items() if k.startswith("AZURE_OPENAI")}}
    return vals["AZURE_OPENAI_ENDPOINT"], vals["AZURE_OPENAI_API_KEY"]


def _pace(model: str, expected: int) -> None:
    limit = TPM.get(model, 100_000)
    while True:
        with _lock:
            now = time.time()
            _window[:] = [(t, n) for t, n in _window if now - t < 60]
            if sum(n for _, n in _window) + expected <= limit:
                _window.append((now, expected))
                return
        time.sleep(1.0)


def chat(messages: list[dict], *, model: str = "DeepSeek-V4-Flash", max_tokens: int = 4000, json_mode: bool = False,
         temperature: float = 0.0) -> dict:
    """One completion. Returns {text, prompt_tokens, completion_tokens, seconds}."""
    import httpx

    endpoint, key = _env()
    expected = sum(len(m["content"]) for m in messages) // 3 + max_tokens // 2
    body: dict = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    for attempt in range(6):
        _pace(model, expected)
        t0 = time.time()
        try:
            r = httpx.post(f"{endpoint}/chat/completions", headers={"api-key": key}, json=body, timeout=240)
        except httpx.HTTPError:
            time.sleep(5 * (attempt + 1))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(float(r.headers.get("retry-after", 10 * (attempt + 1))))
            continue
        r.raise_for_status()
        j = r.json()
        u = j.get("usage") or {}
        text = j["choices"][0]["message"].get("content") or ""
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        return {"text": text, "prompt_tokens": u.get("prompt_tokens", 0),
                "completion_tokens": u.get("completion_tokens", 0), "seconds": time.time() - t0}
    raise RuntimeError(f"model {model} unavailable after retries")


def parse_json(text: str):
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if m:
        text = m.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=0)
    return json.loads(text[start:])

"""Read PDF pages with NVIDIA's document parsing model (PDF_PARSER=nvidia).

Each page is rendered to an image and sent to the model, which returns the page as markdown: reading order across
columns, tables as tables, and text on scanned pages. The model is reached through NVIDIA's OpenAI-style
``/chat/completions`` API (NVIDIA_API_BASE): the hosted catalogue, or a self-hosted NIM at its own address.
Newer parse models (``nvidia/nemotron-3.5-parse``) are reached through NVIDIA's retrieval API instead
(NVIDIA_RETRIEVAL_BASE ``/<model>/parse``): the page goes up as a file, and the answer is tagged text blocks.

A page the model cannot read keeps the text the ordinary extractor found for it, so a parsing outage slows nothing
down and loses no document; it only lowers the quality of that page.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

# Rendered at 150 dpi: an A4 page is about 1240 x 1750 pixels, close to the model's own input size, and the PNG
# stays well under the request limit.
_DPI = 150
_RETRIES = 8
# A rate-limited key rests this long before it is used again.
_RATE_LIMIT_REST = 20.0


class _KeyPacer:
    """Keeps every key under its per-minute limit across all threads of this process (NVIDIA's hosted keys: 40 RPM
    each). A request takes the key free soonest and waits for its slot, so three keys give a steady 120 a minute
    instead of bursts that get refused."""

    def __init__(self) -> None:
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()

    def take(self, keys: list[str], rpm: float) -> str:
        gap = 60.0 / max(rpm, 1.0)
        with self._lock:
            now = time.monotonic()
            key = min(keys, key=lambda k: self._next.get(k, 0.0))
            at = max(now, self._next.get(key, 0.0))
            self._next[key] = at + gap
        if at > now:
            time.sleep(at - now)
        return key

    def rest(self, key: str, seconds: float) -> None:
        with self._lock:
            self._next[key] = max(self._next.get(key, 0.0), time.monotonic() + seconds)


_PACER = _KeyPacer()
# Pages in flight at once, per document. The hosted catalogue limits requests per minute.
_CONCURRENCY = 4


class ParseError(RuntimeError):
    pass


# Models served by the retrieval API (multipart upload, tagged text back) rather than chat completions.
RETRIEVAL_PARSE_MODELS = frozenset({"nvidia/nemotron-3.5-parse"})

# A block in the retrieval API's answer: <x_..><y_..>text<x_..><y_..><class_Kind>
_BLOCK = re.compile(r"<x_[\d.]+><y_[\d.]+>(.*?)<x_[\d.]+><y_[\d.]+><class_([A-Za-z-]+)>", re.S)
# Repeated on every page, so they would only add noise to search.
_SKIPPED_BLOCKS = frozenset({"Page-header", "Page-footer", "Picture"})


def page_text_from_tagged(content: str) -> str:
    """Plain page text from the retrieval API's tagged blocks: headers become markdown headings, running page
    headers and footers are dropped. Text with no tags is returned as it is."""
    blocks = _BLOCK.findall(content or "")
    if not blocks:
        return re.sub(r"<x_[\d.]+>|<y_[\d.]+>|<class_[A-Za-z-]+>", "", content or "").strip()
    out = []
    for text, kind in blocks:
        text = text.strip()
        if not text or kind in _SKIPPED_BLOCKS:
            continue
        if kind in ("Title", "Section-header") and not text.startswith("#"):
            text = ("# " if kind == "Title" else "## ") + text
        out.append(text)
    return "\n\n".join(out)


def _texts(value) -> list[str]:
    """Every "text" in the model's answer, in order, whatever nesting it comes in."""
    if isinstance(value, dict):
        out = [value["text"]] if isinstance(value.get("text"), str) else []
        for k, v in value.items():
            if k != "text" and isinstance(v, (list, dict)):
                out += _texts(v)
        return out
    if isinstance(value, list):
        return [t for item in value for t in _texts(item)]
    return []


def page_text_from_response(body: dict) -> str:
    """The page's markdown from a chat-completions answer (tool call arguments, or plain message content)."""
    message = (body.get("choices") or [{}])[0].get("message") or {}
    parts: list[str] = []
    for call in message.get("tool_calls") or []:
        args = (call.get("function") or {}).get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                parts.append(args)
                continue
        parts += _texts(args)
    if not parts and isinstance(message.get("content"), str):
        parts.append(message["content"])
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


class NvidiaPageParser:
    def __init__(self, *, base_url: str, api_key: str, model: str, timeout: float = 120.0,
                 retrieval_base: str = "https://ai.api.nvidia.com/v1/retrieval", rpm_per_key: float = 38.0) -> None:
        # Several keys may be given, comma-separated: each is paced under its own per-minute limit, and a request
        # refused for its rate moves on to another key.
        self._keys = [k.strip() for k in (api_key or "").split(",") if k.strip()]
        if not self._keys:
            raise ParseError("NVIDIA_API_KEY is not set")
        self._rpm = rpm_per_key
        self._retrieval = model in RETRIEVAL_PARSE_MODELS
        self._url = (f"{retrieval_base.rstrip('/')}/{model}/parse" if self._retrieval
                     else base_url.rstrip("/") + "/chat/completions")
        self._model = model
        self._client = httpx.Client(timeout=timeout)

    @classmethod
    def from_settings(cls) -> "NvidiaPageParser":
        from app.config import settings

        return cls(base_url=settings.nvidia_api_base, api_key=settings.nvidia_api_key,
                   model=settings.nvidia_parse_model, timeout=settings.nvidia_parse_timeout,
                   retrieval_base=settings.nvidia_retrieval_base, rpm_per_key=settings.nvidia_rpm_per_key)

    def parse_png(self, png: bytes) -> str:
        return self.parse_image(png, "image/png")

    def parse_image(self, data: bytes, mime: str) -> str:
        if self._retrieval:
            ext = "jpg" if mime == "image/jpeg" else "png"
            request = {"files": {
                "document": (f"page.{ext}", data, mime),
                "options": (None, json.dumps({"decoding": {"max_output_tokens": 8192}}), "application/json"),
            }}
        else:
            image = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
            request = {"json": {
                "model": self._model,
                "tools": [{"type": "function", "function": {"name": "markdown_no_bbox"}}],
                "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": image}}]}],
            }}
        delay = 2.0
        err = ""
        for attempt in range(_RETRIES):
            key = _PACER.take(self._keys, self._rpm)
            headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
            try:
                resp = self._client.post(self._url, headers=headers, **request)
            except httpx.HTTPError as exc:
                err = type(exc).__name__
            else:
                if resp.status_code == 200:
                    if self._retrieval:
                        return page_text_from_tagged(resp.json().get("content") or "")
                    return page_text_from_response(resp.json())
                err = f"HTTP {resp.status_code}: {resp.text[:200]}"
                if resp.status_code == 429:
                    _PACER.rest(key, _RATE_LIMIT_REST)  # another key (or this one, rested) takes the retry
                    continue
                if resp.status_code < 500:
                    raise ParseError(err)
            if attempt + 1 < _RETRIES:
                time.sleep(delay)
                delay = min(delay * 2, 30.0)
        raise ParseError(err)


def parse_pdf_pages(path: str, fallback: list[str], *, parser: NvidiaPageParser | None = None,
                    max_pages: int = 500) -> list[str]:
    """Page texts read by the model; ``fallback[i]`` for each page it could not read."""
    from app.ingest.page_image import PageImageError, available, render_png

    if not available():
        log.warning("pypdfium2 is not installed; PDF pages are not sent to the parsing model")
        return fallback
    try:
        parser = parser or NvidiaPageParser.from_settings()
    except ParseError as exc:
        log.warning("document parsing model unavailable (%s); using the PDF's own text", exc)
        return fallback
    pages = list(range(1, min(len(fallback), max_pages) + 1))

    def read(number: int, workdir: Path) -> str | None:
        image = workdir / f"p{number}.png"
        try:
            render_png(path, number, image, dpi=_DPI)  # one render at a time (page_image's lock), several reads at once
            return parser.parse_png(image.read_bytes())
        except (PageImageError, ParseError, OSError) as exc:
            log.warning("parsing model could not read page %s (%s); keeping its own text", number, exc)
            return None

    out = list(fallback)
    read_by_model = 0
    with tempfile.TemporaryDirectory(prefix="nv-parse-") as tmp, ThreadPoolExecutor(_CONCURRENCY) as pool:
        for number, text in zip(pages, pool.map(lambda n: read(n, Path(tmp)), pages)):
            if text and text.strip():
                out[number - 1] = text
                read_by_model += 1
    log.info("parsing model read %d of %d pages", read_by_model, len(fallback))
    return out

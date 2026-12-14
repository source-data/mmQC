"""NCBI's E-utilities and PMC ID Converter, called within NCBI's terms.

- **Identification.** Every request carries `tool` (a generic name, never a
  person's) and, when configured, `email` and `api_key`. The email comes from
  configuration only (`NCBI_EMAIL` or the server's `--email`), the key from
  `NCBI_API_KEY`; neither is ever written in the code, the cache key or a
  record.
- **Rate.** One limiter per process spaces every request that reaches NCBI:
  10 a second with a key, 3 without (NCBI's limits). One server serves every
  session of a run, so the limit holds across sessions.
- **Retries.** A timeout, a dropped connection, HTTP 429 or 5xx, and NCBI's
  "API rate limit exceeded" answer are retried with exponential backoff
  (honouring `Retry-After`); after the last attempt, or on any other refusal,
  `EUtilsError` says what happened, for the tool to hand to the model.
- **Cache.** Responses are cached by request (URL and parameters, without the
  identification), when a cache directory is given: a run replays what an
  earlier run fetched, NCBI sees fewer requests, and `offline` serves only the
  cache, for replaying a session and for the tests.
- **Records.** Each request is appended to the list in `REQUESTS`, which the
  server sets per tool call and writes to the session's record.
- **Scrubbing.** NCBI can echo a request in its answer (the PMC ID Converter
  does, key and email included). Every answer has the key and the email
  replaced by placeholders as it arrives, before it is cached, recorded or
  read by a tool.
"""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import json
import os
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus

import httpx

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
IDCONV = "https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/"
#: The `tool` every request names: generic, as NCBI asks, never a person.
TOOL = "mmqc-harness-pubmed"
#: Parameters that identify the caller: sent, never cached or recorded.
_IDENTIFICATION = ("tool", "email", "api_key")
_RETRY_STATUS = {429, 500, 502, 503, 504}
#: Requests a second NCBI allows, with and without an API key.
RATE_WITH_KEY, RATE_WITHOUT_KEY = 10.0, 3.0

#: The requests made for the current tool call; the server sets a fresh list.
REQUESTS: contextvars.ContextVar[list[dict[str, Any]] | None] = contextvars.ContextVar("pubmed_requests", default=None)

Params = Sequence[tuple[str, str]] | dict[str, Any]


class EUtilsError(Exception):
    """A request NCBI did not answer, or refused: the message is written for
    the model, which may try again later when `retryable`."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class RateLimiter:
    """Spaces calls at least `1 / rate` seconds apart, across every task."""

    def __init__(self, rate: float, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep):
        if rate <= 0:
            raise ValueError("rate must be positive")
        self.interval = 1.0 / rate
        self._clock, self._sleep = clock, sleep
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            wait = self._next - self._clock()
            if wait > 0:
                await self._sleep(wait)
            self._next = max(self._clock(), self._next) + self.interval


@dataclass
class Cache:
    """Responses on disk, one JSON file per request, keyed by its hash."""

    root: Path

    def key(self, method: str, url: str, params: list[tuple[str, str]]) -> str:
        kept = sorted((k, v) for k, v in params if k not in _IDENTIFICATION)
        blob = json.dumps([method, url, kept], ensure_ascii=False)
        return hashlib.sha256(blob.encode()).hexdigest()

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        path = self._path(key)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put(self, key: str, entry: dict[str, Any]) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)


@dataclass
class Response:
    text: str
    status: int
    cached: bool

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except json.JSONDecodeError as exc:
            raise EUtilsError(f"NCBI's answer was not the JSON expected: {self.text[:200]!r}") from exc


@dataclass
class EUtils:
    """The client every tool uses. `transport` and `sleep` are for the tests."""

    api_key: str | None = None
    email: str | None = None
    cache: Cache | None = None
    offline: bool = False
    rate: float | None = None
    max_attempts: int = 5
    backoff: float = 1.0
    timeout: float = 30.0
    transport: httpx.AsyncBaseTransport | None = None
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    limiter: RateLimiter = field(init=False)
    _client: httpx.AsyncClient | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        if self.offline and self.cache is None:
            raise ValueError("offline needs a cache to serve from")
        rate = self.rate or (RATE_WITH_KEY if self.api_key else RATE_WITHOUT_KEY)
        self.limiter = RateLimiter(rate, sleep=self.sleep)

    @classmethod
    def from_environment(cls, **kwargs: Any) -> EUtils:
        """A client with the key and contact email from the environment
        (`NCBI_API_KEY`, `NCBI_EMAIL`), unless given."""
        kwargs.setdefault("api_key", os.environ.get("NCBI_API_KEY") or None)
        kwargs.setdefault("email", os.environ.get("NCBI_EMAIL") or None)
        return cls(**kwargs)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout, transport=self.transport, follow_redirects=True,
                                             headers={"User-Agent": TOOL})
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _identification(self) -> list[tuple[str, str]]:
        ident = [("tool", TOOL)]
        if self.email:
            ident.append(("email", self.email))
        if self.api_key:
            ident.append(("api_key", self.api_key))
        return ident

    async def eutil(self, name: str, params: Params, *, post: bool = False) -> Response:
        """`name` (`esearch.fcgi`, `efetch.fcgi`, ...) with `params`."""
        return await self.request(EUTILS + name, params, post=post)

    async def request(self, url: str, params: Params, *, post: bool = False) -> Response:
        pairs = [(k, str(v)) for k, v in (params.items() if isinstance(params, dict) else params) if v is not None]
        method = "POST" if post else "GET"
        record: dict[str, Any] = {"method": method, "url": url, "params": pairs}
        log = REQUESTS.get()
        if log is not None:
            log.append(record)
        key = self.cache.key(method, url, pairs) if self.cache else None
        if key is not None:
            hit = self.cache.get(key)
            if hit is not None:
                record.update(status=hit["status"], cached=True, cache_key=key)
                return Response(hit["text"], hit["status"], True)
        if self.offline:
            record.update(status=None, cached=False, cache_key=key, error="not in the cache (offline)")
            raise EUtilsError("This request is not in the cache, and the server is offline.")
        response, attempts = await self._send(method, url, pairs + self._identification())
        text = self.scrub(response.text)
        record.update(status=response.status_code, cached=False, attempts=attempts, cache_key=key)
        if response.status_code != 200:
            record["error"] = text[:300]
            raise EUtilsError(f"NCBI refused the request (HTTP {response.status_code}): {text[:300]}")
        if key is not None:
            self.cache.put(key, {"method": method, "url": url, "params": pairs, "status": 200,
                                 "text": text, "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        return Response(text, 200, False)

    def scrub(self, text: str) -> str:
        """`text` with the key and the email replaced, however NCBI wrote them
        (as sent, URL-encoded, or JSON-escaped)."""
        for secret, placeholder in ((self.api_key, "<api_key>"), (self.email, "<email>")):
            if not secret:
                continue
            for form in dict.fromkeys((secret, quote(secret, safe=""), quote_plus(secret),
                                       json.dumps(secret)[1:-1])):
                text = text.replace(form, placeholder)
        return text

    async def _send(self, method: str, url: str, pairs: list[tuple[str, str]]) -> tuple[httpx.Response, int]:
        problem = ""
        for attempt in range(1, self.max_attempts + 1):
            await self.limiter.acquire()
            retry_after = None
            try:
                if method == "POST":
                    response = await self._http().post(url, data=dict(_merge(pairs)))
                else:
                    response = await self._http().get(url, params=pairs)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                problem = f"{type(exc).__name__}"
            else:
                if response.status_code in _RETRY_STATUS:
                    problem = f"HTTP {response.status_code}"
                    retry_after = _seconds(response.headers.get("Retry-After"))
                elif response.status_code == 200 and _rate_limited(response.text):
                    problem = "API rate limit exceeded"
                else:
                    return response, attempt
            if attempt < self.max_attempts:
                delay = retry_after if retry_after is not None else self.backoff * 2 ** (attempt - 1)
                await self.sleep(min(delay, 60.0) + random.uniform(0, self.backoff / 4))
        raise EUtilsError(f"NCBI did not answer after {self.max_attempts} attempts ({problem}); try again later.",
                          retryable=True)


def _merge(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Repeated keys joined by commas, for a POST body (E-utilities read
    `id=1,2` and `id=1&id=2` alike, but ELink's per-ID form needs GET)."""
    merged: dict[str, list[str]] = {}
    for k, v in pairs:
        merged.setdefault(k, []).append(v)
    return [(k, ",".join(vs)) for k, vs in merged.items()]


def _seconds(value: str | None) -> float | None:
    try:
        return max(0.0, float(value)) if value else None
    except ValueError:
        return None


def _rate_limited(text: str) -> bool:
    head = text[:300].lower()
    return "rate limit exceeded" in head and ('"error"' in head or "<error>" in head)


def redacted(record: dict[str, Any]) -> dict[str, Any]:
    """A request as recorded: identification never appears (it is added only
    when sending, but a caller's own `params` are checked too)."""
    out = dict(record)
    out["params"] = [[k, v] for k, v in record.get("params", []) if k not in _IDENTIFICATION]
    return out

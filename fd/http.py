"""The only SEC network client. Every request to sec.gov / data.sec.gov goes through here.

SEC fair-access rules this module enforces:
- User-Agent comes from SEC_USER_AGENT in .env ("Name email"). Missing or malformed: we
  raise before any request is made.
- At most 8 requests per second: a token bucket with capacity 1 that refills at
  config.MAX_RPS tokens/s, so requests are spaced >= 125 ms apart. (A bucket of capacity 8
  that starts full would allow ~16 requests in its first second.)
- 429 and 5xx are retried with exponential backoff plus jitter, honoring Retry-After.
  403 and 404 are NOT retried: a 403 from the SEC means a bad User-Agent, and retrying
  would just hammer them.
- Callers (discover.py, fetch.py) check the raw cache before calling, so nothing cached
  is re-fetched.
"""

from __future__ import annotations

import os
import random
import re
import threading
import time
from collections.abc import Callable
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv

from fd import config

ALLOWED_HOSTS = {"www.sec.gov", "sec.gov", "data.sec.gov"}
UA_PATTERN = re.compile(r"^\S.*\s\S+@\S+\.\S+$")
RETRY_STATUSES = {429, 500, 502, 503, 504}

# Module-level request counter (every attempt that hits the wire). Tests read it.
REQUEST_COUNT = 0
_count_lock = threading.Lock()


class SecConfigError(RuntimeError):
    """Raised before any request when the client is misconfigured (e.g. no User-Agent)."""


class SecHTTPError(RuntimeError):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status
        self.url = url


def reset_request_count() -> None:
    global REQUEST_COUNT
    with _count_lock:
        REQUEST_COUNT = 0


def _bump() -> None:
    global REQUEST_COUNT
    with _count_lock:
        REQUEST_COUNT += 1


def load_user_agent() -> str:
    """Read SEC_USER_AGENT from the environment / .env and validate its shape."""
    load_dotenv(config.REPO_ROOT / ".env", override=False)
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if not ua or not UA_PATTERN.match(ua):
        raise SecConfigError(
            "SEC_USER_AGENT is missing or malformed. Put 'Your Name you@example.com' in .env "
            "(see .env.example). The SEC blocks requests without a contact User-Agent."
        )
    return ua


class TokenBucket:
    """Thread-safe token bucket. Capacity 1 means strict spacing of 1/rate seconds."""

    def __init__(
        self,
        rate: float,
        capacity: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.rate = rate
        self.capacity = capacity
        self.clock = clock
        self.sleep = sleep
        self.tokens = capacity
        self.last = clock()
        self.lock = threading.Lock()

    def acquire(self) -> None:
        with self.lock:
            now = self.clock()
            self.tokens = min(self.capacity, self.tokens + (now - self.last) * self.rate)
            self.last = now
            if self.tokens < 1.0:
                wait = (1.0 - self.tokens) / self.rate
                self.sleep(wait)
                self.last = self.clock()
                self.tokens = 1.0
            self.tokens -= 1.0


class SecClient:
    """Polite GET client for SEC hosts. Construct once and reuse."""

    def __init__(
        self,
        user_agent: str | None = None,
        *,
        rate: float = config.MAX_RPS,
        max_tries: int = config.HTTP_MAX_TRIES,
        backoff_cap: float = config.HTTP_BACKOFF_CAP_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.user_agent = load_user_agent() if user_agent is None else user_agent.strip()
        if not UA_PATTERN.match(self.user_agent):
            raise SecConfigError("User-Agent must look like 'Name email@example.com'")
        self.bucket = TokenBucket(rate, 1.0, clock=clock, sleep=sleep)
        self.max_tries = max_tries
        self.backoff_cap = backoff_cap
        self.sleep = sleep
        self.client = httpx.Client(
            headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=config.HTTP_TIMEOUT_S,
            follow_redirects=True,
        )

    def _backoff(self, attempt: int, resp: httpx.Response | None) -> float:
        if resp is not None and "Retry-After" in resp.headers:
            try:
                return min(self.backoff_cap, float(resp.headers["Retry-After"]))
            except ValueError:
                pass
        return min(self.backoff_cap, 2.0**attempt) + random.uniform(0, 0.5)

    def get(self, url: str) -> bytes:
        """GET a URL from an SEC host and return the (decompressed) body bytes."""
        host = urlparse(url).hostname or ""
        if host not in ALLOWED_HOSTS:
            raise ValueError(f"fd.http only talks to SEC hosts, got {host!r}")
        for attempt in range(self.max_tries):
            self.bucket.acquire()
            _bump()
            try:
                resp = self.client.get(url)
            except httpx.TransportError:
                if attempt == self.max_tries - 1:
                    raise
                self.sleep(self._backoff(attempt, None))
                continue
            if resp.status_code == 200:
                return resp.content
            if resp.status_code in RETRY_STATUSES and attempt < self.max_tries - 1:
                self.sleep(self._backoff(attempt, resp))
                continue
            raise SecHTTPError(resp.status_code, url)
        raise SecHTTPError(-1, url)  # unreachable

    def close(self) -> None:
        self.client.close()

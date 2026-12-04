"""Polite HTTP client: honest User-Agent, robots.txt, rate limiting, backoff.

Access controls are respected, never bypassed: a 401/403/"Access Denied"
response raises AccessBlocked, and the calling stage stops after a configurable
number of consecutive blocks while preserving completed work. No browser
impersonation, CAPTCHA solving, proxy rotation or header spoofing is performed.
"""
from __future__ import annotations

import logging
import time
import urllib.robotparser
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from backend.config import Settings, get_settings

log = logging.getLogger(__name__)


class FetchError(Exception):
    def __init__(self, message: str, error_type: str = "network", status: int | None = None):
        super().__init__(message)
        self.error_type = error_type
        self.status = status


class AccessBlocked(FetchError):
    def __init__(self, message: str, status: int | None = 403):
        super().__init__(message, "access_denied", status)


class RobotsDisallowed(FetchError):
    def __init__(self, url: str):
        super().__init__(f"robots.txt disallows {url}", "robots_disallowed", None)


class NotFound(FetchError):
    def __init__(self, url: str, status: int = 404):
        super().__init__(f"{status} for {url}", "not_found", status)


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    text: str
    content: bytes


def looks_blocked(status: int, text: str) -> bool:
    if status in (401, 403):
        return True
    low = text[:3000].lower()
    return ("access denied" in low and ("edgesuite" in low or "reference&#32;&#35;" in low or "reference #" in low)) or \
        "captcha" in low and "verify you are human" in low


class PoliteClient:
    def __init__(self, settings: Settings | None = None, transport: httpx.BaseTransport | None = None):
        self.s = settings or get_settings()
        self.client = httpx.Client(
            headers={"User-Agent": self.s.crawler_user_agent, "Accept": "text/html,application/xhtml+xml"},
            timeout=self.s.request_timeout_seconds,
            follow_redirects=True,
            transport=transport,
        )
        self._last = 0.0
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.request_count = 0

    def close(self) -> None:
        self.client.close()

    def _wait(self) -> None:
        delta = time.monotonic() - self._last
        if delta < self.s.request_min_interval_seconds:
            time.sleep(self.s.request_min_interval_seconds - delta)
        self._last = time.monotonic()

    def _get_with_deadline(self, url: str, headers: dict | None = None) -> httpx.Response:
        """GET with an overall time limit. httpx timeouts apply per read, so a server that
        trickles bytes slowly (archive.org sometimes does) could otherwise hang forever."""
        deadline = time.monotonic() + self.s.request_total_timeout_seconds
        with self.client.stream("GET", url, headers=headers) as r:
            chunks: list[bytes] = []
            for chunk in r.iter_bytes():
                chunks.append(chunk)
                if time.monotonic() > deadline:
                    raise httpx.ReadTimeout(f"no complete response within {self.s.request_total_timeout_seconds:.0f}s")
            r._content = b"".join(chunks)  # make .text/.content available after the stream closes
            return r

    def _raw_get(self, url: str) -> httpx.Response:
        self._wait()
        self.request_count += 1
        try:
            return self._get_with_deadline(url)
        except httpx.DecodingError:
            # Archived responses sometimes declare a Content-Encoding that does not match
            # the stored bytes. Ask once more for an unencoded body.
            log.warning("decoding error for %s; retrying with Accept-Encoding: identity", url)
            self._wait()
            self.request_count += 1
            return self._get_with_deadline(url, headers={"Accept-Encoding": "identity"})

    def check_robots(self, url: str) -> None:
        if not self.s.respect_robots_txt:
            return
        parts = urlsplit(url)
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots:
            robots_url = host + "/robots.txt"
            try:
                r = self._raw_get(robots_url)
            except httpx.HTTPError as e:
                raise FetchError(f"robots.txt fetch failed: {e}", "network") from e
            if looks_blocked(r.status_code, r.text):
                self._robots[host] = None
                raise AccessBlocked(
                    f"{robots_url} returned HTTP {r.status_code} (access denied). The site is refusing automated "
                    f"access from this client; collection stopped without workarounds.", r.status_code)
            if r.status_code >= 500:
                raise FetchError(f"robots.txt returned {r.status_code}", "server_error", r.status_code)
            rp = urllib.robotparser.RobotFileParser()
            if r.status_code in (404, 410):
                rp.parse([])  # no robots.txt -> allowed
            else:
                rp.parse(r.text.splitlines())
            self._robots[host] = rp
        rp = self._robots[host]
        if rp is None:
            raise AccessBlocked(f"{host} previously denied access", 403)
        if not rp.can_fetch(self.s.crawler_user_agent, url):
            raise RobotsDisallowed(url)

    def get(self, url: str) -> FetchResult:
        self.check_robots(url)
        attempt = 0
        while True:
            try:
                r = self._raw_get(url)
            except httpx.HTTPError as e:
                # timeouts, dropped connections, protocol and decoding errors: retry with backoff
                attempt += 1
                if attempt > self.s.max_retries:
                    kind = ("timeout" if isinstance(e, httpx.TimeoutException)
                            else "decoding" if isinstance(e, httpx.DecodingError) else "network")
                    raise FetchError(f"{type(e).__name__}: {e}", kind) from e
                log.warning("%s for %s (attempt %d)", type(e).__name__, url, attempt)
                self._backoff(attempt, None)
                continue
            status = r.status_code
            if looks_blocked(status, r.text):
                raise AccessBlocked(f"HTTP {status} access denied for {url}", status)
            if status in (404, 410):
                raise NotFound(url, status)
            if status == 429 or status >= 500:
                attempt += 1
                if attempt > self.s.max_retries:
                    raise FetchError(f"HTTP {status} after {attempt - 1} retries", "rate_limited" if status == 429 else "server_error", status)
                self._backoff(attempt, r.headers.get("Retry-After"))
                continue
            if status >= 400:
                raise FetchError(f"HTTP {status}", "http_error", status)
            if not r.text.strip():
                raise FetchError("empty response body", "empty", status)
            return FetchResult(url, str(r.url), status, r.text, r.content)

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        delay = self.s.backoff_base_seconds * (2 ** (attempt - 1))
        if retry_after and retry_after.isdigit():
            delay = max(delay, float(retry_after))
        delay = min(delay, 300)
        log.warning("backing off %.1fs (attempt %d)", delay, attempt)
        time.sleep(delay)

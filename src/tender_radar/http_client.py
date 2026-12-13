"""A polite HTTP client for the public data sources (ADR-0003, ADR-0029).

Every request to Find a Tender, Contracts Finder or Companies House goes
through `PoliteClient`. It does four things a plain `httpx.get` does not:

1. **Pacing**: at most one request per `min_interval` seconds per source.
2. **Retry-After**: on 429 or 503 it waits as long as the server asks.
3. **Source-specific back-off**: Contracts Finder answers 403 when you are
   over its limit, and its docs say wait 5 minutes. Only that source treats a
   403 as "slow down"; everywhere else a 403 is a real error and fails fast.
4. **Bounded retries** with exponential back-off on transient failures
   (500, 502, 504, timeouts, dropped connections), then a clear error.

Clock and sleep are injectable, so tests run instantly and can assert exactly
how long the client would have waited.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from tender_radar import __version__

log = logging.getLogger(__name__)

USER_AGENT = f"tender-radar/{__version__} (+https://github.com/spaghettiSnapper/tenderRadar)"

# Transient server failures worth retrying with our own back-off.
_TRANSIENT_STATUSES = frozenset({500, 502, 504})
# Statuses where the server tells us to slow down, usually with Retry-After.
_THROTTLE_STATUSES = frozenset({429, 503})


@dataclass(frozen=True)
class SourcePolicy:
    """How politely to call one source."""

    name: str
    min_interval: float = 1.0  # seconds between request starts
    max_attempts: int = 5  # total tries per request, including the first
    backoff_base: float = 2.0  # first back-off for transient errors, doubled each time
    backoff_max: float = 60.0
    default_retry_after: float = 30.0  # when a 429/503 carries no Retry-After
    max_retry_after: float = 900.0  # a longer wait than this means give up
    throttle_on_403: bool = False  # Contracts Finder signals its rate limit with 403
    throttle_403_wait: float = 300.0
    timeout: float = 60.0


FIND_A_TENDER = SourcePolicy(name="fts")
CONTRACTS_FINDER = SourcePolicy(name="cf", throttle_on_403=True)


class SourceError(Exception):
    """A request failed and will not be retried further."""

    def __init__(self, source: str, url: str, message: str, status: int | None = None) -> None:
        super().__init__(f"[{source}] {message} ({url})")
        self.source = source
        self.url = url
        self.status = status


class SourceUnavailable(SourceError):
    """Retries were exhausted, or the server asked us to wait too long."""


class RequestRejected(SourceError):
    """The server rejected the request itself (for example a 400 or 404). Retrying won't help."""


@dataclass
class ClientStats:
    """Counts for the run manifest: how hard we hit each source."""

    requests: int = 0
    retries: int = 0
    throttled: int = 0
    seconds_waited: float = 0.0
    by_status: dict[int, int] = field(default_factory=dict)


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Seconds to wait from a Retry-After header: either seconds or an HTTP date."""
    if value is None or not value.strip():
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    now = now or datetime.now(UTC)
    return max(0.0, (when - now).total_seconds())


class PoliteClient:
    """Paced, retrying JSON GETs against one source. Use one instance per source."""

    def __init__(
        self,
        policy: SourcePolicy,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        self.policy = policy
        self.stats = ClientStats()
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None
        self._http = httpx.Client(
            transport=transport,
            timeout=policy.timeout,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})},
            follow_redirects=True,
        )

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def get_json(self, url: str, params: Mapping[str, Any] | None = None) -> Any:
        """GET a URL and return the decoded JSON body, retrying politely."""
        response = self.get(url, params)
        try:
            return response.json()
        except ValueError as exc:
            raise SourceError(
                self.policy.name, str(response.url), "response is not JSON", response.status_code
            ) from exc

    def get(self, url: str, params: Mapping[str, Any] | None = None) -> httpx.Response:
        """GET with pacing and retries. Returns only a 2xx response; raises otherwise."""
        policy = self.policy
        backoff = policy.backoff_base

        for attempt in range(1, policy.max_attempts + 1):
            self._pace()
            try:
                response = self._http.get(url, params=params)
            except httpx.TransportError as exc:
                wait, reason = backoff, f"{type(exc).__name__}: {exc}"
                backoff = min(backoff * 2, policy.backoff_max)
            else:
                status = response.status_code
                self.stats.by_status[status] = self.stats.by_status.get(status, 0) + 1
                if response.is_success:
                    return response

                if status in _THROTTLE_STATUSES:
                    wait = self._retry_after(response)
                    reason = f"HTTP {status}, server asked us to slow down"
                    self.stats.throttled += 1
                elif status == 403 and policy.throttle_on_403:
                    wait = policy.throttle_403_wait
                    reason = "HTTP 403, this source's rate-limit signal"
                    self.stats.throttled += 1
                elif status in _TRANSIENT_STATUSES:
                    wait, reason = backoff, f"HTTP {status}"
                    backoff = min(backoff * 2, policy.backoff_max)
                else:
                    raise RequestRejected(
                        policy.name, str(response.url), _describe(response), status
                    )

                if wait > policy.max_retry_after:
                    raise SourceUnavailable(
                        policy.name,
                        str(response.url),
                        f"server asked us to wait {wait:.0f}s, "
                        f"over the {policy.max_retry_after:.0f}s limit",
                        status,
                    )

            if attempt == policy.max_attempts:
                raise SourceUnavailable(
                    policy.name, url, f"gave up after {attempt} attempts; last: {reason}"
                )

            log.warning(
                "%s: %s; waiting %.0fs before attempt %d of %d",
                policy.name,
                reason,
                wait,
                attempt + 1,
                policy.max_attempts,
            )
            self.stats.retries += 1
            self._wait(wait)

        raise AssertionError("unreachable")  # pragma: no cover

    def _pace(self) -> None:
        """Wait so that request starts are at least min_interval apart."""
        if self._last_request_at is not None:
            elapsed = self._clock() - self._last_request_at
            if elapsed < self.policy.min_interval:
                self._wait(self.policy.min_interval - elapsed)
        self._last_request_at = self._clock()
        self.stats.requests += 1

    def _wait(self, seconds: float) -> None:
        if seconds > 0:
            self.stats.seconds_waited += seconds
            self._sleep(seconds)

    def _retry_after(self, response: httpx.Response) -> float:
        parsed = parse_retry_after(response.headers.get("Retry-After"))
        return self.policy.default_retry_after if parsed is None else parsed


def _describe(response: httpx.Response) -> str:
    """A short error description, using the server's JSON message when it has one."""
    detail = ""
    try:
        body = response.json()
        if isinstance(body, dict):
            detail = str(body.get("message") or body.get("error") or "")
    except ValueError:
        pass
    text = f"HTTP {response.status_code}"
    return f"{text}: {detail}" if detail else text

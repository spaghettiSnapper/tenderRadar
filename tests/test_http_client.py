"""Tests for the polite HTTP client (ADR-0003, ADR-0029).

No test touches the network: httpx.MockTransport serves recorded or scripted
responses, and a fake clock records every wait instead of sleeping.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from tender_radar.http_client import (
    COMPANIES_HOUSE_DOWNLOAD,
    CONTRACTS_FINDER,
    FIND_A_TENDER,
    USER_AGENT,
    PoliteClient,
    RequestRejected,
    SourceError,
    SourcePolicy,
    SourceUnavailable,
    parse_retry_after,
)

FIXTURES = Path(__file__).parent / "fixtures" / "http"
FTS_URL = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
CF_URL = "https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class FakeClock:
    """Time only moves when the client sleeps, so waits are exact and instant."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(
    policy: SourcePolicy, responses: list[httpx.Response | Exception]
) -> tuple[PoliteClient, FakeClock, list[httpx.Request]]:
    """A client whose transport returns `responses` in order and records requests."""
    clock = FakeClock()
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client = PoliteClient(
        policy, transport=httpx.MockTransport(handler), sleep=clock.sleep, clock=clock
    )
    return client, clock, seen


def ok(name: str = "fts_release_page.json") -> httpx.Response:
    return httpx.Response(200, content=fixture(name), headers={"Content-Type": "application/json"})


# --- Happy path with recorded responses ----------------------------------------


def test_returns_recorded_fts_page() -> None:
    client, clock, seen = make_client(FIND_A_TENDER, [ok()])
    body = client.get_json(FTS_URL, {"limit": 2, "updatedFrom": "2026-12-12T00:00:00"})

    assert body["releases"][0]["ocid"] == "ocds-h6vhtk-07d121"
    assert "cursor=" in body["links"]["next"]
    assert body["license"].endswith("open-government-licence/version/3/")
    assert seen[0].url.params["limit"] == "2"
    assert seen[0].headers["User-Agent"] == USER_AGENT
    assert clock.sleeps == []  # first request never waits


def test_empty_cf_window_has_no_next_link() -> None:
    client, _, _ = make_client(CONTRACTS_FINDER, [ok("cf_search_empty.json")])
    body = client.get_json(CF_URL)
    assert body["releases"] == []
    assert "links" not in body


# --- Pacing --------------------------------------------------------------------


def test_requests_are_spaced_by_min_interval() -> None:
    client, clock, _ = make_client(FIND_A_TENDER, [ok(), ok(), ok()])
    for _ in range(3):
        client.get(FTS_URL)
    assert clock.sleeps == [1.0, 1.0]
    assert client.stats.requests == 3


def test_no_pacing_wait_if_enough_time_has_passed() -> None:
    client, clock, _ = make_client(FIND_A_TENDER, [ok(), ok()])
    client.get(FTS_URL)
    clock.now += 5  # e.g. time spent writing the page to bronze
    client.get(FTS_URL)
    assert clock.sleeps == []


# --- Throttling ----------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 503])
def test_retry_after_seconds_is_honoured(status: int) -> None:
    throttled = httpx.Response(status, headers={"Retry-After": "7"})
    client, clock, seen = make_client(FIND_A_TENDER, [throttled, ok()])
    client.get(FTS_URL)
    assert len(seen) == 2
    assert clock.sleeps == [7.0]  # Retry-After covers the pacing gap too
    assert client.stats.throttled == 1


def test_missing_retry_after_uses_policy_default() -> None:
    client, clock, _ = make_client(FIND_A_TENDER, [httpx.Response(429), ok()])
    client.get(FTS_URL)
    assert clock.sleeps == [FIND_A_TENDER.default_retry_after]


def test_cf_403_waits_five_minutes_then_retries() -> None:
    client, clock, seen = make_client(CONTRACTS_FINDER, [httpx.Response(403), ok()])
    client.get(CF_URL)
    assert len(seen) == 2
    assert clock.sleeps == [300.0]


def test_fts_403_is_a_real_error_not_retried() -> None:
    client, clock, seen = make_client(FIND_A_TENDER, [httpx.Response(403)])
    with pytest.raises(RequestRejected) as err:
        client.get(FTS_URL)
    assert err.value.status == 403
    assert len(seen) == 1
    assert clock.sleeps == []


def test_excessive_retry_after_gives_up_instead_of_hanging() -> None:
    throttled = httpx.Response(429, headers={"Retry-After": "3600"})
    client, clock, _ = make_client(FIND_A_TENDER, [throttled])
    with pytest.raises(SourceUnavailable, match="3600s"):
        client.get(FTS_URL)
    assert clock.sleeps == []


# --- Transient failures --------------------------------------------------------


def test_transient_errors_back_off_exponentially() -> None:
    responses: list[httpx.Response | Exception] = [
        httpx.Response(502),
        httpx.ConnectError("connection reset"),
        httpx.Response(500),
        ok(),
    ]
    client, clock, _ = make_client(FIND_A_TENDER, responses)
    client.get(FTS_URL)
    assert clock.sleeps == [2.0, 4.0, 8.0]
    assert client.stats.retries == 3


def test_gives_up_after_max_attempts() -> None:
    policy = SourcePolicy(name="test", max_attempts=3)
    client, _, seen = make_client(policy, [httpx.Response(504)] * 3)
    with pytest.raises(SourceUnavailable, match="gave up after 3 attempts; last: HTTP 504"):
        client.get(FTS_URL)
    assert len(seen) == 3


# --- Errors that must not be retried ------------------------------------------


def test_bad_request_raises_with_server_message() -> None:
    bad = httpx.Response(400, content=fixture("fts_400_limit.json"))
    client, _, seen = make_client(FIND_A_TENDER, [bad])
    with pytest.raises(RequestRejected, match="'limit' must not exceed the maximum value"):
        client.get(FTS_URL, {"limit": 500})
    assert len(seen) == 1


def test_non_json_body_is_a_source_error() -> None:
    html = httpx.Response(200, content=b"<html>maintenance</html>")
    client, _, _ = make_client(FIND_A_TENDER, [html])
    with pytest.raises(SourceError, match="not JSON"):
        client.get_json(FTS_URL)


def test_stats_count_statuses() -> None:
    client, _, _ = make_client(FIND_A_TENDER, [httpx.Response(503), ok()])
    client.get(FTS_URL)
    assert client.stats.by_status == {503: 1, 200: 1}
    assert client.stats.seconds_waited == FIND_A_TENDER.default_retry_after


# --- Retry-After parsing -------------------------------------------------------


def test_parse_retry_after_forms() -> None:
    now = datetime(2026, 12, 13, 12, 0, 0, tzinfo=UTC)
    assert parse_retry_after("120") == 120.0
    assert parse_retry_after("Sun, 13 Dec 2026 12:01:30 GMT", now) == 90.0
    assert parse_retry_after("Sun, 13 Dec 2026 11:59:00 GMT", now) == 0.0  # in the past
    assert parse_retry_after(None) is None
    assert parse_retry_after("soon") is None


def test_fixtures_are_valid_json() -> None:
    for path in FIXTURES.glob("*.json"):
        json.loads(path.read_text(encoding="utf-8"))


# --- Streaming downloads -------------------------------------------------------

FILE_URL = "https://download.companieshouse.gov.uk/BasicCompanyDataAsOneFile-2026-12-01.zip"


def test_download_streams_to_disk_and_hashes(tmp_path):
    import hashlib

    body = bytes(range(256)) * 1000
    client, _clock, seen = make_client(
        COMPANIES_HOUSE_DOWNLOAD, [httpx.Response(200, content=body)]
    )
    result = client.download(FILE_URL, tmp_path / "f.zip", chunk_size=4096)

    assert (tmp_path / "f.zip").read_bytes() == body
    assert result.bytes == len(body) == result.content_length
    assert result.sha256 == hashlib.sha256(body).hexdigest()
    assert seen[0].headers["Accept"] == "*/*"
    assert seen[0].headers["User-Agent"] == USER_AGENT


def test_download_gives_up_when_every_body_is_cut_short(tmp_path):
    def short() -> httpx.Response:
        return httpx.Response(200, content=b"x" * 10, headers={"Content-Length": "1000"})

    attempts = COMPANIES_HOUSE_DOWNLOAD.max_attempts
    client, clock, _seen = make_client(COMPANIES_HOUSE_DOWNLOAD, [short() for _ in range(attempts)])
    with pytest.raises(SourceUnavailable, match="body cut short"):
        client.download(FILE_URL, tmp_path / "f.zip")
    assert client.stats.retries == attempts - 1
    assert clock.sleeps == [2.0, 4.0, 8.0, 16.0]


def test_download_404_is_rejected_at_once(tmp_path):
    client, _clock, seen = make_client(COMPANIES_HOUSE_DOWNLOAD, [httpx.Response(404, text="nope")])
    with pytest.raises(RequestRejected) as info:
        client.download(FILE_URL, tmp_path / "f.zip")
    assert info.value.status == 404
    assert len(seen) == 1

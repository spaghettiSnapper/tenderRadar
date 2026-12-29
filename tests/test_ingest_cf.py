"""Tests for Contracts Finder ingest. The shared paging is tested in test_ingest_fts.py;
these cover what is specific to CF: its window parameters, its 403 rate-limit signal
and its error shape, using responses recorded on 21 December 2026."""

import gzip
import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from tender_radar.bronze import LocalBronze, Partition
from tender_radar.http_client import PoliteClient, RequestRejected
from tender_radar.ingest.cf import CF_RELEASES, ingest_releases

FIXTURES = Path(__file__).parent / "fixtures" / "http"
NOW = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)
WINDOW = (datetime(2026, 12, 18, 12, tzinfo=UTC), datetime(2026, 12, 18, 16, tzinfo=UTC))


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def recorded_page() -> bytes:
    return (FIXTURES / "cf_search_page.json").read_bytes()


def last_page() -> bytes:
    body = json.loads(recorded_page())
    body.pop("links")
    return json.dumps(body).encode()


def serve(*responses: httpx.Response) -> tuple[PoliteClient, FakeClock, list[httpx.Request]]:
    queue, seen, clock = list(responses), [], FakeClock()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return queue.pop(0)

    client = PoliteClient(
        CF_RELEASES.policy, transport=httpx.MockTransport(handler), sleep=clock.sleep, clock=clock
    )
    return client, clock, seen


@pytest.fixture
def bronze(tmp_path: Path) -> LocalBronze:
    return LocalBronze(tmp_path / "bronze")


def test_uses_published_window_and_follows_recorded_next_link(bronze: LocalBronze) -> None:
    client, _, seen = serve(
        httpx.Response(200, content=recorded_page()), httpx.Response(200, content=last_page())
    )
    manifest = ingest_releases(client, bronze, *WINDOW, page_size=2, now=NOW, run_id="cf-1")

    params = seen[0].url.params
    assert params["publishedFrom"] == "2026-12-18T12:00:00Z"
    assert params["publishedTo"] == "2026-12-18T16:00:00Z"
    assert "updatedFrom" not in params  # CF silently ignores it
    assert str(seen[1].url) == json.loads(recorded_page())["links"]["next"]

    folder = bronze.run_path(Partition("cf", "releases", date(2026, 12, 21)), "cf-1")
    pages = sorted(folder.glob("page-*.json.gz"))
    assert gzip.decompress(pages[0].read_bytes()) == recorded_page()
    assert manifest["releases"] == 4
    assert manifest["releases_outside_window"] == 0
    assert manifest["window_params"] == ["publishedFrom", "publishedTo"]


def test_403_means_wait_five_minutes_then_carry_on(bronze: LocalBronze) -> None:
    client, clock, seen = serve(httpx.Response(403), httpx.Response(200, content=last_page()))
    manifest = ingest_releases(client, bronze, *WINDOW, now=NOW, run_id="cf-2")
    assert len(seen) == 2
    assert 300.0 in clock.sleeps
    assert manifest["http"]["throttled"] == 1
    assert manifest["status"] == "succeeded"


def test_bad_request_reports_cf_message_and_writes_nothing(bronze: LocalBronze) -> None:
    error = httpx.Response(400, content=(FIXTURES / "cf_400_limit.json").read_bytes())
    client, _, _ = serve(error)
    with pytest.raises(RequestRejected, match="maximum is 100"):
        ingest_releases(client, bronze, *WINDOW, now=NOW, run_id="cf-3")
    assert not bronze.partition_path(Partition("cf", "releases", date(2026, 12, 21))).exists()


def test_cf_and_fts_partitions_live_side_by_side(bronze: LocalBronze) -> None:
    client, _, _ = serve(httpx.Response(200, content=last_page()))
    ingest_releases(client, bronze, *WINDOW, now=NOW, run_id="cf-4")
    assert (bronze.root / "source=cf/endpoint=releases/ingest_date=2026-12-21/run_id=cf-4").is_dir()
    assert not (bronze.root / "source=fts").exists()

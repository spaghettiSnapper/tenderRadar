"""Tests for incremental windows and idempotent reruns (ADR-0032)."""

import gzip
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from tender_radar.bronze import LocalBronze, Partition
from tender_radar.http_client import PoliteClient, RequestRejected
from tender_radar.ingest.fts import FTS_RELEASES
from tender_radar.ingest.ocds import ingest_incremental
from tender_radar.ingest.watermark import (
    CatchUpTooLarge,
    plan_window,
    read_high_water_mark,
)

FIXTURE = Path(__file__).parent / "fixtures" / "http" / "fts_release_page.json"
DAY1 = datetime(2026, 12, 21, 6, 0, 30, tzinfo=UTC)  # a 06:00 daily run
DAY2 = DAY1 + timedelta(days=1)


def page(release_ids: list[str], date: str) -> bytes:
    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    template = body["releases"][0]
    body["releases"] = [template | {"id": rid, "date": date} for rid in release_ids]
    body.pop("links", None)
    return json.dumps(body).encode()


def serve(*responses: bytes | httpx.Response) -> tuple[PoliteClient, list[httpx.Request]]:
    queue, seen = list(responses), []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0)
        return item if isinstance(item, httpx.Response) else httpx.Response(200, content=item)

    transport = httpx.MockTransport(handler)
    return PoliteClient(FTS_RELEASES.policy, transport=transport, sleep=lambda s: None), seen


@pytest.fixture
def bronze(tmp_path: Path) -> LocalBronze:
    return LocalBronze(tmp_path / "bronze")


def stored_release_ids(bronze: LocalBronze, when: datetime) -> list[str]:
    folder = bronze.partition_path(Partition("fts", "releases", when.date()))
    ids: list[str] = []
    for path in sorted(folder.glob("page-*.json.gz")):
        ids += [r["id"] for r in json.loads(gzip.decompress(path.read_bytes()))["releases"]]
    return ids


# --- Planning the window --------------------------------------------------------


def test_first_run_starts_at_yesterday_midnight() -> None:
    planned = plan_window(None, DAY1)
    assert planned.window_from == datetime(2026, 12, 20, tzinfo=UTC)
    assert planned.window_to == datetime(2026, 12, 21, 6, 0, tzinfo=UTC)  # floored to the minute
    assert planned.mode == "first-run"


def test_next_window_overlaps_the_mark_by_one_day() -> None:
    mark = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)
    planned = plan_window(mark, DAY2)
    assert planned.window_from == mark - timedelta(days=1)
    assert planned.window_to == datetime(2026, 12, 22, 6, 0, tzinfo=UTC)
    assert planned.mode == "incremental"


def test_a_long_gap_needs_the_backfill() -> None:
    mark = DAY1 - timedelta(days=40)
    with pytest.raises(CatchUpTooLarge, match="Run the backfill"):
        plan_window(mark, DAY1)


def test_naive_now_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        plan_window(None, datetime(2026, 12, 21))


# --- Reading the mark from manifests --------------------------------------------


def write_manifest(bronze: LocalBronze, run_id: str, status: str, window_to: str) -> None:
    partition = Partition("fts", "releases", DAY1.date())
    bronze.write_run_manifest(partition, run_id, {"status": status, "window_to": window_to})


def test_mark_is_latest_succeeded_window_to(bronze: LocalBronze) -> None:
    write_manifest(bronze, "a", "succeeded", "2026-12-19T06:00:00Z")
    write_manifest(bronze, "b", "succeeded", "2026-12-20T06:00:00Z")
    write_manifest(bronze, "c", "failed", "2026-12-21T06:00:00Z")  # proves nothing
    folder = bronze.manifests_path("fts", "releases")
    (folder / "corrupt.json").write_text("{not json", encoding="utf-8")

    assert read_high_water_mark(bronze, "fts", "releases") == datetime(
        2026, 12, 20, 6, 0, tzinfo=UTC
    )


def test_no_manifests_means_no_mark(bronze: LocalBronze) -> None:
    assert read_high_water_mark(bronze, "fts", "releases") is None
    assert read_high_water_mark(bronze, "cf", "releases") is None


# --- End to end: daily runs, failures and reruns --------------------------------


def test_daily_runs_chain_with_overlap(bronze: LocalBronze) -> None:
    client, seen = serve(page(["r1", "r2"], "2026-12-20T10:00:00Z"))
    first = ingest_incremental(FTS_RELEASES, client, bronze, now=DAY1, run_id="day1")
    assert first["window_mode"] == "first-run"
    assert seen[0].url.params["updatedFrom"] == "2026-12-20T00:00:00Z"

    client, seen = serve(page(["r2", "r3"], "2026-12-21T10:00:00Z"))
    second = ingest_incremental(FTS_RELEASES, client, bronze, now=DAY2, run_id="day2")
    assert second["window_mode"] == "incremental"
    assert second["high_water_mark_before"] == "2026-12-21T06:00:00Z"
    # The new window starts a day before the old one ended: the overlap.
    assert seen[0].url.params["updatedFrom"] == "2026-12-20T06:00:00Z"
    assert seen[0].url.params["updatedTo"] == "2026-12-22T06:00:00Z"


def test_failed_run_does_not_move_the_mark(bronze: LocalBronze) -> None:
    client, _ = serve(page(["r1"], "2026-12-20T10:00:00Z"))
    ingest_incremental(FTS_RELEASES, client, bronze, now=DAY1, run_id="day1")

    client, _ = serve(httpx.Response(400, json={"message": "broken"}))
    with pytest.raises(RequestRejected):
        ingest_incremental(FTS_RELEASES, client, bronze, now=DAY2, run_id="day2-failed")

    # The retry plans the same window as the failed run did, from day 1's mark.
    client, seen = serve(page(["r2"], "2026-12-21T10:00:00Z"))
    retry = ingest_incremental(
        FTS_RELEASES, client, bronze, now=DAY2 + timedelta(hours=1), run_id="day2-retry"
    )
    assert retry["high_water_mark_before"] == "2026-12-21T06:00:00Z"
    assert seen[0].url.params["updatedFrom"] == "2026-12-20T06:00:00Z"


def test_rerun_on_the_same_day_is_idempotent(bronze: LocalBronze) -> None:
    client, _ = serve(page(["r1", "r2"], "2026-12-20T10:00:00Z"))
    ingest_incremental(FTS_RELEASES, client, bronze, now=DAY1, run_id="run-a")
    client, _ = serve(page(["r1", "r2"], "2026-12-20T10:00:00Z"))
    ingest_incremental(
        FTS_RELEASES, client, bronze, now=DAY1 + timedelta(minutes=30), run_id="run-b"
    )

    # One partition holding one copy of each release, not two runs stacked up.
    assert stored_release_ids(bronze, DAY1) == ["r1", "r2"]
    manifests = sorted(p.name for p in bronze.manifests_path("fts", "releases").iterdir())
    assert manifests == ["run-a.json", "run-b.json"]  # but both runs are on record

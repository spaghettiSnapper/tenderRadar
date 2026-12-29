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
from tender_radar.ingest.ocds import ingest_incremental, ingest_packages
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
    for path in sorted(folder.glob("run_id=*/page-*.json.gz")):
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


def test_rerun_on_the_same_day_keeps_both_runs(bronze: LocalBronze) -> None:
    client, _ = serve(page(["r1", "r2"], "2026-12-20T10:00:00Z"))
    ingest_incremental(FTS_RELEASES, client, bronze, now=DAY1, run_id="run-a")
    client, _ = serve(page(["r1", "r2"], "2026-12-20T10:00:00Z"))
    ingest_incremental(
        FTS_RELEASES, client, bronze, now=DAY1 + timedelta(minutes=30), run_id="run-b"
    )

    # Bronze keeps both copies (append-only, ADR-0033); silver's MERGE on
    # (source, release id) is what makes the rerun idempotent end to end.
    assert stored_release_ids(bronze, DAY1) == ["r1", "r2", "r1", "r2"]
    assert set(stored_release_ids(bronze, DAY1)) == {"r1", "r2"}
    manifests = sorted(p.name for p in bronze.manifests_path("fts", "releases").iterdir())
    assert manifests == ["run-a.json", "run-b.json"]


# --- A fake API that honours the window ----------------------------------------


class WindowedFakeApi:
    """Serves one release per day, filtered by updatedFrom/updatedTo like the real API."""

    def __init__(self, days: list[str]) -> None:
        self.days = days  # e.g. "2026-12-20"

    def handler(self, request: httpx.Request) -> httpx.Response:
        start = datetime.fromisoformat(request.url.params["updatedFrom"])
        end = datetime.fromisoformat(request.url.params["updatedTo"])
        wanted = [d for d in self.days if start <= datetime.fromisoformat(f"{d}T12:00:00Z") < end]
        body = json.loads(FIXTURE.read_text(encoding="utf-8"))
        template = body["releases"][0]
        body["releases"] = [template | {"id": f"d{d}", "date": f"{d}T12:00:00Z"} for d in wanted]
        body.pop("links", None)
        return httpx.Response(200, content=json.dumps(body).encode())

    def client(self) -> PoliteClient:
        transport = httpx.MockTransport(self.handler)
        return PoliteClient(FTS_RELEASES.policy, transport=transport, sleep=lambda s: None)


def all_stored_release_ids(bronze: LocalBronze) -> set[str]:
    ids: set[str] = set()
    for path in (bronze.root / "source=fts").rglob("page-*.json.gz"):
        ids |= {r["id"] for r in json.loads(gzip.decompress(path.read_bytes()))["releases"]}
    return ids


def test_same_day_rerun_after_catch_up_loses_nothing(bronze: LocalBronze) -> None:
    # Reproduces the data-loss case: a catch-up run, then a rerun on the same day.
    api = WindowedFakeApi([f"2026-12-{d}" for d in range(20, 26)])
    first_day = datetime(2026, 12, 21, 6, 0, tzinfo=UTC)
    ingest_incremental(FTS_RELEASES, api.client(), bronze, now=first_day, run_id="d21")

    # Nothing runs on 22 to 24 December; 25 December catches up several days.
    catch_up = datetime(2026, 12, 25, 6, 0, tzinfo=UTC)
    ingest_incremental(FTS_RELEASES, api.client(), bronze, now=catch_up, run_id="d25")
    # A rerun an hour later plans its window from the mark the catch-up just moved.
    ingest_incremental(
        FTS_RELEASES, api.client(), bronze, now=catch_up + timedelta(hours=1), run_id="d25b"
    )

    expected = {f"d2026-12-{d}" for d in range(20, 25)}  # 25th's release is at noon
    assert all_stored_release_ids(bronze) >= expected


def test_explicit_window_on_a_day_with_a_daily_run_loses_nothing(bronze: LocalBronze) -> None:
    api = WindowedFakeApi([f"2026-12-{d}" for d in range(18, 22)])
    ingest_incremental(FTS_RELEASES, api.client(), bronze, now=DAY1, run_id="daily")
    before = all_stored_release_ids(bronze)

    # A repair run for an older window on the same day must not wipe the daily data.
    ingest_packages(
        FTS_RELEASES,
        api.client(),
        bronze,
        datetime(2026, 12, 18, tzinfo=UTC),
        datetime(2026, 12, 19, tzinfo=UTC),
        now=DAY1 + timedelta(hours=2),
        run_id="repair",
    )
    assert all_stored_release_ids(bronze) >= before | {"d2026-12-18"}

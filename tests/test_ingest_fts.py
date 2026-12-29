"""Tests for FTS ingest to local bronze (ADR-0006, ADR-0030).

Pages are built from the recorded FTS fixture, served by httpx.MockTransport.
"""

import gzip
import json
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from tender_radar.bronze import LocalBronze, Partition, gzip_bytes
from tender_radar.http_client import FIND_A_TENDER, PoliteClient, RequestRejected
from tender_radar.ingest.fts import RELEASES_URL, ingest_releases
from tender_radar.ingest.ocds import IngestError, format_api_time, yesterday_window

FIXTURE = Path(__file__).parent / "fixtures" / "http" / "fts_release_page.json"
NOW = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)
WINDOW = (datetime(2026, 12, 18, tzinfo=UTC), datetime(2026, 12, 19, tzinfo=UTC))
PARTITION = Partition("fts", "releases", date(2026, 12, 19))


def page(n_releases: int, next_cursor: str | None) -> bytes:
    """A page shaped like the recorded one, with n releases and an optional next link."""
    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    template = body["releases"][0]
    body["releases"] = [
        template | {"id": f"r{i}", "date": "2026-12-18T12:00:00Z"} for i in range(n_releases)
    ]
    if next_cursor:
        body["links"] = {"next": f"{RELEASES_URL}?limit=2&cursor={next_cursor}"}
    else:
        body.pop("links", None)
    return json.dumps(body).encode()


def serve(
    *responses: bytes | httpx.Response,
) -> tuple[PoliteClient, list[httpx.Request]]:
    queue = list(responses)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = queue.pop(0)
        return item if isinstance(item, httpx.Response) else httpx.Response(200, content=item)

    client = PoliteClient(
        FIND_A_TENDER, transport=httpx.MockTransport(handler), sleep=lambda s: None
    )
    return client, seen


def run(client: PoliteClient, bronze: LocalBronze, run_id: str = "run-1") -> dict:
    return ingest_releases(client, bronze, *WINDOW, page_size=2, now=NOW, run_id=run_id)


@pytest.fixture
def bronze(tmp_path: Path) -> LocalBronze:
    return LocalBronze(tmp_path / "bronze")


def test_follows_cursor_pages_and_writes_raw_bytes(bronze: LocalBronze) -> None:
    pages = [page(2, "c1"), page(2, "c2"), page(1, None)]
    client, seen = serve(*pages)

    manifest = run(client, bronze)

    # First call carries the window; later calls follow links.next exactly.
    first = seen[0].url.params
    assert first["updatedFrom"] == "2026-12-18T00:00:00Z"
    assert first["updatedTo"] == "2026-12-19T00:00:00Z"
    assert first["limit"] == "2"
    assert seen[1].url.params["cursor"] == "c1"
    assert seen[2].url.params["cursor"] == "c2"

    folder = bronze.run_path(PARTITION, "run-1")
    assert folder.as_posix().endswith(
        "source=fts/endpoint=releases/ingest_date=2026-12-19/run_id=run-1"
    )
    stored = sorted(folder.glob("page-*.json.gz"))
    assert [p.name for p in stored] == [
        "page-0001.json.gz",
        "page-0002.json.gz",
        "page-0003.json.gz",
    ]
    assert [gzip.decompress(p.read_bytes()) for p in stored] == pages  # byte-for-byte

    assert manifest["status"] == "succeeded"
    assert manifest["pages"] == 3
    assert manifest["releases"] == 5
    assert manifest["http"]["requests"] == 3
    assert manifest["releases_outside_window"] == 0
    assert json.loads((folder / "manifest.json").read_text())["run_id"] == "run-1"
    assert (bronze.root / "_manifests/source=fts/endpoint=releases/run-1.json").exists()
    assert list((bronze.root / "_staging").iterdir()) == []


def test_empty_window_still_records_the_page(bronze: LocalBronze) -> None:
    client, seen = serve(page(0, None))
    manifest = run(client, bronze)
    assert len(seen) == 1
    assert manifest["releases"] == 0
    assert manifest["pages"] == 1


def test_rerun_adds_a_run_folder_and_keeps_the_first(bronze: LocalBronze) -> None:
    client, _ = serve(page(2, "a"), page(2, "b"), page(2, None))
    run(client, bronze, run_id="run-1")

    client, _ = serve(page(2, None))  # the rerun finds fewer pages
    run(client, bronze, run_id="run-2")

    # Bronze is append-only (ADR-0033): both runs are kept, nothing is replaced.
    first, second = bronze.run_path(PARTITION, "run-1"), bronze.run_path(PARTITION, "run-2")
    assert len(list(first.glob("page-*"))) == 3
    assert len(list(second.glob("page-*"))) == 1
    assert json.loads((second / "manifest.json").read_text())["run_id"] == "run-2"


def test_a_run_id_cannot_write_twice(bronze: LocalBronze) -> None:
    client, _ = serve(page(1, None))
    run(client, bronze, run_id="same")
    client, _ = serve(page(1, None))
    with pytest.raises(FileExistsError):
        run(client, bronze, run_id="same")


def test_failure_keeps_earlier_runs_and_records_failed_run(bronze: LocalBronze) -> None:
    client, _ = serve(page(2, None))
    run(client, bronze, run_id="good")

    bad = httpx.Response(400, json={"message": "'updatedFrom' must be in the correct format"})
    client, _ = serve(page(2, "x"), bad)
    with pytest.raises(RequestRejected, match="correct format"):
        run(client, bronze, run_id="bad")

    runs = sorted(p.name for p in bronze.partition_path(PARTITION).iterdir())
    assert runs == ["run_id=good"]  # the failed run left no folder
    failed = json.loads(
        (bronze.root / "_manifests/source=fts/endpoint=releases/bad.json").read_text()
    )
    assert failed["status"] == "failed"
    assert failed["pages"] == 1
    assert "correct format" in failed["error"]
    assert not (bronze.root / "_staging" / "bad").exists()


def test_refuses_next_link_to_another_host(bronze: LocalBronze) -> None:
    body = json.loads(page(1, "c"))
    body["links"]["next"] = "https://example.com/steal?cursor=c"
    client, _ = serve(json.dumps(body).encode())
    with pytest.raises(IngestError, match="another endpoint"):
        run(client, bronze)


def test_refuses_to_loop_on_a_repeated_cursor(bronze: LocalBronze) -> None:
    client, _ = serve(page(1, "same"), page(1, "same"))
    with pytest.raises(IngestError, match="loop"):
        run(client, bronze)


def test_page_without_releases_list_is_an_error(bronze: LocalBronze) -> None:
    client, _ = serve(b'{"uri": "x"}')
    with pytest.raises(IngestError, match="no 'releases'"):
        run(client, bronze)


@pytest.mark.parametrize(
    ("window_from", "window_to", "message"),
    [
        (WINDOW[1], WINDOW[0], "empty window"),
        (datetime(2026, 12, 18), WINDOW[1], "timezone-aware"),
    ],
)
def test_bad_windows_are_rejected(
    bronze: LocalBronze, window_from: datetime, window_to: datetime, message: str
) -> None:
    client, seen = serve()
    with pytest.raises(ValueError, match=message):
        ingest_releases(client, bronze, window_from, window_to)
    assert seen == []


def test_gzip_is_deterministic() -> None:
    assert gzip_bytes(b'{"a": 1}') == gzip_bytes(b'{"a": 1}')


def test_helpers() -> None:
    assert yesterday_window(date(2026, 12, 19)) == WINDOW
    assert (
        format_api_time(datetime(2026, 12, 18, 9, 30, 15, 999, tzinfo=UTC))
        == "2026-12-18T09:30:15Z"
    )


def test_releases_dated_outside_window_are_counted(bronze: LocalBronze) -> None:
    # An API that ignores an unknown window parameter returns the latest
    # notices instead; the manifest makes that visible.
    body = json.loads(page(2, None))
    body["releases"][1]["date"] = "2026-12-21T16:03:38Z"
    client, _ = serve(json.dumps(body).encode())
    manifest = run(client, bronze)
    assert manifest["status"] == "succeeded"
    assert manifest["releases_outside_window"] == 1

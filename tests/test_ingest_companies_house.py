"""Tests for the Companies House bulk file into bronze.

The real file is ~470 MB, so these tests build a tiny zip with the same
shape (one CSV, same header style) and serve it through a fake transport.
The company rows are invented."""

import hashlib
import io
import json
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest

from tender_radar.bronze import LocalBronze
from tender_radar.http_client import COMPANIES_HOUSE_DOWNLOAD, PoliteClient, RequestRejected
from tender_radar.ingest.companies_house import (
    DOWNLOAD_PAGE,
    ENDPOINT,
    SOURCE,
    find_latest_snapshot,
    ingest_snapshot,
    verify_zip,
)
from tender_radar.ingest.ocds import IngestError

FIXTURES = Path(__file__).parent / "fixtures" / "http"
NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
FILE = "BasicCompanyDataAsOneFile-2026-12-31.zip"  # as linked on the recorded page
RECORDED_PAGE = (FIXTURES / "ch_download_page.html").read_text()
HEADER = "CompanyName, CompanyNumber,RegAddress.PostCode,CompanyStatus,IncorporationDate"


def make_zip(csv_name: str = "BasicCompanyDataAsOneFile-2026-12-31.csv", rows: int = 50) -> bytes:
    lines = [HEADER] + [
        f'"EXAMPLE DIGITAL {i} LTD","{i:08d}","BS1 1AA","Active","01/01/2020"' for i in range(rows)
    ]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(csv_name, "\r\n".join(lines) + "\r\n")
    return buffer.getvalue()


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeSite:
    """Serves the download page and files by name; anything else is a 404.
    `queued` responses for a name are served first."""

    def __init__(self, files: dict[str, bytes], page: str = RECORDED_PAGE) -> None:
        self.files = {"en_output.html": page.encode(), **files}
        self.queued: dict[str, list[httpx.Response]] = {}
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        name = request.url.path.lstrip("/")
        if self.queued.get(name):
            return self.queued[name].pop(0)
        if name in self.files:
            return httpx.Response(200, content=self.files[name])
        return httpx.Response(404, text="<html>Not Found</html>")

    def client(self) -> PoliteClient:
        clock = FakeClock()
        return PoliteClient(
            COMPANIES_HOUSE_DOWNLOAD,
            transport=httpx.MockTransport(self.handler),
            sleep=clock.sleep,
            clock=clock,
        )


@pytest.fixture
def bronze(tmp_path: Path) -> LocalBronze:
    return LocalBronze(tmp_path / "bronze")


def manifests(bronze: LocalBronze) -> list[dict]:
    return [m for _p, m in bronze.run_manifests(SOURCE, ENDPOINT)]


def test_finds_the_single_file_on_the_recorded_page():
    snapshot = find_latest_snapshot(RECORDED_PAGE)
    assert snapshot.name == FILE  # not one of the seven part files
    assert snapshot.url == "https://download.companieshouse.gov.uk/" + FILE
    assert snapshot.snapshot_date == date(2026, 12, 31)


def test_takes_the_newest_if_the_page_lists_more_than_one():
    page = '<a href="BasicCompanyDataAsOneFile-2026-11-28.zip">old</a>' + RECORDED_PAGE
    assert find_latest_snapshot(page).name == FILE


def test_a_page_without_the_link_fails_loudly():
    with pytest.raises(IngestError, match="naming may have changed"):
        find_latest_snapshot("<html><body>Service unavailable</body></html>", DOWNLOAD_PAGE)


def test_stores_the_file_unchanged_with_checksum(bronze):
    body = make_zip()
    site = FakeSite({FILE: body})
    manifest = ingest_snapshot(site.client(), bronze, now=NOW, run_id="r1")

    assert manifest["status"] == "succeeded"
    stored = Path(manifest["partition"]) / FILE
    assert stored.read_bytes() == body  # stored as received, not re-compressed
    assert manifest["sha256"] == hashlib.sha256(body).hexdigest()
    assert manifest["bytes"] == len(body) == manifest["content_length"]
    assert manifest["snapshot_date"] == "2026-12-31"
    assert manifest["requests"] == 2  # the page, then the file
    assert manifest["csv_columns"][:2] == ["CompanyName", "CompanyNumber"]
    assert manifest["same_bytes_as_run"] is None
    assert Path(manifest["partition"]).parent.name == "ingest_date=2026-12-31"
    assert json.loads((Path(manifest["partition"]) / "manifest.json").read_text())["run_id"] == "r1"
    assert not any((bronze.root / "_staging").glob("*"))


def test_second_run_skips_without_downloading(bronze):
    site = FakeSite({FILE: make_zip()})
    ingest_snapshot(site.client(), bronze, now=NOW, run_id="r1")
    site.requests.clear()

    manifest = ingest_snapshot(site.client(), bronze, now=NOW, run_id="r2")

    assert manifest["status"] == "skipped"
    assert "r1" in manifest["reason"]
    assert [r.url.path for r in site.requests] == ["/en_output.html"]  # the page only
    assert [m["status"] for m in manifests(bronze)] == ["succeeded", "skipped"]


def test_linked_file_missing_fails_cleanly(bronze):
    site = FakeSite({})  # the page links a file that 404s
    with pytest.raises(RequestRejected):
        ingest_snapshot(site.client(), bronze, now=NOW, run_id="r1")

    [failed] = manifests(bronze)
    assert failed["status"] == "failed"
    assert failed["file_name"] == FILE
    assert not (bronze.root / f"source={SOURCE}").exists()
    assert not any((bronze.root / "_staging").glob("*"))


def test_corrupt_zip_is_never_committed(bronze):
    body = bytearray(make_zip(rows=500))
    body[200] ^= 0xFF  # flip bits inside the compressed CSV
    site = FakeSite({FILE: bytes(body)})

    with pytest.raises(IngestError):
        ingest_snapshot(site.client(), bronze, now=NOW, run_id="r1")

    [failed] = manifests(bronze)
    assert failed["status"] == "failed"
    assert failed["file_name"] == FILE
    assert not (bronze.root / f"source={SOURCE}").exists()
    assert not any((bronze.root / "_staging").glob("*"))


def test_a_body_cut_short_is_retried_from_the_start(bronze):
    body = make_zip()
    site = FakeSite({FILE: body})
    short = httpx.Response(200, content=body[:100], headers={"Content-Length": str(len(body))})
    site.queued[FILE] = [short]

    manifest = ingest_snapshot(site.client(), bronze, now=NOW, run_id="r1")

    assert manifest["status"] == "succeeded"
    assert manifest["retries"] == 1
    assert (Path(manifest["partition"]) / FILE).read_bytes() == body


def test_server_error_is_retried(bronze):
    site = FakeSite({FILE: make_zip()})
    site.queued[FILE] = [httpx.Response(503, headers={"Retry-After": "5"})]
    manifest = ingest_snapshot(site.client(), bronze, now=NOW, run_id="r1")
    assert manifest["status"] == "succeeded"
    assert manifest["throttled"] == 1


def test_force_downloads_again_and_notes_identical_bytes(bronze):
    site = FakeSite({FILE: make_zip()})
    ingest_snapshot(site.client(), bronze, now=NOW, run_id="r1")
    manifest = ingest_snapshot(site.client(), bronze, now=NOW, run_id="r2", force=True)

    assert manifest["status"] == "succeeded"
    assert manifest["same_bytes_as_run"] == "r1"
    # Append-only: both copies are kept, each in its own run folder.
    day = bronze.root / f"source={SOURCE}" / f"endpoint={ENDPOINT}" / "ingest_date=2026-12-31"
    assert sorted(p.name for p in day.iterdir()) == ["run_id=r1", "run_id=r2"]


def test_zip_without_a_csv_is_rejected(tmp_path):
    path = tmp_path / "x.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("readme.txt", "hello")
    with pytest.raises(IngestError, match="no CSV"):
        verify_zip(path)


def test_not_a_zip_is_rejected(tmp_path):
    path = tmp_path / "x.zip"
    path.write_bytes(b"<html>maintenance page</html>")
    with pytest.raises(IngestError, match="not a readable zip"):
        verify_zip(path)


def test_new_file_refuses_paths(bronze):
    from tender_radar.bronze import Partition

    writer = bronze.begin(Partition(SOURCE, ENDPOINT, date(2026, 12, 31)), "r1")
    for bad in ["../x.zip", "a/b.zip", ".hidden", "manifest.json", ""]:
        with pytest.raises(ValueError):
            writer.new_file(bad)
    writer.abort()

"""Incremental windows: where did the last good run stop? (ADR-0032)

The high-water mark is the latest `window_to` of a *succeeded* run, read from
the run manifests that bronze already keeps. T-SQL analogy:

    SELECT MAX(window_to) FROM etl.RunLog
    WHERE source = 'fts' AND status = 'succeeded';

The next window starts one day before that mark. The overlap means a release
published late, or a run that was retried, is never missed. Bronze is
append-only (ADR-0033), so a rerun can never remove what an earlier run
stored, and silver's MERGE on (source, release id) absorbs the repeats.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from tender_radar.bronze import LocalBronze

log = logging.getLogger(__name__)

DEFAULT_OVERLAP = timedelta(days=1)
# A gap longer than this is a backfill, not a daily run: it needs the
# checkpointed backfill job (phase 4), not one giant partition.
DEFAULT_MAX_WINDOW = timedelta(days=31)


class CatchUpTooLarge(Exception):
    """The gap since the last good run is too big for an incremental run."""


@dataclass(frozen=True)
class PlannedWindow:
    window_from: datetime
    window_to: datetime
    high_water_mark: datetime | None  # None on the first run

    @property
    def mode(self) -> str:
        return "incremental" if self.high_water_mark else "first-run"


def read_high_water_mark(bronze: LocalBronze, source: str, endpoint: str) -> datetime | None:
    """Latest `window_to` of any succeeded run, or None if there has never been one."""
    latest: datetime | None = None
    for path, manifest in bronze.run_manifests(source, endpoint):
        if not isinstance(manifest, dict):
            log.warning("skipping unreadable run manifest %s", path)
            continue
        if manifest.get("status") != "succeeded":
            continue  # a failed run proves nothing was loaded
        try:
            window_to = datetime.fromisoformat(str(manifest["window_to"]))
        except (KeyError, ValueError):
            log.warning("skipping run manifest without a valid window_to: %s", path)
            continue
        if window_to.tzinfo is None:
            window_to = window_to.replace(tzinfo=UTC)
        if latest is None or window_to > latest:
            latest = window_to
    return latest


def plan_window(
    high_water_mark: datetime | None,
    now: datetime,
    *,
    overlap: timedelta = DEFAULT_OVERLAP,
    max_window: timedelta = DEFAULT_MAX_WINDOW,
) -> PlannedWindow:
    """The next window to ingest: [mark - overlap, now), or yesterday onwards on a first run."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    window_to = now.astimezone(UTC).replace(second=0, microsecond=0)

    if high_water_mark is None:
        start_of_today = datetime.combine(window_to.date(), time.min, tzinfo=UTC)
        window_from = start_of_today - timedelta(days=1)
    else:
        window_from = high_water_mark - overlap

    if window_to - window_from > max_window:
        raise CatchUpTooLarge(
            f"last good run ended {high_water_mark:%Y-%m-%d %H:%M}Z; a window from "
            f"{window_from:%Y-%m-%d} is over {max_window.days} days. Run the backfill, "
            "or pass --from and --to explicitly."
        )
    return PlannedWindow(window_from, window_to, high_water_mark)


def incremental_window(
    bronze: LocalBronze, source: str, endpoint: str, now: datetime, **kwargs: timedelta
) -> PlannedWindow:
    """Read the mark from bronze and plan the next window."""
    return plan_window(read_high_water_mark(bronze, source, endpoint), now, **kwargs)

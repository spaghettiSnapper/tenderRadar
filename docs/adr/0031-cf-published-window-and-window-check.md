# ADR-0031: Read Contracts Finder by published window, and count releases dated outside the window

- Status: Proposed
- Date: 2026-12-21
- Deciders: David

## Context

The design reads both procurement sources "by last-updated or published
window". Checked against the live Contracts Finder API on 21 December 2026:

- `publishedFrom` / `publishedTo` filter as expected: 18 December 2026 was
  149 releases in 2 pages (0.9 MB raw, 0.1 MB gzipped), all dated in the window.
- `updatedFrom` / `updatedTo` are **silently ignored**: the call returns 200
  with the newest notices (one published minutes earlier), not the window.
- Changes to a notice arrive as new releases with their own publish date,
  tagged `tenderAmendment` or `awardUpdate`, so a published window still
  catches them.
- `limit` above 100 is a 400 with code 3200; `stages=a,b,c` works here (unlike
  Find a Tender), but ADR-0030 already rules out filtering by stage.

The wider lesson is that both APIs accept unknown parameters without error.
A renamed or misspelt window parameter would quietly ingest the wrong data.

## Decision

1. Read Contracts Finder with `publishedFrom` / `publishedTo`; Find a Tender
   keeps `updatedFrom` / `updatedTo`. Each source's parameters live in one
   `OcdsEndpoint` definition, and the paging code is shared
   (`ingest/ocds.py`).
2. Every run counts releases whose `date` falls outside the requested window
   and records `releases_outside_window` in the manifest, with a warning in
   the log. It does not fail the run: OCDS `date` semantics can differ
   slightly between publishers, and bronze should still keep what was sent.
3. The manifest records which window parameters were used (`window_params`).

## Consequences

- A silently ignored parameter shows up as a large `releases_outside_window`
  on the first run, and an alert can be put on it in phase 8.
- If Contracts Finder ever edits a notice in place without republishing, a
  published window would miss the change. The registry's monthly bulk counts
  (ADR-0017) are the cross-check for that.
- Adding a third OCDS source is one `OcdsEndpoint` and a policy.

## Alternatives considered

- **Use `updatedFrom` on CF as the design first assumed**: verified not to
  work, so it would ingest the wrong data while appearing to succeed.
- **Fail the run when any release is outside the window**: too brittle for a
  sanity check on third-party data; count and alert instead.
- **Keep two copies of the paging loop, one per source**: duplicated logic
  that would drift, for no gain.

# Polite HTTP clients

## The idea

An API is a shared service. Calling it too fast gets you throttled or banned,
and failing on the first hiccup makes a nightly job fragile. A polite client
does three things: it **paces** itself, it **listens** when the server says
slow down, and it **retries** only what is worth retrying.

T-SQL analogy: think of a SQL Agent job that copies data from a linked server
owned by another team. You would batch it, run it off-peak, add a `WAITFOR
DELAY` between batches, and wrap it in `TRY...CATCH` that retries a deadlock
(error 1205) but not a permissions error (229). Same ideas here.

## Status codes, sorted by what to do

| Status | Meaning | What `PoliteClient` does | T-SQL parallel |
| --- | --- | --- | --- |
| 2xx | Success | Return the response | Statement succeeded |
| 429, 503 | Slow down | Wait for `Retry-After`, then retry | Lock timeout: wait and retry |
| 403 on Contracts Finder | Over CF's limit (its own convention) | Wait 5 minutes, retry | A resource governor throttle |
| 500, 502, 504, dropped connection | Transient failure | Exponential back-off: 2, 4, 8 seconds… | Deadlock victim (1205): retry |
| 400, 404, 403 elsewhere | Your request is wrong | Fail at once with the server's message | Syntax or permission error: retrying is pointless |

**Retry-After** comes in two forms: a number of seconds (`120`) or an HTTP
date (`Sun, 13 Dec 2026 12:01:30 GMT`). `parse_retry_after` handles both.

**Exponential back-off** doubles the wait after each failure, so a struggling
server gets more breathing room each time. A cap and a maximum number of
attempts stop a run hanging forever.

**Pacing** is separate from retrying: even when everything works, requests
start at least 1 second apart.

## Testing without the network or the clock

Two tricks make the tests fast and deterministic:

- **`httpx.MockTransport`** replaces the network with a function that returns
  scripted or recorded responses. The client code is unchanged; only the
  transport is swapped. Analogy: pointing a synonym at a test table.
- **An injected clock and sleep.** The client calls `sleep(seconds)` through a
  parameter. Tests pass a fake that records the number and moves a fake clock,
  so "wait 5 minutes" takes no time and can be asserted exactly.

Recorded responses live in `tests/fixtures/http/`, captured from the real APIs
and scrubbed of names, so tests check the real shape of the data.

## Try it

```bash
uv run pytest tests/test_http_client.py -v
uv run python -c "
from tender_radar.http_client import PoliteClient, FIND_A_TENDER
with PoliteClient(FIND_A_TENDER) as c:
    page = c.get_json('https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages',
                      {'limit': 5, 'updatedFrom': '2026-12-01T00:00:00'})
    print(len(page['releases']), page['links']['next'][:80], c.stats)
"
```

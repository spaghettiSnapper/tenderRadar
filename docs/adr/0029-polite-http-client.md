# ADR-0029: One polite HTTP client built on httpx, with per-source policies

- Status: Proposed
- Date: 2026-12-13
- Deciders: David

<!-- Opened in parallel with the phase 0 docs PR. If another ADR merges first
     with this number, renumber this one to the next free number. -->

## Context

ADR-0003 commits the pipeline to being polite to its sources. Facts checked
on 13 December 2026 against the live APIs and the design's sources:

- Find a Tender and Contracts Finder publish no numeric rate limit. FTS
  answers 429 or 503 with `Retry-After` when overloaded. CF answers **403**
  when you are over its limit, and its docs say to wait 5 minutes.
- Neither needs a key for OCDS reads (confirmed with live calls: 200 with no
  credentials). FTS rejects `limit` over 100 with a 400 and a JSON message.
- Both return the next page as a full URL in `links.next`; an empty window
  has no `links` key.

A generic retry library would treat CF's 403 as an auth failure (give up) or
retry it immediately (hammer the service). Tests must not call the network or
really sleep.

## Decision

1. Every request to an external source goes through `PoliteClient` in
   `src/tender_radar/http_client.py`, one instance per source.
2. Behaviour is set by a frozen `SourcePolicy` per source: 1 second between
   request starts, up to 5 attempts, exponential back-off from 2 seconds
   (capped at 60) on 500, 502, 504 and transport errors, `Retry-After` on 429
   and 503 (30 seconds if absent), and give up if asked to wait over 15 minutes.
3. Only the Contracts Finder policy treats 403 as throttling (wait 300 seconds,
   retry). Any other 4xx fails immediately with the server's message.
4. Built on **httpx**, with retries written in our code rather than a retry
   library, because the rules are source-specific and short.
5. Clock and sleep are injected; tests use `httpx.MockTransport` with
   responses recorded from the live APIs (scrubbed of names).
6. The client counts requests, retries, throttles, seconds waited and statuses,
   for the run manifest.

## Consequences

- Retry behaviour is visible in one 200-line module and fully unit-tested.
- A slow source makes a run slower, never noisier. A day's incremental load
  is a handful of pages, so a 5-minute CF back-off is acceptable.
- Companies House needs a token bucket (500 per 5 minutes) rather than a fixed
  gap; it will be a new policy option when the Companies House client lands
  (phase 5).
- Policies are code constants, not YAML: they are engineering behaviour, not
  "what to track" (ADR-0014).

## Alternatives considered

- **requests with urllib3 `Retry`**: honours `Retry-After`, but has no pacing
  and no way to treat 403 as throttling for one host only.
- **tenacity**: a fine general retry library, but the conditions here are
  simple enough that a dependency adds more to learn than it saves.
- **aiohttp or async httpx**: concurrency is exactly what we must not do to
  these sources; one request at a time per source is the rule.

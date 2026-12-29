# Interview notes: ingestion

Detail in ADR-0003 and ADR-0029.

- **"How do you handle API rate limits?"** One request at a time per source,
  at least a second apart. On 429 or 503 the client waits exactly as long as
  `Retry-After` says. Contracts Finder signals its limit with a 403 and asks
  for a 5-minute wait, so that source's policy treats 403 as throttling.
  Everywhere else a 403 is a real error and fails fast.
- **"Which errors do you retry?"** Only those that can succeed next time:
  throttling, 500, 502, 504 and dropped connections, with exponential back-off
  and a maximum number of attempts. A 400 means my request is wrong, so
  retrying would just repeat the mistake.
- **"How do you test code that talks to an external API?"** I swap the
  transport for `httpx.MockTransport` serving responses recorded from the real
  API, and inject a fake clock, so a 5-minute back-off is asserted in
  milliseconds. No test touches the network.
- **"Why not just use a retry library?"** The rules are source-specific (a 403
  means different things on different hosts) and short. Thirty lines of clear
  code beat configuring a general tool to do something unusual.
- **"How do you know how hard you hit a source?"** The client counts requests,
  retries, throttles and seconds waited; those numbers go into each run's
  manifest, so a change in the source's behaviour shows up in monitoring.
- **"How do you make a load idempotent?"** End to end, not per write. Bronze
  is append-only: each run lands in its own folder via staging and one rename,
  so nothing is ever replaced or half-written. Silver MERGEs on source and
  release id, so repeated releases from overlaps or reruns collapse there.
- **"What's in your bronze layer, exactly?"** The response bodies byte for
  byte, gzipped with a fixed timestamp so identical data hashes identically,
  plus a manifest per run. If a parser bug turns up later, silver is rebuilt
  from bronze without calling the API again.
- **"Tell me about a data trap you found."** On Find a Tender, filtering
  `stages=planning,tender,award` returned zero releases with a 200, not an
  error. Unfiltered calls return everything, including amendments and
  terminations. So bronze takes everything and silver does the filtering.
- **"How do you guard against an API quietly returning the wrong data?"**
  Contracts Finder ignores parameters it doesn't know, so asking for
  `updatedFrom` returns today's notices with a 200. I found that by checking
  the dates of what came back. Now every run counts releases dated outside
  the requested window and records it in the manifest, so a silent change
  shows up as a number I can alert on.
- **"Two sources with different quirks: how do you avoid duplicating code?"**
  One paging loop, and each source is a small declarative definition: URL,
  window parameter names and rate-limit policy. The quirks live in data, not
  in copies of the loop.
- **"How does your incremental load work?"** A high-water mark: the latest
  window end of any successful run, read from the run manifests I already keep
  in bronze, so there's no separate state to drift. The next run goes from that
  mark minus a day up to now. A failed run never moves the mark, so a missed
  day heals itself on the next run.
- **"Doesn't the overlap create duplicates?"** In bronze, yes, across days,
  and that's deliberate: bronze is the raw record. Silver MERGEs on source and
  release id, so the duplicates collapse there. I learned that the hard way:
  an earlier version replaced the day's partition on rerun, and a rerun after
  a catch-up quietly dropped four days (ADR-0033).
- **"Tell me about a bug you caused."** Two decisions that were each fine
  combined badly: reruns replaced the day's bronze partition, and each run's
  window was planned from the previous run's mark. A catch-up followed by a
  rerun asked for one day and replaced five. The test missed it because the
  fake API ignored the window. I fixed it by making bronze append-only, and
  added a fake API that honours the window so the test reproduces it.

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

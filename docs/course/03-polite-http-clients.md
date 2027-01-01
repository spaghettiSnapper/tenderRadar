# Polite HTTP clients: when to wait, when to retry, when to stop

Every request we make to a data source goes through one class, `PoliteClient`.
This note explains what it does that a plain web request doesn't, and how it
is tested without calling anyone or waiting for anything.

Contents:
[1 The problem](#1-the-problem) ·
[2 A request and its reply](#2-a-request-and-its-reply) ·
[3 Three habits](#3-three-habits) ·
[4 Which failures to retry](#4-which-failures-to-retry) ·
[5 How long to wait](#5-how-long-to-wait) ·
[6 The code](#6-the-code) ·
[7 Knowing when to give up](#7-knowing-when-to-give-up) ·
[8 Testing without a network or a clock](#8-testing-without-a-network-or-a-clock) ·
[9 Why not use a library?](#9-why-not-use-a-library) ·
[10 Try it](#10-try-it) ·
[11 Check yourself](#11-check-yourself)

## 1. The problem

Fetching a web page from Python takes one line:

```python
response = httpx.get(url)
```

For a job that runs unattended every morning, that line has three problems:

- **It gives up at the first hiccup.** One dropped connection and the whole
  run fails.
- **It doesn't slow down.** In a loop, it sends requests as fast as the
  replies come back. These are free public services, and they can block us.
- **It doesn't read the answer.** A reply saying "too busy, try in two
  minutes" is still a reply. The line above returns it as if all were well.

The tempting fix is to wrap it in a loop that tries again on any error:

```python
while True:
    try:
        return httpx.get(url).raise_for_status()
    except httpx.HTTPError:
        pass  # try again
```

This is worse. If the service is overloaded, we add to the load. If our
request is wrong, it stays wrong, and the loop never ends.

You have met this in SQL Server. A deadlock (error 1205) is worth retrying. A
permission error (229) will fail the same way for ever. Good retry code knows
which is which.

## 2. A request and its reply

| Word | Meaning |
| --- | --- |
| **HTTP** | The rules for how a program asks a web server for something |
| **GET** | A request to read. It changes nothing on the server |
| **Status code** | A three-digit number in every reply that says how it went |
| **Header** | A labelled line sent beside the content, such as `Retry-After: 120` |
| **Body** | The content itself. For us, JSON |
| **Client** | The side that asks. Here, that's us |
| **Rate limit** | How many requests a service will accept in a period |
| **Timeout** | How long we wait for a reply before treating it as lost. Ours is 60 seconds |

The first digit of the status code gives the broad meaning:

| Code | Meaning |
| --- | --- |
| 2xx | It worked |
| 4xx | The problem is with your request |
| 5xx | The problem is at the server's end |

Sometimes there is no status code, because no reply came: the connection
dropped or timed out. The code has to handle that as well.

It matters that we only send GETs. If a reply gets lost, we can't tell whether
the server did the work. For a read, asking again is harmless. For "place this
order", asking again might place it twice.

## 3. Three habits

A polite client does three separate things:

1. **It paces itself.** Requests start at least one second apart, even when
   all is well. Think of `WAITFOR DELAY` between batches.
2. **It listens.** When the server says how long to wait, it waits that long.
3. **It retries with care.** Only failures that might pass, with growing gaps,
   and a limited number of times.

Pacing prevents trouble, and the other two deal with it. One doesn't replace
the other.

This is a real log line from 30 December 2026, from Find a Tender:

```
fts: HTTP 429, server asked us to slow down; waiting 120s before attempt 2 of 5
```

The second attempt worked, and the run stored 191 releases. With the one-line
version, that morning's run would have failed.

## 4. Which failures to retry

One question decides it: **could the same request succeed later?**

| Reply | What it tells us | What we do | In SQL Server |
| --- | --- | --- | --- |
| 429 or 503 | "Slow down" | Wait as long as the server says, then retry | Waiting for a busy resource |
| 500, 502, 504, or no reply | Something broke at their end | Wait 2, 4, 8, then 16 seconds between tries | Deadlock victim, 1205 |
| 400, 404 and most other errors | Our request is wrong | Stop at once and show the server's message | Syntax error |
| 403 | It depends who says it | See below | Permission denied, 229 |

### The awkward one: 403

A 403 normally means "you're not allowed", and retrying is pointless.
Contracts Finder uses it for something else. It sends 403 when you have made
too many requests, and its documentation says to wait five minutes.

A general rule would get this wrong for one source or the other. Never retrying
a 403 would fail a Contracts Finder run that only needed to wait. Always
retrying would hide a real permission problem elsewhere behind 20 minutes of
waiting. So the rule belongs to the source and not to the status code:

```python
FIND_A_TENDER = SourcePolicy(name="fts")
CONTRACTS_FINDER = SourcePolicy(name="cf", throttle_on_403=True)
```

`SourcePolicy` holds the settings for one source, with sensible defaults. Each
source states only what is different about it.

## 5. How long to wait

### If the server tells us

Replies with 429 or 503 often carry a `Retry-After` header. It has two forms:

```
Retry-After: 120                              seconds
Retry-After: Wed, 30 Dec 2026 11:32:00 GMT    a date and time
```

`parse_retry_after` turns both into a number of seconds. A time already in the
past becomes 0. If the header is missing or makes no sense, we wait 30
seconds.

### If it doesn't

With a 500 or a dropped connection nobody tells us, so we use **exponential
back-off**: each wait is double the last.

| Try | 1 | 2 | 3 | 4 | 5 |
| --- | --- | --- | --- | --- | --- |
| Wait before it | none | 2s | 4s | 8s | 16s |

Why double? We don't know if the problem will last two seconds or twenty.
Short waits first mean a brief glitch costs little. Longer waits later give a
struggling server room to recover. A fixed two-second gap would use up every
try in eight seconds.

## 6. The code

This is the centre of `PoliteClient.get`, shortened. (The loop now lives in
`_with_retries`, which `get` and the streaming `download` share; see
[Bulk files and checksums](05b-bulk-files-and-checksums.md). The rules are
the same.)

```python
for attempt in range(1, policy.max_attempts + 1):
    self._pace()  # 1
    try:
        response = self._http.get(url, params=params)
    except httpx.TransportError as exc:  # 2
        wait = backoff
        backoff = min(backoff * 2, policy.backoff_max)
    else:
        status = response.status_code
        if response.is_success:  # 3
            return response
        if status in {429, 503}:
            wait = self._retry_after(response)
        elif status == 403 and policy.throttle_on_403:  # 4
            wait = policy.throttle_403_wait
        elif status in {500, 502, 504}:
            wait = backoff
            backoff = min(backoff * 2, policy.backoff_max)
        else:
            raise RequestRejected(...)  # 5

        if wait > policy.max_retry_after:  # 6
            raise SourceUnavailable(...)

    if attempt == policy.max_attempts:  # 7
        raise SourceUnavailable(...)
    self._wait(wait)
```

1. **Pace.** Wait until a second has passed since the last request
   **started**. If that request took three seconds, there is nothing to wait
   for.
2. **No reply at all.** `TransportError` covers dropped connections and
   timeouts. `else` runs only when no exception was raised, that is, when
   there is a reply to look at.
3. **Success is the way out.** The loop ends as soon as a try works. A caller
   never has to check the status.
4. **The Contracts Finder rule**, switched on by its policy.
5. **Anything else is our mistake.** It stops at the first try. The error
   includes the server's own message, which usually names the problem.
6. **Too long to wait.** See the next section.
7. **Out of tries.** This check comes before the wait. There is no point in
   waiting 16 seconds and then giving up.

Every branch does one of three things: return, raise, or set `wait` and go
round again. To check the logic, follow one status at a time and see which of
the three it reaches.

## 7. Knowing when to give up

A job that waits for ever is worse than one that fails, because a failure gets
noticed. There are two limits:

- **Five tries.** With back-off, that is 30 seconds of waiting. For a
  Contracts Finder 403, it is four waits of five minutes.
- **No single wait over 15 minutes.** If a server asks for an hour, we stop
  straight away and say so. Coming back after ten minutes would mean ignoring
  what it asked.

There are two kinds of error, because they need different responses:

| Error | Meaning | What you do |
| --- | --- | --- |
| `SourceUnavailable` | The source was busy or down for too long | Run it again later |
| `RequestRejected` | The source refused our request | Fix the code. Running it again won't help |

Giving up is safe here. The run is recorded as failed, the high-water mark
doesn't move, and the next run covers the gap. That is explained in
[incremental loads](05-incremental-loads.md).

## 8. Testing without a network or a clock

How do you test "wait five minutes after a 403"? Waiting five minutes is slow,
and we can't ask Contracts Finder to be overloaded on demand.

The answer is to let the caller supply the parts that touch the outside world:

```python
def __init__(self, policy, *, transport=None, sleep=time.sleep, clock=time.monotonic): ...
```

| Part | In real use | In a test |
| --- | --- | --- |
| `transport` | The network | A function that returns the replies we choose |
| `sleep` | Really waits | Writes down the number of seconds and returns at once |
| `clock` | The computer's timer | A number the test moves forward |

This is called **dependency injection**. The client doesn't go and fetch its
own clock. It is handed one. In T-SQL, it is the difference between calling
`GETDATE()` deep inside a procedure and taking `@now` as a parameter with a
default. Only the second can be tested for 29 February.

The five-minute test then runs in no time, and checks that the client asked to
sleep for exactly 300 seconds.

`time.monotonic` is a timer that only goes forwards. The normal clock can jump
when the computer corrects its time, and a jump would upset the pacing.

Some tests use replies recorded from the real services, stored in
`tests/fixtures/http/` with names removed. Made-up replies only prove that the
code agrees with our guess about the service.

## 9. Why not use a library?

Retry libraries exist, and `tenacity` is a good one. We wrote about 60 lines
ourselves because the unusual parts are specific to our sources: the 403 rule,
the 15-minute limit and the counts we keep for the run manifest. We would have
had to write those anyway. ADR-0029 records the choice.

The cost is that any bug in it is ours, which is why it has its own test file.
With ordinary rules and many services, a library would be the better choice.

## 10. Try it

Save this outside the repo as `polite.py`. It plays the part of the server, so
nothing goes over the network and no time passes:

```python
import httpx

from tender_radar.http_client import CONTRACTS_FINDER, FIND_A_TENDER, PoliteClient, SourceError


def play(label, policy, script):
    """Answer each request with the next line of the script, and don't really wait."""
    answers = iter(script)
    waits = []

    def fake_server(request):
        status, headers = next(answers)
        return httpx.Response(status, headers=headers, json={"message": "from the fake server"})

    client = PoliteClient(
        policy,
        transport=httpx.MockTransport(fake_server),
        sleep=waits.append,
        clock=lambda: 1000 * len(waits),
    )
    try:
        client.get_json("https://example.test/")
        result = "ok"
    except SourceError as exc:
        result = f"{type(exc).__name__}: {exc}"
    print(f"{label}\n   waits: {waits}\n   {result}")


ok = (200, {})
play("A: busy, asks for 20s", FIND_A_TENDER, [(429, {"Retry-After": "20"}), ok])
play("B: 500 twice", FIND_A_TENDER, [(500, {}), (500, {}), ok])
play("C: 500 every time", FIND_A_TENDER, [(500, {})] * 5)
play("D: bad request", FIND_A_TENDER, [(400, {}), ok])
play("E: 403 from Find a Tender", FIND_A_TENDER, [(403, {}), ok])
play("F: 403 from Contracts Finder", CONTRACTS_FINDER, [(403, {}), ok])
play("G: asks for an hour", FIND_A_TENDER, [(503, {"Retry-After": "3600"}), ok])
```

`waits` starts as an empty list, and `sleep=waits.append` means "when asked to sleep,
add the number to this list". Write down your predictions for A to G first:
which waits, and does it end well?

```bash
uv run python /path/to/polite.py
```

<details>
<summary>Answers</summary>

| | Waits | Ends with |
| --- | --- | --- |
| A | 20 | Success |
| B | 2, 4 | Success |
| C | 2, 4, 8, 16 | `SourceUnavailable`, after five tries |
| D | none | `RequestRejected`. The good reply is never asked for |
| E | none | `RequestRejected` |
| F | 300 | Success. Same reply as E, different source |
| G | none | `SourceUnavailable`. An hour is over the limit |
</details>

Then read `tests/test_http_client.py`, which checks the same things:

```bash
uv run pytest tests/test_http_client.py -v
```

## 11. Check yourself

<details>
<summary>1. Requests are paced one second apart. Why do we still need to handle a 429?</summary>

We don't know the real limit, because neither service publishes one, and other
people's traffic can make a server busy too. Pacing makes a 429 less likely but
can't rule it out.
</details>

<details>
<summary>2. A request returns 400. Why not try again, just in case?</summary>

The same request will get the same answer. Retrying delays the error message
you need, and sends traffic that can't succeed.
</details>

<details>
<summary>3. Why is <code>throttle_on_403</code> a setting on the source, and not a rule in the client?</summary>

Because 403 means different things to different services. As a rule in the
client, it would be wrong for Find a Tender.
</details>

<details>
<summary>4. A server replies 503 with no <code>Retry-After</code>. What happens?</summary>

We wait 30 seconds, the policy's default, and try again, up to five tries in
all.
</details>

<details>
<summary>5. Someone reuses this client to send POST requests that create orders. What is the danger?</summary>

If the server creates the order but the reply is lost, the client sees a
dropped connection and sends it again. That makes two orders. Retrying is only
safe when doing it twice has the same result as doing it once.
</details>

## Sources

- [RFC 9110, section 10.2.3](https://www.rfc-editor.org/rfc/rfc9110#section-10.2.3):
  the two forms of `Retry-After`
- Our decisions: [ADR-0003](../adr/0003-sources-ocds-apis-and-companies-house.md) (being polite to
  the sources) and
  [ADR-0029](../adr/0029-polite-http-client.md) (this client)
- The 429 log line is from a live run on 30 December 2026

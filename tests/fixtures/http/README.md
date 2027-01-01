# Recorded HTTP responses

Recorded from the live APIs (dates below), so tests never call the network.

| File | Request | Notes |
| --- | --- | --- |
| `fts_release_page.json` (13 Dec 2026) | FTS `GET /api/1.0/ocdsReleasePackages?limit=2&updatedFrom=...` (200) | Envelope as recorded, including `links.next` with its cursor. The release is reduced to its identifying fields so no names or contact details are committed (ADR-0021). |
| `cf_search_empty.json` (13 Dec 2026) | CF `GET /Published/Notices/OCDS/Search?limit=2&publishedFrom=...` (200) | A window with no releases: no `links` key at all. |
| `fts_400_limit.json` (13 Dec 2026) | FTS `GET /api/1.0/ocdsReleasePackages?limit=500` (400) | The error body for `limit` over 100. |
| `cf_search_page.json` | CF `GET /Published/Notices/OCDS/Search?limit=2&publishedFrom=2026-12-18T12:00:00Z&publishedTo=...` (200), recorded 21 Dec 2026 | Envelope as recorded with `links.next`; releases reduced to identifying fields. |
| `cf_400_limit.json` | CF `GET ...Search?limit=101` (400), recorded 21 Dec 2026 | CF's error shape: `code` 3200, `message`, `property`. |

Both sources publish under the Open Government Licence v3.0. `extensions`
lists are shortened to two entries to keep the files small.

Throttling responses (429, 503 and the CF 403) cannot be recorded without
abusing the services, so tests build those from the documented behaviour.
- `ch_download_page.html`: the download list from the Companies House bulk file page (`download.companieshouse.gov.uk/en_output.html`), recorded 31 December 2026, cut to the links section.

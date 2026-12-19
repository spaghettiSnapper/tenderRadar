# Recorded HTTP responses

Recorded from the live APIs on 13 December 2026, so tests never call the network.

| File | Request | Notes |
| --- | --- | --- |
| `fts_release_page.json` | FTS `GET /api/1.0/ocdsReleasePackages?limit=2&updatedFrom=...` (200) | Envelope as recorded, including `links.next` with its cursor. The release is reduced to its identifying fields so no names or contact details are committed (ADR-0021). |
| `cf_search_empty.json` | CF `GET /Published/Notices/OCDS/Search?limit=2&publishedFrom=...` (200) | A window with no releases: no `links` key at all. |
| `fts_400_limit.json` | FTS `GET /api/1.0/ocdsReleasePackages?limit=500` (400) | The error body for `limit` over 100. |

Both sources publish under the Open Government Licence v3.0. `extensions`
lists are shortened to two entries to keep the files small.

Throttling responses (429, 503 and the CF 403) cannot be recorded without
abusing the services, so tests build those from the documented behaviour.

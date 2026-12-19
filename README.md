# Tender Radar

A contract renewal radar and supplier health check for small IT and digital
suppliers bidding for UK public sector work. Built on open data from Contracts
Finder, Find a Tender and Companies House.

## The problem

A UK IT supplier with 5 to 50 staff usually has no bid team and no paid
tender-intelligence subscription. It hears about a public contract when the
tender is published, which is too late: the requirement was shaped months
earlier, often around the incumbent.

The official sites show one notice or one company at a time. They do not look
ahead, join the two procurement platforms, or say whether the incumbent is in
trouble. Tender Radar answers three questions for the bid manager:

1. **Renewal radar**: which contracts in my niche end in the next 6 to 18
   months, and when is the re-tender likely? Each prediction carries a
   confidence level and is backtested.
2. **Buyer profiles**: who buys what I sell, how (open tender, framework,
   direct award), how often they extend, and whether they give work to small
   firms.
3. **Supplier health check**: is the incumbent, a partner or my own company
   showing Companies House warning signs (overdue accounts, insolvency, new
   charges, director churn)?

Ranking upcoming renewals by the incumbent's warning signs is the
differentiator: a weak incumbent near the end of its contract is the best
opening a small supplier gets.

The first niche is UK-wide IT and digital (ADR-0024); the niche is
configuration, not code.

## How it works

A daily batch on Azure ingests every UK notice to bronze (raw JSON in ADLS
Gen2), parses it into silver (Azure SQL), spends LLM and Companies House API
calls only on the niche, and builds a gold star schema with dbt. A static
Evidence site, built from small Parquet extracts, is the front end. Running
cost is estimated at £2 to £5 a month. See [`docs/adr/`](docs/adr/) for every
decision and why.

Status: early build (phase 0 of 8). Nothing is deployed yet.

## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync            # create .venv and install dependencies
uv run pytest      # run tests
uv run ruff check . && uv run ruff format --check .
```

## Configuration

- [`config/tender_radar.yaml`](config/tender_radar.yaml): what to track (the
  niche of CPV codes and saved views). Committed; changes are reviewed PRs.
- `TENDER_RADAR_*` environment variables, or a local `.env` file (copy
  [`.env.example`](.env.example)): per-environment values and secrets.

Check the effective configuration (secrets masked):

```bash
uv run python -m tender_radar.settings
```

## Docs

- Architecture decisions: [`docs/adr/`](docs/adr/README.md)
- Course notes: [`docs/course/`](docs/course/README.md)
- Interview notes: [`docs/interview/`](docs/interview/README.md)
- Working rules for contributors and Claude Code: [`CLAUDE.md`](CLAUDE.md)

## Data and attribution

Contains public sector information licensed under the
[Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/),
from Find a Tender and Contracts Finder. Company data from Companies House.
No raw data is stored in this repository (ADR-0022), and no personal names are
kept beyond raw ingestion (ADR-0021).

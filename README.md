# Tender Radar

A contract renewal radar and supplier health check for small IT and digital
suppliers bidding for UK public sector work. Built on open data from Contracts
Finder, Find a Tender and Companies House.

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

- Architecture decisions: [`docs/adr/`](docs/adr/)
- Course notes: [`docs/course/`](docs/course/)
- Interview notes: [`docs/interview/`](docs/interview/)

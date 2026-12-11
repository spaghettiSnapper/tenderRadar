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

## Docs

- Architecture decisions: [`docs/adr/`](docs/adr/)
- Course notes: [`docs/course/`](docs/course/)
- Interview notes: [`docs/interview/`](docs/interview/)

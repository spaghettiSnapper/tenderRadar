# ADR-0009: LLM extraction: Azure OpenAI with structured outputs, Pydantic validation and content-hash gating

- Status: Accepted
- Date: 2026-12-10
- Deciders: David
- Source: decision log in the [system design](https://claude.ai/artifact/TTmYpwHFpiWnuvaHHUqYnr)

## Context

Service category, technologies, security clearance, extension pattern and re-procurement signals appear only in the free text of notices. CPV codes are too coarse: 72000000 and 48000000 alone cover 39% of IT awards.

## Decision

1. Extract those fields from niche notices with Azure OpenAI using structured outputs, so the response always matches a Pydantic model.
2. Pydantic then checks meaning: enums, ranges, and that each evidence quote appears in the source text.
3. A content hash over normalised text, prompt version and model deployment gates calls, so unchanged text is never re-extracted.
4. The model is chosen by a hand-labelled gold-set evaluation, starting with the cheapest mini model that supports structured outputs.

## Consequences

- Estimated £1 to £2 a month, plus £3 to £6 one-off for the backfill using the Batch API.
- A CI gate fails a prompt or model change that drops any field more than 2 points below baseline.
- Azure retires model versions; the deployment name is in config.

## Alternatives considered

- **Regex rules only**: cannot handle the variety of free text.
- **A self-hosted open model**: always-on compute cost and more operations work.

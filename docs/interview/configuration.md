# Interview notes: configuration and validation

Detail in ADR-0028 (and ADR-0014 in the system design).

- **"How do you manage configuration across environments?"** Three tiers. What
  the pipeline tracks lives in a committed YAML file, so changing the niche is a
  reviewed pull request. Per-environment values are environment variables.
  Secrets live in Key Vault and reach the container as environment variables,
  so the code has one way to read everything.
- **"How do you stop a bad config reaching production?"** Both halves are strict
  Pydantic models validated at start-up: types, ranges, patterns, unknown keys
  rejected, plus domain rules such as "an exclusion must sit under an included
  CPV prefix". CI loads the committed file in a test, so a bad edit fails the PR.
- **"How do you keep secrets out of logs?"** `SecretStr` masks the value in
  repr and serialisation, and the YAML model forbids unknown keys, so a key
  pasted into the committed file fails validation instead of being used.
  Validation errors name the key and the rule but not the rejected value
  (`hide_input_in_errors`), because a secret under a misspelt name never reaches
  its `SecretStr` field. YAML syntax errors give the position but not the line.
- **"Why not one settings object with every source merged?"** Merging lets any
  environment variable override reviewed product config. Keeping one source per
  value makes precedence trivial and auditable.
- **"How would you add a second market, say facilities management?"** A second
  YAML file chosen with `TENDER_RADAR_CONFIG_FILE`; silver and gold are rebuilt
  from bronze, with no code change and no re-ingest.

# Interview notes: CI/CD and cloud access

Short answers I can give, with the detail behind them in ADR-0027.

- **"How does your pipeline authenticate to Azure?"** OIDC workload identity
  federation. GitHub issues a short-lived signed token per job; Entra ID trusts
  it only for this repo's numeric ID and a specific environment. There are no
  client secrets anywhere to leak or rotate.
- **"How do you stop a bad change reaching prod?"** Three layers: a ruleset on
  `main` (PR only, required checks, no bypass), a read-only `terraform plan` on
  every PR, and a `prod` environment that needs my approval before apply.
- **"Least privilege?"** Workflow tokens default to read-only. PRs use a
  Reader identity; only approved runs on `main` get the deploy identity.
- **"Supply chain security?"** Actions pinned to commit SHAs, Dependabot keeps
  them and Python packages current, dependency review blocks vulnerable
  additions, secret scanning push protection blocks committed keys.
- **"Something you learned the hard way?"** GitHub moved OIDC subjects to an
  immutable format with owner and repo IDs for repos created after
  15 July 2026. Most tutorials still show the old `repo:owner/name` form,
  which silently fails to match. The Entra error quotes the presented subject,
  which is the fastest way to debug it.
- **"Why public, why one environment?"** Cost and evidence: on GitHub Free the
  approval gate and rulesets need a public repo, and a second Azure
  environment would double cost for no user benefit at this scale.

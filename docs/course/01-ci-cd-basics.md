# CI/CD basics for Tender Radar

## The idea

**Continuous integration (CI)** means every change is checked automatically
before it joins `main`: lint, tests, Terraform validation. **Continuous
delivery (CD)** means the path from `main` to Azure is scripted and repeatable,
with a human approval where it matters.

T-SQL analogy: treat `main` like a production database. Nobody runs ad-hoc
`UPDATE`s against it. Every change arrives as a reviewed script (a pull
request) that has passed its tests, and deployment is a SQL Agent job that
waits for a sign-off before it touches prod.

## The moving parts

| GitHub concept | What it is | T-SQL / SQL Server analogy |
| --- | --- | --- |
| Workflow (`.github/workflows/*.yml`) | A script GitHub runs on an event | A SQL Agent job |
| Job | A set of steps on one fresh VM | A job step |
| Ruleset on `main` | Rules for how `main` may change | Permissions: no direct writes, only via approved procs |
| Required status check | A job that must pass before merge | A `CHECK` constraint on the merge |
| Environment (`prod`) | A named deploy target with approval rules | A job step that needs a sign-off, using a proxy account |
| `GITHUB_TOKEN` permissions | What the job's built-in token may do | The login's role, e.g. `db_datareader` |
| OIDC federated credential | Azure trusts tokens from this repo + environment | Windows authentication instead of a SQL login with a password |
| Variable vs secret | Plain config vs encrypted value | A config table vs a credential object |

## How GitHub signs in to Azure

With OIDC federation: GitHub vouches for the job with a short-lived signed
token, and Entra ID swaps it for an Azure token if it matches a rule we set up.
No password is stored anywhere. This needs its own note:
[OIDC federation](01b-oidc-federation.md).

## Least privilege, twice

- The workflow token defaults to `contents: read`; each job asks for more
  explicitly, so escalations show up in code review.
- Two Azure identities: PRs can only read (for `terraform plan`); only the
  approved `prod` environment on `main` can write.

## Try it

- Open the Actions tab after the first PR and read the `python` job log
  top to bottom. Each step maps to one line in `ci.yml`.
- Break a test on a branch and watch the ruleset block the merge.

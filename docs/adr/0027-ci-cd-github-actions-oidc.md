# ADR-0027: CI/CD with GitHub Actions, one gated prod environment and OIDC to Azure

- Status: Proposed
- Date: 2026-12-11
- Deciders: David

## Context

Tender Radar needs automated checks on every change and a safe, repeatable way
to change Azure (Terraform, Container Apps Jobs, the Evidence site on Static
Web Apps). Costs must stay very low, the repo is a public portfolio piece, and
there must be no long-lived cloud credentials that could leak.

On GitHub Free, rulesets, required reviewers on environments and environment
secrets are only available for public repositories. Standard GitHub-hosted
runners are free for public repositories.

## Decision

1. **Public repository** on GitHub Free.
2. **`main` protected by a ruleset** (`protect-main`): pull request required
   (0 approvals, as a solo developer cannot approve their own PR), required
   status checks (`python`, `terraform`, `workflow-lint`), linear history,
   squash merge only, no force pushes or deletions, empty bypass list.
3. **One GitHub environment, `prod`**, limited to `main`, with David as
   required reviewer. No separate `dev` environment: pull requests get a
   read-only `terraform plan` instead.
4. **Azure access by OIDC workload identity federation**, no client secrets:
   - `tenderradar-gh-plan`: federated on the `pull_request` subject; Reader on
     the subscription, Storage Blob Data Reader on the Terraform state container.
   - `tenderradar-gh-deploy`: federated on the `environment:prod` subject;
     Contributor and Role Based Access Control Administrator on the
     subscription, Storage Blob Data Contributor on the state container.
   - Subjects use GitHub's immutable format
     (`repo:spaghettiSnapper@<owner id>/tenderRadar@<repo id>:...`), which
     applies by default to repositories created after 15 July 2026.
5. **Variables, not secrets.** Tenant, subscription and client IDs are stored
   as Actions variables (the deploy client ID on the `prod` environment only).
   Runtime credentials live in Key Vault or are replaced by managed identity.
   The Static Web Apps deployment token is fetched at deploy time after OIDC
   login rather than stored.
6. **Supply chain**: actions pinned to full commit SHAs, Dependabot version
   updates (grouped, weekly), Dependabot security updates, dependency review
   on PRs, secret scanning with push protection, CodeQL default setup.
7. **Terraform state** in a storage account created once by hand
   (`rg-tenderradar-tfstate`), with shared-key access disabled and Entra
   authentication only.

## Consequences

- Pull requests can never change Azure; every Azure change is visible as a
  plan first and needs an explicit approval on `main`.
- Nothing in GitHub is worth stealing: the IDs grant nothing without a
  matching federated credential.
- No `dev` environment means a bad apply is caught only by plan review; this
  is acceptable for a single-user, low-traffic product and keeps cost near zero.
- Making the repo private later would silently remove the ruleset and the
  approval gate on GitHub Free; this ADR would need revisiting first.
- The deploy identity is powerful (it can assign roles). A later hardening
  step is an ABAC condition limiting which roles it may assign.

## Alternatives considered

- **Client secret in GitHub secrets**: simpler to set up, but a long-lived
  credential that needs rotation and can leak. Rejected.
- **Private repo with GitHub Pro**: keeps rulesets and environment secrets but
  still lacks required reviewers on environments, and hides the portfolio.
- **Separate dev and prod Azure environments**: industry norm for teams, but
  doubles cost and Terraform surface for no user benefit at this stage.

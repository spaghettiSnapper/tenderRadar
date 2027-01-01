# CI/CD basics: how a change gets into main

Every change to this project, down to a comma in a note, takes the same route
into `main`. This note follows one change along it: what runs, what can stop
it, and what a green tick does and doesn't prove.

How the pipeline signs in to Azure is a subject of its own, in
[OIDC federation](01b-oidc-federation.md).

Contents:
[1 The problem](#1-the-problem) ·
[2 The idea](#2-the-idea) ·
[3 The words](#3-the-words) ·
[4 The route, step by step](#4-the-route-step-by-step) ·
[5 The workflow file](#5-the-workflow-file) ·
[6 What stops you skipping it](#6-what-stops-you-skipping-it) ·
[7 A real failure](#7-a-real-failure) ·
[8 What a green tick doesn't prove](#8-what-a-green-tick-doesnt-prove) ·
[9 From main to Azure](#9-from-main-to-azure) ·
[10 Trusting other people's code](#10-trusting-other-peoples-code) ·
[11 Try it](#11-try-it) ·
[12 Check yourself](#12-check-yourself)

## 1. The problem

Imagine a team that edits stored procedures directly in production. It's fast,
until:

- someone's change breaks something, and nobody knows which change it was
- two people edit the same procedure, and one loses their work
- it worked on the author's machine, because of a setting nobody else has
- everyone agrees tests should be run first, and one busy Friday they aren't

The last one matters most. Good habits fail when people are tired or in a
hurry. Working alone doesn't help either, because there's nobody to notice.

## 2. The idea

Make `main` something that can only be changed one way, and have a machine
check every change.

**Continuous integration (CI)** means that each change is checked
automatically before it joins `main`.

**Continuous delivery (CD)** means that getting from `main` to the live system
is scripted too, so it happens the same way every time. A person still approves
the steps that matter.

In SQL Server terms, treat `main` like a production database to which nobody
has write access. A change arrives as a script. It is run against a clean copy
first, and applied only if that passes.

We have the CI half today. The CD half arrives in phase 3 of the build plan.

## 3. The words

| Word | Meaning | In SQL Server terms |
| --- | --- | --- |
| **Commit** | A saved set of changes with a message | A change script |
| **Branch** | A line of commits separate from `main` | Your own copy to work in |
| **Pull request (PR)** | A request to bring a branch into `main` | A change request with the script attached |
| **Merge** | Bringing the branch into `main` | Applying the script |
| **Workflow** | A YAML file saying what to run, and when | A SQL Agent job |
| **Event** | What starts a workflow, such as a PR being opened | The job's schedule |
| **Job** | A group of steps that runs on one machine | |
| **Step** | One command within a job | A job step |
| **Runner** | The machine a job runs on. New for each job, then thrown away | A server built for one job |
| **Check** | A job's result, shown on the PR | Job history: succeeded or failed |
| **Ruleset** | Rules for how a branch may change | Permissions on the production database |
| **Lint** | Look for likely mistakes without running the code | Code analysis warnings |

## 4. The route, step by step

```
branch  →  commit and push  →  open a PR  →  checks run  →  review  →  merge
                 ↑                               │
                 └──────── fix and push ─────────┘   if a check fails
```

1. **A branch is made from `main`.** Nothing done there affects anyone else.
2. **Commits are pushed to GitHub**, and a **pull request** is opened. It shows
   every changed line, with room to discuss it.
3. **GitHub starts the checks.** Nobody asks for them. Opening the PR is the
   event that starts them, and so is every later push.
4. **You review it.** The checks deal with what a machine can judge. You judge
   whether it's the right change.
5. **You merge.** The branch's commits become a single commit on `main`, which
   is called **squashing**. That is why each line in the history of `main` ends
   with one PR number.
6. **The checks run once more, on `main`.**

You may have been asked to **update the branch** before merging. That happens
when `main` has moved on since the checks ran. Two changes can each pass alone
and fail together, for example when one renames a function and the other adds a
new call to the old name. So the checks have to pass on the combination.

## 5. The workflow file

The checks are described in `.github/workflows/ci.yml`. It is in the
repository, so changing how we check things is itself a reviewed change. Here
is the main part:

```yaml
on:                          # 1
  pull_request:
  push:
    branches: [main]

permissions:                 # 2
  contents: read

jobs:
  python:                    # 3
    runs-on: ubuntu-latest   # 4
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@3d3c42e...   # 5
      - uses: astral-sh/setup-uv@36300ba...
      - run: uv sync --locked               # 6
      - run: uv run ruff check .            # 7
      - run: uv run ruff format --check .
      - run: uv run pytest
```

1. **When to run**: on every pull request, and on every push to `main`.
2. **What the job may do.** GitHub gives each job a temporary token. This
   limits it to reading the repository, like adding a login to
   `db_datareader` and nothing more.
3. **The job's name.** The ruleset refers to it, so renaming it here without
   changing the ruleset would leave every PR waiting for a check that never
   comes.
4. **A new Linux machine.** It has nothing of ours on it, which is the point.
   "Works on my machine" can't survive a machine that has just been created.
5. **`uses` runs a ready-made action.** This one copies our code on to the
   runner. The next installs `uv`, our Python package tool.
6. **Install exactly the versions in `uv.lock`.** If that file is out of step
   with `pyproject.toml`, `--locked` stops the job rather than picking new
   versions quietly.
7. **`run` runs a command**, the same one you'd type yourself. If a step fails,
   the steps after it are skipped and the job fails.

There are four jobs, and they run at the same time:

| Job | Checks |
| --- | --- |
| `python` | Lint, formatting and tests |
| `terraform` | The infrastructure code. There isn't any yet, so it passes without checking anything |
| `workflow-lint` | The workflow files themselves |
| `dependency-review` | Whether the PR adds a package with a serious known vulnerability |

## 6. What stops you skipping it

A check that can be ignored is only advice. The **ruleset** `protect-main` is
what makes it binding:

| Rule | What it prevents |
| --- | --- |
| Changes need a pull request | Pushing straight to `main` |
| `python`, `terraform` and `workflow-lint` must pass | Merging with a failure |
| The branch must be up to date with `main` | Two changes that only fail together |
| Review comments must be resolved | Merging with a question unanswered |
| No force pushes and no deletion | Rewriting or losing history |

One thing is missing on purpose. The ruleset asks for no approvals, because
GitHub doesn't let you approve your own pull request, and this project has one
owner. A team would require at least one.

`dependency-review` runs but isn't on the required list, so a failure there
would show as a red cross and not block the merge.

## 7. A real failure

On 29 December 2026, PR 11 failed its checks. It changed only a course note,
with no code in it. The jobs looked like this:

```
workflow-lint   passed
terraform       passed
python          failed
    Install dependencies   passed
    Lint                   passed
    Format check           failed
    Tests                  skipped
```

You read it from the top. One job failed, in one step, so that's the log to
open:

```
unformatted: File would be reformatted
   --> docs/course/04-ocds-paging-and-bronze.md:152:41
```

The formatter also checks Python examples inside notes, and one had comments
lined up in a way it doesn't accept. Being strict about this seems fussy, but it
means nobody has to discuss layout in a review.

The fix was one command, `uv run ruff format .`, then another push. The checks
ran again without being asked and passed. Total cost: a few minutes. Two
points are worth remembering:

- **`Tests` says skipped, not passed.** They never ran. After you fix the first
  failure, there may be another behind it.
- **The same commands work on your own machine.** Running them before you push
  is quicker than waiting to be told.

## 8. What a green tick doesn't prove

PR 9 passed every check, and it could lose data. A second run on the same day
could replace five days of releases with one. There was even a test for rerunning
on the same day. It passed because its stand-in for the API ignored the dates
it was asked for. ([Incremental loads](05-incremental-loads.md) tells the
story.)

A green tick means that the things we thought to check are as we expected. It
can't tell you about something nobody thought of. That leaves two jobs for
people:

- **Review**, which asks whether the change is right, and what isn't tested.
- **Adding a test for each bug found**, so that the same one can't return. PR
  12 fixed that bug and added the tests that would have caught it.

## 9. From main to Azure

Nothing is deployed yet. The plan, set out in ADR-0027, is:

1. A pull request that changes infrastructure shows a **plan**: a list of what
   would change in Azure. The identity used there can only read.
2. After the merge, the deploy job stops and **waits for you to approve it**.
3. Once approved, it signs in with a second identity, which can make changes.

The waiting is done by a GitHub **environment**, called `prod`. A job that
names it can't start until the environment's rules are met. Think of a SQL
Agent job that needs a sign-off, and gets its proxy account only after that.

## 10. Trusting other people's code

Our workflows run code written by others: the actions after `uses`, and the
Python packages. All of it runs with whatever access the job has.

- **Actions are fixed to an exact commit.** `@v7` is a label that its owner can
  move to different code. The long string in `@3d3c42e...` identifies one exact
  version, which can't change.
- **Packages are fixed by `uv.lock`**, for the same reason.
- **Fixed versions go stale**, so Dependabot opens a PR each week with any
  updates. Those go through the same checks as ours.
- **The job's access is kept small.** If something bad did get in, a token that
  can only read limits what it could do.

## 11. Try it

### Be the CI

These are the `python` job's commands, in order:

```bash
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Now break something. In `src/tender_radar/ingest/watermark.py`, find the line
that starts `DEFAULT_OVERLAP =` and change it to:

```python
DEFAULT_OVERLAP = timedelta(0)
```

That removes the one-day overlap. Predict which of the four commands will
notice, then run them.

<details>
<summary>Answer</summary>

Only the last one. Lint and formatting look at how code is written, and this
is still well-written code. Three tests in `tests/test_watermark.py` fail,
among them `test_next_window_overlaps_the_mark_by_one_day`. Its name tells you
which rule you broke, which is why tests are named after the behaviour they
protect.
</details>

Put it back with `git checkout src/tender_radar/ingest/watermark.py`.

### Read a failed run

Open [the run from section 7](https://github.com/spaghettiSnapper/tenderRadar/actions/runs/52515468528).
Find the step that failed, and the file and line it complains about. GitHub
only keeps logs for a limited time, so the details may have gone if you're
reading this much later.

## 12. Check yourself

<details>
<summary>1. The checks passed on your branch yesterday. Today GitHub says the branch is out of date. Why does it matter?</summary>

`main` has changed since then. Your change was tested with the old `main`, and
the two may not work together. Updating the branch runs the checks on the
combination.
</details>

<details>
<summary>2. The <code>python</code> job failed at the lint step. What do you know about the tests?</summary>

Nothing. They were skipped. They may pass or fail once lint is fixed.
</details>

<details>
<summary>3. Someone renames the job <code>python</code> to <code>python-tests</code>. What happens to pull requests?</summary>

None can be merged. The ruleset is still waiting for a check called `python`,
which no longer runs. The name has to change in both places.
</details>

<details>
<summary>4. Why does CI use a new machine each time, when keeping one would be faster?</summary>

Leftovers from earlier runs could make a broken change pass: a package
installed by hand, or an old file. A new machine shows that the repository
alone is enough.
</details>

<details>
<summary>5. All the checks are green. Name something that could still be wrong.</summary>

Anything without a test. It could also be a test that checks the wrong thing,
as in PR 9, or a change that works but isn't what was wanted.
</details>

## Sources

- The files described here: `.github/workflows/ci.yml` and
  `.github/workflows/dependency-review.yml`
- Our decisions: [ADR-0015](../adr/0015-repo-and-pr-workflow.md) (small pull requests) and
  [ADR-0027](../adr/0027-ci-cd-github-actions-oidc.md) (CI/CD)
- The ruleset was read from GitHub on 31 December 2026. The failed run is from
  29 December 2026

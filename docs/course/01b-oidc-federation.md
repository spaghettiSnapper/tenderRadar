# OIDC federation: how GitHub signs in to Azure without a password

Read [CI/CD basics](01-ci-cd-basics.md) first for workflows, jobs and
environments. This note explains the sign-in part from nothing: the problem,
the words, each command from the setup, and what happens when a job runs.

**Where we are:** the Azure side (two identities and what they trust) was
created by hand in December 2026 with the commands in section 4. No workflow
signs in to Azure yet. The first one arrives with Terraform in phase 2, so
the workflow in section 5 is a sketch of what is coming.

Contents:
[1 The problem](#1-the-problem) ·
[2 The idea](#2-the-idea) ·
[3 The words](#3-the-words) ·
[4 The setup, command by command](#4-the-setup-command-by-command) ·
[5 What happens when a job runs](#5-what-happens-when-a-job-runs) ·
[6 The subject](#6-the-subject-the-part-that-matters-most) ·
[7 What protects us](#7-what-protects-us-and-what-doesnt) ·
[8 When it fails](#8-when-it-fails) ·
[9 Try it](#9-try-it) ·
[10 Check yourself](#10-check-yourself)

## 1. The problem

`terraform apply` will run on a GitHub virtual machine and change things in
Azure. Azure has to decide: who is asking, and may they do this?

The old answer was a **client secret**: create an identity in Azure, generate
a password for it, paste the password into GitHub. That works, but:

- Anyone who obtains the password can use it from anywhere until it expires.
- It has to be replaced before it expires, or deploys stop.
- Azure can't tell our deploy job from a thief. Both know the password.

T-SQL analogy: this is **SQL authentication**, a login and password sitting
in a config file.

**Why not a managed identity?** It is the natural next thought, because a
managed identity is Azure's way of avoiding passwords. But it works because
Azure runs the machine: Azure knows which VM or container is asking and hands
it a token. A GitHub-hosted runner is a machine in GitHub's fleet. Azure has
no idea what it is, so there is nothing to attach the identity to.

| Where the code runs | Who can vouch for it | What we use |
| --- | --- | --- |
| Container Apps Job, in Azure | Azure itself | Managed identity |
| GitHub Actions job, outside Azure | GitHub | OIDC federation |

So the question becomes: can Azure accept GitHub's word for who is asking?

## 2. The idea

Yes, and that is all "federation" means: **one system agrees to trust
identities vouched for by another.**

Think of a contractor visiting a secure site:

1. The site has a standing instruction at the gate: "Admit someone whose
   letter is from Acme Ltd, is addressed to us, and says *night-shift
   electrician*."
2. Acme gives its electrician a signed letter, valid for a few minutes.
3. The guard checks the signature is really Acme's and compares the letter
   with the instruction, word for word.
4. If it matches, the guard issues a day pass. The pass opens only the doors
   that role is allowed through.

| In the story | In our setup |
| --- | --- |
| Acme Ltd | GitHub's token service |
| The signed letter | The GitHub OIDC token |
| The guard | Microsoft Entra ID |
| The standing instruction | The federated credential |
| The day pass | The Azure access token |
| The doors it opens | The role assignments |

There are **two tokens**, and mixing them up causes most of the confusion.
GitHub's token says *who the job is*. It can't open anything in Azure. Entra
exchanges it for the second token, which can.

T-SQL analogy: this is **Windows authentication**. SQL Server never sees your
Windows password. It trusts the domain to have checked who you are, then looks
up what that login may do.

## 3. The words

| Word | Meaning | Closest T-SQL idea |
| --- | --- | --- |
| **Entra ID** | Microsoft's identity service. Checks who you are and issues Azure tokens. Formerly Azure AD. | The domain controller |
| **Tenant** | Our own directory inside Entra ID | One Windows domain |
| **Subscription** | The container for our Azure resources and their bill | The server the databases live on |
| **App registration** | The definition of a non-human identity | A server login |
| **Service principal** | That app's presence in our tenant. Roles are granted to this. | The database user made from the login |
| **Client ID** (app ID) | The app registration's public identifier | The login's name, not its password |
| **Role assignment** | Who + which role + over what scope | `GRANT ... ON ... TO ...` |
| **OIDC** | OpenID Connect, a standard for tokens that say who someone is | The protocol behind Windows auth |
| **JWT** | The token format: JSON that has been signed | |
| **Claim** | One field in the token, such as `sub` | A column in a one-row result |
| **Issuer** (`iss`) | Who signed the token | Which domain vouched for you |
| **Subject** (`sub`) | Who the token is about | `DOMAIN\username` |
| **Audience** (`aud`) | Who the token is meant for | |
| **Federated credential** | A rule on an app registration: "accept tokens with exactly this issuer, subject and audience" | `CREATE LOGIN [DOMAIN\user] FROM WINDOWS` |

**What "signed" gives you.** GitHub holds a private key and publishes the
matching public key. Only the private key can produce the signature, and
anyone with the public key can check it. Change one character of the token and
the check fails. Signed does not mean encrypted: anyone holding the token can
read it.

## 4. The setup, command by command

This is step 4 of the
[repo setup walkthrough](https://claude.ai/artifact/FG2Ck6wZzyqwH2i6p8LS4z).
We made two identities. Here is the deploy one, taken apart.

### 4.1 Create the identity

```bash
DEPLOY_APP=$(az ad app create --display-name tenderradar-gh-deploy --query appId -o tsv)
az ad sp create --id $DEPLOY_APP
```

The first line creates the app registration and keeps its client ID. The
second creates the service principal, so there is something to grant roles to.

At this point the identity can't do anything, and nobody can sign in as it.
Notice what is missing: we never ran `az ad app credential reset`, which would
have generated a password. **This identity has no password at all.**

### 4.2 Say whose word to accept

```bash
az ad app federated-credential create --id $DEPLOY_APP --parameters '{
  "name":      "github-env-prod",
  "issuer":    "https://token.actions.githubusercontent.com",
  "subject":   "repo:spaghettiSnapper@115044532/tenderRadar@1491303517:environment:prod",
  "audiences": ["api://AzureADTokenExchange"]
}'
```

This is the standing instruction at the gate. Read it as a `WHERE` clause that
Entra will run against each token presented for this identity:

```sql
WHERE iss = 'https://token.actions.githubusercontent.com'  -- signed by GitHub Actions
  AND sub = 'repo:spaghettiSnapper@115044532/tenderRadar@1491303517:environment:prod'
  AND aud = 'api://AzureADTokenExchange'                   -- meant for Entra's exchange
```

- **issuer** is also where Entra finds GitHub's public keys, at the address
  the OIDC standard defines beneath that URL.
- **subject** picks out one repository and one environment. Without this line
  the rule would be "trust GitHub", and GitHub signs tokens for everybody.
- **audience** stops a token meant for another service being used on Azure.
- **name** is only a label.

There is no `LIKE`. The comparison is exact and **case-sensitive**, and
wildcards are not supported. Entra also accepts a wrong subject without
complaint, because it can't know what GitHub will send. You find out when a
job fails to sign in.

### 4.3 Say what it may do

```bash
az role assignment create --assignee $DEPLOY_APP --role Contributor --scope /subscriptions/$SUB_ID
az role assignment create --assignee $DEPLOY_APP --role "Role Based Access Control Administrator" --scope /subscriptions/$SUB_ID
az role assignment create --assignee $DEPLOY_APP --role "Storage Blob Data Contributor" --scope $SCOPE_STATE
```

These are the `GRANT`s, and they are separate from signing in:

- **4.2 is authentication**: who are you?
- **4.3 is authorisation**: what may you do?

Contributor manages resources but can't grant roles, so Terraform also needs
the second role to give the pipeline's managed identity its access. The third
lets it write the Terraform state file.

### 4.4 The second identity

`tenderradar-gh-plan` is built the same way with two differences:

| | `tenderradar-gh-plan` | `tenderradar-gh-deploy` |
| --- | --- | --- |
| Trusted subject ends | `:pull_request` | `:environment:prod` |
| Roles | Reader, plus read the state file | Contributor, assign roles, write the state file |
| Will be used for | `terraform plan` on a PR | `terraform apply` after approval |

Two identities, because a pull request contains code nobody has approved yet.
It may look at Azure to work out a plan, but must not be able to change it.

### 4.5 Tell GitHub which identity to ask for

Three IDs are stored as GitHub **variables**: tenant, subscription and client
ID. They are addresses, not credentials. Knowing the client ID is like knowing
a login name: without a token that satisfies 4.2 it gets you nowhere.

## 5. What happens when a job runs

A sketch of the future deploy job:

```yaml
jobs:
  apply:
    runs-on: ubuntu-latest
    environment: prod          # waits for approval, and sets the token's subject
    permissions:
      contents: read
      id-token: write          # may ask GitHub for an OIDC token
    steps:
      - uses: azure/login@<commit-sha>
        with:
          client-id: ${{ vars.AZURE_CLIENT_ID }}
          tenant-id: ${{ vars.AZURE_TENANT_ID }}
          subscription-id: ${{ vars.AZURE_SUBSCRIPTION_ID }}
      - run: az group list     # now signed in
```

`id-token: write` sounds alarming, but it grants no write access to anything.
It only lets the job request a token about itself.

```mermaid
sequenceDiagram
    participant J as Job on a GitHub runner
    participant G as GitHub token service
    participant E as Entra ID
    participant A as Azure
    J->>G: 1. Give me a token for Entra's exchange
    G-->>J: 2. Signed token: who this job is
    J->>E: 3. I want to be this client ID, here is GitHub's token
    E->>G: 4. Fetch public keys (cached)
    E->>E: 5. Check signature, expiry and the federated credential
    E-->>J: 6. Azure access token
    J->>A: 7. List resource groups, with the Azure token
    A->>A: 8. Check role assignments
    A-->>J: 9. Result
```

**Steps 1 and 2.** `azure/login` asks GitHub for a token. The job doesn't get
to write its own description. GitHub fills in the claims from what it knows
about the run. The important ones for our deploy job would be:

```json
{
  "iss": "https://token.actions.githubusercontent.com",
  "aud": "api://AzureADTokenExchange",
  "sub": "repo:spaghettiSnapper@115044532/tenderRadar@1491303517:environment:prod",
  "repository": "spaghettiSnapper/tenderRadar",
  "ref": "refs/heads/main",
  "environment": "prod",
  "iat": 1798460000,
  "exp": 1798460300
}
```

`iat` and `exp` are the issue and expiry times. GitHub's documented example
lasts five minutes, which is plenty, since it is used once, straight away.

**Step 3.** The exchange is one HTTPS request to Entra:

```
POST https://login.microsoftonline.com/<tenant id>/oauth2/v2.0/token

grant_type=client_credentials
client_id=<deploy client ID>
client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer
client_assertion=<the GitHub token>
scope=https://management.azure.com/.default
```

With a client secret there would be a `client_secret=` line. Here the GitHub
token takes its place: a **password replaced by proof**.

**Steps 4 to 6.** Entra finds the app registration by client ID, verifies the
signature with GitHub's public key, checks the token hasn't expired, and looks
for a federated credential matching issuer, subject and audience. If all of it
passes, it issues an Azure access token. By default those last 60 to 90
minutes.

**Steps 7 to 9.** Azure looks at the second token only. It doesn't know GitHub
was involved. It sees a service principal and checks its role assignments, as
SQL Server checks permissions on every statement after you have connected.

## 6. The subject: the part that matters most

GitHub builds `sub` from how the job was started. The first row that fits wins:

| The job | `sub` ends with |
| --- | --- |
| Names an `environment:` | `:environment:prod` |
| Was triggered by `pull_request` | `:pull_request` |
| Anything else, on a branch | `:ref:refs/heads/main` |

Two consequences to notice:

- **Remove `environment: prod` from the deploy job and sign-in stops working.**
  The subject becomes `:ref:refs/heads/main`, which nothing trusts. So the
  approval gate can't be skipped by deleting the line that asks for approval.
- **`:environment:prod` doesn't mention a branch.** Entra isn't checking that
  the job came from `main`. That rule is the `prod` environment's own setting
  in GitHub, which allows only `main`. Loosen that setting and Azure would not
  notice.

**Why the numbers?** The older format was `repo:owner/name:...`. If an account
was deleted and someone else registered the same name, they could recreate the
repo and produce the same subject. IDs are never reused. Repositories created
after 15 July 2026 get the format with IDs, and ours is one: `115044532` is
the owner and `1491303517` is the repo. Many tutorials still show the old
form, which will not match.

## 7. What protects us, and what doesn't

| Attempt | What happens |
| --- | --- |
| Someone copies our client, tenant and subscription IDs | Nothing. They can't get GitHub to sign a token with our subject. |
| Someone forks the repo and runs the workflow in their fork | Their token names their repo, so the subject doesn't match. |
| Someone opens a PR from a fork | By default GitHub won't give a fork's PR `id-token: write`, so there is no token to exchange. |
| A PR branch in our repo asks for the deploy identity | With no environment the subject is `:pull_request`, which that identity doesn't trust. If the job names `prod`, the environment's `main`-only rule blocks it. |
| Someone steals the GitHub token from a running job | Usable until it expires, minutes later. |
| Someone steals the Azure token | **Usable until it expires**, for whatever the roles allow. |

The remaining risks are worth being able to name:

- **Malicious code inside an approved job** runs with the deploy identity's
  full power. OIDC proves which job is asking, not that its code is safe. This
  is why actions are pinned to commit SHAs and you review before approving.
- **The plan identity can read Terraform state**, and state files can contain
  sensitive values. Anyone who can push a branch to this repo could use it.
  Today that is only David. With more contributors it would need another look.
- **The deploy identity can assign roles**, so it is close to an administrator.
  ADR-0027 lists limiting this as a later step.

## 8. When it fails

First decide which half failed. `AADSTS` means Entra refused the sign-in
(section 4.2). `AuthorizationFailed` means sign-in worked and Azure refused
the action (section 4.3).

| You see | Meaning | Fix |
| --- | --- | --- |
| `Please make sure to give write permissions to id-token` | The job couldn't request a GitHub token | Add `id-token: write` to the job |
| `AADSTS700213: No matching federated identity record found for presented assertion subject '...'` | No federated credential has that subject | Compare the quoted subject with the credential, character by character |
| `AADSTS7002138` | It matches apart from upper and lower case | Fix the case: `spaghettiSnapper`, `tenderRadar` |
| `AADSTS70021` just after creating the credential | Entra hasn't finished copying it to all its servers | Wait a few minutes and rerun |
| `AuthorizationFailed` | Signed in, but no role allows this | Check the role assignments and their scope |

`azure/login` prints the issuer, subject and audience under
`Federated token details` in the job log, which settles most cases.

## 9. Try it

### Look at what you created

In [Azure Cloud Shell](https://shell.azure.com). These commands only read:

```bash
APP=$(az ad app list --display-name tenderradar-gh-deploy --query "[0].appId" -o tsv)

# The standing instruction: issuer, subject, audience (section 4.2)
az ad app federated-credential list --id $APP -o jsonc

# Passwords on this identity: expect an empty list (section 4.1)
az ad app credential list --id $APP

# What it may do (section 4.3)
az role assignment list --assignee $APP --all --query "[].{role:roleDefinitionName, scope:scope}" -o table
```

Repeat with `tenderradar-gh-plan` and compare the subject and the roles.

### Play all three parts on your own machine

This script is GitHub, a thief and Entra in one. It signs a token with a
throwaway key and runs the same kind of checks. Nothing leaves your machine.
Save it outside the repo as `oidc_demo.py`:

```python
import time

import jwt  # PyJWT
from cryptography.hazmat.primitives.asymmetric import rsa

github_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
thief_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

ISSUER = "https://token.actions.githubusercontent.com"
AUDIENCE = "api://AzureADTokenExchange"
REPO = "repo:spaghettiSnapper@115044532/tenderRadar@1491303517"
TRUSTED_SUBJECT = f"{REPO}:environment:prod"  # the federated credential


def issue(subject, key=github_key, lifetime=300):
    """GitHub's part: describe the job and sign the description."""
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": AUDIENCE, "sub": subject, "iat": now, "exp": now + lifetime}
    return jwt.encode(claims, key, algorithm="RS256")


def exchange(token):
    """Entra's part: check signature, expiry, issuer, audience, then subject."""
    try:
        claims = jwt.decode(
            token, github_key.public_key(), algorithms=["RS256"], issuer=ISSUER, audience=AUDIENCE
        )
    except jwt.InvalidTokenError as err:
        return f"REFUSED  {type(err).__name__}"
    if claims["sub"] != TRUSTED_SUBJECT:
        return f"REFUSED  no credential for {claims['sub']}"
    return "ACCEPTED here is an Azure token"


print("prod job          ", exchange(issue(TRUSTED_SUBJECT)))
print("pull request      ", exchange(issue(f"{REPO}:pull_request")))
print("wrong case        ", exchange(issue(TRUSTED_SUBJECT.lower())))
print("signed by a thief ", exchange(issue(TRUSTED_SUBJECT, key=thief_key)))
print("expired           ", exchange(issue(TRUSTED_SUBJECT, lifetime=-60)))
```

```bash
uv run --no-project --with "pyjwt[crypto]" python oidc_demo.py
```

Only the first line is accepted. Before running it, predict the reason given
for each of the others. Then change `TRUSTED_SUBJECT` to end in
`:pull_request` and predict again.

## 10. Check yourself

<details>
<summary>1. Which of the two tokens can list resource groups, and who issued it?</summary>

The Azure access token, issued by Entra ID. GitHub's token only says who the
job is.
</details>

<details>
<summary>2. The IDs are visible to anyone who can read the job logs. Why is that acceptable?</summary>

They say which identity to ask for, like a login name. Using it takes a token
signed by GitHub with the trusted subject.
</details>

<details>
<summary>3. A job signs in, then fails with <code>AuthorizationFailed</code>. Is the federated credential wrong?</summary>

No. Signing in worked, so the credential matched. A role assignment is missing
or has the wrong scope.
</details>

<details>
<summary>4. The pipeline itself will run in a Container Apps Job. Does it need any of this?</summary>

No. It runs inside Azure, so it uses a managed identity. Federation is for
code running somewhere Azure doesn't control.
</details>

<details>
<summary>5. You rename the environment from <code>prod</code> to <code>production</code>. What breaks, and what does the error quote?</summary>

Sign-in, with `AADSTS700213`, quoting a subject that ends
`:environment:production`. The federated credential still says
`:environment:prod`.
</details>

## Sources

Checked 28 December 2026.

- GitHub: [OpenID Connect concepts](https://docs.github.com/en/actions/concepts/security/openid-connect)
  and [reference](https://docs.github.com/en/actions/reference/security/oidc)
  (claims, subject formats, immutable subjects)
- Microsoft: [workload identity federation](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation),
  [considerations](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-considerations)
  (exact matching, propagation delay) and
  [token lifetimes](https://learn.microsoft.com/en-us/entra/identity-platform/configurable-token-lifetimes)
- [`azure/login`](https://github.com/Azure/login): error messages and log output
- Our decision: [ADR-0027](../adr/0027-ci-cd-github-actions-oidc.md)

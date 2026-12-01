# CI Triage Agent

A GitHub App that diagnoses failed CI runs. When a GitHub Actions workflow fails on a
pull request, it downloads the failure log, asks Claude what went wrong, and comments
on the PR with the failure category, likely root cause, and a suggested fix.

**See it in action:** [abdxlll/ci-triage-demo#1](https://github.com/abdxlll/ci-triage-demo/pull/1),
a deliberately broken pull request with the bot's diagnosis.

## How it works

```
PR opened ─▶ GitHub Actions runs tests ─▶ tests fail
                                              │
                         workflow_run webhook │
                                              ▼
                     ┌──────────────── ci-triage-agent ────────────────┐
                     │ 1. Verify the HMAC-SHA256 webhook signature      │
                     │ 2. Ignore everything except failed runs          │
                     │ 3. Reply 200 at once; continue in the background │
                     │ 4. Sign a JWT with the App's private key and     │
                     │    exchange it for an installation token         │
                     │ 5. Download the failed job's log                 │
                     │ 6. Send the trimmed log to Claude, get JSON back │
                     │ 7. Post the diagnosis as a PR comment            │
                     └──────────────────────────────────────────────────┘
```

Each diagnosis is one of five categories: real bug, flaky test, dependency issue,
build/import error, or infrastructure problem. The reply is constrained to a JSON schema
(structured outputs) and validated before it is posted.

The App requests the minimum permissions it needs: read-only access to Actions and
repository contents, and write access to pull requests (for comments only). It never
pushes, merges, or re-runs anything.

## Project layout

| Path | Purpose |
|---|---|
| `app/main.py` | FastAPI app: `/webhook` route and the background job |
| `app/webhooks.py` | Signature verification and event filtering |
| `app/github_client.py` | GitHub App authentication, job logs, PR comments |
| `app/diagnose.py` | Prompt, log preparation, Claude call, comment formatting |
| `app/config.py` | Settings from environment variables |
| `tests/` | pytest suite (signatures, JWTs, parsing, prompt wiring) |

## Tech stack

Python 3.13 · FastAPI · httpx · PyJWT · Anthropic API (Claude) · pytest · Render

## Running locally

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; use `source .venv/bin/activate` elsewhere
pip install -r requirements.txt
cp .env.example .env          # fill in the GitHub App and Anthropic values
pytest
uvicorn app.main:app --port 8000
```

Forward GitHub webhooks to the local server with [smee.io](https://smee.io):

```bash
npx smee-client -u <your smee URL> -t http://127.0.0.1:8000/webhook
```

## Roadmap

- Include the PR diff in the prompt so diagnoses can point at the changed line
- Rule-based log reducer (keep errors, stack traces and failing tests from anywhere in the log)
- Store failures and diagnoses in Postgres; retrieve similar past failures with pgvector
- Evaluation on real failed GitHub Actions runs from open-source projects
  (category accuracy, cost and latency per diagnosis)

# ci-triage-agent

A GitHub App that diagnoses failed CI runs. When a GitHub Actions workflow fails on
a pull request, it reads the failure log, works out why it failed, and comments on
the PR with the failure category, likely root cause, and a suggested fix.

Test subject: [ci-triage-demo](https://github.com/abdxlll/ci-triage-demo).

> Work in progress. Current stage: receiving and verifying webhooks.

## Development

```bash
python -m venv .venv
.venv/Scripts/activate      # Windows; use `source .venv/bin/activate` elsewhere
pip install -r requirements.txt
cp .env.example .env        # then fill in the values
pytest -v
uvicorn app.main:app --port 8000 --reload
```

Forward GitHub webhooks to the local server with [smee.io](https://smee.io):

```bash
npx smee-client -u <your smee URL> -t http://127.0.0.1:8000/webhook
```

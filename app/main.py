"""FastAPI app: receives GitHub webhooks for failed CI runs."""

import json
import logging

from fastapi import FastAPI, Header, HTTPException, Request

from app import config
from app.webhooks import is_failed_workflow_run, verify_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ci_triage")

app = FastAPI(title="CI Triage Agent")


@app.get("/health")
def health():
    """Liveness check."""
    return {"status": "ok"}


@app.post("/webhook")
async def webhook(
    request: Request,
    x_github_event: str | None = Header(default=None),
    x_hub_signature_256: str | None = Header(default=None),
):
    """Entry point for GitHub App webhooks. Only failed workflow runs are acted on."""
    # The signature covers the exact bytes GitHub sent, so verify before parsing JSON.
    body = await request.body()
    if not verify_signature(body, x_hub_signature_256, config.webhook_secret()):
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = json.loads(body)
    if not is_failed_workflow_run(x_github_event, payload):
        return {"status": "ignored", "event": x_github_event}

    run = payload["workflow_run"]
    pr_numbers = [pr["number"] for pr in run.get("pull_requests", [])]
    logger.info(
        "Failed run %s in %s (workflow=%r, branch=%s, PRs=%s)",
        run["id"],
        payload["repository"]["full_name"],
        run["name"],
        run["head_branch"],
        pr_numbers,
    )
    # TODO: fetch the logs, diagnose the failure, and comment on the PR.
    return {"status": "accepted", "run_id": run["id"]}

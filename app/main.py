"""FastAPI app: receives GitHub webhooks for failed CI runs, diagnoses them, and comments on the PR."""

import json
import logging

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request

from app import config, github_client
from app.diagnose import diagnose, format_comment
from app.webhooks import is_failed_workflow_run, verify_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
# httpx logs every request URL at INFO, including signed log-download URLs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("ci_triage")

app = FastAPI(title="CI Triage Agent")


@app.get("/health")
def health():
    """Liveness check."""
    return {"status": "ok"}


@app.post("/webhook")
async def webhook(
    request: Request,
    background_tasks: BackgroundTasks,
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
    repo = payload["repository"]["full_name"]
    pr_numbers = [pr["number"] for pr in run.get("pull_requests", [])]
    logger.info(
        "Failed run %s in %s (workflow=%r, branch=%s, PRs=%s)",
        run["id"], repo, run["name"], run["head_branch"], pr_numbers,
    )
    # GitHub expects a reply within 10 seconds, so the slow work runs after responding.
    background_tasks.add_task(
        process_failed_run,
        repo, run["id"], payload["installation"]["id"], run["head_branch"], pr_numbers,
    )
    return {"status": "accepted", "run_id": run["id"]}


def process_failed_run(
    repo: str, run_id: int, installation_id: int, branch: str, pr_numbers: list[int]
) -> None:
    """Diagnose each failed job in the run and comment on the PR(s). Runs after the response is sent."""
    try:
        token = github_client.get_installation_token(installation_id)
        for job in github_client.get_failed_jobs(repo, run_id, token):
            log = github_client.get_job_log(repo, job["id"], token)
            diagnosis = diagnose(repo, branch, job["name"], log)
            logger.info("Diagnosis for job %r: %s", job["name"], diagnosis)

            if not pr_numbers:
                logger.info("Run %s is not linked to a pull request; not commenting", run_id)
                continue
            body = format_comment(diagnosis, job["name"], job["html_url"])
            for pr_number in pr_numbers:
                url = github_client.post_pr_comment(repo, pr_number, body, token)
                logger.info("Commented on PR #%s: %s", pr_number, url)
    except Exception:
        # Background tasks have no caller to report to, so log the full traceback.
        logger.exception("Failed to process run %s in %s", run_id, repo)

"""GitHub API access as a GitHub App: authentication, workflow jobs, and job logs."""

import time

import httpx
import jwt

from app import config

API = "https://api.github.com"
HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


def create_app_jwt(app_id: str, private_key: str, now: int | None = None) -> str:
    """Create the short-lived JWT that identifies the App itself (GitHub allows at most 10 minutes)."""
    now = int(time.time()) if now is None else now
    claims = {
        "iat": now - 60,  # backdated to tolerate clock drift between us and GitHub
        "exp": now + 540,  # 9 minutes, safely under the 10-minute limit
        "iss": app_id,
    }
    return jwt.encode(claims, private_key, algorithm="RS256")


def get_installation_token(installation_id: int) -> str:
    """Exchange the App JWT for a 1-hour token scoped to one installation's repositories."""
    app_jwt = create_app_jwt(config.github_app_id(), config.github_private_key())
    resp = httpx.post(
        f"{API}/app/installations/{installation_id}/access_tokens",
        headers={**HEADERS, "Authorization": f"Bearer {app_jwt}"},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()["token"]


def select_failed_jobs(jobs_response: dict) -> list[dict]:
    """Keep only the jobs that failed. A workflow run can contain several jobs."""
    return [job for job in jobs_response.get("jobs", []) if job.get("conclusion") == "failure"]


def get_failed_jobs(repo: str, run_id: int, token: str) -> list[dict]:
    """List the failed jobs of a workflow run (latest attempt only)."""
    resp = httpx.get(
        f"{API}/repos/{repo}/actions/runs/{run_id}/jobs",
        headers={**HEADERS, "Authorization": f"Bearer {token}"},
        params={"filter": "latest"},
        timeout=10,
    )
    resp.raise_for_status()
    return select_failed_jobs(resp.json())


def get_job_log(repo: str, job_id: int, token: str) -> str:
    """Download a job's plain-text log.

    GitHub replies with a redirect to a short-lived download URL. httpx drops the
    Authorization header when the redirect goes to another host, so the token isn't leaked.
    """
    resp = httpx.get(
        f"{API}/repos/{repo}/actions/jobs/{job_id}/logs",
        headers={**HEADERS, "Authorization": f"Bearer {token}"},
        follow_redirects=True,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.text


def post_pr_comment(repo: str, pr_number: int, body: str, token: str) -> str:
    """Post a comment on a pull request and return its URL.

    PR conversation comments use the issues endpoint: every PR is also an issue on GitHub.
    """
    resp = httpx.post(
        f"{API}/repos/{repo}/issues/{pr_number}/comments",
        headers={**HEADERS, "Authorization": f"Bearer {token}"},
        json={"body": body},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()["html_url"]

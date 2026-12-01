"""Tests for webhook signature verification, event filtering, and the /webhook route."""

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app import main
from app.main import app
from app.webhooks import is_failed_workflow_run, verify_signature

SECRET = "test-secret"


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def workflow_run_payload(conclusion="failure", action="completed"):
    return {
        "action": action,
        "installation": {"id": 99},
        "repository": {"full_name": "octo/demo"},
        "workflow_run": {
            "id": 123,
            "name": "tests",
            "head_branch": "fix-sorting",
            "conclusion": conclusion,
            "pull_requests": [{"number": 1}],
        },
    }


@pytest.fixture
def processed_runs(monkeypatch):
    """Replace the background job with a recorder so tests never call GitHub."""
    calls = []
    monkeypatch.setattr(main, "process_failed_run", lambda *args: calls.append(args))
    return calls


@pytest.fixture
def client(monkeypatch, processed_runs):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    return TestClient(app)


def post_webhook(client, event, payload, signature="valid"):
    body = json.dumps(payload).encode()
    headers = {"X-GitHub-Event": event, "Content-Type": "application/json"}
    if signature == "valid":
        headers["X-Hub-Signature-256"] = sign(body)
    elif signature is not None:
        headers["X-Hub-Signature-256"] = signature
    return client.post("/webhook", content=body, headers=headers)


# verify_signature

def test_signature_valid():
    body = b'{"hello": "world"}'
    assert verify_signature(body, sign(body), SECRET)


def test_signature_rejects_tampered_body():
    assert not verify_signature(b'{"hello": "evil"}', sign(b'{"hello": "world"}'), SECRET)


def test_signature_rejects_wrong_secret():
    body = b"{}"
    assert not verify_signature(body, sign(body, secret="other"), SECRET)


def test_signature_rejects_missing_header():
    assert not verify_signature(b"{}", None, SECRET)


def test_signature_fails_closed_without_secret():
    body = b"{}"
    assert not verify_signature(body, sign(body, secret=""), "")


# is_failed_workflow_run

def test_failed_run_is_detected():
    assert is_failed_workflow_run("workflow_run", workflow_run_payload("failure"))


def test_successful_run_is_ignored():
    assert not is_failed_workflow_run("workflow_run", workflow_run_payload("success"))


def test_in_progress_run_is_ignored():
    assert not is_failed_workflow_run("workflow_run", workflow_run_payload(None, action="in_progress"))


def test_other_events_are_ignored():
    assert not is_failed_workflow_run("push", workflow_run_payload("failure"))


# /webhook route

def test_webhook_rejects_bad_signature(client):
    resp = post_webhook(client, "workflow_run", workflow_run_payload(), signature="sha256=bad")
    assert resp.status_code == 401


def test_webhook_rejects_missing_signature(client):
    resp = post_webhook(client, "workflow_run", workflow_run_payload(), signature=None)
    assert resp.status_code == 401


def test_webhook_ignores_ping(client):
    resp = post_webhook(client, "ping", {"zen": "Keep it simple."})
    assert resp.status_code == 200
    assert resp.json() == {"status": "ignored", "event": "ping"}


def test_webhook_ignores_successful_run(client, processed_runs):
    resp = post_webhook(client, "workflow_run", workflow_run_payload("success"))
    assert resp.json()["status"] == "ignored"
    assert processed_runs == []


def test_webhook_accepts_failed_run(client, processed_runs):
    resp = post_webhook(client, "workflow_run", workflow_run_payload("failure"))
    assert resp.status_code == 200
    assert resp.json() == {"status": "accepted", "run_id": 123}
    # repo, run id, installation id, branch, PR numbers
    assert processed_runs == [("octo/demo", 123, 99, "fix-sorting", [1])]


def test_webhook_bad_signature_does_not_process(client, processed_runs):
    post_webhook(client, "workflow_run", workflow_run_payload(), signature="sha256=bad")
    assert processed_runs == []

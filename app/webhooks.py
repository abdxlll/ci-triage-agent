"""GitHub webhook helpers: signature verification and event filtering."""

import hashlib
import hmac


def verify_signature(body: bytes, signature_header: str | None, secret: str) -> bool:
    """Check GitHub's X-Hub-Signature-256 header against an HMAC-SHA256 of the raw body.

    Fails closed: a missing secret or header means the request is rejected.
    """
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    # compare_digest runs in constant time, so response timing can't leak the signature.
    return hmac.compare_digest(expected, signature_header)


def is_failed_workflow_run(event: str | None, payload: dict) -> bool:
    """True only for a workflow_run that has finished with conclusion 'failure'."""
    return (
        event == "workflow_run"
        and payload.get("action") == "completed"
        and payload.get("workflow_run", {}).get("conclusion") == "failure"
    )

"""Diagnose a failed CI job by sending its log to an LLM and parsing a structured answer."""

import json
import re

import anthropic

from app import config

# Phase 1 sends a naively truncated log: the last N lines, where pytest prints its summary.
LOG_TAIL_LINES = 200

CATEGORIES = {
    "real_bug": "Real bug",
    "flaky_test": "Flaky test",
    "dependency": "Dependency issue",
    "build_error": "Build / import error",
    "infrastructure": "Infrastructure problem",
}
CONFIDENCE_LEVELS = {"high", "medium", "low"}

# Structured outputs constrain the reply to exactly this JSON shape.
DIAGNOSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "summary": {"type": "string"},
        "root_cause": {"type": "string"},
        "suggested_fix": {"type": "string"},
        "confidence": {"type": "string", "enum": sorted(CONFIDENCE_LEVELS)},
    },
    "required": ["category", "summary", "root_cause", "suggested_fix", "confidence"],
    "additionalProperties": False,
}

SYSTEM_PROMPT = """You are a CI failure triage assistant. You read the log of a failed GitHub Actions job and explain why it failed.

Classify the failure into exactly one category:
- real_bug: the code under test behaves incorrectly (assertion failures, wrong results, exceptions raised by application code)
- flaky_test: the failure depends on timing, randomness, test ordering or external services, and would likely pass on a re-run
- dependency: a package version, installation or compatibility problem
- build_error: the code cannot be compiled or imported (syntax errors, import errors, missing project modules)
- infrastructure: the CI environment failed (timeouts, cancelled jobs, out of disk or memory, network or runner problems)

Respond with a JSON object with exactly these keys:
- "category": one of real_bug, flaky_test, dependency, build_error, infrastructure
- "summary": one sentence describing what failed
- "root_cause": the most likely cause, naming the specific file, function, line or test the log points to
- "suggested_fix": a concrete change the developer can make
- "confidence": "high", "medium" or "low"

Base the diagnosis only on evidence in the log. If the log does not show the cause, say so and use low confidence."""

# GitHub prefixes every log line with a timestamp like "2026-11-30T18:31:50.1234567Z ".
TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T[\d:.]+Z ?")


def prepare_log(raw_log: str, max_lines: int = LOG_TAIL_LINES) -> str:
    """Strip GitHub's per-line timestamps and keep the last max_lines lines."""
    lines = [TIMESTAMP.sub("", line) for line in raw_log.splitlines()]
    return "\n".join(lines[-max_lines:])


def build_user_message(repo: str, branch: str, job_name: str, log: str) -> str:
    return (
        f"Repository: {repo}\n"
        f"Branch: {branch}\n"
        f"Failed job: {job_name}\n\n"
        f"End of the job log:\n```\n{log}\n```"
    )


def parse_diagnosis(text: str) -> dict:
    """Parse and validate the model's JSON reply. Raises ValueError if it is malformed."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Model reply is not valid JSON: {exc}") from exc

    for key in ("category", "summary", "root_cause", "suggested_fix", "confidence"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"Model reply is missing {key!r}")
    if data["category"] not in CATEGORIES:
        raise ValueError(f"Unknown category {data['category']!r}")
    if data["confidence"] not in CONFIDENCE_LEVELS:
        raise ValueError(f"Unknown confidence {data['confidence']!r}")
    return data


def diagnose(
    repo: str, branch: str, job_name: str, raw_log: str, client: anthropic.Anthropic | None = None
) -> dict:
    """Ask Claude to diagnose one failed job. Returns the validated diagnosis dict."""
    client = client or anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
    model = config.claude_model()
    fallback_options = {}
    if not model.startswith("claude-haiku"):
        # If a larger model declines a request, the API retries it on a suitable fallback model.
        # Haiku has no server-side fallback, so the option is only sent for other models.
        fallback_options = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}

    response = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        messages=[
            {"role": "user", "content": build_user_message(repo, branch, job_name, prepare_log(raw_log))},
        ],
        output_config={
            "effort": "medium",
            "format": {"type": "json_schema", "schema": DIAGNOSIS_SCHEMA},
        },
        **fallback_options,
    )
    if response.stop_reason == "refusal":
        raise ValueError("Model declined to diagnose this log")
    # Thinking blocks come first; the JSON answer is in the text block.
    text = next((block.text for block in response.content if block.type == "text"), "")
    # The schema already constrains the shape; parse_diagnosis is a second check.
    return parse_diagnosis(text)


def format_comment(diagnosis: dict, job_name: str, job_url: str) -> str:
    """Render a diagnosis as the Markdown body of a PR comment."""
    return (
        f"### Why CI failed: {CATEGORIES[diagnosis['category']]}\n\n"
        f"**What failed:** {diagnosis['summary']}\n\n"
        f"**Likely root cause:** {diagnosis['root_cause']}\n\n"
        f"**Suggested fix:** {diagnosis['suggested_fix']}\n\n"
        f"<sub>Confidence: {diagnosis['confidence']} · Failed job: [{job_name}]({job_url}) · "
        f"Automated diagnosis by CI Triage Bot</sub>"
    )

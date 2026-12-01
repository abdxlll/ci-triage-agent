"""Tests for log preparation, diagnosis parsing, the LLM call wiring, and comment formatting."""

import json
from types import SimpleNamespace

import pytest

from app.diagnose import (
    build_user_message,
    diagnose,
    format_comment,
    parse_diagnosis,
    prepare_log,
)

VALID = {
    "category": "real_bug",
    "summary": "Two priority-sorting tests fail.",
    "root_cause": "sort_tasks in app/utils.py negates priority, reversing the order.",
    "suggested_fix": "Remove the minus sign so priority 1 sorts first.",
    "confidence": "high",
}


# prepare_log

def test_prepare_log_strips_github_timestamps():
    raw = "2026-11-30T18:31:50.1234567Z FAILED tests/test_utils.py::test_x\n"
    assert prepare_log(raw) == "FAILED tests/test_utils.py::test_x"


def test_prepare_log_keeps_only_the_tail():
    raw = "\n".join(f"line {i}" for i in range(500))
    lines = prepare_log(raw, max_lines=10).splitlines()
    assert lines == [f"line {i}" for i in range(490, 500)]


def test_prepare_log_leaves_untimestamped_lines_alone():
    assert prepare_log("plain line") == "plain line"


def test_build_user_message_includes_context_and_log():
    msg = build_user_message("octo/demo", "fix-sorting", "test", "E  assert 1 == 2")
    assert "octo/demo" in msg and "fix-sorting" in msg and "E  assert 1 == 2" in msg


# parse_diagnosis

def test_parse_valid_diagnosis():
    assert parse_diagnosis(json.dumps(VALID)) == VALID


def test_parse_rejects_invalid_json():
    with pytest.raises(ValueError, match="not valid JSON"):
        parse_diagnosis("Sure! Here's the diagnosis:")


@pytest.mark.parametrize("key", ["category", "summary", "root_cause", "suggested_fix", "confidence"])
def test_parse_rejects_missing_field(key):
    data = {k: v for k, v in VALID.items() if k != key}
    with pytest.raises(ValueError, match=key):
        parse_diagnosis(json.dumps(data))


def test_parse_rejects_unknown_category():
    with pytest.raises(ValueError, match="category"):
        parse_diagnosis(json.dumps(VALID | {"category": "cosmic_rays"}))


def test_parse_rejects_unknown_confidence():
    with pytest.raises(ValueError, match="confidence"):
        parse_diagnosis(json.dumps(VALID | {"confidence": "very sure"}))


# diagnose (LLM call replaced by a fake client)

class FakeMessages:
    """Stands in for client.beta.messages and records the request it receives."""

    def __init__(self, reply: str, stop_reason: str = "end_turn"):
        self.reply = reply
        self.stop_reason = stop_reason
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        content = [
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=self.reply),
        ]
        return SimpleNamespace(stop_reason=self.stop_reason, content=content)


def fake_client(messages: FakeMessages):
    return SimpleNamespace(beta=SimpleNamespace(messages=messages))


def test_diagnose_sends_prepared_log_and_parses_reply(monkeypatch):
    monkeypatch.delenv("CLAUDE_MODEL", raising=False)
    messages = FakeMessages(json.dumps(VALID))

    raw_log = "2026-11-30T18:31:50.1Z E   assert [3, 1, 2] == [2, 1, 3]"
    result = diagnose("octo/demo", "fix-sorting", "test", raw_log, client=fake_client(messages))

    assert result == VALID
    assert messages.kwargs["model"] == "claude-opus-5-5"
    assert messages.kwargs["output_config"]["format"]["type"] == "json_schema"
    assert messages.kwargs["fallbacks"] == "default"
    user_message = messages.kwargs["messages"][0]["content"]
    assert "E   assert [3, 1, 2] == [2, 1, 3]" in user_message
    assert "2026-11-30T" not in user_message


def test_diagnose_skips_fallbacks_for_haiku(monkeypatch):
    monkeypatch.setenv("CLAUDE_MODEL", "claude-haiku-5-5")
    messages = FakeMessages(json.dumps(VALID))
    diagnose("octo/demo", "main", "test", "log", client=fake_client(messages))
    assert messages.kwargs["model"] == "claude-haiku-5-5"
    assert "fallbacks" not in messages.kwargs


def test_diagnose_raises_on_refusal():
    messages = FakeMessages("", stop_reason="refusal")
    with pytest.raises(ValueError, match="declined"):
        diagnose("octo/demo", "main", "test", "log", client=fake_client(messages))


# format_comment

def test_format_comment_contains_all_parts():
    body = format_comment(VALID, "test", "https://github.com/octo/demo/actions/runs/1/job/2")
    assert body.startswith("### Why CI failed: Real bug")
    assert VALID["root_cause"] in body
    assert VALID["suggested_fix"] in body
    assert "Confidence: high" in body
    assert "[test](https://github.com/octo/demo/actions/runs/1/job/2)" in body

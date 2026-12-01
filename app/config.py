"""Configuration read from environment variables.

A local .env file is loaded for development. In production the variables are set
by the hosting platform. Values are read on each call so tests can override them.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")


def webhook_secret() -> str:
    return os.environ.get("GITHUB_WEBHOOK_SECRET", "")


def github_app_id() -> str:
    return os.environ.get("GITHUB_APP_ID", "")


def claude_model() -> str:
    return os.environ.get("CLAUDE_MODEL") or "claude-opus-5-5"


def github_private_key() -> str:
    """Read the App's private key file. Relative paths are resolved from the project root."""
    raw_path = os.environ.get("GITHUB_PRIVATE_KEY_PATH", "")
    if not raw_path:
        raise RuntimeError("GITHUB_PRIVATE_KEY_PATH is not set")
    path = Path(raw_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path.read_text()

"""Configuration read from environment variables.

A local .env file is loaded for development. In production the variables are set
by the hosting platform. Values are read on each call so tests can override them.
"""

import os

from dotenv import load_dotenv

load_dotenv()


def webhook_secret() -> str:
    return os.environ.get("GITHUB_WEBHOOK_SECRET", "")

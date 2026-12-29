"""Settings for the MCP server and the agent.

The two halves are kept apart on purpose: importing this module never reads
`.env`, so the MCP server process has no access to the LLM API key. Only
`load_agent_settings()`, called by the agent, does that.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
SERVER_SCRIPT = PROJECT_ROOT / "server.py"

# --- MCP server -------------------------------------------------------------

LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def notes_dir() -> Path:
    """Folder searched by `search_notes`. Override it with MCP_NOTES_DIR."""
    return Path(os.environ.get("MCP_NOTES_DIR") or PROJECT_ROOT / "notes")


def server_log_level() -> str:
    level = os.environ.get("MCP_LOG_LEVEL", "INFO").upper()
    return level if level in LOG_LEVELS else "INFO"


# --- Agent ------------------------------------------------------------------

DEFAULT_MODEL = "gemini-helium"
DEFAULT_MAX_ROUNDS = 6


class ConfigError(Exception):
    """A setting is missing or invalid. The message is safe to show."""


@dataclass(frozen=True)
class AgentSettings:
    api_key: str = field(repr=False)  # never appears in logs or tracebacks
    model: str = DEFAULT_MODEL
    max_rounds: int = DEFAULT_MAX_ROUNDS


def load_agent_settings() -> AgentSettings:
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your-gemini-api-key-here":
        raise ConfigError(
            "GEMINI_API_KEY is not set. Copy .env.example to .env and put your key "
            "in it (create one at https://aistudio.google.com/api-keys)."
        )

    raw_rounds = os.environ.get("AGENT_MAX_ROUNDS", "").strip() or str(DEFAULT_MAX_ROUNDS)
    if not raw_rounds.isdecimal() or not 1 <= int(raw_rounds) <= 20:
        raise ConfigError("AGENT_MAX_ROUNDS must be a whole number from 1 to 20.")

    return AgentSettings(
        api_key=api_key,
        model=os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL,
        max_rounds=int(raw_rounds),
    )

"""Runtime settings, read once from the environment (and an optional .env file)."""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent.resolve()
load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(f"LEARN_{name}", default)


def _path(name: str, default: Path) -> Path:
    path = Path(_env(name) or default)
    return path if path.is_absolute() else BASE_DIR / path


# --- Storage -----------------------------------------------------------------
DATA_DIR = BASE_DIR / "data"
DB_PATH = _path("DB_PATH", DATA_DIR / "ino.db")
BACKUP_DIR = _path("BACKUP_DIR", BASE_DIR / "backups")
SKILLS_DIR = DATA_DIR / "skills"
PERSONAS_DIR = DATA_DIR / "personas"
PREFERENCES_MD = DATA_DIR / "preferences.md"
PREFERENCES_TEMPLATE_MD = DATA_DIR / "preferences.template.md"

# --- Web server --------------------------------------------------------------
# There is no login: keep the default loopback address, or put the server behind
# something that controls access (for example a Tailscale network) before binding wider.
API_HOST = _env("API_HOST", "127.0.0.1")
API_PORT = int(_env("API_PORT", "8080"))

# --- Discord (optional: the bot starts only when a token is set) -------------
BOT_TOKEN = _env("BOT_TOKEN", "")
AUTHORIZED_USER_ID = int(_env("AUTHORIZED_USER_ID", "0"))
MAX_MESSAGE_LENGTH = 1900

# --- LLM (any OpenAI-compatible endpoint) ------------------------------------
LLM_API_BASE_URL = _env("LLM_BASE_URL")
LLM_API_KEY = _env("LLM_API_KEY")
LLM_MODEL = _env("LLM_MODEL")
LLM_THINKING = _env("LLM_THINKING")  # "enabled" | "disabled" | unset = model default
LLM_TEMPERATURE = float(_env("LLM_TEMPERATURE")) if _env("LLM_TEMPERATURE") else None
LLM_MAX_TOKENS = int(_env("LLM_MAX_TOKENS", "4096"))
LLM_MAX_HISTORY_TOKENS = 40000
LLM_OUTPUT_MODE = (_env("LLM_OUTPUT_MODE", "auto") or "auto").lower()
LLM_FAILURE_LOG_DIR = DATA_DIR / "llm_failures"
LLM_LOG_FAILURE_RAW = True
COMMAND_TIMEOUT = 120
SESSION_TIMEOUT_MINUTES = 15

# Optional separate model for quiz question generation; falls back to the main model.
REASONING_LLM_BASE_URL = _env("REASONING_LLM_BASE_URL")
REASONING_LLM_API_KEY = _env("REASONING_LLM_API_KEY")
REASONING_LLM_MODEL = _env("REASONING_LLM_MODEL")
REASONING_LLM_THINKING = _env("REASONING_LLM_THINKING")

# --- Semantic search ---------------------------------------------------------
# Small multilingual model (English and Chinese notes); the thresholds below assume it.
EMBEDDING_MODEL = _env(
    "EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)
MODEL_CACHE_DIR = DATA_DIR / "models"
SIMILARITY_THRESHOLD_RELATION = 0.5

# --- Spaced repetition and scheduling ----------------------------------------
# interval_days = exp(mastery * SR_INTERVAL_EXPONENT): mastery 50 -> ~43 days.
SR_INTERVAL_EXPONENT = 0.075
REVIEW_CHECK_INTERVAL_MINUTES = 15
REVIEW_NAG_COOLDOWN_HOURS = 2
REVIEW_REMINDER_MAX = 3
QUIET_HOURS = (23, 7)  # local time: no review messages from 23:00 to 07:00
QUIZ_STALENESS_TIMEOUT_MINUTES = 15
TAXONOMY_INTERVAL_HOURS = 168
BACKUP_INTERVAL_HOURS = 24
BACKUP_RETENTION_DAYS = 14


def validate_config() -> list[str]:
    """Return a list of missing required settings."""
    required = {
        "LEARN_LLM_BASE_URL": LLM_API_BASE_URL,
        "LEARN_LLM_API_KEY": LLM_API_KEY,
        "LEARN_LLM_MODEL": LLM_MODEL,
    }
    errors = [f"{name} is not set" for name, value in required.items() if not value]
    if BOT_TOKEN and not AUTHORIZED_USER_ID:
        errors.append("LEARN_AUTHORIZED_USER_ID is required when LEARN_BOT_TOKEN is set")
    return errors

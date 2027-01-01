"""
Telegram Auto-Forward, Smart Renamer, Metadata Enricher, and Optional FFmpeg Video Encoder Bot
=====================================================================================================

Production-ready configuration module with environment variable loading and validation.
"""

import os
import logging
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from .env file
BASE_DIR = Path(__file__).resolve().parent
dotenv_path = BASE_DIR / ".env"
if dotenv_path.exists():
    load_dotenv(dotenv_path)
else:
    logging.warning(f".env file not found at {dotenv_path}, using environment variables only")

# ── Core Telegram Credentials ──────────────────────────────────────────────────
API_ID: int = int(os.getenv("API_ID", "0"))
API_HASH: str = os.getenv("API_HASH", "")
BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
DASHBOARD_PASSWORD: str = os.getenv("DASHBOARD_PASSWORD", "")

# Optional User Session for files > 2GB (requires Telegram Premium)
USER_SESSION_STRING: str | None = os.getenv("USER_SESSION_STRING", None)

# ── Channel Configuration ──────────────────────────────────────────────────────
# Negative IDs for supergroups/channels. Use -100<chat_id> format.
SOURCE_CHANNEL_IDS: list[int] = []
_channels_str = os.getenv("SOURCE_CHANNEL_IDS", "")
if _channels_str:
    SOURCE_CHANNEL_IDS = [int(cid.strip()) for cid in _channels_str.split(",") if cid.strip()]

TARGET_CHANNEL_ID: int = int(os.getenv("TARGET_CHANNEL_ID", "0"))

# Optional separate routing targets
ANIME_CHANNEL_ID: int = int(os.getenv("ANIME_CHANNEL_ID", "0"))
MOVIES_CHANNEL_ID: int = int(os.getenv("MOVIES_CHANNEL_ID", "0"))

# ── Renaming Templates ────────────────────────────────────────────────────────
# Configurable templates using {title}, {year}, {season}, {episode}, {quality}, {encoder}, {ext}
MOVIE_TEMPLATE: str = os.getenv("MOVIE_TEMPLATE", "{title}.{year}.{quality}.{encoder}.{ext}")
SERIES_TEMPLATE: str = os.getenv("SERIES_TEMPLATE", "{title}.S{season:02d}E{episode:02d}.{quality}.{encoder}.{ext}")

# Quality Detection Fallback
QUALITY_FALLBACK: str = os.getenv("QUALITY_FALLBACK", "HD")

# ── API Keys ──────────────────────────────────────────────────────────────────
TMDB_API_KEY: str | None = os.getenv("TMDB_API_KEY", None)
KITSU_API_BASE: str = os.getenv("KITSU_API_BASE", "https://kitsu.io/api/edge")

# ── Encoder Configuration ────────────────────────────────────────────────────
ENCODER_MODE: str = os.getenv("ENCODER_MODE", "fast_rename")  # fast_rename | encode
DEFAULT_QUALITY: str = os.getenv("DEFAULT_QUALITY", "720p")
DEFAULT_CODEC: str = os.getenv("DEFAULT_CODEC", "libx264")
DEFAULT_CRF: int = int(os.getenv("DEFAULT_CRF", "28"))

# ── Bot Behavior ─────────────────────────────────────────────────────────────
MAX_RETRIES: int = int(os.getenv("MAX_RETRIES", "3"))
MIN_PROGRESS_EDIT_INTERVAL: float = float(os.getenv("MIN_PROGRESS_EDIT_INTERVAL", "7"))
COOLDOWN_AFTER_BOT_FILE: float = float(os.getenv("COOLDOWN_AFTER_BOT_FILE", "4"))
COOLDOWN_AFTER_USER_FILE: float = float(os.getenv("COOLDOWN_AFTER_USER_FILE", "10"))
MAX_QUEUE_SIZE: int = int(os.getenv("MAX_QUEUE_SIZE", "50"))

# ── Debug/Logging ────────────────────────────────────────────────────────────
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()
valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR"]
LOG_LEVEL = LOG_LEVEL if LOG_LEVEL in valid_levels else "INFO"


def validate_config() -> bool:
    """Validate that required configuration is present."""
    errors = []
    
    if not API_ID or API_ID == 0:
        errors.append("API_ID is required")
    if not API_HASH:
        errors.append("API_HASH is required")
    if not BOT_TOKEN:
        errors.append("BOT_TOKEN is required")
    if not SOURCE_CHANNEL_IDS:
        errors.append("SOURCE_CHANNEL_IDS is required")
    if not TARGET_CHANNEL_ID:
        errors.append("TARGET_CHANNEL_ID is required")
    
    if errors:
        logging.error("Configuration validation failed:")
        for err in errors:
            logging.error(f"  - {err}")
        return False
    
    return True


# ── Convenience Properties ────────────────────────────────────────────────────
def get_quality_priority(resolution: str) -> int:
    """Get numeric priority for quality resolution (higher = better)."""
    priorities = {
        "2160p": 8, "4K": 8,
        "1080p": 7,
        "720p": 6,
        "576p": 5,
        "540p": 5,
        "480p": 4,
        "360p": 3,
    }
    return priorities.get(resolution.lower(), 0)


# ── Per-Channel Mode Detection ────────────────────────────────────────────────
def is_anime_channel(channel_id: int) -> bool:
    """Check if a channel ID matches the anime routing target."""
    return channel_id == ANIME_CHANNEL_ID

def is_movies_channel(channel_id: int) -> bool:
    """Check if a channel ID matches the movies/tv routing target."""
    return channel_id == MOVIES_CHANNEL_ID


# Export for easy access
__all__ = [
    "API_ID", "API_HASH", "BOT_TOKEN", "DASHBOARD_PASSWORD", "USER_SESSION_STRING",
    "SOURCE_CHANNEL_IDS", "TARGET_CHANNEL_ID", "ANIME_CHANNEL_ID", "MOVIES_CHANNEL_ID",
    "MOVIE_TEMPLATE", "SERIES_TEMPLATE", "QUALITY_FALLBACK",
    "TMDB_API_KEY", "KITSU_API_BASE",
    "ENCODER_MODE", "DEFAULT_QUALITY", "DEFAULT_CODEC", "DEFAULT_CRF",
    "MAX_RETRIES", "MIN_PROGRESS_EDIT_INTERVAL", "COOLDOWN_AFTER_BOT_FILE", 
    "COOLDOWN_AFTER_USER_FILE", "MAX_QUEUE_SIZE", "LOG_LEVEL",
    "validate_config", "get_quality_priority", "is_anime_channel", "is_movies_channel"
]
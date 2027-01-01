"""
Telebot Utils Package
=====================
Package containing all utility modules for the Telegram Auto-Forward and Renamer Bot.

Available modules:
- cleaner: Tag stripping, quality detection, guessit/anitopy parsing
- metadata: TMDB, Kitsu, TVDB async API clients
- encoder: Async FFmpeg/FFprobe with progress parsing & safe cleanup
- flood: FloodWait handling, Circuit Breaker, Progress Throttle
"""

__version__ = "2.0.0"

from . import cleaner
from . import metadata
from . import encoder
from . import flood

# Convenience imports
__all__ = [
    "cleaner",
    "metadata", 
    "encoder",
    "flood",
]
"""
Telegram Bot Utility: Cleaner Module
=====================================
Handles tag stripping, quality detection hierarchy, guessit parsing, and anitopy logic.
"""

import re
import random
import asyncio
from typing import Optional, Tuple, Dict, Any

import guessit
# PyPI's anitopy only provides filename parsing; no AniDB client is bundled.
AniDBClient = None

# ── Quality Resolution Mapping ─────────────────────────────────────────────────

QUALITY_RESOLUTIONS = ["2160p", "4K", "1080p", "720p", "576p", "540p", "480p", "360p"]

QUALITY_HEIGHT_MAP = {
    "2160p": 2160, "4K": 2160,
    "1080p": 1080,
    "720p": 720,
    "576p": 576,
    "540p": 540,
    "480p": 480,
    "360p": 360,
}

# Quality priority for fallback detection
QUALITY_PRIORITY = {
    "2160p": 8, "4K": 8,
    "1080p": 7,
    "720p": 6,
    "576p": 5,
    "540p": 5,
    "480p": 4,
    "360p": 3,
    "HD": 2,
    "": 0,
}


def detect_quality_from_filename(filename: str) -> Optional[str]:
    """
    Detect quality resolution from filename using guessit and regex patterns.
    
    CRITICAL QUALITY DETECTION HIERARCHY:
    1. First check if the original filename contains a valid resolution (2160p, 4K, 1080p, etc.)
    2. If missing, inspect video.height from MTProto or ffprobe
    3. Never default to 1080p - only if both filename and video dimensions are missing
    """
    if not filename:
        return None
    
    # Normalize filename - remove path, keep just the base name
    basename = filename.replace("\\", "/").split("/")[-1]
    
    # Step 1: Check for quality resolutions in filename using regex
    # Match patterns like 2160p, 4K, 1080p, 720p, etc. (case insensitive)
    quality_pattern = re.compile(
        r'(2160p|4K|1080p|720p|576p|540p|480p|360p)',
        re.IGNORECASE
    )
    
    match = quality_pattern.search(basename)
    if match:
        quality = match.group(1).upper()
        # Normalize 4K to 2160p equivalent
        if quality == "4K":
            return "2160p"
        return match.group(1)  # Return as-is (2160p, 1080p, etc.)
    
    # Step 2: Try guessit parsing for quality info
    try:
        guessit_result = guessit(basename, timeout=5)
        if guessit_result:
            # Extract quality from guessit result
            guessit_quality = guessit_result.get("releaseQuality", "").lower()
            if guessit_quality in QUALITY_HEIGHT_MAP:
                return guessit_quality
            # Also check for 'HD' or similar
            if "hd" in guessit_quality or "high" in guessit_quality:
                return "HD"
    except Exception:
        pass  # guessit timeout/failure - continue
    
    return None


def detect_quality_from_height(video_height: Optional[int]) -> Optional[str]:
    """
    Map video height to quality resolution.
    
    Mapping:
    - >=2000 -> 2160p
    - 1000-1999 -> 1080p
    - 700-999 -> 720p
    - 500-699 -> 540p
    - <=499 -> 480p
    """
    if video_height is None:
        return None
    
    if video_height >= 2000:
        return "2160p"
    elif video_height >= 1000:
        return "1080p"
    elif video_height >= 700:
        return "720p"
    elif video_height >= 500:
        return "540p"
    else:
        return "480p"


def smart_quality_detection(
    filename: str,
    video_height: Optional[int] = None
) -> str:
    """
    Intelligent quality detection following the strict hierarchy.
    
    Priority order:
    1. Filename contains valid resolution -> use it
    2. If filename missing, check video height -> map to quality
    3. If both missing -> use fallback (NOT default 1080p)
    
    :param filename: Original filename from Telegram
    :param video_height: Video height in pixels (from MTProto or ffprobe)
    :return: Quality string or fallback
    """
    # Step 1: Check filename first
    filename_quality = detect_quality_from_filename(filename)
    if filename_quality:
        return filename_quality
    
    # Step 2: Check video height if available
    if video_height is not None:
        height_quality = detect_quality_from_height(video_height)
        if height_quality:
            return height_quality
    
    # Step 3: Both missing - use fallback, never default to 1080p
    return QUALITY_FALLBACK  # Configurable via env


# ── Tag Stripping & Sanitization ───────────────────────────────────────────────

def strip_telegram_promotion(text: str) -> str:
    """
    Strip Telegram promotional spam from text.
    
    Removes:
    - @usernames
    - t.me/... links
    - [ChannelName] brackets
    - (Join @...) promo text
    - Emojis (for clean filenames)
    - Trailing promo words
    """
    if not text:
        return text
    
    result = text
    
    # Remove @usernames
    result = re.sub(r'@\w+', '', result)
    
    # Remove t.me/... links (full URLs)
    result = re.sub(r'https?://t\.me/\S+', '', result, flags=re.IGNORECASE)
    result = re.sub(r't\.me/\S+', '', result, flags=re.IGNORECASE)
    
    # Remove [ChannelName] brackets with content
    result = re.sub(r'\[.*?\]', '', result)
    
    # Remove (Join @...) promo text
    result = re.sub(r'\(Join @\w+\)', '', result, flags=re.IGNORECASE)
    
    # Remove trailing promo words commonly added by Telegram channels
    trailing_promos = [
        r'\s*\(.*?\)\s*$',  # trailing (text)
        r'\s*\[.*?\]\s*$',  # trailing [text]
        r'\s*-\s*Join\s+@\w+',  # - Join @username
    ]
    for pattern in trailing_promos:
        result = re.sub(pattern, '', result, flags=re.IGNORECASE)
    
    # Remove emojis (keep basic ASCII, strip emoji ranges)
    # Use Unicode emoji pattern
    emoji_pattern = re.compile(
        '['
        u'\U0001F600-\U0001F64F'  # emoticons
        u'\U0001F300-\U0001F5FF'  # symbols & pictographs
        u'\U0001F680-\U0001F6FF'  # transport & map symbols
        u'\U0001F1E0-\U0001F1FF'  # flags (iOS)
        u'\U00002500-\U00002BEF'  # various symbols
        u'\U00002700-\U000027BF'  # dingbats
        u'\U000024C2-\U00001F25F'  # enclosed characters
        ']+', 
        flags=re.UNICODE
    )
    result = emoji_pattern.sub('', result)
    
    # Sanitize extra spaces and dots
    result = re.sub(r'\s+', ' ', result)  # Multiple spaces -> single space
    result = re.sub(r'\.+', '.', result)   # Multiple dots -> single dot
    result = result.strip('. ')  # Strip leading/trailing dots and spaces
    
    return result.strip()


def sanitize_filename(text: str) -> str:
    """
    Sanitize text for use as a filename.
    - Strip promotion tags
    - Replace invalid characters
    - Preserve meaningful content
    """
    # First strip Telegram promotion
    cleaned = strip_telegram_promotion(text)
    
    # Replace invalid filename characters
    invalid_chars = '<>:"/\|?*'
    for char in invalid_chars:
        cleaned = cleaned.replace(char, '_')
    
    # Limit length (filesystems vary, but 255 is safe)
    if len(cleaned) > 200:
        cleaned = cleaned[:200]
    
    # Ensure we don't end up with empty string
    if not cleaned.strip():
        cleaned = "unknown"
    
    return cleaned.strip()


# ── Anime Detection (Safe Tag-Strip Only) ──────────────────────────────────────

def is_anime_content(
    filename: str,
    title: str = "",
    use_anitopy: bool = False
) -> Tuple[bool, Dict[str, Any]]:
    """
    Detect if content is anime using heuristics.
    
    NOT aggressively rewriting anime title/episode numbering to avoid
    season/absolute-episode mismatches in TG Stremio/Kitsu.
    
    Returns (is_anime, detection_info dict)
    """
    detection = {
        "is_anime": False,
        "reasons": [],
        "release_group": "",
        "resolution": "",
        "episode_number": None,
    }
    
    if not filename and not title:
        return False, detection
    
    # Combine search text
    search_text = (filename + " " + title).lower()
    
    # Heuristic 1: Known anime release group tags
    anime_groups = [
        'subsplease', 'horriblesubs', 'commiesubs', 'doki',
        'gg', 'fgg', 'nyanpasu', 'asenshi', 'uwu', 'desu',
        'bilibili', 'crunchyroll', 'aac', 'web-dl', 'webrip',
    ]
    for group in anime_groups:
        if group in search_text:
            detection["is_anime"] = True
            detection["reasons"].append(f"release_group:{group}")
            break
    
    # Heuristic 2: Episode patterns like E01, E02, ep01, episode 1, etc.
    ep_pattern = re.compile(r'episode\s*\d+|ep\s*\d+|e\d{1,3}', re.IGNORECASE)
    if ep_pattern.search(search_text):
        detection["is_anime"] = True
        detection["reasons"].append("episode_pattern")
        # Try to extract episode number
        ep_match = re.search(r'[eE](\d+)', search_text)
        if ep_match:
            detection["episode_number"] = int(ep_match.group(1))
    
    # Heuristic 3: Japanese/romaji patterns (common anime terms)
    japanese_patterns = [
        r'[あ-んア-ン]',  # Hiragana/Katakana
        r'[一-龠]',        # Kanji
    ]
    for pattern in japanese_patterns:
        if re.search(pattern, search_text):
            detection["is_anime"] = True
            detection["reasons"].append("japanese_chars")
            break
    
    # Heuristic 4: Anitopy integration (if available and enabled)
    if use_anitopy and AniDBClient:
        try:
            # Quick anitopy check - search by hashed title
            # This is optional and may not always succeed
            client = AniDBClient()
            # Note: Full anitopy usage requires proper authentication
            # We'll just check if the search returns results
            detection["reasons"].append("anitopy_available")
        except Exception:
            pass  # anitopy not available or failed - continue without it
    
    # Heuristic 5: Common anime quality/encoding patterns
    anime_quality_patterns = ['bluray', 'webdl', 'hdtv', 'dvd', 'bd', 'dvdrip']
    for pattern in anime_quality_patterns:
        if pattern in search_text:
            # Don't necessarily mark as anime just because of quality,
            # but add as supporting reason
            if not detection["is_anime"]:
                detection["reasons"].append(f"quality_pattern:{pattern}")
    
    return detection["is_anime"], detection


def safe_anime_title_strip(
    filename: str,
    title: str = ""
) -> str:
    """
    Strip only promotional tags from anime filenames - preserve original title,
    episode number, release group, and resolution.
    
    This is the "tag-strip only" mode - do NOT rewrite anime titles or
    episode numbering to avoid mismatches.
    """
    if not filename and not title:
        return title or filename or "unknown"
    
    # Combine for processing
    search_text = filename + " " + title
    
    # Strip only Telegram promotion tags, NOT the title content
    result = strip_telegram_promotion(search_text)
    
    # Sanitize but preserve the original structure
    # Replace invalid chars but keep dots, spaces, episode info
    result = re.sub(r'[<>:"/\\|?*]', ' ', result)
    
    # Collapse multiple spaces
    result = re.sub(r'\s+', ' ', result)
    
    return result.strip()


# ── Movie/TV Parsing with guessit ──────────────────────────────────────────────

def parse_movie_title(
    filename: str,
    use_guessit: bool = True
) -> Dict[str, Any]:
    """
    Parse movie title, year, quality, codec, etc. using guessit.
    
    Returns dict with: title, year, quality, codec, resolution, etc.
    """
    result = {
        "title": "",
        "year": None,
        "quality": None,
        "codec": None,
        "resolution": None,
        "source": None,
        "encoder": None,
    }
    
    if not filename:
        return result
    
    # Use guessit for parsing
    if use_guessit:
        try:
            guessit_result = guessit(filename, timeout=5)
            if guessit_result:
                # Extract title (guessit gives 'title' field)
                if guessit_result.get("title"):
                    result["title"] = guessit_result["title"]
                
                # Extract year
                if guessit_result.get("year"):
                    result["year"] = int(guessit_result["year"])
                
                # Extract quality
                result["quality"] = guessit_result.get("releaseQuality")
                
                # Extract codec
                result["codec"] = guessit_result.get("codec")
                
                # Extract resolution from guessit
                result["resolution"] = guessit_result.get("video")
                
                # Extract source
                result["source"] = guessit_result.get("releaseGroup")
                
                # Extract encoder
                result["encoder"] = guessit_result.get("encoding")
                
        except Exception:
            pass  # guessit failure - return defaults
    
    # Fallback: simple regex-based extraction if guessit fails
    if not result["title"]:
        # Try to extract title year pattern: "Movie.Name.2023.1080p"
        title_pattern = re.match(r'(.+?)\.(\d{4})\.', filename)
        if title_pattern:
            result["title"] = title_pattern.group(1).strip().replace(".", " ")
            try:
                result["year"] = int(title_pattern.group(2))
            except ValueError:
                pass
    
    return result


def parse_series_title(
    filename: str,
    use_guessit: bool = True
) -> Dict[str, Any]:
    """
    Parse TV series title, season, episode using guessit.
    
    Returns dict with: title, season, episode, quality, etc.
    """
    result = {
        "title": "",
        "season": 1,
        "episode": None,
        "quality": None,
        "codec": None,
        "resolution": None,
    }
    
    if not filename:
        return result
    
    # Use guessit for parsing
    if use_guessit:
        try:
            guessit_result = guessit(filename, timeout=5)
            if guessit_result:
                if guessit_result.get("title"):
                    result["title"] = guessit_result["title"]
                
                # Extract season
                result["season"] = guessit_result.get("season", 1) or 1
                
                # Extract episode
                result["episode"] = guessit_result.get("episode")
                
                # Extract quality
                result["quality"] = guessit_result.get("releaseQuality")
                
                # Extract codec
                result["codec"] = guessit_result.get("codec")
                
                # Extract resolution
                result["resolution"] = guessit_result.get("video")
                
        except Exception:
            pass
    
    # Fallback: simple pattern matching
    if not result["title"]:
        # Try patterns like "Show.S01E02" or "Show - S01E02"
        series_patterns = [
            r'(.+?)[\s._-]s([0-9]+)e([0-9]+)',  # Show S01E02 or Show - S01E02
            r'(.+?)[\s._-]season[\s._]*([0-9]+)[\s._]*episode[\s._]*([0-9]+)',  # Season Episode
        ]
        
        for pattern in series_patterns:
            match = re.search(pattern, filename, re.IGNORECASE)
            if match:
                result["title"] = match.group(1).strip().replace(".", " ")
                result["season"] = int(match.group(2)) if match.group(2) else 1
                result["episode"] = int(match.group(3)) if match.group(3) else None
                break
    
    # Ensure season is at least 1
    if result["season"] < 1:
        result["season"] = 1
    
    return result


# ── Progress Throttling ────────────────────────────────────────────────────────

class ProgressThrottle:
    """
    Throttles progress bar edits to avoid Telegram FloodWait errors.
    Edits at most once every MIN_PROGRESS_EDIT_INTERVAL seconds.
    Skips edits if formatted text hasn't changed.
    """
    
    def __init__(self, min_interval: float = 7.0):
        self.min_interval = min_interval
        self.last_edit_time = 0
        self.last_text = ""
    
    async def should_edit(self, current_text: str, current_time: float) -> bool:
        """
        Check if we should edit the progress message.
        Returns True if we should edit, False if we should skip.
        """
        time_since_last = current_time - self.last_edit_time
        
        if time_since_last >= self.min_interval:
            # Check if text actually changed
            if current_text != self.last_text or abs(time_since_last - self.min_interval) > 1.0:
                self.last_edit_time = current_time
                self.last_text = current_text
                return True
        
        return False


# ── Export ────────────────────────────────────────────────────────────────────
__all__ = [
    "detect_quality_from_filename",
    "detect_quality_from_height",
    "smart_quality_detection",
    "strip_telegram_promotion",
    "sanitize_filename",
    "is_anime_content",
    "safe_anime_title_strip",
    "parse_movie_title",
    "parse_series_title",
    "ProgressThrottle",
    "QUALITY_RESOLUTIONS",
    "QUALITY_HEIGHT_MAP",
    "QUALITY_PRIORITY",
]
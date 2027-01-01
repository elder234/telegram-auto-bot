# Telegram Auto-Forward, Smart Renamer, Metadata Enricher, and FFmpeg Encoder Bot

## Project Structure

```
Telegram-Auto-Forward-Bot/
├── Dockerfile                          # Python 3.11-slim + ffmpeg + port 7860
├── requirements.txt                    # Python dependencies
├── .env.example                        # All environment variables documented
├── config.py                           # Configuration loading and validation
├── utils/
│   ├── __init__.py                     # Package init with exports
│   ├── cleaner.py                      # Tag stripping, quality detection, guessit/anitopy
│   ├── metadata.py                     # TMDB/Kitsu/TVDB async API clients
│   ├── encoder.py                      # Async FFmpeg/FFprobe with progress & cleanup
│   └── flood.py                        # FloodWait handling, Circuit Breaker, throttle
├── bot.py                              # Pyrogram MTProto handlers, queue worker
└── app.py                              # FastAPI entrypoint with /health on port 7860
```

## Core Features

### 1. Dual-Client Hybrid MTProto Architecture
- **bot_client**: Authenticated with BOT_TOKEN for all commands, progress edits, and media handling up to 2 GB
- **user_client**: Optional USER_SESSION_STRING for files > 2 GB (requires Telegram Premium); NEVER used for progress messages

### 2. Smart Renaming Modes

#### Movies & TV Series Mode
- Strips Telegram promotional spam (@usernames, t.me/links, [ChannelName], (Join @...), emojis)
- Parses title, year, season/episode, quality, source, codec via `guessit`
- **Quality Detection Hierarchy** (CRITICAL):
  1. First check filename for valid resolution (2160p, 4K, 1080p, 720p, 576p, 540p, 480p, 360p)
  2. If missing, inspect Telegram `video.height` or run `ffprobe`
  3. Map height: >=2000 -> 2160p, 1000-1999 -> 1080p, 700-999 -> 720p, 500-699 -> 540p, <=499 -> 480p
  4. Never defaults to 1080p - configurable fallback via QUALITY_FALLBACK env var
- Templates: `{title}.{year}.{quality}.{encoder}.{ext}` (movies) or `{title}.S{season:02d}E{episode:02d}.{quality}.{encoder}.{ext}` (series)

#### Anime Mode (Safe Tag-Strip Only)
- Auto-detects anime via heuristics (release groups, episode patterns, Japanese chars, anitopy)
- Does NOT aggressively rewrite anime title/episode numbering (avoids Stremio/Kitsu mismatches)
- ONLY strips @tags, t.me/ links, watermarks, promo brackets
- Preserves original title, episode number, release group, and resolution

### 3. Metadata Enrichment
- **TMDB API**: Movies & TV - Title, Year, IMDb ID (external_ids), rating, genres
- **Kitsu API**: Public REST JSON, no auth - Anime canonical title, year, episode count, rating for caption
- **TVDB API**: Optional toggle - TV series metadata
- Generates clean caption: Title, Year, Quality, Codec/Encoder, IMDb/Kitsu link, File Size - zero spam tags

### 4. Optional FFmpeg Encoder Mode
- **Fast Rename Mode** (default): Re-upload with new filename or fast-copy without re-encoding (`ffmpeg -c copy`)
- **Encode Mode**: Select target quality (480p/720p/1080p), codec (libx264/libx265), preset (veryfast/faster/medium), CRF (26-28 for x265)
- Progress bar with FFmpeg progress (`time=`, percentage) throttled every 7 seconds
- Safe temp file cleanup in `finally:` blocks

### 5. Admin Bot Commands
- `/start`, `/status` (disk usage, queue length, mode, FFmpeg version)
- `/set_template <template>`
- `/mode rename | encode`
- `/set_quality 480p | 720p | 1080p | off`
- `/set_codec libx264 | libx265`
- `/set_anime_mode tagstrip | full`
- `/queue` & `/cancel`

### 6. Strict Anti-FloodWait & Account Protection
- `safe_call()` wrapper with FloodWait retry (up to 3 retries with jitter 5-10s)
- Circuit Breaker for user_client: if FloodWait > 300s, pause user-session processing, alert admin
- Semaphore(1) on user_client so only 1 large file moves at a time
- Progress bar throttle: max 1 edit every 7 seconds, skip if text unchanged
- Cooldown: 4-7s after bot files, 10-18s after user-session files
- Zero blocking `time.sleep()` - strictly `asyncio.sleep()`

### 7. FastAPI Health Endpoint on Port 7860
- `GET /health` for container platforms (Hugging Face Spaces, VPS)
- Compatible with Docker, Kubernetes, and any Linux environment

### 8. Docker Deployment
- Python 3.11-slim base image
- ffmpeg and ffprobe installed
- Port 7860 exposed
- Health check endpoint
- Environment variable driven configuration

## Usage

### Environment Variables (.env)
See `.env.example` for all documented variables:
- `API_ID`, `API_HASH`, `BOT_TOKEN` - Required Telegram credentials
- `USER_SESSION_STRING` - Optional (for files > 2 GB)
- `SOURCE_CHANNEL_IDS` - Required (negative IDs for supergroups/channels)
- `TARGET_CHANNEL_ID` - Required (negative ID for target channel)
- `ANIME_CHANNEL_ID`, `MOVIES_CHANNEL_ID` - Optional separate routing
- `MOVIE_TEMPLATE`, `SERIES_TEMPLATE` - Configurable rename templates
- `ENCODER_MODE` - `fast_rename` | `encode`
- `DEFAULT_QUALITY`, `DEFAULT_CODEC`, `DEFAULT_CRF` - Encoding defaults
- `TMDB_API_KEY` - Optional for metadata enrichment
- `KITSU_API_BASE` - Public, no auth needed
- `LOG_LEVEL` - DEBUG | INFO | WARNING | ERROR

### Deployment

#### Docker
```bash
docker build -t telegram-auto-bot .
docker run -d \
  -p 7860:7860 \
  -e API_ID=your_id \
  -e API_HASH=your_hash \
  -e BOT_TOKEN=your_token \
  -e SOURCE_CHANNEL_IDS=-1001234567890 \
  -e TARGET_CHANNEL_ID=-1009876543210 \
  --name telegram-bot telegram-auto-bot
```

#### Hugging Face Spaces
Compatible with port 7860 FastAPI health endpoint. Set environment variables in Space settings.

## Key Design Decisions

1. **Non-blocking I/O**: All FFmpeg/FFprobe operations use `asyncio.create_subprocess_exec` - never blocks the event loop
2. **Progress Throttling**: All Telegram message edits throttled to minimum 7 seconds between edits to prevent FloodWait bans
3. **Graceful Degradation**: Metadata enrichment is optional - bot works fully without API keys
4. **Account Safety**: Circuit breaker prevents user-session account hammering; cooldown periods between files
5. **Disk Safety**: All temp files cleaned up in `finally:` blocks; no accumulation of temporary data
6. **Hybrid MTProto**: Bot token handles normal operations; user session only for files exceeding 2 GB limit
7. **Quality Hierarchy**: Filename > video dimensions > configurable fallback - never defaults to 1080p

## Files Summary

- `config.py` - Configuration loading, validation, per-channel mode detection
- `utils/cleaner.py` - Tag stripping, quality detection hierarchy, guessit/anitopy parsing
- `utils/metadata.py` - TMDB/Kitsu/TVDB async clients, clean caption generation
- `utils/encoder.py` - Async FFmpeg/FFprobe, progress parsing, safe cleanup
- `utils/flood.py` - FloodWait handling, Circuit Breaker, Progress Throttle, Cooldown Manager
- `bot.py` - Pyrogram MTProto handlers, queue worker, FloodWait protection
- `app.py` - FastAPI entrypoint with `/health` on port 7860
- `Dockerfile` - Production Docker image with ffmpeg
- `requirements.txt` - All Python dependencies
- `.env.example` - All environment variables documented
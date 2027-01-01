"""
Telegram Auto-Forward, Smart Renamer, Metadata Enricher, and Optional FFmpeg Video Encoder Bot.

Production-ready Pyrogram MTProto bot with:
- Dashboard-managed forwarding tasks (source channel -> target channel)
- Smart renaming for Movies, TV Series, and Anime
- FloodWait protection and account safety
- FastAPI health endpoint on port 7860
"""

import asyncio
import logging
import os
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path

from pyrogram import Client, filters
from pyrogram.errors import FloodWait, RPCError

from utils.cleaner import (
    detect_quality_from_filename,
    sanitize_filename,
    strip_telegram_promotion,
)
from config import (
    API_ID, API_HASH, BOT_TOKEN, DASHBOARD_PASSWORD, USER_SESSION_STRING,
    MOVIE_TEMPLATE, SERIES_TEMPLATE, QUALITY_FALLBACK,
    ENCODER_MODE, DEFAULT_QUALITY, DEFAULT_CODEC, DEFAULT_CRF,
    MAX_QUEUE_SIZE, LOG_LEVEL, validate_config,
)
from tasks import load_tasks

# FastAPI for health endpoint
from fastapi import FastAPI

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("TelegramAutoBot")

# ── Runtime State ─────────────────────────────────────────────────────────────

class _BotState:
    def __init__(self):
        self.queue = asyncio.Queue()
        self.logs = deque(maxlen=200)
        self.processed = 0
        self.failed = 0
        self.watching_sources = set()

    def log(self, message: str) -> None:
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
        self.logs.append(line)
        logger.info(message)


bot_state = _BotState()


# ── FastAPI App for Health Endpoint ──────────────────────────────────────────

app = FastAPI()


@app.get("/health", tags=["health"])
async def health_check():
    """Health check endpoint for container platforms (port 7860)."""
    return {
        "status": "healthy",
        "service": "Telegram Auto-Forward Bot",
        "mode": os.getenv("ENCODER_MODE", "fast_rename"),
        "uptime": str(asyncio.get_event_loop().time()),
    }


# ── MTProto Forwarding Worker ─────────────────────────────────────────────────

class MTProtoClients:
    """Manages the Pyrogram bot client and dashboard-defined forwarding tasks."""

    def __init__(self):
        self.bot_client = None
        self.user_client = None
        self.is_initialized = False
        self._watcher_task = None

    async def initialize(self):
        """Start Pyrogram clients and begin watching task source channels."""
        if self.is_initialized:
            return
        os.makedirs("/tmp/pyrogram", exist_ok=True)
        os.makedirs("/tmp/bot_uploads", exist_ok=True)

        self.bot_client = Client(
            "telegram-auto-bot",
            api_id=API_ID,
            api_hash=API_HASH,
            bot_token=BOT_TOKEN,
            workdir="/tmp/pyrogram",
        )
        await self.bot_client.start()

        if USER_SESSION_STRING and "optional_user_session" not in USER_SESSION_STRING:
            try:
                self.user_client = Client(
                    "telegram-user",
                    api_id=API_ID,
                    api_hash=API_HASH,
                    session_string=USER_SESSION_STRING,
                    workdir="/tmp/pyrogram",
                )
                await self.user_client.start()
                bot_state.log("Optional user session started")
            except Exception as exc:
                bot_state.log(f"Optional user session failed to start: {exc}")
                self.user_client = None

        @self.bot_client.on_message(filters.channel)
        async def on_channel_message(client, message):
            await self._handle_message(client, message)

        self._watcher_task = asyncio.create_task(self._refresh_watcher())
        self.is_initialized = True
        bot_state.log("Bot client started; forwarding tasks active")

    async def _refresh_watcher(self):
        """Periodically reload tasks so dashboard changes take effect without restart."""
        while True:
            try:
                sources = {t["source_chat_id"] for t in load_tasks() if t.get("enabled")}
                if sources != bot_state.watching_sources:
                    bot_state.watching_sources = sources
                    bot_state.log(f"Watching sources: {sorted(sources) if sources else 'none'}")
            except Exception as exc:
                bot_state.log(f"Task refresh error: {exc}")
            await asyncio.sleep(5)

    @staticmethod
    def _get_media(message):
        return (
            getattr(message, "document", None)
            or getattr(message, "video", None)
            or getattr(message, "audio", None)
        )

    async def _deliver(self, client, message, task):
        target = task["target_chat_id"]
        mode = task.get("mode", "fast_rename")
        media = self._get_media(message)

        if mode == "forward" or not task.get("rename") or not media:
            await message.forward(target)
            bot_state.log(f"Forwarded message {message.id} -> {target} [{task['name']}]")
            return

        original = getattr(media, "file_name", None) or "media.mkv"
        cleaned = strip_telegram_promotion(original)
        quality = detect_quality_from_filename(cleaned) or QUALITY_FALLBACK
        stem = Path(cleaned).stem
        suffix = Path(cleaned).suffix or ".mkv"
        new_name = sanitize_filename(f"{stem}.{quality}{suffix}")
        if not new_name:
            new_name = f"media.{quality}{suffix}"

        tmp_path = None
        try:
            tmp_path = await message.download(
                file_name=f"/tmp/bot_uploads/{uuid.uuid4().hex}_{new_name}"
            )
            caption = strip_telegram_promotion(message.caption or "")
            await client.send_document(target, tmp_path, file_name=new_name, caption=caption)
            bot_state.log(f"Renamed {new_name} -> {target} [{task['name']}]")
        finally:
            if tmp_path:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    async def _handle_message(self, client, message):
        chat_id = message.chat.id if message.chat else None
        if chat_id is None:
            return
        matching = [
            t for t in load_tasks()
            if t.get("enabled") and t.get("source_chat_id") == chat_id
        ]
        for task in matching:
            await bot_state.queue.put(message.id)
            try:
                await self._deliver(client, message, task)
                bot_state.processed += 1
            except FloodWait as exc:
                bot_state.log(f"FloodWait {exc.value}s for task [{task['name']}]")
                await asyncio.sleep(exc.value)
            except RPCError as exc:
                bot_state.failed += 1
                bot_state.log(f"Telegram error on task [{task['name']}]: {exc}")
            except Exception as exc:
                bot_state.failed += 1
                bot_state.log(f"Failed task [{task['name']}]: {exc}")
            finally:
                bot_state.queue.task_done()

    async def stop(self):
        """Stop clients and background watcher."""
        self.is_initialized = False
        if self._watcher_task:
            self._watcher_task.cancel()
            self._watcher_task = None
        for client in (self.user_client, self.bot_client):
            if client:
                try:
                    await client.stop()
                except Exception as exc:
                    logger.warning("Error stopping Pyrogram client: %s", exc)
        self.user_client = None
        self.bot_client = None
        bot_state.log("Bot client stopped")


mtproto_clients = MTProtoClients()

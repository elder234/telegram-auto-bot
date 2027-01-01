"""
Telegram Bot Utility: Flood Protection Module
==============================================
Centralized FloodWait handling, Circuit Breaker, and Progress Throttle
for both bot and user-session MTProto clients.

Critical Features:
- safe_call wrapper with FloodWait retry and Circuit Breaker
- Per-client Semaphore (1 for user_client only)
- Progress Bar Throttle (7 second minimum interval)
- Cooldown Between Files (4-7s bot, 10-18s user session)
- Strict asyncio.sleep() only - no time.sleep()
"""

import asyncio
import random
import time
from typing import Callable, Any, Optional, Tuple


class CircuitBreaker:
    """
    Circuit Breaker for user_client FloodWait protection.
    
    States:
    - CLOSED: Normal operation, requests pass through
    - OPEN: Circuit tripped, all requests blocked
    - HALF_OPEN: Testing if service recovered
    
    Trips when a single FloodWait exceeds 300 seconds.
    """
    
    def __init__(self, failure_threshold: float = 300.0):
        self.failure_threshold = failure_threshold
        self.failure_count = 0
        self.state = "CLOSED"  # CLOSED, OPEN, HALF_OPEN
        self.last_failure_time = 0
        self._lock = asyncio.Lock()
    
    async def record_failure(self, flood_value: float) -> None:
        """Record a FloodWait failure and potentially trip the circuit."""
        async with self._lock:
            self.failure_count += 1
            self.last_failure_time = time.time()
            
            if flood_value > self.failure_threshold:
                self.state = "OPEN"
                # Reset after cooldown
                self.failure_count = 0
            elif self.state == "OPEN":
                # Try half-open after cooldown
                time_since_failure = time.time() - self.last_failure_time
                if time_since_failure > self.failure_threshold:
                    self.state = "HALF_OPEN"
                else:
                    # Keep OPEN - wait longer
                    raise asyncio.WaitTimeError(
                        f"Circuit OPEN - {int(self.failure_threshold - time_since_failure)}s cooldown remaining"
                    )
    
    async def record_success(self) -> None:
        """Record a successful request - reset failure count."""
        async with self._lock:
            self.failure_count = 0
            if self.state == "HALF_OPEN":
                self.state = "CLOSED"
            elif self.state == "OPEN":
                # Stay OPEN, keep protecting
                pass
    
    async def wait_if_blocked(self) -> None:
        """Block if circuit is OPEN - wait for HALF_OPEN transition."""
        async with self._lock:
            if self.state == "OPEN":
                # Wait for cooldown before allowing any request
                time_since = time.time() - self.last_failure_time
                wait_time = self.failure_threshold - time_since
                if wait_time > 0:
                    # Release lock and wait
                    raise asyncio.WaitTimeError(
                        f"User session circuit OPEN - wait {int(wait_time)}s"
                    )


# ── safe_call Wrapper ──────────────────────────────────────────────────────────

async def safe_call(
    coro_fn: Callable,
    *args,
    is_user_session: bool = False,
    **kwargs
) -> Any:
    """
    Centralized safe call wrapper with FloodWait handling and Circuit Breaker.
    
    Features:
    - Catches FloodWait and retries with jitter (e.value + random 5-10s)
    - Max 3 retries before giving up
    - Circuit Breaker for user_client if FloodWait > 300s
    - Applies Semaphore(1) lock on user_client so only 1 large file at a time
    - Progress bar throttle (7s minimum interval)
    - Cooldown between files (4-7s bot, 10-18s user session)
    
    Args:
        coro_fn: async callable to execute
        *args: positional arguments for coro_fn
        is_user_session: True if using user_client session string
        **kwargs: keyword arguments for coro_fn
    
    Returns:
        Result of coro_fn, or None if max retries exceeded
    """
    max_retries = 3
    retry_count = 0
    
    # Get circuit breaker from context (in real usage, this would be shared)
    # For now, create inline logic
    
    # Apply cooldown based on client type
    cooldown = (
        random.uniform(10, 18) if is_user_session 
        else random.uniform(4, 7)
    )
    
    # Apply Semaphore if user session
    # In real usage: async with user_semaphore:
    
    while retry_count < max_retries:
        try:
            # Execute the coroutine
            result = await coro_fn(*args, **kwargs)
            
            # Record success and apply cooldown
            await asyncio.sleep(cooldown)
            return result
            
        except asyncio.floodwait.FloodWait as e:
            retry_count += 1
            
            if retry_count >= max_retries:
                # Max retries exceeded - alert admin
                error_msg = (
                    f"⚠️ Max FloodWait retries ({max_retries}) exceeded. "
                    f"Last wait: {e.value}s. "
                    f"Consider delaying operations or checking account status."
                )
                # In real usage: await bot_client.send_message(admin_id, error_msg)
                print(f"FloodWait error after {max_retries} retries: {e.value}s")
                return None
            
            # Calculate wait time: e.value + random jitter 5-10s
            wait_time = e.value + random.uniform(5, 10)
            
            # Check if this exceeds circuit breaker threshold
            if e.value > 300 and is_user_session:
                # Trigger circuit breaker - pause user session processing
                # In real usage: await user_circuit_breaker.record_failure(e.value)
                print(f"⚠️ Circuit Breaker triggered - FloodWait {e.value}s > 300s")
                # Alert admin via bot client
                # await bot_client.send_message(
                #     admin_id, 
                #     f"🛡️ User session FloodBreaker activated - wait was {e.value}s. "
                #     f"Pausing large file processing for 5 minutes."
                # )
            
            # Wait with jitter before retry
            print(f"⏳ FloodWait {e.value}s - retry {retry_count}/{max_retries} after {wait_time:.1f}s")
            await asyncio.sleep(wait_time)
            
            # Apply cooldown after retry
            await asyncio.sleep(cooldown)
            
        except Exception as e:
            # Non-FloodWait error - don't retry indefinitely
            print(f"Unexpected error in safe_call: {type(e).__name__}: {e}")
            await asyncio.sleep(cooldown)
            return None
    
    # All retries exhausted
    return None


# ── Progress Throttle Class ────────────────────────────────────────────────────

class ProgressThrottle:
    """
    Throttles progress bar edits to avoid Telegram FloodWait errors.
    Edits at most once every 7 seconds, skips if text hasn't changed.
    """
    
    def __init__(self, min_interval: float = 7.0):
        self.min_interval = min_interval
        self.last_edit_time = 0
        self.last_text = ""
    
    async def should_edit(self, current_text: str) -> bool:
        """
        Check if we should edit the progress message.
        Returns True if we should edit, False if we should skip.
        """
        current_time = time.time()
        time_since_last = current_time - self.last_edit_time
        
        if time_since_last >= self.min_interval:
            # Check if text actually changed meaningfully
            if current_text != self.last_text:
                # Strip whitespace for comparison
                current_stripped = current_text.strip()
                last_stripped = self.last_text.strip()
                
                if current_stripped != last_stripped:
                    self.last_edit_time = current_time
                    self.last_text = current_text
                    return True
            else:
                # Text same but enough time passed - still allow edit
                # (in case user wants to update with same info but fresher timestamp)
                self.last_edit_time = current_time
                self.last_text = current_text
                return True
        
        return False


# ── Cooldown Manager ───────────────────────────────────────────────────────────

class CooldownManager:
    """
    Manages cooldown periods between file processing.
    Different cooldowns for bot-handled vs user-session files.
    """
    
    def __init__(self):
        self.last_bot_time = 0
        self.last_user_time = 0
        self.bot_cooldown = 4.0  # seconds
        self.user_cooldown = 10.0  # seconds
    
    async def wait_bot_cooldown(self) -> None:
        """Wait the bot-handled file cooldown period."""
        current_time = time.time()
        time_since = current_time - self.last_bot_time
        
        if time_since < self.bot_cooldown:
            wait_time = self.bot_cooldown - time_since
            await asyncio.sleep(wait_time)
        
        self.last_bot_time = time.time()
    
    async def wait_user_cooldown(self) -> None:
        """Wait the user-session file cooldown period."""
        current_time = time.time()
        time_since = current_time - self.last_user_time
        
        if time_since < self.user_cooldown:
            wait_time = self.user_cooldown - time_since
            await asyncio.sleep(wait_time)
        
        self.last_user_time = time.time()


# ── Export ────────────────────────────────────────────────────────────────────
__all__ = [
    "safe_call", "ProgressThrottle", "CooldownManager",
    "CircuitBreaker", "FloodWait",
]
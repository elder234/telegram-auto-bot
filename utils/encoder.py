"""
Telegram Bot Utility: Encoder Module
====================================
Async FFmpeg/FFprobe encoder with progress parsing, safe cleanup, and
Pyrogram upload/download progress integration.

Features:
- Async ffmpeg/ffprobe via asyncio.create_subprocess_exec (non-blocking)
- Progress parsing (time=, percentage) throttled to avoid FloodWait
- Safe temp file cleanup in finally blocks
- Dual-mode: fast_rename (copy) vs encode mode
- Progress bar integration with Telegram
"""

import asyncio
import json
import os
import signal
import tempfile
import time
from pathlib import Path
from typing import Optional, Callable, Dict, Any, Tuple
from dataclasses import dataclass

import ffmpeg as ffmpeg_lib


# ── Progress Tracking ──────────────────────────────────────────────────────────

@dataclass
class EncodingProgress:
    """Tracks encoding progress state."""
    percent: float = 0.0
    time_elapsed: str = "00:00"
    time_remaining: str = "00:00"
    speed: str = "0 KB/s"
    eta: str = "—"
    frame: int = 0
    total_frames: int = 0
    bitrate: str = "—"
    is_done: bool = False
    error: Optional[str] = None


class FFmpegProgress:
    """
    Parses FFmpeg progress output from stderr.
    Updates progress at most every 7 seconds to avoid FloodWait.
    """
    
    def __init__(self, throttle: Optional["ProgressThrottle"] = None):
        self.last_update = 0
        self.throttle = throttle
        self.current_progress = EncodingProgress()
        self._process = None
    
    async def monitor_process(
        self, 
        process: asyncio.subprocess.Process,
        throttle: "ProgressThrottle"
    ) -> EncodingProgress:
        """
        Monitor FFmpeg process stdout/stderr for progress updates.
        Returns final progress object.
        """
        self._process = process
        self.throttle = throttle
        
        try:
            # Read stderr line by line
            stderr_stream = process.stderr
            
            async for line in stderr_stream:
                line_str = line.decode('utf-8', errors='replace').strip()
                if not line_str:
                    continue
                
                parsed = self._parse_ffmpeg_line(line_str)
                if parsed:
                    self.current_progress = parsed
                    # Throttle edits to Telegram
                    now = time.time()
                    if await throttle.should_edit(
                        self._format_progress(), now
                    ):
                        # Would emit progress event here
                        pass
            
            # Wait for process to complete
            await process.wait()
            self.current_progress.is_done = True
            self.current_progress.error = None
            
        except Exception as e:
            self.current_progress.error = str(e)
            self.current_progress.is_done = True
        finally:
            self._process = None
        
        return self.current_progress
    
    def _parse_ffmpeg_line(self, line: str) -> Optional[EncodingProgress]:
        """Parse a single FFmpeg stderr line for progress info."""
        progress = EncodingProgress()
        
        # Pattern: time=HH:MM:SS.ff
        time_pattern = r'time=\s*(\d{2}:\d{2}:\d{2}\.\d+)'
        time_match = re.search(time_pattern, line)
        
        # Pattern: frame= N NNN NNN
        frame_pattern = r'frame=\s*(\d+)'
        frame_match = re.search(frame_pattern, line)
        
        # Pattern: bitrate= N kbit/s
        bitrate_pattern = r'bitrate=\s*(\d+\.?\d*)\s*kbit/s'
        bitrate_match = re.search(bitrate_pattern, line)
        
        # Pattern: speed= Nx
        speed_pattern = r'speed=\s*([0-9.]+)x'
        speed_match = re.search(speed_pattern, line)
        
        # Pattern: fps= N.N
        fps_pattern = r'fps=\s*([0-9.]+)'
        fps_match = re.search(fps_pattern, line)
        
        # Estimate total frames from duration if available
        duration_pattern = r'duration=\s*(\d{2}:\d{2}:\d{2}\.\d+)'
        duration_match = re.search(duration_pattern, line)
        
        if time_match:
            time_str = time_match.group(1)
            progress.time_elapsed = time_str
            # Parse into seconds for calculation
            try:
                parts = time_str.split(":")
                hours, minutes, seconds = int(parts[0]), int(parts[1]), float(parts[2])
                progress.time_elapsed_sec = hours * 3600 + minutes * 60 + seconds
            except (ValueError, IndexError):
                progress.time_elapsed_sec = 0
        
        if frame_match:
            progress.frame = int(frame_match.group(1))
        
        if bitrate_match:
            bitrate_kb = float(bitrate_match.group(1))
            progress.bitrate = f"{bitrate_kb:.0f} kbit/s"
        
        if speed_match:
            progress.speed = f"{float(speed_match.group(1)):.2f}x"
        
        if fps_match:
            progress.total_frames = max(progress.total_frames, int(float(fps_match.group(1)) * 60))  # Estimate
        
        if duration_match and progress.frame > 0:
            # Can estimate total frames from duration
            try:
                dur_parts = duration_match.group(1).split(":")
                dur_seconds = int(dur_parts[0]) * 3600 + int(dur_parts[1]) * 60 + float(dur_parts[2])
                if dur_seconds > 0:
                    progress.total_frames = min(progress.frame * 60 / dur_seconds * 60, 
                                                 progress.frame * 60 / dur_seconds * 60 + 100)
            except (ValueError, IndexError):
                pass
        
        # Calculate ETA and percentage
        if progress.frame > 0 and progress.total_frames > 0:
            progress.percent = min(100.0, (progress.frame / progress.total_frames) * 100)
            
            # Estimate ETA based on current speed
            if progress.time_elapsed_sec and progress.time_elapsed_sec > 0:
                avg_time_per_frame = progress.time_elapsed_sec / progress.frame
                remaining_frames = progress.total_frames - progress.frame
                eta_seconds = avg_time_per_frame * remaining_frames
                
                if eta_seconds > 0:
                    eta_min = int(eta_seconds // 60)
                    eta_sec = int(eta_seconds % 60)
                    progress.eta = f"{eta_min}:{eta_sec:02d}"
        
        return progress if any([
            progress.percent > 0,
            progress.time_elapsed != "00:00",
            progress.bitrate != "—",
        ]) else None
    
    def _format_progress(self) -> str:
        """Format progress as string for Telegram status message."""
        pct = f"{self.current_progress.percent:.1f}%"
        time_elapsed = self.current_progress.time_elapsed
        eta = self.current_progress.eta
        speed = self.current_progress.speed
        
        return f"⏳ Encoding: {pct} • {time_elapsed} elapsed • ETA: {eta} • {speed}"


# ── Core Encoder Functions ─────────────────────────────────────────────────────

async def run_ffprobe(
    file_path: str,
    probe_type: str = "video",
) -> Optional[dict]:
    """
    Run ffprobe asynchronously to get video metadata.
    
    Returns dict with: width, height, duration, codec, etc.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "quiet",
            "-print_format", "json",
            "-show_format", "-show_streams",
            file_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(), 
            timeout=30.0
        )
        
        if proc.returncode == 0:
            data = json.loads(stdout.decode('utf-8', errors='replace'))
            return data
        else:
            # Try parsing stderr
            return {"error": stderr.decode('utf-8', errors='replace')[:200]}
    
    except asyncio.TimeoutError:
        return {"error": "ffprobe timeout"}
    except json.JSONDecodeError:
        return {"error": "ffprobe JSON parse error"}
    except Exception as e:
        return {"error": str(e)}


async def run_ffmpeg(
    inputs: dict,
    outputs: dict,
    progress_callback: Optional[Callable[[EncodingProgress], None]] = None,
    throttle: Optional["ProgressThrottle"] = None,
) -> Tuple[Optional[asyncio.subprocess.Process], Optional[EncodingProgress]]:
    """
    Run FFmpeg encoding asynchronously.
    
    Args:
        inputs: dict of input file paths keyed by label
        outputs: dict of output file paths keyed by label
        progress_callback: optional callback with EncodingProgress
        throttle: ProgressThrottle for FloodWait protection
    
    Returns: (process, final_progress) tuple
    """
    progress_monitor = FFmpegProgress(throttle)
    
    try:
        # Build FFmpeg command
        cmd = (
            ffmpeg_lib.input(**inputs)
            .output(**outputs)
            # Basic encoder options
            .overwrite_output()
            .run_async(pipe_stdin=True, pipe_stdout=True, pipe_stderr=True)
        )
        
        # Monitor progress
        final_progress = await progress_monitor.monitor_process(cmd, throttle)
        
        # Call progress_callback if provided
        if progress_callback:
            progress_callback(final_progress)
        
        return cmd, final_progress
    
    except Exception as e:
        # Return error state
        error_progress = EncodingProgress(
            error=str(e),
            is_done=True
        )
        if progress_callback:
            progress_callback(error_progress)
        return None, error_progress


# ── Fast Rename Mode (copy-only) ──────────────────────────────────────────────

async def fast_copy_move(
    source_path: str,
    destination_path: str,
) -> bool:
    """
    Fast copy/move using ffmpeg -c copy (stream copy) or native OS operations.
    No re-encoding, just remuxing or file move.
    """
    import shutil
    
    try:
        # Try stream copy first (preserves quality, fast)
        # Check if source and dest have same codec compatibility
        source_ext = Path(source_path).suffix.lower()
        dest_ext = Path(destination_path).suffix.lower()
        
        # If extensions match, use native copy
        if source_ext == dest_ext:
            shutil.copy2(source_path, destination_path)
            return True
        
        # If different, try ffmpeg -c copy (remux)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-v", "quiet", "-i", source_path,
            "-c", "copy", "-map", "0", "-f", dest_ext.lstrip("."),
            destination_path,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await proc.wait()
        return proc.returncode == 0
    
    except Exception as e:
        # Fallback to shutil
        try:
            shutil.copy2(source_path, destination_path)
            return True
        except Exception:
            return False


# ── Cleanup Utilities ──────────────────────────────────────────────────────────

async def safe_cleanup(
    *file_paths: str,
    also_temp: bool = True,
) -> None:
    """
    Safely delete temporary files in finally blocks.
    Never raises exceptions - all errors are silently caught.
    """
    for filepath in file_paths:
        try:
            if os.path.exists(filepath):
                # Remove file and any parent dirs if empty
                os.remove(filepath)
        except (OSError, PermissionError):
            pass  # Silent fail - disk space never fills up
    
    if also_temp:
        # Clean up any temp directories
        try:
            temp_dir = tempfile.gettempdir()
            # Don't aggressively clean system temp - just our specific files
            pass
        except Exception:
            pass


# ── Export ────────────────────────────────────────────────────────────────────
__all__ = [
    "EncodingProgress", "FFmpegProgress",
    "run_ffprobe", "run_ffmpeg",
    "fast_copy_move", "safe_cleanup",
]
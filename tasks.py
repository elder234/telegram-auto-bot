"""
Forwarding task storage
=======================
Tasks are source-channel -> target-channel rules persisted as JSON and shared
between the dashboard (add/edit/delete) and the Pyrogram worker.
"""

import json
import logging
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
TASKS_FILE = Path(os.getenv("TASKS_FILE", str(BASE_DIR / "data" / "tasks.json")))
_lock = threading.Lock()
logger = logging.getLogger("TelegramAutoBot.Tasks")

VALID_MODES = ("forward", "fast_rename", "encode")


def _normalize_chat_id(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def load_tasks() -> List[Dict[str, Any]]:
    """Return all saved tasks."""
    with _lock:
        try:
            if not TASKS_FILE.exists():
                return []
            data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [t for t in data if isinstance(t, dict)]
        except Exception as exc:
            logger.error("Failed to load tasks from %s: %s", TASKS_FILE, exc)
        return []


def save_tasks(tasks: List[Dict[str, Any]]) -> None:
    """Atomically write the task list to disk."""
    with _lock:
        TASKS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = TASKS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(tasks, indent=2), encoding="utf-8")
        tmp.replace(TASKS_FILE)


def create_task(
    name: str,
    source_chat_id: Any,
    target_chat_id: Any,
    rename: bool = True,
    enabled: bool = True,
    mode: str = "fast_rename",
) -> Dict[str, Any]:
    """Create and persist a new forwarding task."""
    src = _normalize_chat_id(source_chat_id)
    dst = _normalize_chat_id(target_chat_id)
    if src is None or dst is None:
        raise ValueError("Source and target channel IDs must be numeric (e.g. -1001234567890)")
    task = {
        "id": uuid.uuid4().hex[:8],
        "name": (str(name or "").strip() or f"{src} -> {dst}")[:80],
        "source_chat_id": src,
        "target_chat_id": dst,
        "enabled": bool(enabled),
        "rename": bool(rename),
        "mode": mode if mode in VALID_MODES else "fast_rename",
    }
    tasks = load_tasks()
    tasks.append(task)
    save_tasks(tasks)
    return task


def get_task(task_id: str) -> Optional[Dict[str, Any]]:
    return next((t for t in load_tasks() if t.get("id") == task_id), None)


def update_task(task_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
    tasks = load_tasks()
    for task in tasks:
        if task.get("id") != task_id:
            continue
        for key, value in fields.items():
            if key in ("source_chat_id", "target_chat_id"):
                normalized = _normalize_chat_id(value)
                if normalized is None:
                    raise ValueError(f"{key} must be numeric")
                task[key] = normalized
            elif key in ("enabled", "rename"):
                task[key] = bool(value)
            elif key == "name":
                task[key] = str(value).strip()[:80]
            elif key == "mode" and value in VALID_MODES:
                task[key] = value
        save_tasks(tasks)
        return task
    return None


def delete_task(task_id: str) -> bool:
    tasks = load_tasks()
    remaining = [t for t in tasks if t.get("id") != task_id]
    if len(remaining) == len(tasks):
        return False
    save_tasks(remaining)
    return True

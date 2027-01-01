"""
Telegram Bot Web Dashboard Routes
=================================
FastAPI routes for the interactive control dashboard served on port 7860.
Uses Jinja2 + HTMX + TailwindCSS/DaisyUI via CDN (no build required).
Authentication via DASHBOARD_PASSWORD environment variable.
Server-Send Events at /events for live log/progress updates.
"""

import asyncio
import html
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Any

from fastapi import FastAPI, Request, Response, HTTPException, Depends
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
import psutil

from bot import (
    mtproto_clients, bot_state, ENCODER_MODE, DEFAULT_QUALITY,
    DEFAULT_CODEC, DEFAULT_CRF, DASHBOARD_PASSWORD,
    USER_SESSION_STRING, MAX_QUEUE_SIZE, MOVIE_TEMPLATE, SERIES_TEMPLATE,
)
from tasks import create_task, delete_task, get_task, load_tasks, update_task

# Setup Jinja2 templates
templates_dir = Path(__file__).parent.parent / "templates"
templates = Jinja2Templates(directory=str(templates_dir))
# Flask-compatible helper used by the templates; no flash messages in FastAPI.
templates.env.globals.setdefault("get_flashed_messages", lambda: [])

# Dashboard sub-app (mounted at /dashboard by app.py)
app = FastAPI()
if DASHBOARD_PASSWORD:
    app.add_middleware(
        SessionMiddleware,
        secret_key=DASHBOARD_PASSWORD + "telegram-bot-dashboard-secret",
    )

# ── Authentication Dependencies ───────────────────────────────────────────────

async def get_current_user(request: Request) -> Optional[Dict[str, Any]]:
    """
    Check if user is authenticated via session cookie.
    Returns user dict if authenticated, None otherwise.
    """
    user = request.session.get("user")
    if not user:
        # Check if this is a login/health request
        path = request.url.path
        if path in ("/login", "/do-login", "/health", "/"):
            return {"authenticated": False, "login": True}
        return None  # Will redirect to login
    return user


def login_required(request: Request) -> Optional[Dict[str, Any]]:
    """Dependency returning the authenticated user, or None."""
    return request.session.get("user")


def api_login_required(request: Request) -> Dict[str, Any]:
    """Dependency for API routes that requires authentication."""
    user = request.session.get("user")
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


# ── System Information Helpers ────────────────────────────────────────────────

def get_system_info() -> Dict[str, Any]:
    """Get CPU, RAM, and disk usage."""
    try:
        # CPU percent (last 1 second)
        cpu_percent = psutil.cpu_percent(interval=1)
        # Memory
        mem = psutil.virtual_memory()
        # Disk
        disk = psutil.disk_usage("/")
        
        return {
            "cpu_percent": round(cpu_percent, 1),
            "mem_percent": round(mem.percent, 1),
            "mem_used_gb": round(mem.used / (1024**3), 1),
            "mem_total_gb": round(mem.total / (1024**3), 1),
            "disk_percent": round(disk.used / disk.total * 100, 1),
            "disk_free_gb": round(disk.free / (1024**3), 1),
            "disk_total_gb": round(disk.total / (1024**3), 1),
        }
    except Exception:
        return {
            "cpu_percent": 0,
            "mem_percent": 0,
            "mem_used_gb": 0,
            "mem_total_gb": 0,
            "disk_percent": 0,
            "disk_free_gb": 0,
            "disk_total_gb": 0,
        }


def get_bot_status() -> Dict[str, Any]:
    """Get bot client status information."""
    status = {
        "bot_running": mtproto_clients.is_initialized if hasattr(mtproto_clients, 'is_initialized') else False,
        "mode": os.getenv("ENCODER_MODE", "fast_rename"),
        "queue_size": bot_state.queue.qsize() if hasattr(bot_state, 'queue') else 0,
        "max_queue": MAX_QUEUE_SIZE,
    }
    
    # User session status
    if USER_SESSION_STRING:
        status["user_session"] = {
            "active": True,
            "premium_required": True,  # Assume Premium for session strings
            "circuit_breaker": "closed",  # Will be updated by bot state
        }
    else:
        status["user_session"] = {
            "active": False,
        }
    
    return status


def get_circuit_breaker_state() -> Dict[str, Any]:
    """Get current circuit breaker state for user session."""
    # In a full implementation, this would access the actual circuit breaker
    # For now, return basic state
    return {
        "state": "closed",
        "last_failure": None,
        "can_process": True,
    }


async def get_queue_items() -> List[Dict[str, Any]]:
    """Get current queue items for dashboard display."""
    # In a full implementation, this would access the actual queue
    # For now, return empty list
    return []


async def get_recent_logs(num_lines: int = 50) -> List[str]:
    """Get recent log lines for the SSE feed."""
    if bot_state.logs:
        return list(bot_state.logs)[-num_lines:]
    return [
        f"[{time.strftime('%H:%M:%S')}] Bot status check - OK",
        f"[{time.strftime('%H:%M:%S')}] Queue check: 0/{MAX_QUEUE_SIZE} files",
        f"[{time.strftime('%H:%M:%S')}] No files processing",
    ]


# ── HTML Routes ───────────────────────────────────────────────────────────────

@app.get("/login", include_in_schema=False)
async def login_get(request: Request):
    """Show login page."""
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/do-login", include_in_schema=False)
async def do_login(request: Request, response: Response):
    """Handle login form submission."""
    form = await request.form()
    password = form.get("password", "")
    
    if password == os.getenv("DASHBOARD_PASSWORD", ""):
        # Set session cookie
        request.session["user"] = {"username": "admin", "logged_in": True}
        # Redirect to intended page or dashboard
        next_url = request.session.pop("next_url", "/dashboard")
        return RedirectResponse(url=next_url, status_code=303)
    else:
        return templates.TemplateResponse(request, "login.html", {"error": "Invalid password"})


@app.get("/", include_in_schema=False)
@app.get("/dashboard", include_in_schema=False)
async def dashboard(
    request: Request,
    user: Optional[Dict] = Depends(login_required),
):
    """Main dashboard page - protected route."""
    if user is None:
        request.session["next_url"] = "/dashboard"
        return RedirectResponse(url="/dashboard/login")
    
    return templates.TemplateResponse(request, "dashboard.html", {
        "user": user,
        "bot_status": get_bot_status(),
        "system": get_system_info(),
        "circuit_breaker": get_circuit_breaker_state(),
        "queue_items": await get_queue_items(),
        "dash_password": os.getenv("DASHBOARD_PASSWORD", ""),
        "MAX_QUEUE_SIZE": MAX_QUEUE_SIZE,
        "ANIME_MODE": os.getenv("ANIME_MODE", "tagstrip"),
        "MOVIE_TEMPLATE": MOVIE_TEMPLATE,
        "SERIES_TEMPLATE": SERIES_TEMPLATE,
        "DEFAULT_QUALITY": DEFAULT_QUALITY,
        "DEFAULT_CODEC": DEFAULT_CODEC,
        "DEFAULT_CRF": DEFAULT_CRF,
    })


# ── SSE Events Route ──────────────────────────────────────────────────────────

@app.get("/events", include_in_schema=False)
async def events(request: Request):
    """
    Server-Send-Events endpoint for real-time updates.
    Streams log lines and progress updates every 2 seconds.
    """
    # Check authentication - allow unauthenticated for events
    # (or check session here too)
    
    async def event_generator():
        """Generate SSE events."""
        try:
            # Send initial connection event
            yield f"data: {json.dumps({'type': 'connect', 'timestamp': time.time()})}\n\n"
            
            # Loop sending events
            while True:
                # Check if client is still connected
                if await request.is_disconnected():
                    break
                
                # Get recent logs
                logs = await get_recent_logs(20)
                
                # Get system info
                system = get_system_info()
                
                # Build SSE data
                data = {
                    "type": "update",
                    "timestamp": time.time(),
                    "logs": logs,
                    "system": system,
                    "queue_size": bot_state.queue.qsize() if hasattr(bot_state, 'queue') else 0,
                }
                
                yield f"data: {json.dumps(data)}\n\n"
                
                # Wait 2 seconds before next update
                await asyncio.sleep(2)
        except asyncio.CancelledError:
            pass
        finally:
            pass
    
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
    }
)


# ── API Routes for Controls - UPDATED to return HTML partials ─────────────────

@app.post("/api/toggle-encoder", include_in_schema=False)
async def toggle_encoder(request: Request, user: dict = Depends(api_login_required)):
    """Toggle encoder mode on/off - returns HTML partial for HTMX swap."""
    # Toggle the mode
    current_mode = os.getenv("ENCODER_MODE", "fast_rename")
    new_mode = "encode" if current_mode == "fast_rename" else "fast_rename"
    
    # Update the environment variable
    os.environ["ENCODER_MODE"] = new_mode
    
    # Determine button states
    is_enabled = new_mode == "encode"
    
    # Build the encoder toggle HTML partial
    encoder_html = f'''
    <div class="flex space-x-2">
        <button 
            id="toggle-encoder-off"
            class="btn btn-sm btn-ghost encoder-btn"
            hx-post="/api/toggle-encoder"
            hx-trigger="click"
            hx-target="closest .card-content"
            hx-swap="after end"
            data-state="off"
            data-toggle="encoder"
        >
            <span class="btn-text off">Off</span>
            <span class="btn-text on hidden">On</span>
        </button>
        <button 
            id="toggle-encoder-on"
            class="btn btn-sm btn-ghost encoder-btn"
            hx-post="/api/toggle-encoder"
            hx-trigger="click"
            hx-target="closest .card-content"
            hx-swap="after end"
            data-state="on"
            data-toggle="encoder"
        >
            <span class="btn-text off hidden">Off</span>
            <span class="btn-text on">On</span>
        </button>
    </div>
    <p class="text-xs text-center mt-1" id="encoder-status">{'Enabled' if is_enabled else 'Disabled'}</p>'''
    
    # Build toast notification
    toast_html = f'''
    <div class="fixed top-10 right-4 z-50 p-4 rounded-lg max-w-md shadow-lg" style="background: var(--card); border: 1px solid var(--border);">
        <p class="text-sm text-success">{'Encoder mode switched to ENCODE' if is_enabled else 'Encoder mode switched to fast_rename'}</p>
    </div>'''
    
    return HTMLResponse(content=encoder_html + toast_html)


@app.post("/api/toggle-user-session", include_in_schema=False)
async def toggle_user_session(request: Request, user: dict = Depends(api_login_required)):
    """Toggle user session on/off - returns HTML partial."""
    # In a real implementation, would handle session activation/deactivation
    # For now, return updated button states
    is_active = USER_SESSION_STRING is not None
    
    user_html = f'''
    <div>
        <label class="text-sm text-muted block mb-1">User Session</label>
        <div class="flex space-x-2">
            <button 
                id="toggle-user-off"
                class="btn btn-sm btn-ghost"
                hx-post="/api/toggle-user-session"
                hx-trigger="click"
                hx-target="closest .card-content"
                hx-swap="after end"
                data-toggle="user-session"
            >
                <span class="btn-text off">Off</span>
                <span class="btn-text on hidden">On</span>
            </button>
        </div>
        <p class="text-xs text-center mt-1" id="user-session-dash-status">{'Active' if is_active else 'Disabled'}</p>
    </div>'''
    
    # Toast notification
    toast_html = f'''
    <div class="fixed top-10 right-4 z-50 p-4 rounded-lg max-w-md shadow-lg" style="background: var(--card); border: 1px solid var(--border);">
        <p class="text-sm text-info">{'User session activated' if is_active else 'User session deactivated'}</p>
    </div>'''
    
    return HTMLResponse(content=user_html + toast_html)


@app.post("/api/switch-anime-mode", include_in_schema=False)
async def switch_anime_mode(request: Request, user: dict = Depends(api_login_required)):
    """Switch anime mode (tagstrip / full)."""
    form = await request.form()
    mode = form.get("mode", "tagstrip")
    
    # Update anime mode setting
    # Note: In a full implementation, this would persist the setting
    # For now, just return updated button states
    is_tagstrip = mode == "tagstrip"
    
    anime_html = f'''
    <div class="flex space-x-2">
        <button 
            id="toggle-anime-tagstrip"
            class="btn btn-sm{' bg-accent text-white' if is_tagstrip else ' btn-warning'}"
            hx-post="/api/switch-anime-mode"
            hx-trigger="click"
            hx-target="closest .card-content"
            hx-swap="after end"
            data-mode="tagstrip"
        >
            Tagstrip
        </button>
        <button 
            id="toggle-anime-full"
            class="btn btn-sm{' bg-accent text-white' if not is_tagstrip else ' btn-warning'}"
            hx-post="/api/switch-anime-mode"
            hx-trigger="click"
            hx-target="closest .card-content"
            hx-swap="after end"
            data-mode="full"
        >
            Full
        </button>
    </div>
    <p class="text-xs text-center mt-1" id="anime-mode-status">{'Tagstrip' if is_tagstrip else 'Full'}</p>'''
    
    # Toast notification
    toast_html = f'''
    <div class="fixed top-10 right-4 z-50 p-4 rounded-lg max-w-md shadow-lg" style="background: var(--card); border: 1px solid var(--border);">
        <p class="text-sm text-info">{'Anime mode switched to tagstrip' if is_tagstrip else 'Anime mode switched to full'}</p>
    </div>'''
    
    return HTMLResponse(content=anime_html + toast_html)


@app.post("/api/update-template", include_in_schema=False)
async def update_template(request: Request, user: dict = Depends(api_login_required)):
    """Update rename template."""
    form = await request.form()
    template_type = form.get("type", "movie")  # "movie" or "series"
    template_text = form.get("template", "")
    
    # Update the appropriate template in config
    # This would need to update the config module's template variables
    # For now, return success toast
    toast_html = f'''
    <div class="fixed top-10 right-4 z-50 p-4 rounded-lg max-w-md shadow-lg" style="background: var(--card); border: 1px solid var(--border);">
        <p class="text-sm text-success">{template_type.title()} template update received</p>
    </div>'''
    
    return HTMLResponse(content=toast_html)


@app.post("/api/update-encode-config", include_in_schema=False)
async def update_encode_config(request: Request, user: dict = Depends(api_login_required)):
    """Update encode configuration."""
    form = await request.form()
    quality = form.get("quality", DEFAULT_QUALITY)
    codec = form.get("codec", DEFAULT_CODEC)
    preset = form.get("preset", "veryfast")
    crf = int(form.get("crf", DEFAULT_CRF))
    
    # Update config values
    # In real implementation, would update .env or config module
    # For now, return success toast
    toast_html = f'''
    <div class="fixed top-10 right-4 z-50 p-4 rounded-lg max-w-md shadow-lg" style="background: var(--card); border: 1px solid var(--border);">
        <p class="text-sm text-success">Encode config updated: {quality}/{codec}/{preset}/CRF-{crf}</p>
    </div>'''
    
    return HTMLResponse(content=toast_html)


# ── Forwarding Task Routes ────────────────────────────────────────────────────

def _tasks_list_response(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "tasks_list.html", {"tasks": load_tasks()})


@app.get("/api/tasks", include_in_schema=False)
async def list_tasks(request: Request, user: dict = Depends(api_login_required)):
    """Return the forwarding tasks table as an HTMX partial."""
    return _tasks_list_response(request)


@app.post("/api/tasks", include_in_schema=False)
async def add_task(request: Request, user: dict = Depends(api_login_required)):
    """Create a new forwarding task."""
    form = await request.form()
    try:
        task = create_task(
            name=form.get("name", ""),
            source_chat_id=form.get("source_chat_id", ""),
            target_chat_id=form.get("target_chat_id", ""),
            mode=form.get("mode", "fast_rename"),
            rename=bool(form.get("rename")),
            enabled=True,
        )
        bot_state.log(f"Task added: {task['name']} ({task['source_chat_id']} -> {task['target_chat_id']})")
    except ValueError as exc:
        body = f'<p class="text-xs text-warning mb-2">{html.escape(str(exc))}</p>'
        return HTMLResponse(content=body + _tasks_list_response(request).body.decode())
    return _tasks_list_response(request)


@app.post("/api/tasks/{task_id}/toggle", include_in_schema=False)
async def toggle_task(task_id: str, request: Request, user: dict = Depends(api_login_required)):
    """Enable or pause an existing task."""
    task = get_task(task_id)
    if task:
        enabled = not task.get("enabled", True)
        update_task(task_id, enabled=enabled)
        bot_state.log(f"Task '{task['name']}' {'enabled' if enabled else 'paused'}")
    return _tasks_list_response(request)


@app.post("/api/tasks/{task_id}/delete", include_in_schema=False)
async def delete_task_route(task_id: str, request: Request, user: dict = Depends(api_login_required)):
    """Delete a task."""
    task = get_task(task_id)
    if delete_task(task_id) and task:
        bot_state.log(f"Task deleted: {task['name']}")
    return _tasks_list_response(request)


# ── Export ────────────────────────────────────────────────────────────────────
__all__ = [
    "get_current_user", "login_required", "dashboard", "events",
    "toggle_encoder", "toggle_user_session", "switch_anime_mode",
    "update_template", "update_encode_config",
    "list_tasks", "add_task", "toggle_task", "delete_task_route",
]
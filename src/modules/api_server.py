"""
Embedded HTTP + WebSocket API Server
=====================================

Lightweight aiohttp server running on a daemon thread inside the bot process.
Provides REST endpoints and WebSocket event streaming with direct access to
all config.* internals.

Runs its own asyncio event loop to avoid blocking the bot or tkinter main loop.
Binds to localhost only for security.

Usage:
    from src.modules.api_server import BotAPIServer

    server = BotAPIServer()
    server.start()
    # Server is now running on http://127.0.0.1:8377
"""

import asyncio
import base64
import ctypes
import io
import json
import os
import shutil
import subprocess
import sys
import time
import threading
import zipfile
from typing import Optional, Set

import cv2
import numpy as np
from aiohttp import web

from src.common import config, utils
from src.common.bot_state import BotState
from src.common.local_settings import local_settings

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DEFAULT_HOST = local_settings.get_api_host()
DEFAULT_PORT = local_settings.get_api_port()
MAX_WS_QUEUE = 256
POSITION_THROTTLE_SEC = 0.5  # Max 2 position events/sec
LOG_FILE_PATH = os.path.join('logs', 'session.log')

# Win32 mouse event constants
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010

# ---------------------------------------------------------------------------
# Path security for file operations
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
_BLOCKED_NAMES = {'.git', '.env', '__pycache__', '.venv', 'node_modules'}
MAX_FILE_READ_SIZE = 5 * 1024 * 1024  # 5 MB


def _safe_resolve(relative_path: str) -> str:
    """Resolve a relative path and verify it is within the project root.

    Raises ValueError if the path escapes the project or targets a blocked dir.
    """
    normalized = relative_path.replace('\\', '/')
    if '..' in normalized.split('/'):
        raise ValueError(f"Path traversal rejected: {relative_path}")

    absolute = os.path.realpath(os.path.join(_PROJECT_ROOT, relative_path))

    if not absolute.startswith(_PROJECT_ROOT + os.sep) and absolute != _PROJECT_ROOT:
        raise ValueError(f"Path escapes project root: {relative_path}")

    parts = os.path.relpath(absolute, _PROJECT_ROOT).replace('\\', '/').split('/')
    for part in parts:
        if part in _BLOCKED_NAMES:
            raise ValueError(f"Access to '{part}' is not allowed")

    return absolute


def _win32_click(x: int, y: int, button: str = 'left', clicks: int = 1):
    """Click at screen coordinates using win32 SetCursorPos + mouse_event.

    Bypasses Interception driver — works on Hyper-V VMs where the synthetic
    mouse device doesn't support absolute positioning via Interception.
    """
    user32 = ctypes.windll.user32
    user32.SetCursorPos(x, y)
    time.sleep(0.05)

    if button == 'left':
        down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    else:
        down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP

    for _ in range(clicks):
        user32.mouse_event(down, 0, 0, 0, 0)
        time.sleep(0.03)
        user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.05)


def _focus_game_window():
    """Focus the MapleStory window before game controller actions.

    API-triggered actions run from a thread pool where the bot's tkinter GUI
    may have keyboard focus. This ensures key presses (ESC, etc.) go to the
    game window, not the bot GUI.
    """
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, 'MapleStory')
    if hwnd:
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)


class BotAPIServer:
    """Embedded HTTP + WebSocket server for the bot.

    Runs aiohttp on a daemon thread with its own asyncio event loop.
    All endpoints read from config.* — never write to shared state
    except through the established module APIs (vkeys, state_manager).
    """

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        self._host = host
        self._port = port
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ws_clients: Set[web.WebSocketResponse] = set()
        self._running = False
        self._last_position_broadcast = 0.0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self):
        """Start the API server on a daemon thread."""
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        """Create event loop and run the server."""
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._start_server())

    @staticmethod
    @web.middleware
    async def _json_error_middleware(request, handler):
        """Return 400 on malformed JSON instead of crashing the handler."""
        try:
            return await handler(request)
        except json.JSONDecodeError as e:
            # Log raw body snippet for debugging the culprit client
            try:
                raw = await request.text()
                snippet = raw[:200]
            except Exception:
                snippet = '<unreadable>'
            print(f"[API] Malformed JSON from {request.remote} "
                  f"on {request.method} {request.path}: {e} — body: {snippet!r}")
            return web.json_response(
                {'error': f'Invalid JSON in request body: {e}'},
                status=400,
            )

    async def _start_server(self):
        """Build the aiohttp app and run it."""
        app = web.Application(
            middlewares=[self._json_error_middleware],
            client_max_size=10 * 1024 * 1024,  # 10 MB for deploy archives
        )
        self._register_routes(app)

        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, self._host, self._port)
        try:
            await site.start()
            self._running = True
            # Register as state listener for WS broadcasts
            config.state_manager.add_listener(self._on_state_change)
            # Subscribe to structured events for WS broadcast
            try:
                from src.common.events import event_bus
                event_bus.subscribe(lambda e: self.broadcast_event(e['type'], e['data']))
            except Exception:
                pass
            # Keep running forever
            while self._running:
                await asyncio.sleep(1)
        except OSError as e:
            print(f"[API] Failed to start server: {e}")
        finally:
            await runner.cleanup()

    # ------------------------------------------------------------------
    # Route registration
    # ------------------------------------------------------------------
    def _register_routes(self, app: web.Application):
        """Register all HTTP and WebSocket routes."""
        # GET endpoints
        app.router.add_get('/status', self._handle_status)
        app.router.add_get('/screenshot', self._handle_screenshot)
        app.router.add_get('/minimap', self._handle_minimap)
        app.router.add_get('/logs', self._handle_logs)
        app.router.add_get('/routine', self._handle_routine)
        app.router.add_get('/templates', self._handle_templates)
        app.router.add_get('/config', self._handle_get_config)
        app.router.add_get('/bot/movement', self._handle_movement_state)
        app.router.add_get('/bot/movement/stats', self._handle_movement_stats)
        app.router.add_get('/bot/movement/history', self._handle_movement_history)
        app.router.add_get('/bot/movement/analysis', self._handle_movement_analysis)

        # POST endpoints
        app.router.add_post('/input/key', self._handle_key)
        app.router.add_post('/input/click', self._handle_click)
        app.router.add_post('/input/move', self._handle_move)
        app.router.add_post('/focus', self._handle_focus)
        app.router.add_post('/login', self._handle_login)
        app.router.add_post('/template/create', self._handle_create_template)
        app.router.add_post('/template/match', self._handle_match_template)
        app.router.add_post('/bot/toggle', self._handle_toggle)
        app.router.add_post('/bot/reload', self._handle_reload)
        app.router.add_post('/bot/restart', self._handle_restart)
        app.router.add_post('/bot/run-action', self._handle_run_action)
        app.router.add_post('/config', self._handle_set_config)

        # Preset management
        app.router.add_get('/presets', self._handle_get_presets)
        app.router.add_post('/presets/{n}', self._handle_set_preset)

        # File operations
        app.router.add_post('/files/read', self._handle_file_read)
        app.router.add_post('/files/write', self._handle_file_write)
        app.router.add_get('/files/list', self._handle_file_list)

        # Deploy operations
        app.router.add_post('/deploy', self._handle_deploy)
        app.router.add_get('/version', self._handle_version)

        # System operations
        app.router.add_post('/system/exec', self._handle_exec)

        # WebSocket
        app.router.add_get('/ws', self._handle_ws)

    # ------------------------------------------------------------------
    # GET handlers
    # ------------------------------------------------------------------
    async def _handle_status(self, request: web.Request) -> web.Response:
        """Return current bot status as JSON."""
        state = config.state_manager.state.value if config.state_manager else 'unknown'
        routine_name = ''
        routine_index = 0
        routine_length = 0
        if config.routine:
            routine_name = getattr(config.routine, 'name', '')
            routine_index = getattr(config.routine, 'index', 0)
            routine_length = len(config.routine)

        # Window geometry for coordinate translation
        window = None
        if config.capture and config.capture.window:
            w = config.capture.window
            window = {
                'left': w.get('left', 0),
                'top': w.get('top', 0),
                'width': w.get('width', 0),
                'height': w.get('height', 0),
            }

        # Input backend info
        input_info = {}
        try:
            import interception as _icp
            input_info['keyboard_id'] = _icp.inputs.keyboard
            input_info['mouse_id'] = _icp.inputs.mouse
        except Exception:
            pass

        data = {
            'state': state,
            'player_pos': list(config.player_pos),
            'enabled': config.enabled,
            'stage_fright': getattr(config, 'stage_fright', False),
            'routine': {
                'name': routine_name,
                'index': routine_index,
                'length': routine_length,
            },
            'capture_ready': config.capture.ready if config.capture else False,
            'current_preset': config.current_preset,
            'window': window,
            'input': input_info,
        }
        return web.json_response(data)

    async def _handle_screenshot(self, request: web.Request) -> web.Response:
        """Return current frame as JPEG image or base64 JSON."""
        frame = config.capture.frame if config.capture else None
        if frame is None:
            return web.json_response({'error': 'No frame available'}, status=503)

        # Optional region crop: ?region=x,y,w,h
        region = request.query.get('region')
        if region:
            try:
                x, y, w, h = (int(v) for v in region.split(','))
                fh, fw = frame.shape[:2]
                x = max(0, min(x, fw - 1))
                y = max(0, min(y, fh - 1))
                w = min(w, fw - x)
                h = min(h, fh - y)
                frame = frame[y:y+h, x:x+w]
            except (ValueError, IndexError):
                return web.json_response({'error': 'Invalid region format. Use x,y,w,h'}, status=400)

        quality = int(request.query.get('quality', '80'))
        quality = max(1, min(100, quality))

        # Check if client wants base64 JSON (for MCP) or raw binary
        accept = request.headers.get('Accept', '')
        _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, quality])

        if 'application/json' in accept:
            b64 = base64.b64encode(buf.tobytes()).decode('ascii')
            return web.json_response({'image': b64, 'format': 'jpeg', 'width': frame.shape[1], 'height': frame.shape[0]})

        return web.Response(body=buf.tobytes(), content_type='image/jpeg')

    async def _handle_minimap(self, request: web.Request) -> web.Response:
        """Return current minimap image as PNG."""
        minimap = None
        if config.capture and config.capture.minimap:
            minimap = config.capture.minimap.get('minimap')

        if minimap is None:
            return web.json_response({'error': 'No minimap available'}, status=503)

        _, buf = cv2.imencode('.png', minimap)

        accept = request.headers.get('Accept', '')
        if 'application/json' in accept:
            b64 = base64.b64encode(buf.tobytes()).decode('ascii')
            return web.json_response({'image': b64, 'format': 'png'})

        return web.Response(body=buf.tobytes(), content_type='image/png')

    async def _handle_logs(self, request: web.Request) -> web.Response:
        """Return last N lines from session log."""
        lines = int(request.query.get('lines', '100'))
        lines = max(1, min(5000, lines))

        try:
            with open(LOG_FILE_PATH, 'r', encoding='utf-8') as f:
                all_lines = f.readlines()
            result = all_lines[-lines:]
            return web.json_response({'lines': [l.rstrip('\n') for l in result], 'total': len(all_lines)})
        except FileNotFoundError:
            return web.json_response({'lines': [], 'total': 0})

    async def _handle_routine(self, request: web.Request) -> web.Response:
        """Return current routine as JSON."""
        if not config.routine or len(config.routine) == 0:
            return web.json_response({'components': [], 'index': 0})

        components = []
        for i, component in enumerate(config.routine):
            components.append({
                'index': i,
                'type': type(component).__name__,
                'repr': str(component),
            })

        return web.json_response({
            'components': components,
            'index': config.routine.index,
            'name': getattr(config.routine, 'name', ''),
        })

    async def _handle_templates(self, request: web.Request) -> web.Response:
        """List all template files in assets/."""
        subdirectory = request.query.get('subdir', '')
        base = os.path.join('assets', subdirectory)
        if not os.path.isdir(base):
            return web.json_response({'error': f'Directory not found: {base}'}, status=404)

        templates = []
        for root, _, files in os.walk(base):
            for f in files:
                if f.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp')):
                    rel = os.path.relpath(os.path.join(root, f), 'assets')
                    templates.append(rel.replace('\\', '/'))

        templates.sort()
        return web.json_response({'templates': templates, 'count': len(templates)})

    async def _handle_get_config(self, request: web.Request) -> web.Response:
        """Read config values (credentials masked by default)."""
        data = {
            'debug_adjust': getattr(config, 'debug_adjust', False),
            'stage_fright': getattr(config, 'stage_fright', False),
            'current_preset': config.current_preset,
            'login_username': config.login_username,
            'login_username_saved': config.login_username_saved,
            'enable_auto_login': getattr(config, 'enable_auto_login', False),
            'has_password': bool(config.login_password),
            'has_pin': bool(config.pin),
            'has_otp_secret': bool(config.otp_secret),
        }
        return web.json_response(data)

    async def _handle_movement_state(self, request: web.Request) -> web.Response:
        """Return current movement state snapshot for real-time observation."""
        from src.common.movement_state import movement_state
        snapshot = movement_state.snapshot()
        # Include last completed result if not currently active
        if not snapshot['active'] and movement_state.last_result:
            snapshot['last_result'] = movement_state.last_result
        return web.json_response(snapshot)

    async def _handle_movement_stats(self, request: web.Request) -> web.Response:
        """Return session-level movement statistics."""
        from src.common.movement_state import movement_state
        return web.json_response(movement_state.session_stats())

    async def _handle_movement_history(self, request: web.Request) -> web.Response:
        """Return last N completed movements."""
        from src.common.movement_state import movement_state
        limit = int(request.query.get('limit', '50'))
        limit = max(1, min(200, limit))
        return web.json_response({'movements': movement_state.movement_history(limit)})

    async def _handle_movement_analysis(self, request: web.Request) -> web.Response:
        """Return per-type accuracy analysis and pattern detection."""
        from src.common.movement_state import movement_state
        return web.json_response(movement_state.movement_analysis())

    # ------------------------------------------------------------------
    # Preset handlers
    # ------------------------------------------------------------------
    async def _handle_get_presets(self, request: web.Request) -> web.Response:
        """Return all configured presets."""
        presets = {}
        for n in range(1, 5):
            presets[str(n)] = local_settings.get_preset(n)
        return web.json_response({
            'presets': presets,
            'current': config.current_preset,
            'available_command_books': local_settings.list_available_command_books(),
        })

    async def _handle_set_preset(self, request: web.Request) -> web.Response:
        """Update a preset configuration."""
        n = int(request.match_info['n'])
        if n < 1 or n > 4:
            return web.json_response({'error': 'Preset must be 1-4'}, status=400)

        body = await request.json()
        cmd_book = body.get('command_book', '')
        routine = body.get('routine', '')
        auto_ardent = body.get('auto_ardent', False)

        if cmd_book and routine:
            local_settings.set_preset(n, cmd_book, routine, auto_ardent)
        else:
            local_settings.set(f'presets.{n}', None)
        local_settings.save()

        return web.json_response({
            'ok': True,
            'preset': n,
            'data': local_settings.get_preset(n),
        })

    # ------------------------------------------------------------------
    # POST handlers
    # ------------------------------------------------------------------
    async def _handle_key(self, request: web.Request) -> web.Response:
        """Send key press via vkeys."""
        body = await request.json()
        key = body.get('key')
        if not key:
            return web.json_response({'error': 'Missing "key" parameter'}, status=400)

        count = int(body.get('count', 1))
        duration = float(body.get('duration', 0.05))

        from src.common.vkeys import operational_press
        try:
            operational_press(key, count, down_time=duration)
            return web.json_response({'ok': True, 'key': key, 'count': count})
        except Exception as e:
            return web.json_response({'error': str(e)}, status=500)

    async def _handle_click(self, request: web.Request) -> web.Response:
        """Send mouse click.

        Supports:
        - frame_coords: auto-translate frame coords to screen coords
        - method: 'interception' (default) or 'win32' (SetCursorPos + mouse_event)
        """
        body = await request.json()
        x = body.get('x')
        y = body.get('y')
        if x is None or y is None:
            return web.json_response({'error': 'Missing "x" or "y" parameter'}, status=400)

        x, y = int(x), int(y)

        # Convert frame coordinates to screen coordinates
        frame_coords = body.get('frame_coords', False)
        if frame_coords and config.capture and config.capture.window:
            w = config.capture.window
            x += w.get('left', 0)
            y += w.get('top', 0)

        button = body.get('button', 'left')
        clicks = int(body.get('clicks', 1))
        method = body.get('method', 'interception')

        try:
            if method == 'win32':
                _win32_click(x, y, button=button, clicks=clicks)
            else:
                from src.common.vkeys import operational_click
                operational_click((x, y), button=button, clicks=clicks)
            return web.json_response({
                'ok': True, 'x': x, 'y': y,
                'button': button, 'method': method,
                'frame_coords': frame_coords,
            })
        except Exception as e:
            return web.json_response({'error': str(e)}, status=500)

    async def _handle_move(self, request: web.Request) -> web.Response:
        """Move cursor to position."""
        body = await request.json()
        x = body.get('x')
        y = body.get('y')
        if x is None or y is None:
            return web.json_response({'error': 'Missing "x" or "y" parameter'}, status=400)

        from src.common.vkeys import mouse_move_to
        mouse_move_to(int(x), int(y))
        return web.json_response({'ok': True, 'x': x, 'y': y})

    async def _handle_focus(self, request: web.Request) -> web.Response:
        """Bring MapleStory window to foreground."""
        user32 = ctypes.windll.user32

        hwnd = user32.FindWindowW(None, 'MapleStory')
        if not hwnd:
            return web.json_response({'error': 'MapleStory window not found'}, status=404)

        user32.SetForegroundWindow(hwnd)
        return web.json_response({'ok': True, 'hwnd': hwnd})

    async def _handle_login(self, request: web.Request) -> web.Response:
        """Trigger the deterministic login_flow.

        Brings the game window to the foreground (so Interception clicks land
        on the game, not the funkytown GUI), then starts the login flow in a
        background thread via the Listener. Credentials/OTP/PIN are read from
        config (set via POST /config). Returns immediately; poll /status + /logs
        for progress.
        """
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, 'MapleStory')
        if not hwnd:
            return web.json_response({'error': 'MapleStory window not found'}, status=404)
        user32.SetForegroundWindow(hwnd)

        from src.modules.listener import Listener
        Listener.start_login()
        return web.json_response({'ok': True, 'started': True, 'hwnd': hwnd})

    async def _handle_create_template(self, request: web.Request) -> web.Response:
        """Crop region from current frame and save as template."""
        body = await request.json()
        name = body.get('name')
        x = body.get('x')
        y = body.get('y')
        w = body.get('w')
        h = body.get('h')

        if not all([name, x is not None, y is not None, w, h]):
            return web.json_response({'error': 'Missing parameters: name, x, y, w, h'}, status=400)

        frame = config.capture.frame if config.capture else None
        if frame is None:
            return web.json_response({'error': 'No frame available'}, status=503)

        x, y, w, h = int(x), int(y), int(w), int(h)
        fh, fw = frame.shape[:2]

        if x < 0 or y < 0 or x + w > fw or y + h > fh:
            return web.json_response({'error': f'Region out of bounds. Frame is {fw}x{fh}'}, status=400)

        crop = frame[y:y+h, x:x+w]

        # Convert to grayscale to match existing template convention
        grayscale = body.get('grayscale', True)
        if grayscale and len(crop.shape) == 3:
            crop = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)

        # Ensure subdirectories exist
        path = os.path.join('assets', name)
        os.makedirs(os.path.dirname(path), exist_ok=True)

        cv2.imwrite(path, crop)
        return web.json_response({'ok': True, 'path': path, 'size': [w, h]})

    async def _handle_match_template(self, request: web.Request) -> web.Response:
        """Test a template against current frame."""
        body = await request.json()
        template_name = body.get('template')
        if not template_name:
            return web.json_response({'error': 'Missing "template" parameter'}, status=400)

        threshold = float(body.get('threshold', 0.8))

        from src.common.templates import load_template
        template = load_template(template_name)
        if template is None:
            return web.json_response({'error': f'Template not found: {template_name}'}, status=404)

        frame = config.capture.frame if config.capture else None
        if frame is None:
            return web.json_response({'error': 'No frame available'}, status=503)

        matches = utils.multi_match(frame, template, threshold=threshold)
        return web.json_response({
            'matches': [{'x': int(m[0]), 'y': int(m[1])} for m in matches],
            'count': len(matches),
            'threshold': threshold,
        })

    async def _handle_toggle(self, request: web.Request) -> web.Response:
        """Toggle bot enabled/disabled."""
        if config.listener:
            config.listener.toggle_enabled()
            return web.json_response({'ok': True, 'state': config.state_manager.state.value})
        return web.json_response({'error': 'Listener not available'}, status=503)

    async def _handle_reload(self, request: web.Request) -> web.Response:
        """Reload current routine."""
        if config.listener:
            config.listener.reload_routine()
            return web.json_response({'ok': True})
        return web.json_response({'error': 'Listener not available'}, status=503)

    async def _handle_set_config(self, request: web.Request) -> web.Response:
        """Set config values. Supports debug flags, credentials, and preset."""
        body = await request.json()
        updated = {}

        if 'debug_adjust' in body:
            config.debug_adjust = bool(body['debug_adjust'])
            updated['debug_adjust'] = config.debug_adjust

        # Security settings — update both runtime config and persistent storage
        security_keys = {
            'login_username': 'login_username',
            'login_password': 'login_password',
            'login_username_saved': 'login_username_saved',
            'enable_auto_login': 'enable_auto_login',
            'pin': 'pin',
            'otp_secret': 'otp_secret',
        }
        security_changed = False
        for api_key, config_key in security_keys.items():
            if api_key in body:
                value = body[api_key]
                setattr(config, config_key, value)
                updated[api_key] = True if api_key in ('login_password', 'pin', 'otp_secret') else value
                security_changed = True

        if security_changed:
            self._persist_security_settings()

        # Preset tracking
        if 'current_preset' in body:
            preset = body['current_preset']
            if preset is None or (isinstance(preset, int) and 1 <= preset <= 4):
                config.save_preset(preset)
                updated['current_preset'] = preset

        return web.json_response({'ok': True, 'updated': updated})

    @staticmethod
    def _persist_security_settings():
        """Save current security config values to persistent storage."""
        try:
            from src.common.interfaces import Configurable
            import pickle

            path = os.path.join('.settings', 'security')
            data = {}
            if os.path.isfile(path):
                with open(path, 'rb') as f:
                    data = pickle.load(f)

            data['login_username'] = config.login_username
            data['login_password'] = config.login_password
            data['login_username_saved'] = config.login_username_saved
            data['enable_auto_login'] = getattr(config, 'enable_auto_login', False)
            data['pin'] = config.pin
            data['otp_secret'] = config.otp_secret

            os.makedirs('.settings', exist_ok=True)
            with open(path, 'wb') as f:
                pickle.dump(data, f)
            print('[API] Security settings persisted to disk')
        except Exception as e:
            print(f'[API] Failed to persist security settings: {e}')

    # ------------------------------------------------------------------
    # Game action handlers
    # ------------------------------------------------------------------
    async def _handle_run_action(self, request: web.Request) -> web.Response:
        """Run a game controller action. Actions are blocking (10-60s)."""
        body = await request.json()
        action = body.get('action')
        if not action:
            return web.json_response({'error': 'Missing "action" parameter'}, status=400)

        available = [
            'store_meso', 'store_pets', 'retrieve_pets',
            'swap_to_first', 'swap_to', 'swap_character',
            'start_dailies', 'complete_dailies', 'collect_union_coins',
            'travel_henesys', 'travel_to_bookmark',
            'ensure_ardent_closed', 'load_preset', 'reset_ardent_timer',
            'login',
        ]

        if action not in available:
            return web.json_response({
                'error': f'Unknown action: {action}',
                'available': available,
            }, status=400)

        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(
                None, lambda: self._execute_action(action, body))
            return web.json_response({'ok': True, 'action': action, 'result': result or {}})
        except Exception as e:
            return web.json_response({'error': str(e), 'action': action}, status=500)

    def _execute_action(self, action: str, body: dict) -> dict:
        """Execute a game controller action (runs in thread pool)."""
        if action == 'load_preset':
            return self._load_preset(body)

        if action == 'reset_ardent_timer':
            config.ardent.reset_timer()
            print('[API] Ardent timer reset - next visit in 30.5 minutes')
            return {'next_visit_in': config.ardent.ARDENT_INTERVAL}

        if action == 'login':
            return self._run_login()

        # Focus game window before any game controller action so key presses
        # (ESC, menu navigation, etc.) go to MapleStory, not the bot GUI.
        _focus_game_window()

        from src.game.storage import storage
        from src.game.scheduler import dailies
        from src.game.character_swap import character_swap
        from src.game import cash_shop as cash_shop_win
        from src.game import ardent as ardent_win
        from src.game.world_map import world_map
        from src.game.game_guide import game_guide

        # Actions that accept parameters from the request body
        if action == 'swap_to':
            preset = int(body.get('preset', 0))
            if preset < 1 or preset > 4:
                raise ValueError('preset must be 1-4')
            character_swap.swap_to(preset)
            return {}

        dispatch = {
            'store_meso': storage.store_meso,
            'store_pets': cash_shop_win.store_pets,
            'retrieve_pets': cash_shop_win.retrieve_pets,
            'swap_to_first': character_swap.swap_to_first,
            'swap_character': character_swap.swap_character,
            'start_dailies': dailies.start_dailies,
            'complete_dailies': dailies.complete_dailies,
            'collect_union_coins': dailies.collect_union_coins,
            'travel_henesys': game_guide.travel_henesys,
            'travel_to_bookmark': world_map.travel_to_bookmark,
            'ensure_ardent_closed': ardent_win.ensure_closed,
        }

        fn = dispatch[action]
        fn()
        return {}

    def _load_preset(self, body: dict) -> dict:
        """Load a character preset (command book + routine) from local settings."""
        preset = int(body.get('preset', 1))
        if preset < 1 or preset > 4:
            raise ValueError('Preset must be 1-4')

        if config.enabled:
            raise RuntimeError('Bot must be disabled before loading a preset')

        preset_data = local_settings.get_preset(preset)
        if not preset_data:
            raise ValueError(f'Preset {preset} not configured')

        cmd_book = preset_data.get('command_book', '')
        routine_name = preset_data.get('routine', '')
        auto_ardent_enabled = preset_data.get('auto_ardent', False)

        if not cmd_book:
            raise ValueError(f'Preset {preset} has no command_book configured')
        if not routine_name:
            raise ValueError(f'Preset {preset} has no routine configured')

        cmd_book_path = os.path.join(config.RESOURCES_DIR, 'command_books', f'{cmd_book}.py')
        if not os.path.exists(cmd_book_path):
            raise FileNotFoundError(f'Command book not found: {cmd_book_path}')

        routine_dir = os.path.join(config.RESOURCES_DIR, 'routines', cmd_book)
        routine_path = os.path.join(routine_dir, f'{routine_name}.csv')
        if not os.path.exists(routine_path):
            raise FileNotFoundError(f'Routine not found: {routine_path}')

        config.save_preset(preset)
        print(f'[API] Loading preset {preset}: cmd_book={cmd_book}, routine={routine_name}')

        config.bot.load_commands(cmd_book_path)
        config.routine.load(routine_path)

        # Update auto-ardent setting via GUI settings
        try:
            auto_change = config.gui.settings.auto
            auto_change.auto_change_settings.set('Auto-Ardent', auto_ardent_enabled)
            auto_change.auto_ardent.set(auto_ardent_enabled)
            if auto_ardent_enabled:
                auto_change.cc_checkbox.deselect()
            auto_change.auto_change_settings.save_config()
            print(f'[API] Set Auto-Ardent to {auto_ardent_enabled}')
        except Exception as e:
            print(f'[API] Could not update Auto-Ardent GUI setting: {e}')

        return {
            'preset': preset,
            'command_book': cmd_book,
            'routine': routine_name,
            'auto_ardent': auto_ardent_enabled,
        }

    def _run_login(self) -> dict:
        """Trigger the login flow (same as pressing F3)."""
        from src.modules.listener import Listener
        Listener.start_login()
        return {'started': True}

    # ------------------------------------------------------------------
    # File operation handlers
    # ------------------------------------------------------------------
    async def _handle_file_read(self, request: web.Request) -> web.Response:
        """Read a file from the project directory."""
        body = await request.json()
        rel_path = body.get('path')
        if not rel_path:
            return web.json_response({'error': 'Missing "path" parameter'}, status=400)

        try:
            abs_path = _safe_resolve(rel_path)
        except ValueError as e:
            return web.json_response({'error': str(e)}, status=403)

        if not os.path.isfile(abs_path):
            return web.json_response({'error': f'File not found: {rel_path}'}, status=404)

        size = os.path.getsize(abs_path)
        if size > MAX_FILE_READ_SIZE:
            return web.json_response(
                {'error': f'File too large ({size} bytes, max {MAX_FILE_READ_SIZE})'}, status=413)

        loop = asyncio.get_event_loop()
        content = await loop.run_in_executor(None, lambda: open(abs_path, 'r', encoding='utf-8', errors='replace').read())
        return web.json_response({'path': rel_path, 'content': content, 'size': size})

    async def _handle_file_write(self, request: web.Request) -> web.Response:
        """Write file content to the project directory."""
        body = await request.json()
        rel_path = body.get('path')
        content = body.get('content')
        if not rel_path or content is None:
            return web.json_response({'error': 'Missing "path" or "content"'}, status=400)

        try:
            abs_path = _safe_resolve(rel_path)
        except ValueError as e:
            return web.json_response({'error': str(e)}, status=403)

        create_dirs = body.get('create_dirs', True)

        def _write():
            parent = os.path.dirname(abs_path)
            if create_dirs:
                os.makedirs(parent, exist_ok=True)
            elif not os.path.isdir(parent):
                raise FileNotFoundError(f"Parent directory does not exist: {os.path.dirname(rel_path)}")
            with open(abs_path, 'w', encoding='utf-8', newline='') as f:
                f.write(content)
            return os.path.getsize(abs_path)

        loop = asyncio.get_event_loop()
        try:
            size = await loop.run_in_executor(None, _write)
        except FileNotFoundError as e:
            return web.json_response({'error': str(e)}, status=404)
        except Exception as e:
            return web.json_response({'error': str(e)}, status=500)

        return web.json_response({'ok': True, 'path': rel_path, 'size': size})

    async def _handle_file_list(self, request: web.Request) -> web.Response:
        """List files in a project subdirectory."""
        rel_path = request.query.get('path', '.')

        try:
            abs_path = _safe_resolve(rel_path) if rel_path != '.' else _PROJECT_ROOT
        except ValueError as e:
            return web.json_response({'error': str(e)}, status=403)

        if not os.path.isdir(abs_path):
            return web.json_response({'error': f'Not a directory: {rel_path}'}, status=404)

        pattern = request.query.get('pattern', '')

        def _list():
            entries = []
            for entry in os.scandir(abs_path):
                if entry.name in _BLOCKED_NAMES:
                    continue
                if pattern and not entry.is_dir():
                    suffix = pattern.lstrip('*')
                    if not entry.name.endswith(suffix):
                        continue
                entries.append({
                    'name': entry.name,
                    'is_dir': entry.is_dir(),
                    'size': entry.stat().st_size if entry.is_file() else 0,
                })
            entries.sort(key=lambda e: (not e['is_dir'], e['name']))
            return entries

        loop = asyncio.get_event_loop()
        entries = await loop.run_in_executor(None, _list)
        return web.json_response({'path': rel_path, 'entries': entries})

    # ------------------------------------------------------------------
    # Deploy operation handlers
    # ------------------------------------------------------------------
    DEPLOY_BACKUP_DIR = os.path.join(_PROJECT_ROOT, '.deploy_backup')

    async def _handle_deploy(self, request: web.Request) -> web.Response:
        """Accept a base64-encoded zip, validate, back up, and extract.

        Body: {"archive": "<base64 zip>", "validate": true, "restart": false}
        """
        body = await request.json()
        archive_b64 = body.get('archive')
        if not archive_b64:
            return web.json_response({'error': 'Missing "archive" parameter'}, status=400)

        validate = body.get('validate', True)
        restart = body.get('restart', False)

        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(
                None, lambda: self._execute_deploy(archive_b64, validate))
        except ValueError as e:
            return web.json_response({'error': str(e)}, status=400)
        except Exception as e:
            return web.json_response({'error': str(e)}, status=500)

        if restart:
            # Schedule restart after response is sent
            async def _delayed_restart():
                await asyncio.sleep(0.5)
                def _do_restart():
                    main_script = os.path.join(_PROJECT_ROOT, 'main.py')
                    subprocess.Popen([sys.executable, main_script], cwd=_PROJECT_ROOT)
                    time.sleep(1)
                    os._exit(0)
                threading.Thread(target=_do_restart, daemon=True).start()

            asyncio.ensure_future(_delayed_restart())
            result['restarting'] = True

        return web.json_response(result)

    @staticmethod
    def _execute_deploy(archive_b64: str, validate: bool) -> dict:
        """Decode, validate, back up, and extract a deploy archive.

        Returns manifest dict. Raises ValueError on validation failure.
        """
        # Decode base64 to bytes
        try:
            archive_bytes = base64.b64decode(archive_b64)
        except Exception as e:
            raise ValueError(f'Invalid base64 archive: {e}')

        # Open as zipfile
        try:
            zf = zipfile.ZipFile(io.BytesIO(archive_bytes))
        except zipfile.BadZipFile as e:
            raise ValueError(f'Invalid zip archive: {e}')

        # Validate all paths and collect file list
        manifest = []
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel_path = info.filename.replace('\\', '/')
            try:
                _safe_resolve(rel_path)
            except ValueError as e:
                raise ValueError(f'Blocked path "{rel_path}": {e}')
            manifest.append(rel_path)

        if not manifest:
            raise ValueError('Archive contains no files')

        # Syntax-check all .py files
        if validate:
            for rel_path in manifest:
                if rel_path.endswith('.py'):
                    source = zf.read(rel_path)
                    try:
                        compile(source, rel_path, 'exec')
                    except SyntaxError as e:
                        raise ValueError(
                            f'Syntax error in {rel_path} line {e.lineno}: {e.msg}')

        # Back up existing files that will be overwritten
        backup_dir = os.path.join(_PROJECT_ROOT, '.deploy_backup')
        if os.path.isdir(backup_dir):
            shutil.rmtree(backup_dir)
        backed_up = []
        for rel_path in manifest:
            abs_path = os.path.join(_PROJECT_ROOT, rel_path.replace('/', os.sep))
            if os.path.isfile(abs_path):
                backup_path = os.path.join(backup_dir, rel_path.replace('/', os.sep))
                os.makedirs(os.path.dirname(backup_path), exist_ok=True)
                shutil.copy2(abs_path, backup_path)
                backed_up.append(rel_path)

        # Extract files in-place
        for rel_path in manifest:
            data = zf.read(rel_path)
            abs_path = os.path.join(_PROJECT_ROOT, rel_path.replace('/', os.sep))
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, 'wb') as f:
                f.write(data)

        zf.close()

        # Write deploy info
        deploy_info = {
            'timestamp': time.time(),
            'files': manifest,
            'backed_up': backed_up,
            'file_count': len(manifest),
        }
        info_path = os.path.join(_PROJECT_ROOT, '.deploy_info.json')
        with open(info_path, 'w', encoding='utf-8') as f:
            json.dump(deploy_info, f, indent=2)

        print(f'[API] Deploy complete: {len(manifest)} files, {len(backed_up)} backed up')
        return {'ok': True, **deploy_info}

    async def _handle_version(self, request: web.Request) -> web.Response:
        """Return version from pyproject.toml and last deploy info."""
        from src.common.version import get_version, get_deploy_info
        return web.json_response({
            'version': get_version(),
            'deploy': get_deploy_info(),
        })

    # ------------------------------------------------------------------
    # System exec handler
    # ------------------------------------------------------------------
    async def _handle_exec(self, request: web.Request) -> web.Response:
        """Execute a shell command on the host machine."""
        body = await request.json()
        command = body.get('command')
        if not command:
            return web.json_response({'error': 'Missing "command" parameter'}, status=400)

        cwd = body.get('cwd', _PROJECT_ROOT)
        timeout = min(int(body.get('timeout', 30)), 120)

        def _run():
            return subprocess.run(
                command, shell=True,
                capture_output=True, text=True,
                cwd=cwd, timeout=timeout,
            )

        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(None, _run)
        except subprocess.TimeoutExpired:
            return web.json_response({'error': f'Command timed out after {timeout}s'}, status=504)

        return web.json_response({
            'ok': result.returncode == 0,
            'exit_code': result.returncode,
            'stdout': result.stdout,
            'stderr': result.stderr,
        })

    # ------------------------------------------------------------------
    # Bot restart handler
    # ------------------------------------------------------------------
    async def _handle_restart(self, request: web.Request) -> web.Response:
        """Gracefully restart the bot process."""
        body = await request.json() if request.content_length else {}
        reason = body.get('reason', 'API request')
        print(f'[API] Restart requested: {reason}')

        # Send response BEFORE restarting so the caller gets confirmation
        response = web.json_response({'ok': True, 'message': f'Restarting: {reason}'})
        await response.prepare(request)
        await response.write_eof()

        await asyncio.sleep(0.5)

        def _restart():
            main_script = os.path.join(_PROJECT_ROOT, 'main.py')
            print(f'[API] Starting new instance: {sys.executable} {main_script}')
            subprocess.Popen([sys.executable, main_script], cwd=_PROJECT_ROOT)
            time.sleep(1)
            os._exit(0)

        threading.Thread(target=_restart, daemon=True).start()
        return response

    # ------------------------------------------------------------------
    # WebSocket handler
    # ------------------------------------------------------------------
    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        """WebSocket endpoint for real-time event streaming."""
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self._ws_clients.add(ws)

        try:
            # Send initial status on connect
            await ws.send_json({
                'type': 'connected',
                'timestamp': time.time(),
                'data': {'state': config.state_manager.state.value},
            })

            async for msg in ws:
                # Client can send ping/pong or requests; we mainly stream events
                if msg.type == web.WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                        if data.get('type') == 'ping':
                            await ws.send_json({'type': 'pong', 'timestamp': time.time()})
                    except json.JSONDecodeError:
                        pass
        finally:
            self._ws_clients.discard(ws)

        return ws

    # ------------------------------------------------------------------
    # Event broadcasting
    # ------------------------------------------------------------------
    def broadcast_event(self, event_type: str, data: dict = None):
        """Queue an event for broadcast to all connected WebSocket clients.

        Thread-safe: can be called from any thread (bot, notifier, capture).
        """
        if not self._ws_clients or not self._loop:
            return

        event = {
            'type': event_type,
            'timestamp': time.time(),
            'data': data or {},
        }

        # Schedule the broadcast on the server's event loop
        asyncio.run_coroutine_threadsafe(self._broadcast(event), self._loop)

    async def _broadcast(self, event: dict):
        """Send event to all connected WebSocket clients."""
        dead = set()
        for ws in self._ws_clients:
            try:
                await ws.send_json(event)
            except Exception:
                dead.add(ws)
        self._ws_clients -= dead

    def broadcast_log(self, line: str):
        """Broadcast a log line to WebSocket clients. Thread-safe."""
        self.broadcast_event('log', {'line': line})

    def _on_state_change(self, new_state: BotState):
        """State listener callback — registered with BotStateManager."""
        self.broadcast_event('state_change', {'state': new_state.value})

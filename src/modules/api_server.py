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
import json
import os
import time
import threading
from typing import Optional, Set

import cv2
import numpy as np
from aiohttp import web

from src.common import config, utils
from src.common.bot_state import BotState

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 8377
MAX_WS_QUEUE = 256
POSITION_THROTTLE_SEC = 0.5  # Max 2 position events/sec
LOG_FILE_PATH = os.path.join('logs', 'session.log')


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

    async def _start_server(self):
        """Build the aiohttp app and run it."""
        app = web.Application()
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

        # POST endpoints
        app.router.add_post('/input/key', self._handle_key)
        app.router.add_post('/input/click', self._handle_click)
        app.router.add_post('/input/move', self._handle_move)
        app.router.add_post('/focus', self._handle_focus)
        app.router.add_post('/template/create', self._handle_create_template)
        app.router.add_post('/template/match', self._handle_match_template)
        app.router.add_post('/bot/toggle', self._handle_toggle)
        app.router.add_post('/bot/reload', self._handle_reload)
        app.router.add_post('/config', self._handle_set_config)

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

        data = {
            'state': state,
            'player_pos': list(config.player_pos),
            'enabled': config.enabled,
            'stage_fright': config.stage_fright,
            'routine': {
                'name': routine_name,
                'index': routine_index,
                'length': routine_length,
            },
            'capture_ready': config.capture.ready if config.capture else False,
            'current_preset': config.current_preset,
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
        if not config.capture or not hasattr(config.capture, 'minimap_display'):
            minimap = config.capture.minimap.get('minimap') if config.capture and config.capture.minimap else None
        else:
            minimap = getattr(config.capture, 'minimap_display', None)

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
        """Read config values."""
        data = {
            'debug_adjust': config.debug_adjust,
            'stage_fright': config.stage_fright,
        }
        return web.json_response(data)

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
        """Send mouse click."""
        body = await request.json()
        x = body.get('x')
        y = body.get('y')
        if x is None or y is None:
            return web.json_response({'error': 'Missing "x" or "y" parameter'}, status=400)

        button = body.get('button', 'left')
        clicks = int(body.get('clicks', 1))

        from src.common.vkeys import operational_click
        try:
            operational_click((int(x), int(y)), button=button, clicks=clicks)
            return web.json_response({'ok': True, 'x': x, 'y': y, 'button': button})
        except Exception as e:
            return web.json_response({'error': str(e)}, status=500)

    async def _handle_move(self, request: web.Request) -> web.Response:
        """Move cursor to position."""
        body = await request.json()
        x = body.get('x')
        y = body.get('y')
        if x is None or y is None:
            return web.json_response({'error': 'Missing "x" or "y" parameter'}, status=400)

        import interception
        interception.move_to(int(x), int(y))
        return web.json_response({'ok': True, 'x': x, 'y': y})

    async def _handle_focus(self, request: web.Request) -> web.Response:
        """Bring MapleStory window to foreground."""
        import ctypes
        user32 = ctypes.windll.user32

        hwnd = user32.FindWindowW(None, 'MapleStory')
        if not hwnd:
            return web.json_response({'error': 'MapleStory window not found'}, status=404)

        user32.SetForegroundWindow(hwnd)
        return web.json_response({'ok': True, 'hwnd': hwnd})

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
        """Set config values."""
        body = await request.json()
        updated = {}
        if 'debug_adjust' in body:
            config.debug_adjust = bool(body['debug_adjust'])
            updated['debug_adjust'] = config.debug_adjust
        return web.json_response({'ok': True, 'updated': updated})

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

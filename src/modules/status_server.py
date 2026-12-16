"""
Read-Only Status Server
========================

Minimal stdlib HTTP server for remote observation of the bot. Serves
GET-only endpoints — it cannot mutate bot state, inject input, or touch
the filesystem beyond reading the session log.

Endpoints:
    /status               Bot state, player position, routine info
    /screenshot           Current frame as JPEG (?region=x,y,w,h&quality=N)
    /minimap              Current minimap as PNG
    /logs                 Last N session log lines (?lines=N)
    /movement             Real-time movement state snapshot
    /movement/stats       Session movement statistics
    /movement/history     Last N completed movements (?limit=N)
    /movement/analysis    Per-type accuracy analysis
    /version              App version + git revision

Disable entirely with local settings key 'api_server.enabled': false.
"""

import base64
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

DEBUG_CONTENT_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.json': 'application/json',
                       '.jsonl': 'application/x-ndjson',
                       '.log': 'text/plain; charset=utf-8'}

import cv2

from src.common import config
from src.common.local_settings import local_settings
from src.modules.server_monitor import server_monitor

LOG_FILE_PATH = os.path.join('logs', 'session.log')
MAX_LOG_LINES = 5000
MAX_MEMORY_TOP = 50


class _StatusRequestHandler(BaseHTTPRequestHandler):
    """Routes GET requests to read-only handlers. All other methods are 405."""

    # Avoid per-request stderr spam in session.log
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        parsed = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        routes = {
            '/status': self._get_status,
            '/screenshot': self._get_screenshot,
            '/minimap': self._get_minimap,
            '/logs': self._get_logs,
            '/movement': self._get_movement,
            '/movement/stats': self._get_movement_stats,
            '/movement/history': self._get_movement_history,
            '/movement/analysis': self._get_movement_analysis,
            '/version': self._get_version,
            '/memory': self._get_memory,
            '/debug': self._get_debug,
            '/debug/file': self._get_debug_file,
        }
        handler = routes.get(parsed.path)
        if handler is None:
            self._send_json({'error': f'Not found: {parsed.path}'}, status=404)
            return
        try:
            handler(query)
        except Exception as e:
            self._send_json({'error': str(e)}, status=500)

    def _get_debug(self, query):
        """Saved debug screenshots and captcha recordings (read-only listing)."""
        from src.common import debug_shots
        self._send_json(debug_shots.listing())

    def _get_debug_file(self, query):
        """One file from the /debug listing: ?path=debug/<category>/<name>."""
        from src.common import debug_shots
        path = debug_shots.resolve(query.get('path', ''))
        if path is None:
            self._send_json({'error': 'Unknown or disallowed path'}, status=404)
            return
        with open(path, 'rb') as fh:
            body = fh.read()
        content_type = DEBUG_CONTENT_TYPES.get(os.path.splitext(path)[1], 'application/octet-stream')
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------
    # Response helpers
    # ------------------------------------------------------------------
    def _send_json(self, data, status=200):
        body = json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_image(self, buf, content_type, image_format, shape, query):
        """Send an encoded image as raw bytes, or base64 JSON if requested."""
        if query.get('format') == 'json':
            b64 = base64.b64encode(buf.tobytes()).decode('ascii')
            self._send_json({'image': b64, 'format': image_format,
                             'width': shape[1], 'height': shape[0]})
            return
        body = buf.tobytes()
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------
    # Endpoint handlers
    # ------------------------------------------------------------------
    def _get_status(self, query):
        state = config.state_manager.state.value if config.state_manager else 'unknown'
        routine_name = ''
        routine_index = 0
        routine_length = 0
        if config.routine:
            routine_name = getattr(config.routine, 'name', '')
            routine_index = getattr(config.routine, 'index', 0)
            routine_length = len(config.routine)

        window = None
        if config.capture and config.capture.window:
            w = config.capture.window
            window = {
                'left': w.get('left', 0),
                'top': w.get('top', 0),
                'width': w.get('width', 0),
                'height': w.get('height', 0),
            }

        # Read-only observability for the orchestrator: True once the daily meso
        # rotation has fully completed (all presets capped, parked). Set by the
        # notifier on config.consumables.meso_capped; guarded as consumables may
        # be None before the bot is running.
        daily_limit_reached = False
        if config.consumables is not None:
            daily_limit_reached = bool(config.consumables.meso_capped)

        # How long ago the notifier's watchers (death, Lie Detector, black screen)
        # last came round: more than a minute or two while farming means nobody looks.
        looked_at = getattr(config.notifier, 'looked_at', None)
        watchers_idle_s = None if looked_at is None else round(time.perf_counter() - looked_at, 1)

        self._send_json({
            'state': state,
            'watchers_idle_s': watchers_idle_s,
            'player_pos': list(config.player_pos),
            'enabled': config.enabled,
            'routine': {
                'name': routine_name,
                'index': routine_index,
                'length': routine_length,
            },
            'capture_ready': config.capture.ready if config.capture else False,
            'capture': dict(config.capture.stats.snapshot) if config.capture and hasattr(config.capture, 'stats') else {},
            'current_preset': config.current_preset,
            'daily_limit_reached': daily_limit_reached,
            'window': window,
            'server_online': server_monitor.server_online,
        })

    def _get_screenshot(self, query):
        frame = config.capture.frame if config.capture else None
        if frame is None:
            self._send_json({'error': 'No frame available'}, status=503)
            return
        # Copy before encoding — the capture thread reassigns/writes the
        # shared frame buffer concurrently.
        frame = frame.copy()

        region = query.get('region')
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
                self._send_json({'error': 'Invalid region format. Use x,y,w,h'}, status=400)
                return

        quality = max(1, min(100, int(query.get('quality', '80'))))
        _, buf = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
        self._send_image(buf, 'image/jpeg', 'jpeg', frame.shape, query)

    def _get_minimap(self, query):
        minimap = None
        if config.capture and config.capture.minimap:
            minimap = config.capture.minimap.get('minimap')
        if minimap is None:
            self._send_json({'error': 'No minimap available'}, status=503)
            return
        minimap = minimap.copy()
        _, buf = cv2.imencode('.png', minimap)
        self._send_image(buf, 'image/png', 'png', minimap.shape, query)

    def _get_logs(self, query):
        lines = max(1, min(MAX_LOG_LINES, int(query.get('lines', '100'))))
        try:
            with open(LOG_FILE_PATH, encoding='utf-8') as f:
                all_lines = f.readlines()
            result = all_lines[-lines:]
            self._send_json({'lines': [line.rstrip('\n') for line in result],
                             'total': len(all_lines)})
        except FileNotFoundError:
            self._send_json({'lines': [], 'total': 0})

    def _get_movement(self, query):
        from src.common.movement_state import movement_state
        snapshot = movement_state.snapshot()
        if not snapshot['active'] and movement_state.last_result:
            snapshot['last_result'] = movement_state.last_result
        self._send_json(snapshot)

    def _get_movement_stats(self, query):
        from src.common.movement_state import movement_state
        self._send_json(movement_state.session_stats())

    def _get_movement_history(self, query):
        from src.common.movement_state import movement_state
        limit = max(1, min(200, int(query.get('limit', '50'))))
        self._send_json({'movements': movement_state.movement_history(limit)})

    def _get_movement_analysis(self, query):
        from src.common.movement_state import movement_state
        self._send_json(movement_state.movement_analysis())

    def _get_memory(self, query):
        """This machine's memory and the programs holding most of it (?top=N, default 15)."""
        from src.common import sysinfo
        top = max(1, min(MAX_MEMORY_TOP, int(query.get('top', '15'))))
        self._send_json({'memory': sysinfo.memory_status(), 'processes': sysinfo.top_processes(top)})

    def _get_version(self, query):
        from src.common.version import get_build_stamp, get_git_revision, get_version
        build = get_build_stamp()
        self._send_json({
            'version': get_version(),
            # a deployed VM is not a git checkout: its commit is the build stamp's
            'revision': get_git_revision() or (build or {}).get('commit'),
            'build': build,
        })


class StatusServer:
    """Read-only HTTP status server on a daemon thread."""

    def __init__(self, host=None, port=None):
        self._host = host if host is not None else local_settings.get_api_host()
        self._port = port if port is not None else local_settings.get_api_port()
        self._server = None
        self._thread = None

    def start(self):
        """Start serving. Returns False if disabled or the bind fails."""
        if not local_settings.get('api_server.enabled', True):
            print('[Status] Status server disabled in settings')
            return False
        try:
            self._server = ThreadingHTTPServer(
                (self._host, self._port), _StatusRequestHandler)
            self._server.daemon_threads = True
        except OSError as e:
            print(f'[Status] Failed to bind {self._host}:{self._port}: {e}')
            return False
        self._thread = threading.Thread(target=self._server.serve_forever,
                                        daemon=True)
        self._thread.start()
        print(f'[Status] Read-only status server on http://{self._host}:{self._port}')
        return True

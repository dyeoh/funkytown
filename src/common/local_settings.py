"""
Local Settings — JSON-based configuration for funkytown.

Replaces .env file with a structured JSON config at .settings/config.json.
Supports dotted-key access (e.g., 'presets.1.command_book'), auto-migration
from .env on first run, and env var overrides for VM deployment.

Usage:
    from src.common.local_settings import local_settings

    book = local_settings.get('presets.1.command_book')
    local_settings.set('presets.1.command_book', 'kanna')
    local_settings.save()
"""

import json
import os
from typing import Any, Dict, Optional


SETTINGS_DIR = '.settings'
CONFIG_FILE = os.path.join(SETTINGS_DIR, 'config.json')

DEFAULT_CONFIG = {
    'presets': {
        '1': None,
        '2': None,
        '3': None,
        '4': None,
    },
    'notifications': {
        'sms_enabled': False,
        'twilio_account_sid': '',
        'twilio_auth_token': '',
        'twilio_from_number': '',
        'twilio_to_number': '',
        'char_name': '',
    },
    'rune_solver': {
        'base_url': 'http://127.0.0.1:8001',
    },
    'api_server': {
        'enabled': True,
        'host': '0.0.0.0',
        'port': 8377,
    },
    'updater': {
        'enabled': False,
        'interval_sec': 300,
        'auto_restart': False,
    },
}

# Preset schema for reference:
# {
#     'command_book': 'kanna',
#     'routine': 'lowerlevel3loot',
#     'auto_ardent': True,
# }


class LocalSettings:
    """JSON-based settings manager with dotted-key access.

    Reads from .settings/config.json. Falls back to defaults for missing keys.
    Env var overrides still work for FUNKYTOWN_API_HOST/PORT (VM deployment).
    """

    def __init__(self):
        self._config: Dict[str, Any] = {}
        self._loaded = False

    def load(self) -> None:
        """Load config from disk. Auto-migrates from .env if config.json missing."""
        if os.path.isfile(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                    self._config = json.load(f)
            except (json.JSONDecodeError, OSError) as e:
                print(f"[Settings] Failed to load {CONFIG_FILE}: {e}, using defaults")
                self._config = {}
        else:
            self._config = {}
            self._migrate_from_env()

        self._merge_defaults()
        self._loaded = True

    def save(self) -> None:
        """Persist current config to disk."""
        os.makedirs(SETTINGS_DIR, exist_ok=True)
        with open(CONFIG_FILE, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(self._config, f, indent=2)
            f.flush()
            os.fsync(f.fileno())

    def get(self, dotted_key: str, default: Any = None) -> Any:
        """Get a value by dotted key path (e.g., 'presets.1.command_book')."""
        if not self._loaded:
            self.load()
        keys = dotted_key.split('.')
        node = self._config
        for key in keys:
            if isinstance(node, dict) and key in node:
                node = node[key]
            else:
                return default
        return node

    def set(self, dotted_key: str, value: Any) -> None:
        """Set a value by dotted key path. Creates intermediate dicts as needed."""
        if not self._loaded:
            self.load()
        keys = dotted_key.split('.')
        node = self._config
        for key in keys[:-1]:
            if key not in node or not isinstance(node[key], dict):
                node[key] = {}
            node = node[key]
        node[keys[-1]] = value

    def get_preset(self, n: int) -> Optional[Dict[str, Any]]:
        """Get preset N (1-4). Returns None if not configured."""
        return self.get(f'presets.{n}')

    def set_preset(self, n: int, command_book: str, routine: str,
                   auto_ardent: bool = False) -> None:
        """Set preset N (1-4) with command book, routine, and auto-ardent flag."""
        self.set(f'presets.{n}', {
            'command_book': command_book,
            'routine': routine,
            'auto_ardent': auto_ardent,
        })

    def get_api_host(self) -> str:
        """Get API host with env var override for VM deployment."""
        return os.environ.get('FUNKYTOWN_API_HOST', self.get('api_server.host', '0.0.0.0'))

    def get_api_port(self) -> int:
        """Get API port with env var override for VM deployment."""
        env_port = os.environ.get('FUNKYTOWN_API_PORT')
        if env_port:
            return int(env_port)
        return int(self.get('api_server.port', 8377))

    def get_notification_config(self) -> Dict[str, Any]:
        """Get all notification settings as a dict."""
        return self.get('notifications', {})

    def get_rune_solver_url(self) -> str:
        """Get rune solver base URL."""
        return self.get('rune_solver.base_url', 'http://127.0.0.1:8001')

    def list_available_command_books(self) -> list:
        """Scan resources/command_books/ for available command book files."""
        cb_dir = os.path.join('resources', 'command_books')
        if not os.path.isdir(cb_dir):
            return []
        return sorted([
            f[:-3] for f in os.listdir(cb_dir)
            if f.endswith('.py') and not f.startswith('_')
        ])

    def list_available_routines(self, command_book: str) -> list:
        """List available routine CSV files for a given command book."""
        routine_dir = os.path.join('resources', 'routines', command_book)
        if not os.path.isdir(routine_dir):
            return []
        return sorted([
            f[:-4] for f in os.listdir(routine_dir)
            if f.endswith('.csv')
        ])

    def _merge_defaults(self) -> None:
        """Ensure all default keys exist without overwriting user values."""
        _deep_merge(DEFAULT_CONFIG, self._config)

    def _migrate_from_env(self) -> None:
        """One-time migration from .env file to config.json."""
        env_path = '.env'
        if not os.path.isfile(env_path):
            return

        print("[Settings] Migrating from .env to .settings/config.json...")

        # Parse .env manually (don't require python-dotenv)
        env_vars = {}
        try:
            with open(env_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    if '=' in line:
                        key, _, value = line.partition('=')
                        env_vars[key.strip()] = value.strip()
        except OSError:
            return

        # Migrate presets
        for n in range(1, 5):
            cmd_book = env_vars.get(f'CMD_BOOK_{n}', '')
            routine = env_vars.get(f'ROUTINE_{n}', '')
            auto_ardent = env_vars.get(f'AUTO_ARDENT_ENABLED_{n}', '').lower() in ('true', '1', 'yes', 'on')
            if cmd_book and routine:
                self._config.setdefault('presets', {})[str(n)] = {
                    'command_book': cmd_book,
                    'routine': routine,
                    'auto_ardent': auto_ardent,
                }

        # Migrate notifications
        notif = {}
        if env_vars.get('SMS_ENABLED', '').lower() == 'true':
            notif['sms_enabled'] = True
        if env_vars.get('TWILIO_ACCOUNT_SID'):
            notif['twilio_account_sid'] = env_vars['TWILIO_ACCOUNT_SID']
        if env_vars.get('TWILIO_AUTH_TOKEN'):
            notif['twilio_auth_token'] = env_vars['TWILIO_AUTH_TOKEN']
        if env_vars.get('TWILIO_FROM_NUMBER'):
            notif['twilio_from_number'] = env_vars['TWILIO_FROM_NUMBER']
        if env_vars.get('TWILIO_TO_NUMBER'):
            notif['twilio_to_number'] = env_vars['TWILIO_TO_NUMBER']
        if env_vars.get('CHAR_NAME'):
            notif['char_name'] = env_vars['CHAR_NAME']
        if notif:
            self._config['notifications'] = notif

        # Migrate rune solver
        if env_vars.get('RUNE_SOLVER_BASE_URL'):
            self._config.setdefault('rune_solver', {})['base_url'] = env_vars['RUNE_SOLVER_BASE_URL']

        # Migrate API server
        if env_vars.get('FUNKYTOWN_API_HOST'):
            self._config.setdefault('api_server', {})['host'] = env_vars['FUNKYTOWN_API_HOST']
        if env_vars.get('FUNKYTOWN_API_PORT'):
            self._config.setdefault('api_server', {})['port'] = int(env_vars['FUNKYTOWN_API_PORT'])

        self.save()
        print("[Settings] Migration complete. Config saved to .settings/config.json")


def _deep_merge(defaults: dict, target: dict) -> None:
    """Merge defaults into target without overwriting existing values."""
    for key, value in defaults.items():
        if key not in target:
            target[key] = value
        elif isinstance(value, dict) and isinstance(target[key], dict):
            _deep_merge(value, target[key])


# Singleton instance
local_settings = LocalSettings()

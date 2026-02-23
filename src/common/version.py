"""Shared version reader for pyproject.toml."""

import json
import os

_PROJECT_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
DEPLOY_INFO_PATH = os.path.join(_PROJECT_ROOT, '.deploy_info.json')


def get_version():
    """Read version from pyproject.toml."""
    try:
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib
        with open(os.path.join(_PROJECT_ROOT, 'pyproject.toml'), 'rb') as f:
            data = tomllib.load(f)
            return data.get('project', {}).get('version', '0.0.0')
    except Exception:
        return '0.0.0'


def get_deploy_info():
    """Read last deploy info from .deploy_info.json, or None if not deployed."""
    try:
        with open(DEPLOY_INFO_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None

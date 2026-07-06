"""Shared version reader for pyproject.toml."""

import os
import subprocess

_PROJECT_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
_GIT_TIMEOUT = 10

_git_revision_cache = None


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


def get_git_revision():
    """Return the short git SHA of the running checkout, or None. Cached."""
    global _git_revision_cache
    if _git_revision_cache is not None:
        return _git_revision_cache or None
    try:
        result = subprocess.run(
            ['git', 'rev-parse', '--short', 'HEAD'],
            cwd=_PROJECT_ROOT, capture_output=True, text=True,
            timeout=_GIT_TIMEOUT,
        )
        _git_revision_cache = result.stdout.strip() if result.returncode == 0 else ''
    except Exception:
        _git_revision_cache = ''
    return _git_revision_cache or None

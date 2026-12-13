"""Shared version reader: pyproject.toml, the git checkout, and the deploy's build stamp."""

import json
import os
import subprocess

_PROJECT_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), '..', '..'))
_GIT_TIMEOUT = 10
BUILD_STAMP = 'build_stamp.json'  # written into the bot folder by the deploy tool (ADR-0011)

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


def get_build_stamp(root=None):
    """What the deploy tool wrote about this installation, or None for a checkout that was not deployed.

    A game VM is not a git checkout, so the stamp is how it knows which commit it runs:
    version, commit, branch, dirty, deployed_at, lock_sha256, files, folders.
    """
    path = os.path.join(root or _PROJECT_ROOT, BUILD_STAMP)
    try:
        with open(path, encoding='utf-8-sig') as f:   # PowerShell writes a byte-order mark
            stamp = json.load(f)
    except (OSError, ValueError):
        return None
    return stamp if isinstance(stamp, dict) else None

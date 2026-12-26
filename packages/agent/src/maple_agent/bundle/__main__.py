"""The steps of a bundle's build that are Python's, for ``scripts/vm/Build-AgentBundle.ps1``.

python -m maple_agent.bundle assets --source <checkout>/assets --bundle <folder>
python -m maple_agent.bundle seal --bundle <folder> --project <checkout>/pyproject.toml --commit a5555fb1 ...
python -m maple_agent.bundle check --bundle <folder>
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from maple_contracts.common import BuildStamp
from maple_core.errors import SettingsError
from maple_core.settings import read_toml

from ..control.surface import utc_now
from ..folders import ASSETS
from .contents import copy_assets, needed_assets
from .manifest import BundleError, problems, seal


def main(argv: Sequence[str] | None = None, now: datetime | None = None) -> int:
    """Run one step. 0 when it went well."""
    args = _parser().parse_args(argv)
    try:
        said = _run(args, now or utc_now())
    except (BundleError, SettingsError, OSError) as exc:
        sys.stderr.write(f"{exc}\n")
        return 1
    sys.stdout.write(f"{said}\n")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m maple_agent.bundle", description="Build and check a bundle.")
    steps = parser.add_subparsers(dest="step", required=True)
    assets = steps.add_parser("assets", help="copy the assets a watch-only agent reads")
    assets.add_argument("--source", type=Path, required=True, help="the checkout's assets folder")
    sealing = steps.add_parser("seal", help="write the manifest and the build stamp")
    sealing.add_argument("--project", type=Path, required=True, help="the pyproject.toml whose version it has")
    sealing.add_argument("--commit", required=True)
    sealing.add_argument("--branch")
    sealing.add_argument("--dirty", action="store_true", help="the checkout had changes that are in no commit")
    sealing.add_argument("--lock-sha256")
    check = steps.add_parser("check", help="compare the bundle with its manifest")
    for step in (assets, sealing, check):
        step.add_argument("--bundle", type=Path, required=True)
    return parser


def _version_of(project: Path) -> str:
    version = read_toml(project).get("project", {}).get("version")
    if not isinstance(version, str) or not version:
        raise BundleError(f"{project.name} names no version of the project")
    return version


def _run(args: argparse.Namespace, now: datetime) -> str:
    bundle: Path = args.bundle
    if args.step == "assets":
        return f"{len(copy_assets(args.source, bundle / ASSETS))} asset files"
    if args.step == "seal":
        stamp = BuildStamp(
            version=_version_of(args.project),
            commit=args.commit,
            branch=args.branch,
            dirty=args.dirty,
            built_at=now,
            lock_sha256=args.lock_sha256,
        )
        return f"sealed {stamp.version} @ {stamp.commit}, manifest {seal(bundle, stamp).manifest_sha256}"
    wrong = problems(bundle)
    if wrong:
        raise BundleError("\n".join(wrong))
    return f"the bundle is as it was built, with {len(needed_assets(bundle / ASSETS))} asset files in place"


if __name__ == "__main__":
    raise SystemExit(main())

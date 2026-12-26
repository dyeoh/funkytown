"""The bundle: the self-contained folder an agent is delivered in (ADR-0011).

``manifest`` lists its files with their hashes, writes its build stamp and checks both.
``contents`` says which assets a watch-only agent reads. ``python -m maple_agent.bundle`` is the
command line that ``scripts/vm/Build-AgentBundle.ps1`` uses.
"""

from .contents import copy_assets, needed_assets
from .manifest import BundleError, problems, read_sealed, seal

__all__ = ["BundleError", "copy_assets", "needed_assets", "problems", "read_sealed", "seal"]

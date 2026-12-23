"""The maple bot runtime (ported from legacy funkytown subsystem by subsystem).

Subpackages:
    api       the local API: the control surface over HTTP (LocalApi, ADR-0007), standard library only
    control   commands in, snapshots and events out (ControlSurface, ADR-0007); no network code
    movement  closed-loop walking on the minimap (HorizontalWalker) and its physics fake
"""

__version__ = "0.1.0"

"""Trial of the monorepo's closed-loop walker inside the legacy bot.

``timing``, ``errors``, ``types`` and ``walker`` are vendored copies from
the monorepo (maple_core / maple_agent.movement); ``legacy`` adapts them to
legacy capture and keys. Off unless ``movement.closed_loop_walker`` is true
in .settings/config.json or FUNKYTOWN_WALKER=closed_loop is set.
"""

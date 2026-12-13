"""Wire contracts shared by every maple package.

Only pydantic models and enums live here: no I/O, no runtime behaviour.
Each API family is versioned by module (``api.v1``, ``solver.v1``); a
breaking change means a new ``v2`` module and a major version bump of this
package (ADR-0011). Additive, backwards-compatible fields are minor bumps.
"""

__version__ = "0.1.0"

"""The filter tracker's image cues: an adapter over maple_solver.figure.cues (ADR-0009).

It keeps the names legacy callers use. The constants are the package's: changing one here changes nothing.
"""

from maple_solver.figure.cues import (
    ANGLE_STEP, MIN_FILL, MIN_RIM, N_IN, N_RIM, RING_OUT, THIN_DEPTH, THIN_RING, DiscSampler, Maps, Sampler,
    cues, difference,
)

__all__ = ['ANGLE_STEP', 'MIN_FILL', 'MIN_RIM', 'N_IN', 'N_RIM', 'RING_OUT', 'THIN_DEPTH', 'THIN_RING', 'DiscSampler',
           'Maps', 'Sampler', 'cues', 'difference']

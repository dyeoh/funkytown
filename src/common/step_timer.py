"""Log how long a flow step took: ``with timed('Login: OTP'): ...`` -> ``[Timing] Login: OTP: 1.23 s``.

Used by the login flow and the Ardent visit, where the VMs run seconds slower
than the code's own waits suggest; the per-step lines show where.
"""

import time
from contextlib import contextmanager


@contextmanager
def timed(label: str):
    """Print the elapsed perf_counter time of the block, also when it raises."""
    started = time.perf_counter()
    try:
        yield
    finally:
        print(f'[Timing] {label}: {time.perf_counter() - started:.2f} s')

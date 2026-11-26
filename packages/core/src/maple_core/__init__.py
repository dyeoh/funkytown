"""Runtime foundations shared by the maple agent, solver and orchestrator.

Modules:
    timing    Deadline, AbortToken, interruptible sleep/wait (no raw time.sleep)
    bus       typed in-process event bus with bounded, drop-on-full subscribers
    fsm       explicit transition-table state machine
    settings  layered typed settings: defaults < TOML < env < CLI
    secrets   SecretRef resolution (Credential Manager, DPAPI, env)
    logging   structlog setup + ring buffer for /v1/logs
    errors    shared exception hierarchy
"""

__version__ = "0.1.0"

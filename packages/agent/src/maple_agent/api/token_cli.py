"""The API token on a machine without a UI, for a person at that machine.

    python -m maple_agent.api.token_cli fingerprint --data-dir <the agent's data folder>
    python -m maple_agent.api.token_cli new --data-dir ...     # replaces the token, and prints the new one
    python -m maple_agent.api.token_cli show --data-dir ...    # prints the token

Run it as the Windows user the agent runs as: nobody else can read the agent's secrets. It logs nothing.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from maple_core.secrets import SecretResolver, default_resolver, is_secret_ref

from .settings import TOKEN_REF
from .tokens import fingerprint, new_token, usable

VERBS = ("fingerprint", "new", "show")


def run(verb: str, secrets: SecretResolver, ref: str) -> str | None:
    """What to print for ``verb``; None when there is no token yet, which only ``new`` changes."""
    if verb == "new":
        return new_token(secrets, ref)
    token = secrets.find(ref)
    if token is None:
        return None
    return token if verb == "show" else fingerprint(usable(token))


def main(argv: Sequence[str] | None = None, resolver: Callable[[Path], SecretResolver] = default_resolver) -> int:
    """Run the command line; 0 when it did what was asked."""
    parser = argparse.ArgumentParser(prog="python -m maple_agent.api.token_cli", description="The local API's token.")
    parser.add_argument("verb", choices=VERBS)
    parser.add_argument("--data-dir", type=Path, required=True, help="the agent's data folder, which holds its secrets")
    parser.add_argument("--ref", default=TOKEN_REF, help="the setting api.token, when it is not the default")
    args = parser.parse_args(argv)
    if not args.data_dir.is_dir():
        parser.error("--data-dir: there is no such folder")
    if not is_secret_ref(args.ref):
        parser.error("--ref: a secret reference is needed, such as dpapi:agent_api_token")
    try:
        said = run(args.verb, resolver(args.data_dir), args.ref)
    except Exception as exc:  # noqa: BLE001 (a store fails in its own ways; its text may hold a part of the secret)
        print(f"the token could not be read or stored: {type(exc).__name__}", file=sys.stderr)  # noqa: T201 (a console command)
        return 1
    if said is None:
        print("there is no token yet: the agent makes one when it starts", file=sys.stderr)  # noqa: T201 (a console command)
        return 1
    print(said)  # noqa: T201 (a console command; the person at this console asked for it)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

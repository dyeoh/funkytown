"""The API token on a machine without a UI, for a person at that machine.

    python -m maple_agent.api.token_cli fingerprint
    python -m maple_agent.api.token_cli new     # replaces the token, and prints the new one
    python -m maple_agent.api.token_cli show    # prints the token

It looks in the agent's own data folder (``maple_agent.folders``) unless ``--data-dir`` names another.
Run it as the Windows user the agent runs as: nobody else can read the agent's secrets. It logs nothing.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import NoReturn

from maple_core.errors import SettingsError
from maple_core.secrets import SecretResolver, default_resolver, is_secret_ref

from ..folders import DATA_DIR_OPTION, DATA_DIR_VARIABLE, data_folder
from .settings import TOKEN_REF
from .tokens import NOT_STORED, UNREADABLE, UNUSABLE, TokenError, fingerprint, new_token, read_token

VERBS = ("fingerprint", "new", "show")
WRONG_USAGE = 2
MEANINGS: Mapping[str, str] = MappingProxyType(
    {
        NOT_STORED: "the new token could not be stored",
        UNREADABLE: "the stored token cannot be read (is this the agent's Windows user?); `new` replaces it",
        UNUSABLE: "what is stored is no usable token, and is not shown; `new` replaces it",
    }
)
NOT_THERE: Mapping[str, str] = MappingProxyType(
    {
        DATA_DIR_OPTION: f"{DATA_DIR_OPTION}: there is no such folder",
        DATA_DIR_VARIABLE: f"the variable {DATA_DIR_VARIABLE} names a folder that is not there",
    }
)


class Parser(argparse.ArgumentParser):
    """Refuses a wrong command line without repeating any of it: somebody may have pasted the token there."""

    def error(self, message: str) -> NoReturn:  # noqa: ARG002 (it quotes what was typed)
        """Say how the command is used, and leave."""
        self.refuse("this is not how the command is used (what was typed is not repeated: it may hold a token)")

    def refuse(self, why: str) -> NoReturn:
        """Leave with ``why``, which quotes nothing."""
        self.print_usage(sys.stderr)
        self.exit(WRONG_USAGE, f"{why}\n")


def run(verb: str, secrets: SecretResolver, ref: str) -> str | None:
    """What to print for ``verb``; None when there is no token yet, which only ``new`` changes."""
    if verb == "new":
        return new_token(secrets, ref)
    token = read_token(secrets, ref)
    if token is None or verb == "show":
        return token
    return fingerprint(token)


def main(argv: Sequence[str] | None = None, resolver: Callable[[Path], SecretResolver] = default_resolver) -> int:
    """Run the command line; 0 when it did what was asked."""
    parser = Parser(prog="python -m maple_agent.api.token_cli", description="The local API's token.")
    parser.add_argument("verb", choices=VERBS)
    parser.add_argument("--data-dir", type=Path, help="the agent's data folder, when it is not the default")
    parser.add_argument("--ref", default=TOKEN_REF, help="the setting api.token, when it is not the default")
    args = parser.parse_args(argv)
    try:
        folder = data_folder(args.data_dir)
    except SettingsError:
        parser.refuse("--data-dir is needed: this machine has no default for it")
    if not folder.root.is_dir():
        parser.refuse(NOT_THERE.get(folder.named_by, "the agent has not run here yet: it has no data folder"))
    if not is_secret_ref(args.ref):
        parser.refuse("--ref: a secret reference is needed, such as dpapi:agent_api_token")
    try:
        said = run(args.verb, resolver(folder.root), args.ref)
    except TokenError as exc:
        print(f"{MEANINGS[exc.reason]} ({exc.detail})", file=sys.stderr)  # noqa: T201 (a console command)
        return 1
    if said is None:
        print("there is no token yet: the agent makes one when it starts", file=sys.stderr)  # noqa: T201 (a console command)
        return 1
    print(said)  # noqa: T201 (a console command; the person at this console asked for it)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""The commands the agent takes: those of a whole bot that make sense while it only watches.

``start``, ``reload`` and ``restart`` are refused before they are queued, each with its reason. No
setting can be changed by a command, ``watch_only`` least of all: there is no handler for one.
"""

from __future__ import annotations

from types import MappingProxyType

from maple_contracts.api.v1 import BotCommand, BotRequest, BotState

from ..control import CommandContext, CommandFailedError, CommandHandler, CommandRefusedError, Done
from .states import HELD, StateKeeper
from .stop import StopRequest
from .world import WorldModel

NOT_YET = MappingProxyType(
    {
        BotCommand.START: "there is nothing to start yet: this agent watches and does not farm",
        BotCommand.RELOAD: "there is nothing to reload yet: this agent has no routine and no command book",
        BotCommand.RESTART: "this agent cannot start itself again: stop it, and start it on its machine",
    }
)


class BotCommands:
    """Runs ``bot`` commands, on the bot thread."""

    def __init__(self, state: StateKeeper, world: WorldModel, stop: StopRequest) -> None:
        self._state = state
        self._world = world
        self._stop = stop

    def handler(self) -> CommandHandler[BotRequest]:
        """For the ``CommandRegistry``."""
        return CommandHandler(BotRequest, self.run, self.check)

    @staticmethod
    def check(request: BotRequest) -> None:
        """Refuse what this agent has nothing for. On the sender's thread: it looks at no state."""
        reason = NOT_YET.get(request.command)
        if reason is not None:
            raise CommandRefusedError(reason)

    def run(self, request: BotRequest, _context: CommandContext) -> Done:
        """Carry the command out. One that asks for what already is so succeeds and says so."""
        if request.command is BotCommand.STOP:
            self._stop.ask("command")
            return Done("the agent is stopping")
        if request.command is BotCommand.PAUSE:
            return self._pause()
        if request.command is BotCommand.RESUME:
            return self._resume()
        raise CommandFailedError(f"nothing carries out {request.command.value!r}")  # a kind this version does not know

    def _pause(self) -> Done:
        before = self._state.now
        if not self._state.pause():
            raise CommandFailedError(f"it cannot be paused while its state is {before.value!r}: resume it first")
        return Done("it was paused already" if before is BotState.PAUSED else None)

    def _resume(self) -> Done:
        before = self._state.now
        if before not in HELD:
            return Done("it was not paused")
        self._state.resume(self._world.seen)
        if self._state.now is BotState.PAUSED:
            return Done("the error is cleared; it was paused before and still is")
        return Done()

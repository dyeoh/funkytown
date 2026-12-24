"""The commands the agent takes: those of a whole bot that make sense while it only watches.

``start``, ``reload`` and ``restart`` are refused before they are queued, each with its reason. No
setting can be changed by a command, ``watch_only`` least of all: there is no handler for one.
"""

from __future__ import annotations

from types import MappingProxyType

from maple_contracts.api.v1 import BotCommand, BotRequest, BotState
from maple_core.fsm import StateMachine

from ..control import CommandContext, CommandFailedError, CommandHandler, CommandRefusedError, Done
from .states import Trigger
from .stop import StopRequest

NOT_YET = MappingProxyType(
    {
        BotCommand.START: "there is nothing to start yet: this agent watches and does not farm",
        BotCommand.RELOAD: "there is nothing to reload yet: this agent has no routine and no command book",
        BotCommand.RESTART: "this agent cannot start itself again: stop it, and start it on its machine",
    }
)


class BotCommands:
    """Runs ``bot`` commands, on the bot thread."""

    def __init__(self, fsm: StateMachine[BotState], stop: StopRequest) -> None:
        self._fsm = fsm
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
        if self._fsm.state is BotState.PAUSED:
            return Done("it was paused already")
        if not self._fsm.can_fire(Trigger.PAUSE):
            raise CommandFailedError(f"it cannot be paused while its state is {self._fsm.state.value!r}")
        self._fsm.fire(Trigger.PAUSE)
        return Done()

    def _resume(self) -> Done:
        if not self._fsm.can_fire(Trigger.RESUME):
            return Done("it was not paused")
        self._fsm.fire(Trigger.RESUME)
        return Done()

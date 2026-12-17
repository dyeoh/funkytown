"""Shared command-book module introspection.

Used by both the runtime loader (CommandBook.load_commands) and
scripts/validate_command_books.py, which previously reimplemented this
exact structural-check logic independently (import + reload, Key class
presence, command registration via inspect.getmembers, Buff/Move/Adjust/step
requirements) — any change to what a command book must provide had to be
mirrored by hand in both places or they'd silently drift out of sync.

This module only covers "given an already-imported module, what does it
provide" — the import step itself (and what to do with the result: apply
side effects vs. just report pass/fail) stays with each caller, since that
part genuinely differs between the loader and the validator.
"""

import inspect
from dataclasses import dataclass, field

from src.command_book.constants import ADJUST_COMMAND, MOVE_COMMAND, REQUIRED_COMMAND
from src.routine import components


@dataclass
class CommandBookIntrospection:
    """What a command book module provides, as discovered by introspection."""

    registered_commands: dict = field(default_factory=dict)  # lowercase name -> Command subclass
    has_key_class: bool = False
    key_defaults: dict = field(default_factory=dict)  # Key class attrs (name -> default keybind)
    step_function: object = None  # the module's step function, if any
    has_step: bool = False
    has_buff: bool = False
    has_movement: bool = False  # both Move and Adjust registered

    @property
    def is_loadable(self) -> bool:
        """Whether this module satisfies the minimum contract a command
        book must provide: a Buff command, plus either a step function or
        both Move and Adjust commands."""
        return self.has_buff and (self.has_step or self.has_movement)


def introspect_command_book(module) -> CommandBookIntrospection:
    """Introspect an already-imported command book module.

    Registers the built-in Wait/Walk/Fall/PressUp commands, plus base Move/Adjust
    as a fallback, alongside whatever the module itself defines. The
    Move/Adjust fallback matters in practice: no command book in this repo
    currently defines its own top-level `Move` class (they rely on
    step()-based movement + a custom `Adjust` subclass), so
    command_book['move'] must resolve to the base components.Move or every
    step()-only book's movement breaks at runtime.
    """
    module_commands = {}
    for name, command in inspect.getmembers(module, inspect.isclass):
        if issubclass(command, components.Command):
            module_commands[name.lower()] = command

    # has_movement reflects whether the BOOK ITSELF defines Move/Adjust —
    # computed before the base-class fallback below, since that fallback
    # would otherwise make this trivially always true.
    has_movement = MOVE_COMMAND in module_commands and ADJUST_COMMAND in module_commands

    registered_commands = {
        c.__name__.lower(): c
        for c in (components.Wait, components.Walk, components.Fall, components.PressUp,
                  components.Move, components.Adjust)
    }
    registered_commands.update(module_commands)

    has_key_class = hasattr(module, 'Key')
    key_defaults = {}
    if has_key_class:
        key_defaults = {
            key: value for key, value in module.Key.__dict__.items()
            if not (key.startswith('__') and key.endswith('__'))
        }

    step_function = None
    for name, func in inspect.getmembers(module, inspect.isfunction):
        if name.lower() == 'step':
            step_function = func
            break
    has_step = step_function is not None

    # has_buff reflects the book's own definition too — Buff has no
    # base-class fallback (a missing Buff is a hard error, not a default).
    has_buff = REQUIRED_COMMAND in module_commands

    return CommandBookIntrospection(
        registered_commands=registered_commands,
        has_key_class=has_key_class,
        key_defaults=key_defaults,
        step_function=step_function,
        has_step=has_step,
        has_buff=has_buff,
        has_movement=has_movement,
    )

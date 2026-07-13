"""Shared command-name constants.

The strings 'buff'/'move'/'adjust' (the lowercased Command subclass names
every command book must provide) were previously retyped as literals across
command_book.py, components.py, bot.py, and movement_state.py with no single
source of truth.
"""

REQUIRED_COMMAND = 'buff'
MOVE_COMMAND = 'move'
ADJUST_COMMAND = 'adjust'

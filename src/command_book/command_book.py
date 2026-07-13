import importlib
import os
import traceback
from os.path import basename, splitext

from src.command_book.constants import REQUIRED_COMMAND
from src.command_book.introspection import introspect_command_book
from src.common import config, utils
from src.common.interfaces import Configurable
from src.common.vkeys import clear_mobbing_keys
from src.routine import components

CB_KEYBINDING_DIR = os.path.join('resources', 'keybindings')

# Command books are trusted local Python files, imported and executed with
# full process privileges on every load/reload (see load_commands() below).
# There is no sandboxing, allowlisting, or static analysis of a book's
# contents before import — this is equivalent to running arbitrary code if
# a shared/downloaded command book is ever placed in resources/command_books/
# and loaded. Accepted for a single-user local tool where the user controls
# their own filesystem; would need real sandboxing before command books are
# ever fetched from a remote/untrusted source.


class CommandBook(Configurable):
    def __init__(self, file):
        self.name = splitext(basename(file))[0]
        self.buff = components.Buff()
        self.mobbing_keys = []
        self.DEFAULT_CONFIG = {}
        result = self.load_commands(file)
        if result is None:
            raise ValueError(f"Invalid command book at '{file}'")
        self.dict, self.module = result
        super().__init__(self.name, directory=CB_KEYBINDING_DIR)

    def load_commands(self, file):
        """Import FILE as this command book's module and apply it.

        Two-step: _import_and_introspect() answers "can this module load and
        what does it provide" with no side effects; on success, the results
        are applied here (this class's own state, the module-level
        components.step global, mobbing keys, GUI notifications, clearing
        the current routine).
        """
        utils.print_separator()
        print(f"[~] Loading command book '{basename(file)}':")

        ext = splitext(file)[1]
        if ext != '.py':
            print(f" !  '{ext}' is not a supported file extension.")
            return None

        introspection = self._import_and_introspect(file)
        if introspection is None:
            return None

        if not introspection.has_key_class:
            print(f" !  Error loading command book '{self.name}', keymap class 'Key' is missing")
            return None
        if not introspection.has_buff:
            print(f" !  Error: Must implement required command '{REQUIRED_COMMAND}'.")
        if not introspection.has_step and not introspection.has_movement:
            print(" !  Error: Must either implement both 'Move' and 'Adjust' commands, "
                  "or the function 'step'")
        if not introspection.is_loadable:
            print(f" !  Command book '{self.name}' was not loaded")
            return None

        return self._apply(file, introspection)

    def _import_and_introspect(self, file):
        """Import (or reload) the command book module and introspect it.
        Returns None (printing the traceback) if the import itself fails."""
        target = '.'.join(['resources', 'command_books', self.name])
        try:
            module = importlib.import_module(target)
            module = importlib.reload(module)
        except ImportError:
            print(' !  Errors during compilation:\n')
            for line in traceback.format_exc().split('\n'):
                line = line.rstrip()
                if line:
                    print(' ' * 4 + line)
            print(f"\n !  Command book '{self.name}' was not loaded")
            return None

        introspection = introspect_command_book(module)
        introspection.module = module
        return introspection

    def _apply(self, file, introspection):
        """Apply a successfully-introspected module's effects: this
        instance's state, the shared components.step global, mobbing keys,
        GUI notifications, and clearing the current routine (a routine's
        commands are command-book-specific, so switching/reloading the
        command book invalidates whatever routine was loaded)."""
        module = introspection.module
        self.DEFAULT_CONFIG = introspection.key_defaults
        self.buff = introspection.registered_commands[REQUIRED_COMMAND]()
        if introspection.has_step:
            components.step = introspection.step_function

        clear_mobbing_keys()
        self.mobbing_keys = getattr(module, 'MOBBING_KEYS', [])
        if self.mobbing_keys:
            print(f" ~  Mobbing keys registered: {self.mobbing_keys}")

        config.gui.menu.file.enable_routine_state()
        config.gui.view.status.set_cb(basename(file))
        config.routine.clear()
        print(f" ~  Successfully loaded command book '{self.name}'")
        return introspection.registered_commands, module

    def __getitem__(self, item):
        return self.dict[item]

    def __contains__(self, item):
        return item in self.dict

    def load_config(self):
        super().load_config()
        self._set_keybinds()

    def save_config(self):
        self._set_keybinds()
        super().save_config()

    def _set_keybinds(self):
        for k, v in self.config.items():
            setattr(self.module.Key, k, v)

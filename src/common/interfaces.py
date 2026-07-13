import json
import os


class Configurable:
    """Persists a flat {str: primitive} config dict as JSON.

    Was pickle-based until this was flagged in a security audit: pickle.load
    executes arbitrary code as a side effect of deserialization, before any
    except clause can catch it — a strictly more dangerous format than JSON
    for data that's always just primitives (see DEFAULT_CONFIG). Old
    pickle-format files are deliberately NOT read as pickle during migration
    (that would reintroduce the exact risk being removed) — they're treated
    like any other unreadable file: fall back to defaults, then overwrite
    with a fresh JSON file.
    """

    TARGET = 'default_configurable'
    DIRECTORY = '.settings'
    DEFAULT_CONFIG = {          # Must be overridden by subclass
        'Default configuration': 'None'
    }

    def __init__(self, target, directory='.settings'):
        assert self.DEFAULT_CONFIG != Configurable.DEFAULT_CONFIG, 'Must override Configurable.DEFAULT_CONFIG'
        self.TARGET = target
        self.DIRECTORY = directory
        self.config = self.DEFAULT_CONFIG.copy()        # Shallow copy, should only contain primitives
        self.load_config()

    def load_config(self):
        path = os.path.join(self.DIRECTORY, self.TARGET)
        if os.path.isfile(path):
            try:
                with open(path, 'r', encoding='utf-8') as file:
                    loaded = json.load(file)
                    if not isinstance(loaded, dict):
                        raise ValueError('config file did not contain a JSON object')
                    # Use DEFAULT_CONFIG value as fallback for missing keys
                    self.config = {
                        key: loaded.get(key, self.DEFAULT_CONFIG[key])
                        for key in self.DEFAULT_CONFIG
                    }
                    # Save config if new keys were added (keeps config file in sync)
                    if set(loaded.keys()) != set(self.DEFAULT_CONFIG.keys()):
                        self.save_config()
            except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
                # Empty/corrupted file, or a pre-migration pickle file —
                # never attempted to unpickle it, just treat as unreadable.
                print(f"Warning: Config file {path} is empty or corrupted, using defaults")
                self.save_config()
        else:
            self.save_config()

    def save_config(self):
        path = os.path.join(self.DIRECTORY, self.TARGET)
        if not os.path.exists(self.DIRECTORY):
            os.makedirs(self.DIRECTORY)
        with open(path, 'w', encoding='utf-8') as file:
            json.dump(self.config, file, indent=2)
            file.flush()
            os.fsync(file.fileno())  # Force write to disk (important for VMs)

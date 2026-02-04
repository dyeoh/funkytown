import os
import pickle


class Configurable:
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
                with open(path, 'rb') as file:
                    loaded = pickle.load(file)
                    # Use DEFAULT_CONFIG value as fallback for missing keys
                    self.config = {
                        key: loaded.get(key, self.DEFAULT_CONFIG[key]) 
                        for key in self.DEFAULT_CONFIG
                    }
                    # Save config if new keys were added (keeps config file in sync)
                    if set(loaded.keys()) != set(self.DEFAULT_CONFIG.keys()):
                        self.save_config()
            except (EOFError, pickle.UnpicklingError, FileNotFoundError):
                # Handle empty files or corrupted pickle files
                print(f"Warning: Config file {path} is empty or corrupted, using defaults")
                self.save_config()
        else:
            self.save_config()

    def save_config(self):
        path = os.path.join(self.DIRECTORY, self.TARGET)
        print(f"[DEBUG] save_config() called, path={path}")
        print(f"[DEBUG] config to save: {self.config}")
        if not os.path.exists(self.DIRECTORY):
            os.makedirs(self.DIRECTORY)
        with open(path, 'wb') as file:
            pickle.dump(self.config, file)
            file.flush()
            os.fsync(file.fileno())  # Force write to disk (important for VMs)
        print(f"[DEBUG] File written, verifying...")
        # Verify it was saved
        with open(path, 'rb') as file:
            verify = pickle.load(file)
            print(f"[DEBUG] Verification read: {verify}")

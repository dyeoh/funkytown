"""
Logs Tab - Display Python Logs in GUI.

This tab displays all Python print statements and logging output
in a scrollable text area within the GUI instead of a separate terminal.
"""

import json
import os
import sys
import tkinter as tk
from tkinter import ttk

from src.common import config
from src.gui.interfaces import LabelFrame, Tab
from src.gui.theme import Theme

DEBUG_SETTINGS_FILE = '.settings/debug.json'


def _load_debug_settings() -> dict:
    """Load saved debug settings from disk."""
    try:
        if os.path.exists(DEBUG_SETTINGS_FILE):
            with open(DEBUG_SETTINGS_FILE) as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def _save_debug_settings(settings: dict) -> None:
    """Save debug settings to disk."""
    os.makedirs(os.path.dirname(DEBUG_SETTINGS_FILE), exist_ok=True)
    with open(DEBUG_SETTINGS_FILE, 'w') as f:
        json.dump(settings, f)


# Global buffer to capture early logs before GUI is ready
_early_log_buffer = []
_original_stdout = None
_original_stderr = None
_log_file = None


def _open_log_file():
    """Open log file for writing. Creates logs/ directory if needed."""
    global _log_file
    try:
        log_dir = os.path.join(os.getcwd(), 'logs')
        os.makedirs(log_dir, exist_ok=True)
        _archive_previous_log(os.path.join(log_dir, 'session.log'))
        # Long-lived handle written to from other functions across the module's
        # lifetime — not scoped to a `with` block. Never explicitly closed today.
        _log_file = open(  # noqa: SIM115
            os.path.join(log_dir, 'session.log'), 'w',
            encoding='utf-8', buffering=1  # line-buffered
        )
    except Exception:
        _log_file = None


def _archive_previous_log(path):
    """Keep the previous run's log (logs/debug/sessions/) instead of truncating it."""
    try:
        from src.common import debug_shots
        debug_shots.archive_session_log(path)
    except Exception as e:
        print(f'[Logs] could not archive the previous session log: {e}')


def _write_to_log_file(text):
    """Write text to the log file if open."""
    if _log_file and text and text.strip():
        try:
            from datetime import datetime
            timestamp = datetime.now().strftime('%H:%M:%S.%f')[:-3]
            for line in text.rstrip('\n').split('\n'):
                formatted = f"[{timestamp}] {line}"
                _log_file.write(formatted + '\n')
        except Exception:
            pass


class EarlyLogCapture:
    """
    Captures logs before the GUI is ready.

    Stores all output in a buffer that can be flushed to the GUI later.
    Also mirrors all output to logs/session.log for external monitoring.
    """

    def __init__(self, tag='stdout', original_stream=None):
        self.tag = tag
        self.original_stream = original_stream

    def write(self, text):
        if text:
            _early_log_buffer.append((self.tag, text))
            _write_to_log_file(text)
            if self.original_stream:
                self.original_stream.write(text)

    def flush(self):
        if self.original_stream:
            self.original_stream.flush()


def setup_early_capture():
    """Set up early log capture before GUI is ready. Call this at app startup."""
    global _original_stdout, _original_stderr
    _original_stdout = sys.stdout
    _original_stderr = sys.stderr
    _open_log_file()
    sys.stdout = EarlyLogCapture('stdout', _original_stdout)
    sys.stderr = EarlyLogCapture('stderr', _original_stderr)


class TextRedirector:
    """
    Redirects stdout/stderr to a tkinter Text widget.

    This class captures print statements and logging output,
    displaying them in the GUI while optionally preserving
    the original output stream.

    Args:
        text_widget: The tkinter Text widget to write to
        tag: Text tag for styling (e.g., 'stdout', 'stderr')
        original_stream: Original sys.stdout/stderr to also write to
    """

    def __init__(self, text_widget, tag='stdout', original_stream=None):
        self.text_widget = text_widget
        self.tag = tag
        self.original_stream = original_stream

    def write(self, text):
        """Write text to the widget and optionally the original stream."""
        if text:
            # Schedule GUI update on main thread
            self.text_widget.after(0, self._append_text, text)
            # Mirror to log file
            _write_to_log_file(text)
            # Also write to original stream if available
            if self.original_stream:
                self.original_stream.write(text)

    def _append_text(self, text):
        """Append text to the widget (called on main thread)."""
        self.text_widget.config(state='normal')
        self.text_widget.insert('end', text, (self.tag,))
        self.text_widget.see('end')  # Auto-scroll to bottom
        self.text_widget.config(state='disabled')
        # Limit lines to prevent memory issues
        self._trim_lines()

    def _trim_lines(self, max_lines=5000):
        """Remove old lines if exceeding max_lines."""
        line_count = int(self.text_widget.index('end-1c').split('.')[0])
        if line_count > max_lines:
            self.text_widget.config(state='normal')
            self.text_widget.delete('1.0', f'{line_count - max_lines}.0')
            self.text_widget.config(state='disabled')

    def flush(self):
        """Flush the stream (required for compatibility)."""
        if self.original_stream:
            self.original_stream.flush()


class Logs(Tab):
    """
    The logs tab showing Python console output.

    Displays stdout and stderr in a scrollable text area with
    different colors for each stream type.

    Args:
        parent: Parent ttk.Notebook widget
        **kwargs: Additional arguments passed to Tab

    Attributes:
        log_text: The Text widget displaying log output
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Logs', **kwargs)

        # Configure grid
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Create main container with padding
        container = LabelFrame(self, 'Console Output')
        container.grid(row=0, column=0, sticky='nsew',
                      padx=Theme.PADDING['medium'], pady=Theme.PADDING['medium'])
        container.grid_columnconfigure(0, weight=1)
        container.grid_rowconfigure(0, weight=1)

        # Create text widget with scrollbar
        text_frame = tk.Frame(container, bg=Theme.COLORS['bg_secondary'])
        text_frame.grid(row=0, column=0, sticky='nsew', padx=5, pady=5)
        text_frame.grid_columnconfigure(0, weight=1)
        text_frame.grid_rowconfigure(0, weight=1)

        # Scrollbar
        scrollbar = ttk.Scrollbar(text_frame)
        scrollbar.grid(row=0, column=1, sticky='ns')

        # Text widget for logs
        self.log_text = tk.Text(
            text_frame,
            wrap='word',
            bg=Theme.COLORS['canvas_bg'],
            fg=Theme.COLORS['text'],
            font=Theme.FONTS['monospace'],
            insertbackground=Theme.COLORS['text'],
            selectbackground=Theme.COLORS['accent'],
            selectforeground=Theme.COLORS['text'],
            borderwidth=0,
            highlightthickness=0,
            state='disabled',
            yscrollcommand=scrollbar.set
        )
        self.log_text.grid(row=0, column=0, sticky='nsew')
        scrollbar.config(command=self.log_text.yview)

        # Configure text tags for different output types
        self.log_text.tag_config('stdout', foreground=Theme.COLORS['text'])
        self.log_text.tag_config('stderr', foreground=Theme.COLORS['error'])
        self.log_text.tag_config('info', foreground=Theme.COLORS['info'])
        self.log_text.tag_config('success', foreground=Theme.COLORS['success'])
        self.log_text.tag_config('warning', foreground=Theme.COLORS['warning'])

        # Button frame
        btn_frame = tk.Frame(container, bg=Theme.COLORS['bg_secondary'])
        btn_frame.grid(row=1, column=0, sticky='ew', padx=5, pady=(0, 5))

        # Load saved debug state
        saved = _load_debug_settings()
        config.debug_adjust = saved.get('debug_adjust', False)

        # Debug checkbox (left side)
        self._debug_var = tk.BooleanVar(value=config.debug_adjust)
        debug_cb = tk.Checkbutton(
            btn_frame,
            text='Debug Adjust',
            variable=self._debug_var,
            command=self._toggle_debug,
            bg=Theme.COLORS['bg_secondary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['bg_secondary'],
            activeforeground=Theme.COLORS['text'],
            selectcolor=Theme.COLORS['bg_tertiary'],
            font=Theme.FONTS['small']
        )
        debug_cb.pack(side='left')

        # Clear button
        clear_btn = tk.Button(
            btn_frame,
            text='Clear Logs',
            command=self._clear_logs,
            bg=Theme.COLORS['bg_tertiary'],
            fg=Theme.COLORS['text'],
            activebackground=Theme.COLORS['accent'],
            activeforeground=Theme.COLORS['text'],
            borderwidth=0,
            padx=10,
            pady=5,
            font=Theme.FONTS['small']
        )
        clear_btn.pack(side='right')

        # Setup output redirection
        self._setup_redirection()

    def _setup_redirection(self):
        """Redirect stdout and stderr to this widget."""
        global _original_stdout, _original_stderr, _early_log_buffer

        # Use the original streams captured at startup (before early capture)
        if _original_stdout:
            self._original_stdout = _original_stdout
            self._original_stderr = _original_stderr
        else:
            # Fallback if early capture wasn't set up
            self._original_stdout = sys.stdout
            self._original_stderr = sys.stderr

        # Create redirectors that write to both GUI and original streams
        sys.stdout = TextRedirector(self.log_text, 'stdout', self._original_stdout)
        sys.stderr = TextRedirector(self.log_text, 'stderr', self._original_stderr)

        # Flush any early buffered logs to the GUI
        if _early_log_buffer:
            self.log_text.config(state='normal')
            for tag, text in _early_log_buffer:
                self.log_text.insert('end', text, (tag,))
            self.log_text.see('end')
            self.log_text.config(state='disabled')
            _early_log_buffer.clear()

    def _clear_logs(self):
        """Clear all log text."""
        self.log_text.config(state='normal')
        self.log_text.delete('1.0', 'end')
        self.log_text.config(state='disabled')

    def _toggle_debug(self):
        """Toggle debug_adjust flag in config and save preference."""
        config.debug_adjust = self._debug_var.get()
        _save_debug_settings({'debug_adjust': config.debug_adjust})
        status = 'enabled' if config.debug_adjust else 'disabled'
        print(f"[Debug] Adjust debug logging {status}")

    def restore_streams(self):
        """Restore original stdout and stderr (call on shutdown)."""
        sys.stdout = self._original_stdout
        sys.stderr = self._original_stderr

"""
Version Info Dialog.

Displays the current application version and git revision.
Updates arrive via git pull (see src/modules/updater.py).
"""

import tkinter as tk

from src.common.version import get_git_revision, get_version
from src.gui.theme import Theme


class Update:
    """Version info handler for the menu bar.

    Args:
        parent: Parent menu (can be None if used standalone)
        **kwargs: Additional arguments (unused)
    """

    def __init__(self, parent=None, **kwargs):
        if parent is not None and hasattr(parent, 'add_command'):
            parent.add_command(label='Version', command=self.show_version)

    def show_version(self):
        """Show version info dialog."""
        dialog = tk.Toplevel()
        dialog.title('Version')
        dialog.resizable(False, False)
        dialog.transient()
        dialog.grab_set()
        dialog.configure(bg=Theme.COLORS['bg_secondary'])

        try:
            icon = tk.PhotoImage(file='assets/app/icon.png')
            dialog.iconphoto(False, icon)
            dialog._icon = icon
        except Exception:
            pass

        version = get_version()
        revision = get_git_revision()

        lines = [f'funkytown v{version}']
        if revision:
            lines.append(f'\nGit revision: {revision}')
        lines.append('\nUpdates arrive via git pull.')

        tk.Label(
            dialog, text='\n'.join(lines), justify='left',
            bg=Theme.COLORS['bg_secondary'], fg=Theme.COLORS['text'],
            font=Theme.FONTS['default'],
            wraplength=int(350 * Theme.SCALE),
        ).pack(padx=20, pady=(20, 10))

        ok_btn = tk.Button(
            dialog, text='OK', width=10,
            command=dialog.destroy,
        )
        Theme.apply_to_button(ok_btn)
        ok_btn.pack(pady=(0, 15))

        ok_btn.focus_set()
        dialog.bind('<Return>', lambda e: dialog.destroy())
        dialog.bind('<Escape>', lambda e: dialog.destroy())

        dialog.update_idletasks()
        min_w = int(300 * Theme.SCALE)
        w = max(min_w, dialog.winfo_reqwidth())
        h = dialog.winfo_reqheight()
        x = (dialog.winfo_screenwidth() // 2) - (w // 2)
        y = (dialog.winfo_screenheight() // 2) - (h // 2)
        dialog.geometry(f'{w}x{h}+{x}+{y}')

        dialog.wait_window()

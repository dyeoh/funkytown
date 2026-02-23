"""
Version Info Dialog.

Displays the current application version and deploy status.
Updates are deployed externally via the orchestration API.
"""

import tkinter as tk
from src.common.version import get_version, get_deploy_info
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
        deploy = get_deploy_info()

        lines = [f'funkytown v{version}']
        if deploy:
            import time
            ts = deploy.get('timestamp', 0)
            when = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts))
            count = deploy.get('file_count', 0)
            lines.append(f'\nLast deploy: {when}')
            lines.append(f'Files updated: {count}')
        lines.append('\nUpdates deployed via orchestration API.')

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

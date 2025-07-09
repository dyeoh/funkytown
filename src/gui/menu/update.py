import tkinter as tk
from src.common import config

class Update:
    def __init__(self, parent, **kwargs):
        # Add Update as a direct command to the menu bar, not a submenu
        parent.add_command(
            label='Update',
            command=lambda: config.bot.update_program()
        )

        # self.add_command(
        #     label='Restart Program',
        #     command=lambda: config.bot.update_program()
        # )

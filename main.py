"""The central program that ties all the modules together."""

import time
from src.common.timing import timing  # Initialize timing system early
from src.modules.bot import Bot
from src.modules.capture import Capture
from src.modules.notifier import Notifier
from src.modules.listener import Listener
from src.modules.ardent import ArdentManager
from src.modules.gui import GUI


bot = Bot()
capture = Capture()
notifier = Notifier()
listener = Listener()

# Use adaptive polling during startup
poll_interval = timing.get('position_update')

bot.start()
while not bot.ready:
    time.sleep(poll_interval)

capture.start()
while not capture.ready:
    time.sleep(poll_interval)

notifier.start()
while not notifier.ready:
    time.sleep(poll_interval)

listener.start()
while not listener.ready:
    time.sleep(poll_interval)

# Ardent manager doesn't need a thread - bot calls it directly
ardent = ArdentManager()

print('\n[~] Successfully initialized Auto Maple')
print(f'[~] Performance profile: {timing.profile.value} (multiplier: {timing.multiplier:.2f})')

gui = GUI()
gui.start()

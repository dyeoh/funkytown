"""
Login Flow Controllers
=======================

Pre-game authentication controllers that handle the login sequence:
    LoginScreen → ChannelSelector → CharacterSelect → LoginPin (popup)

These are separate from in-game controllers (src/game/) because login
is a one-time pre-game authentication phase with its own bot states,
templates, and failure modes.

Architecture:
    - LoginScreen (ScreenInterface) — credentials, MFA, popup dismissal
    - ChannelSelector (ScreenInterface) — world + channel selection
    - CharacterSelect (ScreenInterface) — character slot selection
    - GamePin (WindowInterface) — reusable PIN dialog (src/game/game_pin.py)
      Uses shared PinKeyboard (src/common/pin_keyboard.py) for on-screen
      keyboard entry across login and in-game contexts
    - LoginFlow — orchestrator chaining all steps

Usage:
    from src.login import login_screen, login_flow

    # Check if login is needed and run it
    if login_flow.should_login():
        login_flow.run()

    # Or full login with explicit credentials
    login_flow.full_login(username='user', password='pass')
"""

from src.login.login_screen import login_screen
from src.login.login_otp import login_otp
from src.login.channel_selector import channel_selector
from src.login.character_select import character_select
from src.login.login_flow import login_flow

__all__ = [
    'login_screen',
    'login_otp',
    'channel_selector',
    'character_select',
    'login_flow',
]

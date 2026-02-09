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
    - ChannelSelector (ScreenInterface) — world + channel selection (TODO)
    - CharacterSelect (ScreenInterface) — character slot selection (TODO)
    - LoginPin (WindowInterface) — PIN popup over character select (TODO)
    - LoginFlow — orchestrator chaining all steps (TODO)

Usage:
    from src.login import login_screen
    from src.login.login_flow import login_flow

    login_flow.full_login(username, password, world=1, channel=1, character_slot=1)
"""

from src.login.login_screen import login_screen

__all__ = [
    'login_screen',
]

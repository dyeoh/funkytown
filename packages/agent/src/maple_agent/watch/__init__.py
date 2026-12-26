"""The agent's eyes: watchers that look at the newest frame and say what they see (ADR-0003).

A watcher never acts. What it sees goes to the bot thread as an intent, and the bot thread's
answer is ``SightingAnswers``: an event and a log line.
"""

from .answers import SightingAnswers
from .kit import Kit
from .plans import Plan, watcher_plans
from .sights import Sight, Sighting, Sightings, What
from .views import View, Views
from .watchers import Watchers

__all__ = [
    "Kit",
    "Plan",
    "Sight",
    "Sighting",
    "SightingAnswers",
    "Sightings",
    "View",
    "Views",
    "Watchers",
    "What",
    "watcher_plans",
]

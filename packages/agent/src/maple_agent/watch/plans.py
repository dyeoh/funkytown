"""Which watchers there are: how often each looks, how urgent what it sees is, and when it is over."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..runtime.lanes import Lane
from .kit import Kit
from .looks import (
    DeathLook,
    EntryNoticeLook,
    Look,
    LostGameLook,
    MaxMesoLook,
    MinigamesLook,
    RoomOfTruthLook,
    RuneLook,
    TextPanelLook,
)


@dataclass(frozen=True, slots=True)
class Plan:
    """One watcher. ``name`` is also its setting's name and its intent's."""

    name: str
    every_s: float  # from the beginning of one look to the next, or later when the thread is busy
    gone_s: float  # not seen for this long: what comes then is a new sighting
    lane: Lane
    load: Callable[[Kit], Look]  # on the watcher thread, before its first look
    dear: bool = False  # its look takes 10 ms and more: one of these in a pass, no more
    needs_frame: bool = True  # it looks at each frame once at most, and not without one


def watcher_plans() -> tuple[Plan, ...]:
    """Every watcher, the ones whose sight is over soonest first: that is the order of the quick ones within a pass.

    The paces are about the legacy notifier's, whose passes are 50 ms of sleep and some 20 to 60 ms
    of work apart: the revive dialog and the max meso message on every pass, the notice and the
    panel on every third, the minigames on every tenth. The dearest looks are the panel's and the
    minigames', and 0.3 s twice is well within the 1.5 s that ADR-0003 gives a Lie Detector.

    A rune and the max meso message are RECOVERY. CRITICAL would end a running step, and neither is
    lost within minutes. GAMEPLAY is served only while the agent farms, and is thrown away whenever
    something CRITICAL comes in: a rune would then be forgotten because of a death.
    """
    critical, recovery = Lane.CRITICAL, Lane.RECOVERY
    return (
        Plan("death", 0.1, 5.0, critical, DeathLook),  # legacy presses the dialog away within 1.5 s
        Plan("max_meso", 0.1, 120.0, recovery, MaxMesoLook),
        Plan("entry_notice", 0.25, 30.0, critical, EntryNoticeLook, dear=True),
        Plan("text_panel", 0.3, 15.0, critical, lambda _kit: TextPanelLook(), dear=True),
        Plan("minigames", 0.75, 15.0, critical, MinigamesLook, dear=True),
        Plan("room_of_truth", 0.5, 60.0, critical, RoomOfTruthLook),
        Plan("rune", 0.25, 60.0, recovery, RuneLook),  # the player's marker hides a rune while it is solved
        Plan("lost_game", 2.0, 30.0, critical, LostGameLook, dear=True, needs_frame=False),
    )

"""Run the live checks one after another on a game VM and hand their results to the bot's status page.

Started by ``run-live-checks.cmd`` from the bundle ``Build-LiveCheckBundle.ps1`` makes, with the
bot's own Python. It sends no input to the game.

Each check is its own pytest process. Its ``summary.json`` and its output go to the bot's
``logs\\debug\\live`` folder as ``<name>_summary.json`` and ``<name>_run.log`` as soon as it ends,
and ``all_done.json`` when all have run: the status page serves that folder
(``/debug/file?path=debug/live/<file>``), so the host can read the results.

The rune and captcha checks run their networks on every core. Next to a farming bot that cut
the bot's capture from 30 to between 4 and 16 pictures a second (Maple2, 2026-12-20), so those
two run below normal priority: the game and the bot go first, the check takes what is left. The
Lie Detector check runs no network, but it keeps a core busy for minutes with whole-frame
searches and loads the bot's captcha reader at import: it runs below normal priority too, and so
does the entry notice check, which turns and matches whole frames at every tilt for minutes,
the Violetta check, which fits some forty shuffles and then runs its small network on live frames,
and the figure check, which runs both figure trackers of both sides for minutes on one core.
Their timings are then of a machine that is busy with the game, the same for the legacy side
and the new one.
"""

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = Path(os.environ.get("LIVE_OUT", r"C:\funkytown\logs\debug\live"))
STATUS_URL = "http://localhost:8377/status"
GAME_WAIT_S = 15 * 60
POLL_S = 5
IN_GAME = ("Enabled", "Idle")
# name, what pytest runs, the start of its summary folder's name under logs/, how long, below normal priority
CHECKS = (
    ("assets", "tests/live/assets", "live-assets-", "under a minute", False),
    ("rune", "tests/live/solver/test_rune_live.py", "live-solver-rune-", "one to two minutes", True),
    ("captcha", "tests/live/solver/test_captcha_live.py", "live-solver-captcha-", "about four minutes", True),
    ("lie_detector", "tests/live/solver/test_lie_detector_live.py", "live-solver-lie-detector-", "about six minutes", True),
    ("entry_notice", "tests/live/solver/test_entry_notice_live.py", "live-solver-entry-notice-", "about six minutes", True),
    ("violetta", "tests/live/solver/test_violetta_live.py", "live-solver-violetta-", "about eight minutes", True),
    ("figure", "tests/live/solver/test_figure_live.py", "live-solver-figure-", "about ten minutes", True),
    ("matching", "tests/live/matching", "live-matching-", "five minutes", False),
)


def say(text):
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def wait_for_the_game():
    """True once the bot's status page says it is in the game world; False after GAME_WAIT_S."""
    say("waiting for the bot to be in the game world...")
    deadline = time.monotonic() + GAME_WAIT_S
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(STATUS_URL, timeout=5) as reply:
                status = json.load(reply)
        except (OSError, ValueError):
            status = {}
        if status.get("capture_ready") and status.get("state") in IN_GAME:
            say(f"the bot is {status['state']}: starting")
            return True
        time.sleep(POLL_S)
    say("the bot did not reach the game world in 15 minutes: nothing was run")
    return False


def run(name, target, summary_prefix, how_long, below_normal):
    """Run one check; its exit code (0 = passed)."""
    say(f"{name}: running ({how_long}{', below normal priority' if below_normal else ''})...")
    log = HERE / "logs" / f"{name}_run.log"
    log.parent.mkdir(exist_ok=True)
    started = time.time()
    flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS if below_normal else 0
    with open(log, "w", encoding="utf-8") as out:
        code = subprocess.call(
            [sys.executable, "-m", "pytest", "-m", "live", target, "-p", "no:cacheprovider", "-s"],
            cwd=str(HERE), stdout=out, stderr=subprocess.STDOUT, creationflags=flags,
        )
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(log, OUT / f"{name}_run.log")
    made = sorted(folder for folder in (HERE / "logs").glob(summary_prefix + "*") if folder.stat().st_mtime >= started - 5)
    served = OUT / f"{name}_summary.json"
    if made and (made[-1] / "summary.json").exists():
        shutil.copyfile(made[-1] / "summary.json", served)
    elif served.exists():
        served.unlink()  # a summary of an earlier run must not pass for this one's
    say(f"{name}: {'passed' if code == 0 else f'FAILED (exit {code})'} in {time.time() - started:.0f} s")
    return code


def main():
    only = [name.strip() for name in os.environ.get("LIVE_ONLY", "").split(",") if name.strip()]
    unknown = [name for name in only if name not in [check[0] for check in CHECKS]]
    if unknown:
        say(f"no such check: {', '.join(unknown)} (there are: {', '.join(check[0] for check in CHECKS)}): nothing was run")
        return 1
    if os.environ.get("LIVE_SKIP_WAIT") != "1" and not wait_for_the_game():
        return 1
    codes = {}
    for name, target, summary_prefix, how_long, below_normal in CHECKS:
        if not only or name in only:
            codes[name] = run(name, target, summary_prefix, how_long, below_normal)
    done = {"finished_at": time.strftime("%Y-%m-%d %H:%M:%S"), "exit_codes": codes}
    (OUT / "all_done.json").write_text(json.dumps(done), encoding="utf-8")
    say("results: " + ", ".join(f"{name} {'ok' if code == 0 else 'FAILED'}" for name, code in codes.items()))
    return 0 if all(code == 0 for code in codes.values()) else 1


if __name__ == "__main__":
    sys.exit(main())

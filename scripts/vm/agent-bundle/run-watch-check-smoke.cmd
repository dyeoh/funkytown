@echo off
rem A short try of the watch-only check, beside the farming bot: about 8 minutes. It sends no input to the game.
rem Leave this window open until it says Done: closing it stops the check and the agent. Ctrl+C ends it early, with a result.
rem The whole check: run-watch-check.cmd
title Watch-only check - leave this window open
cd /d "%~dp0"
echo Leave this window open until it says Done.
"%~dp0python\python.exe" -B -m maple_agent.watch_check --minutes 5 %*
echo.
echo Done. You can close this window.
pause

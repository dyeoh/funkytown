@echo off
rem The watch-only check of the new agent, beside the farming bot: about 65 minutes. It sends no input to the game.
rem Leave this window open until it says Done: closing it stops the check and the agent. Ctrl+C ends it early, with a result.
rem A short try first: run-watch-check-smoke.cmd
title Watch-only check - leave this window open
cd /d "%~dp0"
echo Leave this window open until it says Done.
"%~dp0python\python.exe" -B -m maple_agent.watch_check --minutes 60 %*
echo.
echo Done. You can close this window.
pause

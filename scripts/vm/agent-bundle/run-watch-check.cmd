@echo off
rem The watch-only check of the new agent, beside the farming bot: about 65 minutes. It sends no input to the game.
rem Leave this window open until it says Done: closing it stops the check and the agent. Ctrl+C ends it early, with a result.
rem A short try first: run-watch-check-smoke.cmd
title Watch-only check - leave this window open
cd /d "%~dp0"
echo Leave this window open until it says Done.
"%~dp0python\python.exe" -I -B -m maple_agent.watch_check --minutes 60 %*
set RESULT=%ERRORLEVEL%
echo.
if "%RESULT%"=="0" echo The check ran to its end, and nothing failed.
if "%RESULT%"=="3" echo The check ran to its end, and something FAILED: see the lines above.
if "%RESULT%"=="1" echo The check was CUT SHORT or did NOT START: see the lines above.
if not "%RESULT%"=="0" if not "%RESULT%"=="1" if not "%RESULT%"=="3" echo The check did NOT RUN (code %RESULT%): the bundle may be damaged.
echo Done. You can close this window.
pause
exit /b %RESULT%

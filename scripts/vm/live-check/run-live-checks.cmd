@echo off
rem Live checks of this build on a game VM (assets, rune, captcha, lie_detector, entry_notice, violetta, figure, matching). Sends no input to the game.
rem Leave this window open until it says Done: closing it stops the checks. About forty minutes in all.
rem One check alone: run-one-live-check.cmd
cd /d "%~dp0"
set MAPLE_LIVE=1
set PYTHONPATH=%~dp0live-deps;%~dp0packages\contracts\src;%~dp0packages\core\src;%~dp0packages\input\src;%~dp0packages\vision\src;%~dp0packages\solver\src
"C:\funkytown\.venv\Scripts\python.exe" "%~dp0live_run.py"
echo.
echo Done. You can close this window.
pause

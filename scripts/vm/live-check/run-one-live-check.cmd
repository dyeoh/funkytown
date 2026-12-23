@echo off
rem One live check alone (or several, with commas), on a game VM. Sends no input to the game.
rem Leave this window open until it says Done: closing it stops the check.
cd /d "%~dp0"
echo Checks: assets, rune, captcha, lie_detector, entry_notice, violetta, figure, matching
set /p LIVE_ONLY=Which one (several with commas)? 
set MAPLE_LIVE=1
set PYTHONPATH=%~dp0live-deps;%~dp0packages\contracts\src;%~dp0packages\core\src;%~dp0packages\input\src;%~dp0packages\vision\src;%~dp0packages\solver\src
"C:\funkytown\.venv\Scripts\python.exe" "%~dp0live_run.py"
echo.
echo Done. You can close this window.
pause

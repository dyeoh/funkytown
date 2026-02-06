@echo off
REM Auto Maple - VM Mode
REM Use this script when running in a virtual machine for better input timing

set PERFORMANCE_PROFILE=vm
echo [*] Running with VM performance profile (3.5x timing multiplier)
python main.py

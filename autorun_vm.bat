@echo off
REM Auto Maple - VM Mode
REM Use low_end profile with custom multiplier for VM
REM Adjust TIMING_MULTIPLIER as needed: 1.5=medium, 2.0=balanced, 2.5=slow, 3.5=very slow

set PERFORMANCE_PROFILE=low_end
set TIMING_MULTIPLIER=2.0
echo [*] Running with custom timing multiplier: 2.0x
python main.py

@echo off
REM Auto Maple - VM Mode
REM Use medium profile for VM - balanced between speed and reliability
REM Adjust TIMING_MULTIPLIER as needed: 1.0=fast, 1.25=slight margin, 1.5=medium

set PERFORMANCE_PROFILE=medium
echo [*] Running with medium profile (1.5x timing multiplier)
python main.py

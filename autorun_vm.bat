@echo off
REM Auto Maple - VM Mode
REM Profiles: high_end (1.0x), medium (1.5x), low_end (2.5x), vm (3.5x)
REM Use high_end for powerful VMs, medium for average VMs

set PERFORMANCE_PROFILE=high_end
echo [*] Running with high_end profile (1.0x timing multiplier)
python main.py

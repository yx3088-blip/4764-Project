@echo off
cd /d "%~dp0"
if defined PANTRY_PYTHON (
  "%PANTRY_PYTHON%" run.py %*
) else (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 run.py %*
  ) else (
    python run.py %*
  )
)
pause

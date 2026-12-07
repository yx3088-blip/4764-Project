@echo off
setlocal
cd /d "%~dp0"

set "PY="
if defined PANTRY_PYTHON if exist "%PANTRY_PYTHON%" set "PY=%PANTRY_PYTHON%"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY if exist "%USERPROFILE%\miniforge3\envs\aiot\python.exe" set "PY=%USERPROFILE%\miniforge3\envs\aiot\python.exe"
if not defined PY if exist "%USERPROFILE%\anaconda3\envs\aiot\python.exe" set "PY=%USERPROFILE%\anaconda3\envs\aiot\python.exe"
if not defined PY if exist "%USERPROFILE%\miniconda3\envs\aiot\python.exe" set "PY=%USERPROFILE%\miniconda3\envs\aiot\python.exe"
if not defined PY if exist "%USERPROFILE%\miniforge3\python.exe" set "PY=%USERPROFILE%\miniforge3\python.exe"

if defined PY (
  "%PY%" tools\pantry_ctl.py %*
) else (
  where py >nul 2>nul
  if not errorlevel 1 (
    py -3 tools\pantry_ctl.py %*
  ) else (
    python tools\pantry_ctl.py %*
  )
)

set "RC=%ERRORLEVEL%"
if "%~1"=="" if not "%RC%"=="0" pause
exit /b %RC%

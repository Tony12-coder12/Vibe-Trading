@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
echo Running from: %CD%
if not exist "quantfund\__main__.py" (
  echo ERROR: the quantfund folder is not next to this file.
  echo Copy ALL the files from the zip into the bot folder ^(the one with .venv^).
  pause
  exit /b 1
)
set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo ERROR: could not find the bot's Python at .venv\Scripts\python.exe
  echo This file must sit in the same folder as the .venv folder.
  pause
  exit /b 1
)
"%PY%" -m quantfund.round4 today --version F3 --equity 100000 %*
pause

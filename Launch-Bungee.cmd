@echo off
cd /d "%~dp0"
if exist "%~dp0desktop\node_modules\.bin\electron.cmd" (
  if exist "%~dp0desktop\dist\index.html" (
    start "" /B "%~dp0desktop\node_modules\.bin\electron.cmd" "%~dp0desktop"
    exit /b 0
  )
)
start "" "%~dp0.venv\Scripts\pythonw.exe" -m bungee.ui %*

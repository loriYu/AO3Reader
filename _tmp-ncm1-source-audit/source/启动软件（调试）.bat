@echo off
setlocal
cd /d "%~dp0"
set "PY=%~dp0..\rt\venv\Scripts\python.exe"
if not exist "%PY%" goto noenv
echo Starting in DEBUG mode. Console stays open; errors will be shown here.
echo.
"%PY%" "%~dp0main.py"
set "CODE=%errorlevel%"
echo.
echo [INFO] Program exited, exit code = %CODE%
pause
exit /b %CODE%

:noenv
echo [ERROR] Python environment not found:
echo     %PY%
pause
exit /b 1

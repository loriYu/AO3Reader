@echo off
setlocal
cd /d "%~dp0"
set "PYW=%~dp0..\rt\venv\Scripts\pythonw.exe"
if not exist "%~dp0main.py" goto nonexe
if not exist "%PYW%" goto noenv
start "" "%PYW%" "%~dp0main.py"
exit /b 0

:nonexe
echo [ERROR] main.py not found next to this bat.
echo Please put this bat back into the software folder.
pause
exit /b 1

:noenv
echo [ERROR] Python environment not found:
echo     %PYW%
echo Please read README.md to restore it.
pause
exit /b 1

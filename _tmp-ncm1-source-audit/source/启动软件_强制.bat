@echo off
setlocal
cd /d "%~dp0"
for %%I in ("%~dp0..") do set "ROOT=%%~fI"
rem 只清理本项目运行环境里的 pythonw，避免旧实例占着单实例锁但窗口在别的桌面
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like '%ROOT%\rt\*' } | Stop-Process -Force"
start "" "%ROOT%\rt\venv\Scripts\pythonw.exe" "%~dp0main.py"
exit /b 0

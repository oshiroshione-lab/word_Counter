@echo off
REM ============================================================================
REM  install_autostart.bat  (ASCII only - codepage independent, no chcp needed)
REM
REM  Registers keycounter.py to start (window-less) at every Windows sign-in by
REM  creating a tiny VBS launcher in the current user's Startup folder.
REM
REM  keycounter.py stays in THIS folder. The launcher embeds its ABSOLUTE path,
REM  so keycounter.py does NOT need to be copied into the Startup folder.
REM  Older versions copied only the VBS, so the copy could not find keycounter.py
REM  beside it and autostart silently failed. This version fixes that.
REM
REM  Usage: keep this file in the same folder as keycounter.py, then double-click.
REM  This file is pure ASCII on purpose: it works under any console code page and
REM  never produces mojibake.
REM ============================================================================

setlocal
set "PYSCRIPT=%~dp0keycounter.py"
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "DST=%STARTUP%\start_keycounter.vbs"

if not exist "%PYSCRIPT%" (
  echo [ERROR] keycounter.py was not found next to this script:
  echo         "%PYSCRIPT%"
  echo Put install_autostart.bat in the SAME folder as keycounter.py, then retry.
  echo.
  pause
  exit /b 1
)

REM --- Generate the launcher. Body is ASCII only, so UTF-8 and CP932 read it the same. ---
> "%DST%" echo ' Auto-generated launcher for keycounter.py - keep ASCII only, no Japanese here.
>>"%DST%" echo Set sh = CreateObject("WScript.Shell")
>>"%DST%" echo sh.Run "pythonw ""%PYSCRIPT%""", 0, False

if exist "%DST%" (
  echo [OK] Autostart registered.
  echo      keycounter will start automatically at your next Windows sign-in.
  echo      Launches : "%PYSCRIPT%"
  echo      Launcher : "%DST%"
  echo.
  echo To start it right now without signing out, double-click start_keycounter.vbs
  echo in this folder.
  echo To remove autostart later: press Win+R, type  shell:startup  then delete
  echo start_keycounter.vbs from that folder.
) else (
  echo [ERROR] Could not create the launcher at:
  echo         "%DST%"
  echo Create start_keycounter.vbs manually: press Win+R and type  shell:startup
)
echo.
pause
endlocal

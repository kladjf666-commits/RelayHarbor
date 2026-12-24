@echo off
setlocal
chcp 65001 >nul
title RelayHarbor T07
cd /d "%~dp0"
if not exist "runtime\python.exe" (
  echo Extract the entire T07 kit before running.
  pause
  exit /b 2
)
"runtime\python.exe" -I -B -S -X utf8 "tests\t07_oneclick.py"
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Test failed or was blocked. Exit code %rc%.
pause
exit /b %rc%

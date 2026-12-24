@echo off
setlocal
cd /d "%~dp0" || exit /b 2
set "work=%CD%\scratch\test-%RANDOM%-%RANDOM%"
if exist "%work%" exit /b 2
set "PATH=%CD%\runtime;%PATH%"
set "RH_STANDALONE_DATA=%work%\app"
set "RH_STANDALONE_V2=%work%\old"
set "RH_SYSTEM_PROXY_REAL_TEST="
if not exist results mkdir results
echo T11 0.2 offline package verification
runtime\python.exe -I -B -S -X utf8 -c "from pathlib import Path;import json,hashlib;d=Path('windows');m=json.loads((d/'package.json').read_text(encoding='utf-8-sig'));assert m['version']=='0.2';assert all(hashlib.sha256((d/f['path']).read_bytes()).hexdigest()==f['sha256'] for f in m['files']);print('Package files OK:',len(m['files']))" || goto fail
runtime\python.exe -I -B -S -X utf8 windows\isolated_check.py --work-dir "%work%\isolated" > results\isolated.log 2>&1
if errorlevel 1 goto fail
echo PASS 1/3   Import, connect, switch, exit, restart, DPAPI migration and rollback
runtime\python.exe -I -B -S -X utf8 tests\t11_crash.py windows > results\crash.log 2>&1
if errorlevel 1 goto fail
type results\crash.log
echo PASS 2/3   Seven crashes, independent repairs and restart
call windows\RelayHarborRepair.cmd --inspect > results\inspect.log 2>&1
if errorlevel 1 goto fail
echo PASS 3/3   Repair launcher
echo T11-C PASS
if /I "%~1"=="--wininet" (
  chcp 65001 >nul
  runtime\python.exe -I -B -S -X utf8 tests\t07_oneclick.py
  if errorlevel 1 goto fail
)
if /I not "%~1"=="--batch" pause
exit /b 0
:fail
echo T11-C FAILED
type results\*.log
if /I not "%~1"=="--batch" pause
exit /b 1

@echo off
setlocal
set "PY="
set "PYARG="
if exist "%~dp0runtime\python.exe" (set "PY=%~dp0runtime\python.exe" & goto run)
if exist "%~dp0python.path" set /p PY=<"%~dp0python.path"
if defined PY goto run
where python >nul 2>nul
if not errorlevel 1 (set "PY=python" & goto run)
where py >nul 2>nul
if not errorlevel 1 (set "PY=py" & set "PYARG=-3" & goto run)
echo Local Python 3.9+ is required. Create python.path in this package or add Python to PATH.
exit /b 2
:run
"%PY%" %PYARG% -I -S -B -X utf8 "%~dp0relay_repair.py" %*
exit /b %ERRORLEVEL%

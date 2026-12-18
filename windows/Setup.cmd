@echo off
setlocal
pushd "%~dp0" || exit /b 1
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; $python=Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' } | Select-Object -First 1; if(!$python){throw 'Python 3.9+ was not found on PATH.'}; & $python.Source -I -S -B -c 'import sys;sys.exit(sys.version_info < (3,9))'; if($LASTEXITCODE){throw 'Python 3.9+ is required.'}; [IO.File]::WriteAllText((Join-Path $PWD 'python.path'),$python.Source); try{$app=Get-AppxPackage -Name Microsoft.DesktopAppInstaller | Select-Object -First 1; $meta=Join-Path $app.InstallLocation 'Microsoft.Management.Deployment.winmd'; Copy-Item -LiteralPath $meta -Destination '.\WinGet' -Force}catch{Write-Warning 'Optional WinGet catalog unavailable. Other search methods are still available.'}"
if errorlevel 1 (
    echo Setup failed. Check Python and extract the whole ZIP to a writable folder.
    popd
    pause
    exit /b 1
)
echo Ready. Open RelayHarbor.exe in this folder.
popd
exit /b 0

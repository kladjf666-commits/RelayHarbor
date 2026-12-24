@echo off
setlocal
cd /d "%SystemRoot%\System32" || exit /b 1
echo T12 - offline guest only. Please wait for both test and cleanup.
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop';$bios=Get-ItemProperty 'HKLM:\HARDWARE\DESCRIPTION\System\BIOS';if($bios.SystemProductName -ne 'Virtual Machine' -or $bios.SystemManufacturer -ne 'Microsoft Corporation'){throw 'Hyper-V guest only'};if(!([Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'Please right-click this guest launcher and run as administrator'};$target=Join-Path $env:ProgramFiles ('RH-T12-'+[guid]::NewGuid().ToString('N').Substring(0,8));New-Item -ItemType Directory -Path $target|Out-Null;Write-Host $target;$copy=Join-Path $target 'package.zip';[IO.File]::Copy('C:\PLACEKIT\T12.zip',$copy,$false);if((Get-FileHash -LiteralPath $copy).Hash -ne 'PLACEHASH'){throw 'Kit hash mismatch'};Add-Type -AssemblyName System.IO.Compression.FileSystem;[IO.Compression.ZipFile]::ExtractToDirectory($copy,$target);& (Join-Path $target 't12_guest.ps1');exit $LASTEXITCODE"
if errorlevel 1 echo TEST INCOMPLETE
pause

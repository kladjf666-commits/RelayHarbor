# Package only. Does not access Hyper-V or request elevation.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Out)
$ErrorActionPreference='Stop'
$root=(Get-Item -LiteralPath "$PSScriptRoot\..").FullName
$lab=Join-Path $root 'build\RelayHarbor-T12-Lab'
if(Test-Path -LiteralPath $Out){throw 'Choose an unused output directory.'}
$dir=(New-Item -Path $Out -ItemType Directory).FullName
$kit='RH-T12-'+[guid]::NewGuid().ToString('N').Substring(0,8)
$archive=Join-Path $dir 'T12.zip'
$names='t12_guest.ps1','t12_isolated.ps1','RelayHarbor.TunLab.exe','mihomo-windows-amd64-v1.exe'
$files=@(foreach($name in $names){(Get-Item -LiteralPath (Join-Path $lab $name)).FullName})
Compress-Archive -LiteralPath $files -DestinationPath $archive
# Retain the exact comparison files even after a later build changes its output.
foreach($item in $files){[IO.File]::Copy($item,(Join-Path $dir ([IO.Path]::GetFileName($item))),$false)}
$sha=(Get-FileHash -LiteralPath $archive).Hash
$cmd=[IO.File]::ReadAllText("$PSScriptRoot\t12_bootstrap.cmd").Replace('PLACEKIT',$kit).Replace('PLACEHASH',$sha)
[IO.File]::WriteAllText("$dir\T12-Test.cmd",$cmd,[Text.Encoding]::ASCII)
Write-Output "Copy T12.zip to C:\$kit\T12.zip in the disconnected Hyper-V guest."
Write-Output "Run T12-Test.cmd in that guest as administrator after taking a checkpoint."
Write-Output "SHA256 $sha"

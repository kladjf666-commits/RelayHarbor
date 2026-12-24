# Build + validate only. No installation, driver loading or service operations.
param([switch]$Test,[string]$TestDirectory)
$ErrorActionPreference='Stop'
$root=(Get-Item -LiteralPath "$PSScriptRoot\..").FullName
$out=Join-Path $root 'build\RelayHarbor-T12-Lab'
$core='mihomo-windows-amd64-v1.exe'
$hash='91252a65f22b21fe9185872f38b58e793c994bd2a3749df2327612c827eef292'
$inputCore=Join-Path "$root\build\offline\mihomo" $core
if ((Get-FileHash -LiteralPath $inputCore).Hash -ne $hash) { throw 'Invalid offline core.' }
$csc="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
New-Item -ItemType Directory -Force -Path $out | Out-Null
$exe=Join-Path $out 'RelayHarbor.TunLab.exe'
& $csc /nologo /target:exe /codepage:65001 /platform:x64 /optimize+ /r:System.ServiceProcess.dll "/out:$exe" "$PSScriptRoot\TunLab.cs"
if ($LASTEXITCODE) { throw 'Lab build failed.' }
& $exe --self-test
if ($LASTEXITCODE) {throw 'Lab protocol regression.'}
Copy-Item -LiteralPath $inputCore -Destination $out -Force
if ((Get-FileHash -LiteralPath "$out\$core").Hash -ne $hash) {throw 'Bad packaged core.'}
$script=[IO.File]::ReadAllText("$root\tests\t12_isolated.ps1").Replace('__SERVICE_HASH__',(Get-FileHash -LiteralPath $exe).Hash)
[void][scriptblock]::Create($script)
[IO.File]::WriteAllText("$out\t12_isolated.ps1",$script,[Text.UTF8Encoding]::new($true))
$guest=[IO.File]::ReadAllText("$root\tests\t12_guest.ps1")
[void][scriptblock]::Create($guest)
[IO.File]::WriteAllText("$out\t12_guest.ps1",$guest,[Text.UTF8Encoding]::new($true))
$preflight=Join-Path $root ('build\T12-preflight-'+[guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $preflight | Out-Null
& $exe --show-policy | Set-Content -LiteralPath "$preflight\config.yaml" -Encoding ascii
if ($LASTEXITCODE) {throw 'Cannot generate fixed lab configuration.'}
& "$out\$core" -t -d $preflight -f "$preflight\config.yaml"
if ($LASTEXITCODE) {throw 'Invalid fixed lab configuration.'}
Remove-Item -LiteralPath "$preflight\config.yaml"
[IO.Directory]::Delete($preflight,$false)
if ($Test) {
    $testRoot=if ($TestDirectory) { [IO.Path]::GetFullPath($TestDirectory) } else { Join-Path $root 'build\T12-transport' }
    New-Item -ItemType Directory -Path $testRoot -Force | Out-Null
    & $exe --check-limited
    if ($LASTEXITCODE) { throw 'Non-administrator token check failed.' }
    & $csc /nologo /target:exe /codepage:65001 /platform:x64 /optimize+ /main:TestTransport /r:System.ServiceProcess.dll "/out:$testRoot\Transport.exe" "$PSScriptRoot\TunLab.cs" "$root\tests\t12_transport.cs"
    if ($LASTEXITCODE) { throw 'IPC test compilation failed.' }
    & "$testRoot\Transport.exe"
    if ($LASTEXITCODE) { throw 'IPC handshake check failed.' }
    $python=(Get-Command python.exe -CommandType Application | Where-Object Source -NotLike '*\Microsoft\WindowsApps\*' | Select-Object -First 1).Source
    if (!$python) { throw 'Local CPython required for transport test.' }
    & $python -I -B -S -X utf8 "$root\tests\t12_transport.py" "$testRoot\Transport.exe"
    if ($LASTEXITCODE) {throw 'TCP/UDP/DNS loopback regression failed.'}
}
Write-Output "T12 lab build OK (not installed): $out"

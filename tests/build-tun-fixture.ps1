# Run only against a disposable extracted copy of the standalone candidate.
param(
    [Parameter(Mandatory)][string]$ExtractedCopy,
    [Parameter(Mandatory)][Guid]$VmId,
    [Parameter(Mandatory)][string]$InterfaceAlias
)
$ErrorActionPreference = 'Stop'
$package = (Resolve-Path -LiteralPath $ExtractedCopy).Path
$kit = Join-Path $package 'test'
$lab = Join-Path $package 'RelayHarbor.TestTun.exe'
if ($VmId -eq [Guid]::Empty -or (Test-Path $lab) -or (Test-Path $kit)) { throw 'Use a fresh extracted copy and a valid VM ID.' }
$manifest = Get-Content -LiteralPath "$package\package.json" -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($file in $manifest.files) {
    if ((Get-FileHash -LiteralPath (Join-Path $package $file.path)).Hash -ne $file.sha256) {
        throw "Package mismatch: $($file.path)"
    }
}
$null = New-Item -ItemType Directory -Path $kit
$target = Join-Path $kit 'TestTarget.cs'
try {
    ('namespace RelayHarbor.Tun { static class TestTarget { internal const string Id="' + $VmId.ToString('D') + '"; } }') |
        Set-Content -LiteralPath $target -Encoding ASCII
    & "$env:windir\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /platform:x64 /target:exe /define:RH_TUN_TEST /optimize+ /utf8output /codepage:65001 "/out:$lab" "$PSScriptRoot\..\windows\TunBridge.cs" $target
    if ($LASTEXITCODE) { throw 'Fixture compilation failed' }
} finally {
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target }
}
Copy-Item -LiteralPath "$PSScriptRoot\tun_echo.py" -Destination $kit
# Test PowerShell's uppercase digest with the exact Python runtime shipped to the VM.
(Get-FileHash -LiteralPath $lab).Hash | Set-Content -LiteralPath "$kit\bridge.sha256" -Encoding ASCII
& "$package\runtime\python.exe" -I -B -S -X utf8 "$kit\tun_echo.py" --preflight --interface $InterfaceAlias
if ($LASTEXITCODE) { throw 'Fixture preflight failed. Do not deploy.' }

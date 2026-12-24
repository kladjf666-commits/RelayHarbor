# Ordinary regression only. No UAC, guest control or system setting writes.
$ErrorActionPreference='Stop'
$root=(Get-Item -LiteralPath "$PSScriptRoot\..").FullName
$out=Join-Path $root ('build\acceptance\T12-local-'+[guid]::NewGuid().ToString('N'))
$old=@{}
foreach ($key in 'RH_TEST_CORE','RH_TEST_EVIDENCE','RH_STANDALONE_DATA','RH_STANDALONE_PACKAGE','RH_SYSTEM_PROXY_REAL_TEST') {
    $old[$key]=[Environment]::GetEnvironmentVariable($key,'Process')
}
Push-Location -LiteralPath $root
try {
    $env:RH_TEST_CORE="$root\build\offline\mihomo\mihomo-windows-amd64-v1.exe"
    $env:RH_TEST_EVIDENCE="$out\results"
    $env:RH_STANDALONE_DATA="$out\data"
    $env:RH_STANDALONE_PACKAGE="$root\build\RelayHarbor-0.3-Beta-T12Check"
    Remove-Item Env:RH_SYSTEM_PROXY_REAL_TEST -ErrorAction SilentlyContinue
    New-Item -Path $env:RH_TEST_EVIDENCE,$env:RH_STANDALONE_DATA -ItemType Directory -Force | Out-Null
    Write-Output "Evidence: $out"
    & "$root\windows\build-standalone.ps1" -Release 0.3 -Variant T12Check -Test -TestDirectory "$out\ui"
    if ($LASTEXITCODE) { throw 'WPF regression failed.' }
    & "$root\windows\build-tun-lab.ps1" -Test -TestDirectory "$out\transport"
    if ($LASTEXITCODE) { throw 'Lab build failed.' }
    $p=$env:RH_STANDALONE_PACKAGE
    & "$p\runtime\python.exe" -I -S -B -X utf8 "$p\isolated_check.py" --work-dir "$out\portable"
    if ($LASTEXITCODE) { throw 'Portable check failed.' }
    $python=(Get-Command python.exe -CommandType Application | Where-Object Source -NotLike '*\Microsoft\WindowsApps\*' | Select-Object -First 1).Source
    if (!$python) {throw 'Local CPython is required for source tests.'}
    & $python -B -S -X utf8 -m unittest discover -s tests
    if ($LASTEXITCODE) {throw 'Source regression failed.'}
    Write-Output 'T12 ORDINARY REGRESSION OK. Not proof of TUN or full acceptance.'
} finally {
    Pop-Location
    foreach ($key in $old.Keys) {[Environment]::SetEnvironmentVariable($key,$old[$key],'Process')}
}

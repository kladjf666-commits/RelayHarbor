# T10 Windows one-click rerun. Uses only local components; never downloads.
param(
    [string]$OutDir = ("build\acceptance\T10-windows-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')),
    [ValidatePattern('^T10[A-Za-z0-9_-]+$')][string]$Variant = "T10Check",
    [switch]$SkipBuildUi,
    [string]$Firefox
)
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath "$PSScriptRoot\..").FullName
if ([IO.Path]::IsPathRooted($OutDir)) { $out = $OutDir } else { $out = Join-Path $root $OutDir }
New-Item -ItemType Directory -Force -Path $out | Out-Null
$python = (Get-Command python.exe -CommandType Application -ErrorAction Stop |
    Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' } | Select-Object -First 1).Source
if (!$python) { throw 'Local Python 3.9+ required (no automatic download).' }
& $python -I -S -B -c 'import sys;sys.exit(sys.version_info < (3,9))'
if ($LASTEXITCODE) { throw 'Local Python 3.9+ required.' }
$env:RH_TEST_EVIDENCE = Join-Path $out 'results'
$env:RH_STANDALONE_DATA = Join-Path $out 'data'
$env:RH_TEST_CORE = Join-Path $root 'build\offline\mihomo\mihomo-windows-amd64-v1.exe'
$env:RH_STANDALONE_PACKAGE = Join-Path $root "build\RelayHarbor-0.1-Beta-$Variant"
$env:RH_SYSTEM_PROXY_REAL_TEST = $null
New-Item -ItemType Directory -Force -Path $env:RH_TEST_EVIDENCE,$env:RH_STANDALONE_DATA | Out-Null
$failed = $false
Push-Location $root
try {
    $flags = @('-Variant', $Variant)
    if (!$SkipBuildUi) { $flags += @('-Test', '-TestDirectory', (Join-Path $out 'ui')) }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$root\windows\build-standalone.ps1" @flags > (Join-Path $out 'build-ui.log')
    if ($LASTEXITCODE) { throw 'T10 build failed. See build-ui.log.' }
    foreach ($suite in @(
        'tests\test_config_model.py',
        'tests\test_standalone.py',
        'tests\test_t06.py',
        'tests\test_t07.py',
        'tests\test_t09.py',
        'tests\test_t10.py'
    )) {
        $tag = [IO.Path]::GetFileNameWithoutExtension($suite)
        $log = Join-Path $out ($tag + '.log')
        Write-Host "=== $suite ==="
        $stdout = Join-Path $out ($tag + '.stdout.log')
        $proc = Start-Process -FilePath $python -WorkingDirectory $root -WindowStyle Hidden -Wait -PassThru `
            -ArgumentList @('-B', '-S', '-X', 'utf8', $suite) `
            -RedirectStandardError $log -RedirectStandardOutput $stdout
        $code = $proc.ExitCode
        Get-Content -LiteralPath $log,$stdout -Encoding UTF8 | ForEach-Object { Write-Host $_ }
        if ($code -ne 0) { $failed = $true }
        if ($tag -in @('test_t09','test_t10') -and (Select-String -LiteralPath $log -Pattern 'skipped=')) {
            $failed = $true
        }
    }
    if ($Firefox) {
        $exe = (Get-Item -LiteralPath $Firefox -ErrorAction Stop).FullName
        if ([IO.Path]::GetFileName($exe) -ine 'firefox.exe') { throw 'Expected local firefox.exe' }
        & $python -B -S -X utf8 tests\t10_firefox_real.py $env:RH_TEST_CORE $exe > (Join-Path $out 'firefox.log')
        if ($LASTEXITCODE) { $failed = $true }
    }
} finally {
    Pop-Location
}
if ($failed) { Write-Host 'T10 one-click rerun failed; see logs in the output directory.'; exit 1 }
Write-Host "T10 one-click rerun completed. Logs: $out"

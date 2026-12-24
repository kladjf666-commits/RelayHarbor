# T11 Windows one-click rerun for the 0.2 test variant. Never downloads.
param(
    [string]$OutDir = ("build\acceptance\T11-windows-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff')),
    [ValidatePattern('^T11[A-Za-z0-9_-]+$')][string]$Variant = "T11Check",
    [string]$Firefox = "",
    [switch]$SkipBuildUi,
    [switch]$SkipB01,
    [switch]$SkipIsolated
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
$env:RH_STANDALONE_V2 = Join-Path $out 'no-v2'
$env:RH_TEST_CORE = Join-Path $root 'build\offline\mihomo\mihomo-windows-amd64-v1.exe'
$env:RH_STANDALONE_PACKAGE = Join-Path $root "build\RelayHarbor-0.2-Beta-$Variant"
$env:RH_SYSTEM_PROXY_REAL_TEST = $null
New-Item -ItemType Directory -Force -Path $env:RH_TEST_EVIDENCE,$env:RH_STANDALONE_DATA | Out-Null
$failed = $false
Push-Location $root
try {
    $flags = @('-Release', '0.2', '-Variant', $Variant)
    if (!$SkipBuildUi) { $flags += @('-Test', '-TestDirectory', (Join-Path $out 'ui')) }
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$root\windows\build-standalone.ps1" @flags > (Join-Path $out 'build-ui.log')
    if ($LASTEXITCODE) { throw 'T11 0.2 build failed. See build-ui.log.' }
    foreach ($suite in @(
        'tests\test_config_model.py',
        'tests\test_standalone.py',
        'tests\test_t06.py',
        'tests\test_t07.py',
        'tests\test_t09.py',
        'tests\test_t10.py',
        'tests\test_t11.py'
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
        if ($tag -in @('test_t09','test_t10','test_t11') -and
            (Select-String -LiteralPath $log -Pattern 'skipped=')) {
            $failed = $true
        }
    }
    if (!$SkipB01) {
        $log = Join-Path $out 'B01.log'
        Write-Host '=== B01 unittest discover ==='
        $proc = Start-Process -FilePath $python -WorkingDirectory $root -WindowStyle Hidden -Wait -PassThru `
            -ArgumentList @('-B', '-S', '-X', 'utf8', '-m', 'unittest', 'discover', '-s', 'tests', '-v') `
            -RedirectStandardError $log -RedirectStandardOutput (Join-Path $out 'B01.stdout.log')
        Get-Content -LiteralPath $log -Encoding UTF8 -Tail 30 | ForEach-Object { Write-Host $_ }
        if ($proc.ExitCode -ne 0) { $failed = $true }
    }
    if ($Firefox) {
        $Firefox = (Get-Item -LiteralPath $Firefox -ErrorAction Stop).FullName
        $log = Join-Path $out 't10_firefox_real.log'
        $proc = Start-Process -FilePath $python -WorkingDirectory $root -WindowStyle Hidden -Wait -PassThru `
            -ArgumentList @('-B', '-S', '-X', 'utf8', 'tests\t10_firefox_real.py', ('"'+$env:RH_TEST_CORE+'"'), ('"'+$Firefox+'"')) `
            -RedirectStandardError $log -RedirectStandardOutput (Join-Path $out 't10_firefox_real.stdout.log')
        Get-Content -LiteralPath $log,$log.Replace('.log','.stdout.log') -Encoding UTF8 | ForEach-Object { Write-Host $_ }
        if ($proc.ExitCode -ne 0) { $failed = $true }
    }
    if (!$SkipIsolated -and !$failed) {
        $iso = Join-Path $env:TEMP ("RH-T11-Isolated-" + [Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Force -Path $iso | Out-Null
        try {
            Copy-Item -LiteralPath $env:RH_STANDALONE_PACKAGE -Destination (Join-Path $iso 'Package') -Recurse -Force
            $pkg = Join-Path $iso 'Package'
            $work = Join-Path $iso 'Work'
            $log = Join-Path $out 'isolated-check.log'
            $proc = Start-Process -FilePath $python -WorkingDirectory $pkg -WindowStyle Hidden -Wait -PassThru `
                -ArgumentList @('-I', '-S', '-B', '-X', 'utf8', 'isolated_check.py', '--work-dir', ('"'+$work+'"')) `
                -RedirectStandardError $log -RedirectStandardOutput (Join-Path $out 'isolated-check.stdout.log')
            Get-Content -LiteralPath $log,($log.Replace('.log','.stdout.log')) -Encoding UTF8 | ForEach-Object { Write-Host $_ }
            if ($proc.ExitCode -ne 0) { $failed = $true }
            if (!$failed) {
                & $python -I -B -S -X utf8 tests\t11_crash.py $pkg > (Join-Path $out 'crash.log')
                if ($LASTEXITCODE) { $failed = $true }
            }
        } finally {
            if ((Split-Path -Parent $iso) -ne [IO.Path]::GetFullPath($env:TEMP).TrimEnd('\') -or
                (Split-Path -Leaf $iso) -notmatch '^RH-T11-Isolated(?:Run)?-[a-f0-9]{32}$') { throw 'Invalid temp directory' }
            Remove-Item -LiteralPath $iso -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
} finally {
    Pop-Location
}
if ($failed) { Write-Host 'T11 one-click rerun failed; see logs in the output directory.'; exit 1 }
Write-Host "T11 one-click rerun completed. Logs: $out"

# T11-C isolated-machine offline smoke check. Requires only an extracted 0.2 package.
param(
    [Parameter(Mandatory=$true)][string]$Package,
    [string]$OutDir = ("build\acceptance\T11-isolated-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
)
$ErrorActionPreference = 'Stop'
$package = (Get-Item -LiteralPath $Package).FullName
if (!(Test-Path -LiteralPath (Join-Path $package 'package.json'))) { throw 'Not a 0.2 package directory (package.json missing).' }
if (![IO.Path]::IsPathRooted($OutDir)) { $OutDir = Join-Path (Get-Location).Path $OutDir }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$python = (Get-Command python.exe -CommandType Application -ErrorAction Stop |
    Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' } | Select-Object -First 1).Source
if (!$python) { throw 'Local Python 3.9+ required (development package; no download).' }
$iso = Join-Path $env:TEMP ("RH-T11-IsolatedRun-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $iso | Out-Null
$failed = $false
try {
    Copy-Item -LiteralPath $package -Destination (Join-Path $iso 'Package') -Recurse -Force
    $pkg = Join-Path $iso 'Package'
    $work = Join-Path $iso 'Work'
    $env:RH_SYSTEM_PROXY_REAL_TEST = $null
    $log = Join-Path $OutDir 'isolated-check.log'
    $proc = Start-Process -FilePath $python -WorkingDirectory $pkg -WindowStyle Hidden -Wait -PassThru `
        -ArgumentList @('-I', '-S', '-B', '-X', 'utf8', 'isolated_check.py', '--work-dir', ('"'+$work+'"')) `
        -RedirectStandardError $log -RedirectStandardOutput (Join-Path $OutDir 'isolated-check.stdout.log')
    Get-Content -LiteralPath $log,($log.Replace('.log','.stdout.log')) -Encoding UTF8 | ForEach-Object { Write-Host $_ }
    if ($proc.ExitCode -ne 0) { $failed = $true }
    Copy-Item -LiteralPath (Join-Path $package 'package.json') -Destination (Join-Path $OutDir 'package.json') -Force
    Copy-Item -LiteralPath (Join-Path $package 'VERSION-0.2-BETA.txt') -Destination (Join-Path $OutDir 'VERSION-0.2-BETA.txt') -Force
} finally {
    if ((Split-Path -Parent $iso) -ne [IO.Path]::GetFullPath($env:TEMP).TrimEnd('\') -or
        (Split-Path -Leaf $iso) -notmatch '^RH-T11-Isolated(?:Run)?-[a-f0-9]{32}$') { throw 'Invalid temp directory' }
    Remove-Item -LiteralPath $iso -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failed) { Write-Host 'T11 isolated check failed.'; exit 1 }
Write-Host "T11 isolated check passed. Logs: $OutDir"

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$buildDir = Join-Path $repoRoot 'build'
$srcFile  = Join-Path $PSScriptRoot 'MainForm.cs'
$manifest = Join-Path $PSScriptRoot 'app.manifest'
$icon     = Join-Path $repoRoot 'assets\RelayHarbor.ico'
$outExe   = Join-Path $buildDir '住宅 IP 助手.exe'

$cscCandidates = @(
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'),
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
)
$csc = $cscCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $csc) {
    Write-Error '未找到 .NET Framework 4 C# 编译器 (csc.exe)。'
    exit 1
}

if (-not (Test-Path $buildDir)) {
    New-Item -ItemType Directory -Path $buildDir -Force | Out-Null
}

$args = @(
    '/nologo',
    '/target:winexe',
    '/utf8output',
    '/optimize+',
    "/win32manifest:$manifest",
    "/win32icon:$icon",
    '/r:System.dll',
    '/r:System.Core.dll',
    '/r:System.Drawing.dll',
    '/r:System.Windows.Forms.dll',
    '/r:System.Web.Extensions.dll',
    "/out:$outExe",
    $srcFile
)

& $csc @args
if ($LASTEXITCODE -ne 0) {
    Write-Error "编译失败，退出码 $LASTEXITCODE"
    exit $LASTEXITCODE
}

Write-Host "已生成 $outExe"

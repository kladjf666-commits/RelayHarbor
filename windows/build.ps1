param([switch]$Test, [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Variant)
$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath "$PSScriptRoot\..").FullName
$out = Join-Path $root 'build\RelayHarbor'
if ($Variant) { $out = Join-Path $root "build\RelayHarbor-$Variant" }
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$csc = Join-Path $framework 'csc.exe'
if (!(Test-Path -LiteralPath $csc)) { throw 'Local .NET Framework 4 compiler required.' }
$python = (Get-Command python.exe -CommandType Application -ErrorAction Stop |
    Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' } | Select-Object -First 1).Source
if (!$python) { throw 'Local Python installation required.' }
& $python -I -S -B -c 'import sys;sys.exit(sys.version_info < (3,9))'
if ($LASTEXITCODE) { throw 'Local Python 3.9+ required.' }
New-Item -ItemType Directory -Force -Path $out | Out-Null
$common = @('/nologo','/optimize+','/utf8output','/codepage:65001',
    '/r:System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll,System.Xaml.dll,System.Xml.dll,Microsoft.CSharp.dll',
    "/lib:$framework\WPF",'/r:PresentationCore.dll,PresentationFramework.dll,WindowsBase.dll',
    "/resource:$PSScriptRoot\Main.xaml,Harbor.xaml","/win32icon:$root\assets\RelayHarbor.ico",
    "/win32manifest:$root\windows\app.manifest","$PSScriptRoot\Harbor.cs","$PSScriptRoot\AppCatalog.cs")
& $csc /target:winexe "/out:$out\RelayHarbor.exe" @common
if ($LASTEXITCODE) { throw 'Compilation failed' }
foreach ($path in @("$root\shared\control.py","$root\shared\browser_proxy.py","$PSScriptRoot\engine.py","$PSScriptRoot\routing.py",
                     "$PSScriptRoot\strict.py","$PSScriptRoot\firefox_binding.py","$PSScriptRoot\relay.py","$PSScriptRoot\guard.py")) {
    Copy-Item -LiteralPath $path -Destination $out -Force
}
[IO.File]::WriteAllText("$out\python.path",$python)
# Use only the installed WinGet metadata. The separate process keeps WinRT optional.
try {
    $package = Get-AppxPackage -Name Microsoft.DesktopAppInstaller -ErrorAction Stop | Select-Object -First 1
    if (!$package) { throw 'No App Installer' }
    $metadata = Join-Path $package.InstallLocation 'Microsoft.Management.Deployment.winmd'
    $adapter = Join-Path $out 'WinGet'
    New-Item -ItemType Directory -Force -Path $adapter | Out-Null
    $adapterArgs = @('/nologo','/target:exe','/codepage:65001',"/out:$adapter\Catalog.exe",'/r:System.Web.Extensions.dll',
        "/r:$framework\System.Runtime.dll","/r:$framework\System.Runtime.InteropServices.WindowsRuntime.dll",
        "/r:$env:WINDIR\System32\WinMetadata\Windows.Foundation.winmd","/r:$metadata","$PSScriptRoot\WinGetCatalog.cs")
    & $csc @adapterArgs
    if ($LASTEXITCODE) { throw 'Unsupported WinGet metadata' }
    Copy-Item -LiteralPath $metadata -Destination $adapter -Force
} catch {
    Write-Warning 'Optional WinGet catalog not built. Windows app discovery is still available.'
    $global:LASTEXITCODE = 0
}
if ($Test) {
    & $csc /target:exe /main:TestHarbor "/out:$out\..\HarborTests.exe" @common "$root\tests\harbor_ui.cs"
    if ($LASTEXITCODE) { throw 'Test compilation failed' }
    & "$out\..\HarborTests.exe" "$root\build" "$out"
    if ($LASTEXITCODE) { throw 'UI regression failed' }
}
Write-Output "$out\RelayHarbor.exe"

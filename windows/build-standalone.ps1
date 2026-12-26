param([switch]$Test, [ValidatePattern('^[A-Za-z0-9_-]+$')][string]$Variant, [string]$TestDirectory, [ValidateSet('1.2.4')][string]$Release = '1.2.4', [switch]$PackageOnly)
$ErrorActionPreference = 'Stop'
if ($PackageOnly -and $Test) { throw 'PackageOnly cannot be combined with -Test.' }
$root = (Get-Item -LiteralPath "$PSScriptRoot\..").FullName
$baseName = "RelayHarbor-$Release"
$out = Join-Path $root "build\$baseName"
if ($Variant) { $out = Join-Path $root "build\$baseName-$Variant" }
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$csc = Join-Path $framework 'csc.exe'
if (!(Test-Path -LiteralPath $csc)) { throw 'Local .NET Framework 4 compiler required.' }
if (!$PackageOnly) {
$python = (Get-Command python.exe -CommandType Application -ErrorAction Stop |
    Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' } | Select-Object -First 1).Source
if (!$python) { throw 'Local Python installation required.' }
& $python -I -S -B -c 'import sys;sys.exit(sys.version_info < (3,9))'
if ($LASTEXITCODE) { throw 'Local Python 3.9+ required.' }
}

$coreSource = Join-Path $root 'build\offline\mihomo\mihomo-windows-amd64-v1.exe'
$coreSha = '91252a65f22b21fe9185872f38b58e793c994bd2a3749df2327612c827eef292'
if (!(Test-Path -LiteralPath $coreSource)) {
    throw "Missing official Mihomo v1.19.35 core. Place mihomo-windows-amd64-v1.exe at $coreSource."
}
$sourceSha = (Get-FileHash -LiteralPath $coreSource -Algorithm SHA256).Hash.ToLowerInvariant()
if ($sourceSha -ne $coreSha) { throw "Mihomo core SHA-256 mismatch: $sourceSha" }

New-Item -ItemType Directory -Force -Path $out | Out-Null
$common = @('/nologo','/optimize+','/utf8output','/codepage:65001',
    '/r:System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll,System.Xaml.dll,System.Xml.dll,Microsoft.CSharp.dll',
    "/lib:$framework\WPF",'/r:PresentationCore.dll,PresentationFramework.dll,WindowsBase.dll',
    "/r:System.ServiceProcess.dll,System.Security.dll","$PSScriptRoot\TunStatus.cs","$PSScriptRoot\Speed.cs","$PSScriptRoot\Theme.cs",
    "/resource:$PSScriptRoot\Standalone.xaml,Standalone.xaml","/win32icon:$root\assets\RelayHarbor-Beacon.ico","/resource:$root\assets\RelayHarbor-Beacon.ico,RelayHarbor.ico",
    "/resource:$PSScriptRoot\update-public.xml,update-public.xml","$PSScriptRoot\UpdateCore.cs","$PSScriptRoot\UpdateUi.cs",
    "/win32manifest:$PSScriptRoot\standalone.manifest","$PSScriptRoot\Standalone.cs","$PSScriptRoot\Dashboard.cs","$PSScriptRoot\Atlas.cs","$PSScriptRoot\WorldMap.cs","$PSScriptRoot\AppCatalog.cs")
& $csc /target:winexe "/out:$out\RelayHarbor.exe" @common
if ($LASTEXITCODE) { throw 'RelayHarbor compilation failed' }

& $csc /nologo /optimize+ /utf8output /codepage:65001 /target:winexe /platform:x64 "/out:$out\Updater.exe" /r:System.IO.Compression.dll,System.Web.Extensions.dll,System.Windows.Forms.dll,Microsoft.CSharp.dll "/win32manifest:$PSScriptRoot\updater.manifest" "/resource:$PSScriptRoot\update-public.xml,update-public.xml" "$PSScriptRoot\UpdateCore.cs" "$PSScriptRoot\Updater.cs"
if ($LASTEXITCODE) { throw 'Updater compilation failed.' }

# Optional local WinGet catalog adapter; absence never blocks app search.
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
    Write-Warning 'Optional WinGet catalog not built. Windows app discovery and manual EXE selection still work.'
    $global:LASTEXITCODE = 0
}

foreach ($path in @("$PSScriptRoot\standalone.py","$PSScriptRoot\core_host.py","$PSScriptRoot\core_api.py",
                     "$PSScriptRoot\config_model.py","$PSScriptRoot\subscription_links.py","$PSScriptRoot\subscriptions.py","$PSScriptRoot\routing.py",
                     "$PSScriptRoot\subscription_fetch.py","$PSScriptRoot\subscription_vault.py",
                     "$PSScriptRoot\https_trust.py","$PSScriptRoot\cacert.pem","$PSScriptRoot\licenses\certifi-MPL-2.0.txt",
                     "$PSScriptRoot\subscription_policy.py","$PSScriptRoot\system_proxy.py",
                     "$PSScriptRoot\residential_policy.py","$PSScriptRoot\dashboard_probe.py","$PSScriptRoot\diagnostics.py","$PSScriptRoot\network_watch.py","$PSScriptRoot\xray_home.py",
                     "$PSScriptRoot\firefox_binding.py","$PSScriptRoot\strict.py",
                     "$PSScriptRoot\firefox_gate.py",
                     "$PSScriptRoot\migration.py","$PSScriptRoot\recovery.py",
                     "$PSScriptRoot\relay_repair.py","$PSScriptRoot\RelayHarborRepair.cmd",
                     "$PSScriptRoot\isolated_check.py",
                     "$root\shared\control.py","$root\shared\browser_proxy.py")) {
    Copy-Item -LiteralPath $path -Destination $out -Force
}
$caHash = (Get-FileHash -LiteralPath "$out\cacert.pem" -Algorithm SHA256).Hash.ToLowerInvariant()
if (![IO.File]::ReadAllText("$out\https_trust.py").Contains("CA_SHA256 = '$caHash'")) {
    throw 'Bundled certifi root certificate SHA-256 mismatch.'
}
$parser = Join-Path $PSScriptRoot 'rh_pyyaml'
$parserOut = Join-Path $out 'rh_pyyaml'
New-Item -ItemType Directory -Force -Path $parserOut | Out-Null
Copy-Item -Path "$parser\*.py" -Destination $parserOut -Force
Copy-Item -LiteralPath "$parser\LICENSE" -Destination $parserOut -Force
Copy-Item -LiteralPath "$parser\NOTICE.md" -Destination $parserOut -Force

$coreOut = Join-Path $out 'mihomo'
New-Item -ItemType Directory -Force -Path $coreOut | Out-Null
$coreTarget = Join-Path $coreOut 'mihomo-windows-amd64-v1.exe'
Copy-Item -LiteralPath $coreSource -Destination $coreTarget -Force
$packedSha = (Get-FileHash -LiteralPath $coreTarget -Algorithm SHA256).Hash.ToLowerInvariant()
if ($packedSha -ne $coreSha) { throw "Packaged core SHA-256 mismatch: $packedSha" }
$bridgeSource = [IO.File]::ReadAllText("$PSScriptRoot\tun_bridge.py")
$bridge = Join-Path $out 'RelayHarbor.Tun.exe'
& $csc /nologo /optimize+ /utf8output /codepage:65001 /target:exe /platform:x64 "/out:$bridge" "$PSScriptRoot\TunBridge.cs"
if ($LASTEXITCODE) { throw 'TUN bridge compilation failed' }
$bridgeSource = $bridgeSource.Replace('BUILD_TUN_SHA',(Get-FileHash -LiteralPath $bridge).Hash.ToLowerInvariant())
[IO.File]::WriteAllText("$out\tun_bridge.py",$bridgeSource)

$versionText = "RelayHarbor Windows $Release x64`r`nMihomo v1.19.35 ($coreSha)`r`nCPython 3.14.7 x64 embedded`r`n"
$runtime = "$root\build\offline\runtime"
if (!(Test-Path "$runtime\python.exe")) { throw 'Missing local embedded CPython 3.14.7 AMD64 runtime.' }
New-Item -ItemType Directory -Force "$out\runtime" | Out-Null
Get-ChildItem -LiteralPath $runtime -File | Where-Object { $_.Extension -in '.pyd','.dll','.zip','._pth' -or $_.Name -in 'python.exe','LICENSE.txt' } |
    Copy-Item -Destination "$out\runtime" -Force
$xrayName = 'Xray-windows-64.zip'
$xraySource = Join-Path $root "build\offline\xray\$xrayName"
$xrayTarget = Join-Path $out $xrayName
Copy-Item -LiteralPath $xraySource -Destination $xrayTarget -Force
if (Test-Path -LiteralPath $xrayTarget) {
    $xrayHash = (Get-FileHash -LiteralPath $xrayTarget -Algorithm SHA256).Hash.ToLowerInvariant()
    if (![IO.File]::ReadAllText("$out\xray_home.py").Contains("SHA256 = '$xrayHash'")) {
        throw 'Expected original Xray-windows-64.zip v26.12.22 from XTLS/Xray-core.'
    }
    $versionText += "Default HTTP residential outbound: Xray v26.12.22 (MPL-2.0). Source: https://github.com/XTLS/Xray-core/tree/v26.12.22`r`n"
}
[IO.File]::WriteAllText("$out\VERSION.txt",$versionText)
$manifestFiles = @(Get-ChildItem -LiteralPath $out -Recurse -File | Where-Object {
    $_.Name -ne 'package.json' -and $_.FullName -notlike '*\__pycache__\*'
} | Sort-Object FullName | ForEach-Object {
    $rel = $_.FullName.Substring($out.Length + 1).Replace('\','/')
    [ordered]@{ path = $rel; bytes = $_.Length;
        sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
})
$manifest = [ordered]@{
    name = 'RelayHarbor'; version = $Release; edition = 'windows-standalone'
    core = [ordered]@{ path = 'mihomo/mihomo-windows-amd64-v1.exe'; file = 'mihomo-windows-amd64-v1.exe';
        version = 'v1.19.35'; sha256 = $coreSha; architecture = 'amd64' }
    yaml = [ordered]@{ module = 'rh_pyyaml'; version = '6.0.3'; libyaml = $false }
    runtime = [ordered]@{ distribution = 'CPython 3.14.7 embedded amd64'; python_path_file = 'runtime/python.exe' }
    xray = [ordered]@{ version = 'v26.12.22'; path = $xrayName; sha256 = $xrayHash }
    features = @('crash-recovery-journal','independent-relay-repair','firefox-binding','residential-chain','residential-profiles','tun','smart-failover','diagnostics')
    files = $manifestFiles
}
$manifest | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath "$out\package.json" -Encoding UTF8
if ($PackageOnly) {
    Write-Output "Packaged without executing the runtime. Verify in the offline guest: $out"
    return
}
& $python -I -S -B -X utf8 -c 'import sys;sys.path.insert(0,sys.argv[1]);import rh_pyyaml as y,config_model as m,standalone as st,residential_policy as rp,firefox_binding as fb,firefox_gate as fg,strict as sg,browser_proxy as bp,migration as mg,recovery as rc,relay_repair as rr;assert m.yaml is y and y.__version__ == sys.argv[2] and not y.__with_libyaml__;m.parse_source(sys.argv[3]);assert st.DEFAULT_VERSION == sys.argv[4] and st.PACKAGE_VERSION == sys.argv[8] and st.CORE_VERSION == sys.argv[5] and rp.RESIDENTIAL_PREFIX == sys.argv[6] and sg.StrictIngress.parse is not None and fg.FirefoxGate is not None and fb.preferences(1)[sys.argv[7]] == 1 and mg.MIGRATION_VERSION == 1 and rc.JOURNAL_VERSION == 1 and rr.main is not None' $out '6.0.3' 'proxies: []' $Release 'v1.19.35' '__rh_home_' 'network.proxy.type' $Release
if ($LASTEXITCODE) { throw 'Bundled offline runtime check failed.' }

if ($Test) {
    $testRoot = if ($TestDirectory) { [IO.Path]::GetFullPath($TestDirectory) } else { Join-Path $root 'build' }
    New-Item -ItemType Directory -Force -Path $testRoot | Out-Null
    $testFlags = $common | Where-Object { $_ -like '/r:*' -or $_ -like '/lib:*' }
    & $csc /nologo /utf8output /codepage:65001 /target:exe /main:TestStandalone "/out:$testRoot\StandaloneTests.exe" @testFlags "/r:$out\RelayHarbor.exe" "$root\tests\standalone_ui.cs"
    if ($LASTEXITCODE) { throw 'Standalone UI test compilation failed.' }
    & "$testRoot\StandaloneTests.exe" "$testRoot" "$out"
    if ($LASTEXITCODE) { throw 'Standalone UI regression failed.' }
    & $csc /nologo /utf8output /codepage:65001 /target:exe /main:TestT06 "/out:$testRoot\T06UiTests.exe" @testFlags "/r:$out\RelayHarbor.exe" "$root\tests\t06_ui.cs"
    if ($LASTEXITCODE) { throw 'T06 UI test compilation failed.' }
    & "$testRoot\T06UiTests.exe" "$testRoot" "$out"
    if ($LASTEXITCODE) { throw 'T06 UI regression failed.' }
    & $csc /nologo /utf8output /codepage:65001 /target:exe /main:TestT07 "/out:$testRoot\T07UiTests.exe" @testFlags "/r:$out\RelayHarbor.exe" "$root\tests\t07_ui.cs"
    if ($LASTEXITCODE) { throw 'T07 UI test compilation failed.' }
    & "$testRoot\T07UiTests.exe" "$testRoot" "$out"
    if ($LASTEXITCODE) { throw 'T07 UI regression failed.' }
    & $csc /nologo /utf8output /codepage:65001 /target:exe /main:TestT08 "/out:$testRoot\T08UiTests.exe" @testFlags "/r:$out\RelayHarbor.exe" "$root\tests\t08_ui.cs"
    if ($LASTEXITCODE) { throw 'T08 UI test compilation failed.' }
    # Explorer may reject notification icons from a Documents checkout.
    # Exercise the real notification area with the test host in local temp.
    $trayTest = Join-Path ([IO.Path]::GetTempPath()) ("RelayHarbor-T08-" + [Guid]::NewGuid().ToString('N') + ".exe")
    Copy-Item -LiteralPath "$testRoot\T08UiTests.exe" -Destination $trayTest
    try {
        & $trayTest "$testRoot" "$out"
        if ($LASTEXITCODE) { throw 'T08 UI regression failed.' }
    } finally {
        Remove-Item -LiteralPath $trayTest -Force
    }
    & $csc /nologo /utf8output /codepage:65001 /target:exe /main:TestT09 "/out:$testRoot\T09UiTests.exe" @testFlags "/r:$out\RelayHarbor.exe" "$root\tests\t09_ui.cs"
    if ($LASTEXITCODE) { throw 'T09 UI test compilation failed.' }
    & "$testRoot\T09UiTests.exe" "$testRoot" "$out"
    if ($LASTEXITCODE) { throw 'T09 UI test failed.' }
    & $csc /nologo /utf8output /codepage:65001 /target:exe /main:TestT10 "/out:$testRoot\T10UiTests.exe" @testFlags "/r:$out\RelayHarbor.exe" "$root\tests\t10_ui.cs"
    if ($LASTEXITCODE) { throw 'T10 UI test compilation failed.' }
    & "$testRoot\T10UiTests.exe" "$testRoot" "$out"
    if ($LASTEXITCODE) { throw 'T10 UI test failed.' }
    & $csc /nologo /utf8output /codepage:65001 /target:exe /main:TestT11 "/out:$testRoot\T11UiTests.exe" @testFlags "/r:$out\RelayHarbor.exe" "$root\tests\t11_ui.cs"
    if ($LASTEXITCODE) { throw 'T11 UI test compilation failed.' }
    & "$testRoot\T11UiTests.exe" "$testRoot" "$out"
    if ($LASTEXITCODE) { throw 'T11 UI test failed.' }
    & $csc /nologo /utf8output /codepage:65001 /target:exe /main:TestT12 "/out:$testRoot\T12UiTests.exe" @testFlags "/r:$out\RelayHarbor.exe" "$root\tests\t12_ui.cs"
    if ($LASTEXITCODE) { throw 'T12 UI test compilation failed.' }
    & "$testRoot\T12UiTests.exe" "$testRoot" "$out"
    if ($LASTEXITCODE) { throw 'T12 UI test failed.' }
}
Write-Output "$out\RelayHarbor.exe"

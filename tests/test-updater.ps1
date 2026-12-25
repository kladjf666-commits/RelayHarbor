param([switch]$PublicCheck)
$ErrorActionPreference='Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    $version="1.2.3"
    $out=(New-Item -ItemType Directory -Force "build/acceptance/windows/$version/updater").FullName
    $csc="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
    & $csc /nologo /utf8output /codepage:65001 /target:exe /platform:x64 /main:UpdateChecks "/out:$out\UpdateChecks.exe" /r:System.IO.Compression.dll,System.Web.Extensions.dll,System.Windows.Forms.dll,Microsoft.CSharp.dll "/resource:$pwd\windows\update-public.xml,update-public.xml" windows\UpdateCore.cs windows\Updater.cs tests\update_checks.cs
    if($LASTEXITCODE){throw 'Update checks failed'}
    $stage=Join-Path $out ([Guid]::NewGuid().ToString("N"))
    & "$out\UpdateChecks.exe" "$pwd\build\releases\windows\$version\RelayHarbor-${version}-Windows-x64.zip" $stage $version
    if($LASTEXITCODE){throw 'Update checks failed'}
    $fw="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
    $appPath=(Resolve-Path "build/RelayHarbor-$version").Path
    & "$fw\csc.exe" /nologo /utf8output /codepage:65001 /target:exe "/out:$out\UpdateUiChecks.exe" /r:System.dll,System.Core.dll,System.Drawing.dll,System.Windows.Forms.dll,System.Web.Extensions.dll,System.Xaml.dll,System.Xml.dll,Microsoft.CSharp.dll "/lib:$fw\WPF" /r:PresentationCore.dll,PresentationFramework.dll,WindowsBase.dll /r:System.ServiceProcess.dll "/r:$appPath\RelayHarbor.exe" "$pwd\tests\update_ui.cs"
    if($LASTEXITCODE){throw 'Update UI checks failed'}
    if($PublicCheck){ & "$out\UpdateUiChecks.exe" $appPath --public }
    else { & "$out\UpdateUiChecks.exe" $appPath }
    if($LASTEXITCODE){throw 'Update UI checks failed'}
} finally { Pop-Location }

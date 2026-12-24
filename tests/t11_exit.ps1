# Run in a fresh PowerShell process. All writes stay under a new evidence folder.
param(
    [Parameter(Mandatory=$true)][string]$Package,
    [Parameter(Mandatory=$true)][string]$OutDir
)
$ErrorActionPreference='Stop'
$o=(New-Item -ItemType Directory -Path $OutDir -Force).FullName
$env:RH_STANDALONE_PACKAGE=(Get-Item -LiteralPath $Package).FullName
$env:RH_SYSTEM_PROXY_REAL_TEST=$null
$d="$o\ui-exit"
New-Item -ItemType Directory -Force $d|Out-Null
$b=$env:RH_STANDALONE_PACKAGE
Copy-Item -LiteralPath "$b\RelayHarbor-Beta.exe" -Destination $d -Force
$fw="$env:windir\Microsoft.NET\Framework64\v4.0.30319"
& "$fw\csc.exe" /nologo /target:exe "/out:$d\Exit.exe" "/r:$d\RelayHarbor-Beta.exe" "/lib:$fw\WPF" '/r:System.Xaml.dll,PresentationCore.dll,PresentationFramework.dll,WindowsBase.dll,System.Windows.Forms.dll' "$PSScriptRoot\t11_exit.cs"
if($LASTEXITCODE){throw "compile $LASTEXITCODE"}
$env:RH_STANDALONE_DATA=Join-Path $d ([guid]::NewGuid().ToString('N'))
$env:RH_STANDALONE_V2="$d\no-v2"
$start=[Diagnostics.ProcessStartInfo]::new("$d\Exit.exe")
$start.UseShellExecute=$false
$start.CreateNoWindow=$true
$start.RedirectStandardOutput=$true
$start.RedirectStandardInput=$true
$start.Arguments='"'+$b+'"'
$ui=[Diagnostics.Process]::Start($start)
try{
    $line=$ui.StandardOutput.ReadLineAsync()
    if(!$line.Wait(45000) -or !$line.Result){throw "WPF fixture did not connect $($ui.ExitCode)"}
    $ids=$line.Result.Split(' ')
    $worker=Get-Process -Id $ids[0]
    $core=Get-Process -Id $ids[1]
    if($core.Path -ne "$b\mihomo\mihomo-windows-amd64-v1.exe" -or $worker.ProcessName -ne 'python'){throw 'unexpected fixture processes'}
    $ui.Kill()
    if(!$ui.WaitForExit(6000) -or !$worker.WaitForExit(14000) -or !$core.WaitForExit(6000)){throw 'child survived'}
    $data=$env:RH_STANDALONE_DATA
    if((Test-Path "$data\applying.bin") -or (Get-ChildItem "$data\cores" -Filter 'rh-core-*')){throw 'cleanup incomplete'}
    $listener=[Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback,[int]$ids[2])
    try{$listener.Start()}finally{$listener.Stop()}
    'WPF host forced exit: backend, core stopped; no journal or instance residue; port reusable' | Tee-Object -FilePath "$o\ui-exit.log"
} finally {if(!$ui.HasExited){$ui.Kill()}}

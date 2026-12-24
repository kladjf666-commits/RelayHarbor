# Runs only inside an offline guest from a new, protected verified kit.
$ErrorActionPreference='Stop'
$bios=Get-ItemProperty -LiteralPath 'HKLM:\HARDWARE\DESCRIPTION\System\BIOS'
if($bios.SystemManufacturer -ne 'Microsoft Corporation' -or $bios.SystemProductName -ne 'Virtual Machine' -or ![Environment]::Is64BitProcess){throw 'Requires an x64 Hyper-V guest.'}
$kit=Split-Path $PSScriptRoot -Leaf
if($kit -notmatch '^RH-T12-[0-9a-f]{8}$' -or (Split-Path $PSScriptRoot -Parent) -ne [Environment]::GetFolderPath('ProgramFiles')){throw 'Unexpected kit directory.'}
if(!([Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)){throw 'Authorize guest installation first.'}
Set-Location -LiteralPath $PSScriptRoot
$control=Join-Path $PSScriptRoot 't12_isolated.ps1'
function Write-LabEvent([string]$line){
    [IO.File]::AppendAllText("$PSScriptRoot\audit.log",[DateTime]::UtcNow.ToString('s')+" "+$line+[Environment]::NewLine)
    Write-Host $line
}
if(Test-Path -LiteralPath "$PSScriptRoot\audit.log"){throw 'Use a fresh kit.'}
$appDir=Join-Path $env:ProgramFiles 'RelayHarborTunLab03-Apps'
$serviceDir=Join-Path $env:ProgramFiles 'RelayHarborTunLab03'
$launcher="$PSScriptRoot\RelayHarbor.TunLab.exe"

function Test-InvalidKit {
    $bad=Join-Path $PSScriptRoot 'invalid'
    [void](New-Item -ItemType Directory -Path $bad)
    [IO.File]::Copy($control,"$bad\t12_isolated.ps1")
    [IO.File]::Copy("$PSScriptRoot\network-before.json","$bad\network-before.json")
    foreach($name in 'RelayHarbor.TunLab.exe','mihomo-windows-amd64-v1.exe'){
        [IO.File]::WriteAllText("$bad\$name",'Not an executable')
    }
    $denied=$false
    try{& "$bad\t12_isolated.ps1" -Action Install}
    catch{if($_.Exception.Message -ne 'Lab hash or path mismatch.'){throw};$denied=$true}
    if(!$denied -or (Test-Path $serviceDir) -or (Get-Service RelayHarborTunLab03 -ErrorAction SilentlyContinue)){throw 'Installation did not fail cleanly'}
    Write-LabEvent 'INVALID_HASH_DENIED'
}

function Test-LiveStop {
    $watch=[IO.FileSystemWatcher]::new($serviceDir,'test-held')
    try{
        $watch.EnableRaisingEvents=$true
        $proc=Start-Process -FilePath $launcher -ArgumentList '--limited-hold' -WindowStyle Hidden -PassThru
        $null=$watch.WaitForChanged([IO.WatcherChangeTypes]::Created,13000)
        if(!(Test-Path -LiteralPath "$serviceDir\test-held" -PathType Leaf)){throw 'Did not receive a live TCP confirmation.'}
        $reg=Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Services\RelayHarborTunLab03'
        if($reg.ImagePath -ne ('"'+$serviceDir+'\RelayHarbor.TunLab.exe"')){throw 'Changed service image.'}
        Stop-Service -Name RelayHarborTunLab03
        if(!$proc.WaitForExit(12000) -or $proc.ExitCode -ne 0){throw 'No client stop acknowledgement.'}
    }finally{$watch.Dispose()}
    if((Test-Path "$serviceDir\pending") -or (Test-Path "$serviceDir\test-held") -or
       ([Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces() | Where-Object Name -eq 'RH-Lab03')){
        throw 'Resources remain after service stop.'
    }
    Write-LabEvent 'LIVE_STOP_CLEAN'
    Start-Service -Name RelayHarborTunLab03
    & $launcher --limited-status
    if($LASTEXITCODE){throw 'Service did not recover after live stop.'}
    Write-LabEvent 'LIVE_RESTART_OK'
}

function Test-AppPaths {
    if(Test-Path -LiteralPath $appDir){throw 'Unexpected app test directory.'}
    [void](New-Item -ItemType Directory -Path $appDir)
    try{
        foreach($name in 'A','B'){
            [void](New-Item -ItemType Directory -Path "$appDir\$name")
            [IO.File]::Copy($launcher,"$appDir\$name\RhProbe.exe",$false)
        }
        & $launcher --limited-apps
        if($LASTEXITCODE){throw 'Process path test failed.'}
        Write-LabEvent 'APP_PATH_ABA_OK'
    }finally{
        foreach($name in 'A','B'){
            if(Test-Path -LiteralPath "$appDir\$name"){
                [IO.File]::Delete("$appDir\$name\RhProbe.exe")
                [IO.Directory]::Delete("$appDir\$name",$false)
            }
        }
        [IO.Directory]::Delete($appDir,$false)
    }
}
$rc=1
$client=1
try{
    Write-LabEvent ("BEGIN build="+(Get-ItemProperty -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').CurrentBuildNumber)
    & $control -Action Baseline
    Write-LabEvent 'BASELINE_OK'
    Test-InvalidKit
    try{
        & $control -Action Install
        Write-LabEvent 'INSTALLED'
        & "$PSScriptRoot\RelayHarbor.TunLab.exe" --limited-proof
        $client=$LASTEXITCODE
        Write-LabEvent "CLIENT_FINISHED rc=$client"
        if($client -eq 0){
            # A second session disconnects after the TCP echo. Stop and restart
            # only the verified service installed by this run.
            & "$PSScriptRoot\RelayHarbor.TunLab.exe" --limited-drop
            if($LASTEXITCODE){throw 'Second probe could not send the live TCP control.'}
            Write-LabEvent 'CLIENT_DROPPED'
            Start-Sleep -Seconds 2
            $service=Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Services\RelayHarborTunLab03'
            $expected=Join-Path $env:ProgramFiles 'RelayHarborTunLab03\RelayHarbor.TunLab.exe'
            if($service.ImagePath -ne ('"'+$expected+'"')){throw 'Unexpected service owner.'}
            Stop-Service -Name RelayHarborTunLab03
            Start-Service -Name RelayHarborTunLab03
            & "$PSScriptRoot\RelayHarbor.TunLab.exe" --limited-status
            if($LASTEXITCODE){throw 'Unverified service state after client loss.'}
            Write-LabEvent 'RESTART_CHECK_OK'
            Test-LiveStop
            Test-AppPaths
        }
    } finally {
        if(Test-Path -LiteralPath "$env:ProgramFiles\RelayHarborTunLab03"){
            & $control -Action Remove
            Write-LabEvent 'REMOVED'
        }
    }
    Start-Sleep -Seconds 3
    & $control -Action Compare
    Write-LabEvent 'LAB_NETWORK_STATE_MATCH'
    if($client -eq 0){$rc=0}
} catch {
    Write-LabEvent ("FAILED "+$_.Exception.Message+" line="+$_.InvocationInfo.ScriptLineNumber)
    if((Test-Path -LiteralPath "$PSScriptRoot\network-before.json") -and !(Test-Path -LiteralPath "$PSScriptRoot\network-after.json")){
        try{& $control -Action Compare; Write-LabEvent 'CLEANUP_DIFF_MATCH_AFTER_FAILURE'}catch{Write-LabEvent 'CHECKPOINT_REVIEW_REQUIRED'}
    }
    $rc=1
} finally {
    foreach($file in "$PSScriptRoot\service.log","$env:ProgramFiles\RelayHarborTunLab03\lab.log"){
        if(Test-Path -LiteralPath $file){Get-Content -LiteralPath $file -Tail 14}
    }
}
if($rc -eq 0){Write-Host 'T12 BATCH OK - LIVE STOP, APP PATH, NETWORK DIFF' -ForegroundColor Green}
else{Write-Host 'TEST INCOMPLETE - please preserve output' -ForegroundColor Red}
exit $rc

param([Parameter(Mandatory)][string]$Kit,[switch]$WaitForSignal)
$ErrorActionPreference='Stop'
$out=(Get-Item -LiteralPath $Kit).FullName
foreach($item in 'RelayHarbor.TunLab.exe','mihomo-windows-amd64-v1.exe','t12_isolated.ps1','t12_guest.ps1'){
    if(!(Test-Path -LiteralPath "$out\$item" -PathType Leaf)){throw 'Rebuild the offline bundle with t12_stage.ps1 first.'}
}
$token=[guid]::NewGuid().ToString('N')
$log=Join-Path $out "host-$Token.log"
$sha=(Get-FileHash -LiteralPath "$out\T12.zip").Hash
$launcher=(Get-FileHash -LiteralPath "$out\T12-Test.cmd").Hash
$ready=[Threading.EventWaitHandle]::new($false,'ManualReset',"Local\RHready-$token")
$done=[Threading.EventWaitHandle]::new($false,'ManualReset',"Local\RHdone-$token")
try {
    $arg='-NoProfile -ExecutionPolicy Bypass -File "'+$PSScriptRoot+'\t12_hyperv.ps1" -Kit "'+$out+'" -Token '+$token+' -ZipHash '+$sha+' -LauncherHash '+$launcher
    $proc=Start-Process -FilePath "$env:WINDIR\System32\WindowsPowerShell\v1.0\powershell.exe" -WindowStyle Hidden -Verb RunAs -ArgumentList $arg -PassThru
    Write-Output "PID $($proc.Id), log $log, token $token"
    if(!$ready.WaitOne(140000)){throw 'Transfer readiness timeout'}
    Get-Content -LiteralPath $log -Tail 6
    if(!$WaitForSignal -and (Select-String -LiteralPath $log -Pattern '^READY ' -Quiet)){
        [void](Read-Host 'Run the listed batch in the guest. After it finishes, press Enter here to collect the results')
        [void]$done.Set()
    }
    $proc.WaitForExit()
    Get-Content -LiteralPath $log -Tail 15
    if($proc.ExitCode){throw "Host error $($proc.ExitCode)"}
}finally{$ready.Dispose();$done.Dispose()}

# Offline batch for the dedicated Hyper-V test machine. This process is
# one-shot. No credentials, task registrations, or generic command channel.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Kit,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{32}$')][string]$Token,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ZipHash,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$LauncherHash
)
$ErrorActionPreference='Stop'
$out=(Get-Item -LiteralPath $Kit).FullName
$log=Join-Path $out "host-$Token.log"
function Add-Result([string]$text){$text|Out-File -FilePath $log -Append -Encoding utf8}
# Keep the machine-specific allowlist outside source control.
$vmId=[guid]::ParseExact([IO.File]::ReadAllText((Join-Path $PSScriptRoot '..\build\acceptance\T12-vm-id.txt')).Trim(),'D')
if($vmId -eq [guid]::Empty){throw 'Missing dedicated guest ID'}
function Get-OfflineLab {
    $target=Get-VM -Name RelayHarbor-Test
    if($target.Id -ne $vmId -or
        @($target|Get-VMNetworkAdapter|Where-Object SwitchName).Count){throw 'Wrong VM or network connected'}
    $vhds=@($target|Get-VMHardDiskDrive)
    if($vhds.Count -ne 1 -or !$vhds[0].Path.StartsWith('E:\Hyper-V\RelayHarbor-Test\',[StringComparison]::OrdinalIgnoreCase)){throw 'Wrong disk'}
    if(!(Get-VMSnapshot -VMName $target.Name -Name 'T12-before-20261219-183307')){throw 'Missing pre-test checkpoint'}
    return $target
}
try {
    $ready=[Threading.EventWaitHandle]::OpenExisting("Local\RHready-$Token")
    $done=[Threading.EventWaitHandle]::OpenExisting("Local\RHdone-$Token")
    if((Get-FileHash -LiteralPath "$out\T12.zip").Hash -ne $zipHash -or
        (Get-FileHash -LiteralPath "$out\T12-Test.cmd").Hash -ne $LauncherHash){throw 'Kit modified'}
    $cmd=[IO.File]::ReadAllText("$out\T12-Test.cmd")
    if(!$cmd.Contains($zipHash) -or $cmd -notmatch 'C:\\(RH-T12-[0-9a-f]{8})\\T12.zip'){throw 'Incorrect guest path'}
    $dir=$Matches[1]
    $vm=Get-OfflineLab
    Add-Result "Initial state $($vm.State)"
    if($vm.State -in 'Off','Saved'){Start-VM -VM $vm}
    elseif($vm.State -eq 'Paused'){Resume-VM -VM $vm}
    elseif($vm.State -ne 'Running'){throw 'VM transitioning'}
    Wait-VM -VM $vm -For Heartbeat -Timeout 90 -Delay 4
    $vm=Get-OfflineLab
    if($vm.State -ne 'Running'){throw 'Not running'}
    $svc=$vm|Get-VMIntegrationService|Where-Object Name -eq (-join [char[]](0x6765,0x5bbe,0x670d,0x52a1,0x63a5,0x53e3))
    if(!$svc){throw 'No Guest Service Interface'}
    $enabled=$svc.Enabled
    try{
        if(!$enabled){Enable-VMIntegrationService -VMName $vm.Name -Name $svc.Name;Start-Sleep -Seconds 3}
        Copy-VMFile -VM $vm -SourcePath "$out\T12.zip" -DestinationPath "C:\$dir\T12.zip" -CreateFullPath -FileSource Host
        $label='T12-Batch-'+$token.Substring(0,4)+'.cmd'
        Copy-VMFile -VM $vm -SourcePath "$out\T12-Test.cmd" -DestinationPath "C:\Users\Public\Desktop\$label" -CreateFullPath -FileSource Host
    }finally{
        if(!$enabled){Disable-VMIntegrationService -VMName $vm.Name -Name $svc.Name}
        if(($vm|Get-VMIntegrationService|Where-Object Name -eq $svc.Name).Enabled -ne $enabled){throw 'Guest interface not restored'}
        Add-Result 'Guest interface restored'
    }
    Add-Result "READY $label"
    [void]$ready.Set()
    if(!$done.WaitOne(900000)){throw 'Guest wait timed out. No checkpoint requested.'}
    $vm=Get-OfflineLab
    if($vm.State -ne 'Running'){throw 'VM offline'}
    $tag='T12-result-'+(Get-Date -Format 'yyyyMMdd-HHmmss')
    $snapshot=Checkpoint-VM -VM $vm -SnapshotName $tag -Passthru
    if(!$snapshot){$snapshot=Get-VMSnapshot -VMName $vm.Name -Name $tag}
    $drives=@(Get-VMHardDiskDrive -VMSnapshot $snapshot)
    if ($drives.Count -ne 1){throw 'Unexpected disks'}
    $file=$drives[0].Path
    if (!$file.StartsWith('E:\Hyper-V\RelayHarbor-Test\',[StringComparison]::OrdinalIgnoreCase) -or ($vm|Get-VMHardDiskDrive).Path -eq $file){throw 'Unexpected path'}
    Add-Result "$tag offline checkpoint"
    $dest=New-Item -ItemType Directory -Path (Join-Path $out $tag)
    $sub=New-Item -ItemType Directory -Path (Join-Path $dest.FullName 'volume')
    $mount=$sub.FullName+'\'
    $vhd=Mount-VHD -Path $file -ReadOnly -NoDriveLetter -Passthru
    try {
        $disk=Get-Disk -Number $vhd.DiskNumber
        if(!$disk.IsReadOnly -or $disk.IsBoot -or $disk.IsSystem){throw 'Expected guest read-only disk'}
        $part=$disk|Get-Partition|Sort-Object Size -Descending|Select-Object -First 1
        $vol=$part|Get-Volume
        if ($vol.FileSystem -ne 'NTFS' -or $vol.Size -lt 20GB){throw 'Unexpected volume'}
        $part|Add-PartitionAccessPath -AccessPath $mount
        try {

            $programs=Join-Path $mount 'Program Files'
            if((Get-Item -LiteralPath $programs -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Unexpected directory'}
            $kitName='kit'
            $expected=$zipHash
            $matchesFound=@(foreach($folder in (Get-ChildItem -LiteralPath $programs -Directory -Filter 'RH-T12-*')){
                if($folder.Name -notmatch '^RH-T12-[0-9a-f]{8}$' -or ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint)){continue}
                $archive=Get-Item -LiteralPath (Join-Path $folder.FullName 'package.zip') -ErrorAction SilentlyContinue
                if($archive -and $archive.Length -lt 72MB -and !($archive.Attributes -band [IO.FileAttributes]::ReparsePoint) -and (Get-FileHash -LiteralPath $archive.FullName).Hash -eq $expected){$folder}
            })
            if(!$matchesFound.Count){throw 'No matching guest kit'}
            $evidence=New-Item -ItemType Directory -Path (Join-Path $dest.FullName $kitName)
            $base=($matchesFound | Sort-Object CreationTimeUtc -Descending | Select-Object -First 1).FullName
            $service=Join-Path $programs 'RelayHarborTunLab03'
            foreach($folder in @($programs,$base,$service)){
                if(!(Test-Path -LiteralPath $folder)){continue}
                $item=Get-Item -LiteralPath $folder -Force
                if($item.Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Unexpected link'}
            }
            $residue=(Test-Path -LiteralPath $service) -or (Test-Path -LiteralPath ($service+'-Apps'))
            Add-Result "Service or apps directory remaining: $residue"
            foreach($name in 'RelayHarbor.TunLab.exe','mihomo-windows-amd64-v1.exe','t12_isolated.ps1','t12_guest.ps1','package.zip'){
                $entry=Get-Item -LiteralPath "$base\$name" -Force
                if($entry.Length -gt 72MB -or ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Invalid package file'}
                $local=if($name -eq 'package.zip'){'T12.zip'}else{$name}
                if((Get-FileHash -LiteralPath $entry.FullName).Hash -ne (Get-FileHash -LiteralPath "$out\$local").Hash){throw 'Kit hash mismatch'}
            }
            Add-Result "ZIP, helper, core and both scripts match $kitName"
            foreach($name in 'audit.log','service.log','network-before.json','network-after.json','lab.log'){
                $src=if($name -eq 'lab.log'){"$service\lab.log"}else{"$base\$name"}
                if(!(Test-Path -LiteralPath $src -PathType Leaf)){continue}
                $item=Get-Item -LiteralPath $src -Force
                if($item.Length -gt 256KB -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Invalid report'}
                Copy-Item -LiteralPath $item.FullName -Destination $evidence.FullName
                Add-Result "Copied $name"
            }
        }finally{$part|Remove-PartitionAccessPath -AccessPath $mount}
    }finally{Dismount-VHD -Path $file;Add-Result 'Read-only VHD released'}
    if($residue){throw 'Review residual guest files'}
}catch{Add-Result ($_|Out-String); exit 1}
finally{if($ready){[void]$ready.Set();$ready.Dispose()};if($done){$done.Dispose()}}

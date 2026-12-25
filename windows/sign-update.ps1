# Run in Windows PowerShell. Keep signing separate from ordinary development builds.
[CmdletBinding(DefaultParameterSetName='Sign')]
param([Parameter(Mandatory,ParameterSetName='Init')][switch]$Initialize,
      [Parameter(Mandatory,ParameterSetName='Sign')][string]$Package)
$ErrorActionPreference='Stop'
$pub=Join-Path $PSScriptRoot 'update-public.xml'
$params=New-Object System.Security.Cryptography.CspParameters(24)
$params.KeyContainerName='RelayHarbor.Windows.Release.v1'
if($Initialize){
    if(Test-Path -LiteralPath $pub){throw 'A release key is already pinned.'}
    $params.Flags=[Security.Cryptography.CspProviderFlags]::UseNonExportableKey
}else{
    $params.Flags=[Security.Cryptography.CspProviderFlags]::UseExistingKey
}
$key=[Security.Cryptography.RSACryptoServiceProvider]::new(3072,$params)
try {
    if($Initialize){
        [IO.File]::WriteAllText($pub,$key.ToXmlString($false))
        Write-Output 'Initialized the current user signing key and public verification key.'
        return
    }
    if($key.ToXmlString($false) -cne [IO.File]::ReadAllText($pub)){throw 'Wrong signing key'}
    $zip=Get-Item -LiteralPath $Package
    if($zip.Name -cnotmatch '^RelayHarbor-\d+\.\d+(\.\d+)?-Windows-x64\.zip$'){throw 'Unexpected release filename'}
    $stream=$zip.OpenRead()
    try {$signature=$key.SignData($stream,'SHA256')} finally {$stream.Dispose()}
    if(!$key.VerifyData([IO.File]::ReadAllBytes($zip.FullName),'SHA256',$signature)){throw 'Signature verification failed'}
    [IO.File]::WriteAllBytes($zip.FullName+'.sig',$signature)
    Write-Output ($zip.Name+'.sig')
} finally {$key.Dispose()}

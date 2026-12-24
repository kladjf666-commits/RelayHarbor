$ErrorActionPreference = 'Stop'
$code = 2
try {
    $source = 'C:\RH-T07-Kit'
    $dest = Join-Path $env:TEMP ('T07-' + [Guid]::NewGuid().ToString('N'))
    if ($PSScriptRoot -ne $source -or !(Test-Path -LiteralPath 'C:\RH-T07-Reports' -PathType Container)) {
        throw 'Sandbox mappings missing. Launch the .wsb file.'
    }
    New-Item -ItemType Directory -Path $dest | Out-Null
    foreach ($name in 'runtime', 'tests', 'windows') {
        Copy-Item -LiteralPath (Join-Path $source $name) -Destination $dest -Recurse
    }
    Set-Location -LiteralPath $dest
    & "$dest\runtime\python.exe" -I -B -S -X utf8 "$dest\tests\t07_oneclick.py" --sandbox
    $code = $LASTEXITCODE
} catch {
    Write-Host "Sandbox startup failed: $($_.Exception.Message)"
} finally {
    Write-Host "Exit code: $code. Reports are saved to the host folder."
    Read-Host 'Press Enter to finish, then close Windows Sandbox' | Out-Null
}
exit $code

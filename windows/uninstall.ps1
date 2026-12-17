$ErrorActionPreference = 'Stop'

$appData  = $env:APPDATA
$appDir   = Join-Path $appData 'RelayHarbor'
$runtime  = Join-Path $appDir 'browser-switch'
$switchPath = Join-Path $runtime 'switch.py'
$taskName = 'RelayHarbor-BrowserSwitch'
$runKey   = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$runName  = 'RelayHarborBrowserSwitch'

# Stop and remove Scheduled Task if present
try {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
} catch {}

# Remove HKCU Run entry if present
Remove-ItemProperty -Path $runKey -Name $runName -ErrorAction SilentlyContinue

# Stop any running switch.py process
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -and $_.CommandLine.IndexOf($switchPath, [System.StringComparison]::OrdinalIgnoreCase) -ge 0
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}

# Remove Start Menu and Desktop shortcuts and installed exe
$shortcutPath = Join-Path $appData 'Microsoft\Windows\Start Menu\Programs\住宅 IP 助手.lnk'
if (Test-Path $shortcutPath) { Remove-Item -Path $shortcutPath -Force }

$desktopLnk = Join-Path ([Environment]::GetFolderPath('Desktop')) '住宅 IP 助手.lnk'
if (Test-Path $desktopLnk) { Remove-Item -Path $desktopLnk -Force }

$installedExe = Join-Path $appDir '住宅 IP 助手.exe'
if (Test-Path $installedExe) { Remove-Item -Path $installedExe -Force }

Write-Host '已停止后台中转并移除自启动与开始菜单快捷方式。'
Write-Host "如需彻底清理，请从 $runtime\backup.* 恢复 Clash Verge 的 Script.js，并手动删除 $appDir（含 residential.json 密码文件）。"

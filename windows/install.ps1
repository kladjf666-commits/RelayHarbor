param(
    [switch]$ReplaceScript,
    [switch]$DesktopShortcut
)

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$appData  = $env:APPDATA
$vergeScript = Join-Path $appData 'io.github.clash-verge-rev.clash-verge-rev\profiles\Script.js'
$appDir   = Join-Path $appData 'RelayHarbor'
$runtime  = Join-Path $appDir 'browser-switch'
$taskName = 'RelayHarbor-BrowserSwitch'
$runKey   = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
$runName  = 'RelayHarborBrowserSwitch'

if (-not (Test-Path $vergeScript)) {
    Write-Error '请先启动 Clash Verge Rev，并确认已创建全局脚本 (Script.js)。'
    exit 1
}

$repoScript = Join-Path $repoRoot 'Script.js'
$hashRepo = (Get-FileHash -Path $repoScript -Algorithm SHA256).Hash
$hashCur  = (Get-FileHash -Path $vergeScript -Algorithm SHA256).Hash
if (($hashRepo -ne $hashCur) -and (-not $ReplaceScript)) {
    Write-Host '全局脚本与项目不同。请先检查差异，确认替换后运行：'
    Write-Host '  powershell -ExecutionPolicy Bypass -File .\windows\install.ps1 -ReplaceScript'
    exit 1
}

# Locate Python 3.9+ and pythonw.exe
$pythonExe = $null
$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCmd) {
    $pythonExe = $pythonCmd.Source
} else {
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) {
        $pythonExe = (& $pyCmd.Source -3 -c "import sys; print(sys.executable)" 2>$null).Trim()
    }
}
if (-not $pythonExe -or -not (Test-Path $pythonExe)) {
    Write-Error '未找到 Python 3.9+，请先安装 Python 3 并加入 PATH。'
    exit 1
}

& $pythonExe -c "import sys; sys.exit(sys.version_info < (3, 9))"
if ($LASTEXITCODE -ne 0) {
    Write-Error '需要 Python 3.9 或更高版本。'
    exit 1
}

$pythonDir = Split-Path -Parent $pythonExe
$pythonw = Join-Path $pythonDir 'pythonw.exe'
if (-not (Test-Path $pythonw)) {
    $pythonw = $pythonExe
}

# Build GUI executable
& (Join-Path $PSScriptRoot 'build.ps1')
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

New-Item -ItemType Directory -Path $runtime -Force | Out-Null

# Restrict ACL on runtime directory to current user only
$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
& icacls $runtime /inheritance:r /grant:r "${currentUser}:(OI)(CI)F" | Out-Null

# Create backup
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backup = Join-Path $runtime "backup.$stamp"
New-Item -ItemType Directory -Path $backup -Force | Out-Null
Write-Host "备份位置 $backup"

Copy-Item -Path $vergeScript -Destination (Join-Path $backup 'Script.js') -Force
foreach ($f in @('control.py', 'browser_proxy.py', 'firefox_prefs.py', 'switch.py', 'python.path')) {
    $p = Join-Path $runtime $f
    if (Test-Path $p) {
        Copy-Item -Path $p -Destination (Join-Path $backup $f) -Force
    }
}

$modeFile = Join-Path $runtime 'browser-mode'
if (-not (Test-Path $modeFile)) {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($modeFile, 'off', $utf8NoBom)
}

# Stop existing background switch.py processes
$switchPath = Join-Path $runtime 'switch.py'
Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -and $_.CommandLine.IndexOf($switchPath, [System.StringComparison]::OrdinalIgnoreCase) -ge 0
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}

# The UI uses this interpreter to share the gateway's selector logic.
[System.IO.File]::WriteAllText((Join-Path $runtime 'python.path'), $pythonExe, (New-Object System.Text.UTF8Encoding($false)))
# Copy runtime files & GUI
Copy-Item -Path (Join-Path $repoRoot 'control.py') -Destination (Join-Path $runtime 'control.py') -Force
Copy-Item -Path (Join-Path $repoRoot 'browser_proxy.py') -Destination (Join-Path $runtime 'browser_proxy.py') -Force
Copy-Item -Path (Join-Path $repoRoot 'firefox_prefs.py') -Destination (Join-Path $runtime 'firefox_prefs.py') -Force
Copy-Item -Path (Join-Path $repoRoot 'gateway.py') -Destination $switchPath -Force
Copy-Item -Path $repoScript -Destination $vergeScript -Force
$builtExe = Join-Path $repoRoot 'build\住宅 IP 助手.exe'
$installedExe = Join-Path $appDir '住宅 IP 助手.exe'
Copy-Item -Path $builtExe -Destination $installedExe -Force

# Register background autostart (Scheduled Task preferred, HKCU Run fallback)
$taskRegistered = $false
try {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    $action   = New-ScheduledTaskAction -Execute $pythonw -Argument "-I `"$switchPath`""
    $trigger  = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
        -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Description 'RelayHarbor 本地代理中转' -Force | Out-Null
    Start-ScheduledTask -TaskName $taskName
    $taskRegistered = $true
    # Clean up fallback Run key if previously used
    Remove-ItemProperty -Path $runKey -Name $runName -ErrorAction SilentlyContinue
} catch {
    Write-Warning "计划任务注册受限，改用当前用户启动项：$($_.Exception.Message)"
}

if (-not $taskRegistered) {
    Set-ItemProperty -Path $runKey -Name $runName -Value "`"$pythonw`" -I `"$switchPath`""
    Start-Process -FilePath $pythonw -ArgumentList "-I", "`"$switchPath`"" -WindowStyle Hidden
}

# Create Start Menu shortcut
$startMenu = Join-Path $appData 'Microsoft\Windows\Start Menu\Programs'
$shortcutPath = Join-Path $startMenu '住宅 IP 助手.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $installedExe
$shortcut.WorkingDirectory = $appDir
$shortcut.Description = 'RelayHarbor 住宅 IP 助手'
$shortcut.Save()

if ($DesktopShortcut) {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $desktopLnk = Join-Path $desktop '住宅 IP 助手.lnk'
    $dShortcut = $shell.CreateShortcut($desktopLnk)
    $dShortcut.TargetPath = $installedExe
    $dShortcut.WorkingDirectory = $appDir
    $dShortcut.Description = 'RelayHarbor 住宅 IP 助手'
    $dShortcut.Save()
    Write-Host "已创建桌面快捷方式：$desktopLnk"
}

Write-Host '安装完成。请在 Clash Verge 中重新加载配置，保持规则模式。'
Write-Host "可从开始菜单打开「住宅 IP 助手」，或直接运行：$installedExe"

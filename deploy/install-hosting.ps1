# One-time setup so the prototype runs whenever the laptop is on.
# Run from an ADMINISTRATOR PowerShell in the project folder:
#
#   powershell -ExecutionPolicy Bypass -File deploy\install-hosting.ps1
#
# It does four things (each can be skipped with its switch):
#   1. MySQL84 Windows service from the portable MySQL, automatic start   (-SkipMySql)
#   2. "EMSE prototype" scheduled task: serve.py at boot (log: logs\emse.log),
#      as your own account, whether or not anyone is logged in            (-SkipApp)
#   3. "EMSE backup" scheduled task: deploy\backup-emse.ps1 daily at 02:00 (-SkipBackup)
#   4. Windows Firewall rule: inbound TCP <Port> from the local subnet,
#      Private network profile only                                       (-SkipFirewall)
# Undo with deploy\uninstall-hosting.ps1.
param(
    [string]$MySqlDir = "C:\Users\Musa\mysql-portable",
    [string]$ServiceName = "MySQL84",
    [int]$Port = 8000,
    [switch]$SkipMySql,
    [switch]$SkipApp,
    [switch]$SkipBackup,
    [switch]$SkipFirewall
)
$ErrorActionPreference = "Stop"
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "Run this from an administrator PowerShell." }

$project = Split-Path -Parent $PSScriptRoot
$bin = Join-Path $MySqlDir "mysql-8.4.11-winx64\bin"
$me = "$env:USERDOMAIN\$env:USERNAME"

if (-not $SkipMySql) {
    if (Get-Service $ServiceName -ErrorAction SilentlyContinue) {
        Write-Host "[1] service $ServiceName already exists"
    } else {
        # A console mysqld started by hand holds the data folder: stop it first.
        if (Get-Process mysqld -ErrorAction SilentlyContinue) {
            Write-Host "[1] stopping the mysqld started by hand..."
            & (Join-Path $bin "mysqladmin.exe") -u root -h 127.0.0.1 shutdown
            Start-Sleep 5
        }
        & (Join-Path $bin "mysqld.exe") --install $ServiceName --defaults-file="$(Join-Path $MySqlDir 'my.ini')"
        if ($LASTEXITCODE) { throw "mysqld --install failed" }
        Write-Host "[1] service $ServiceName installed"
    }
    Set-Service $ServiceName -StartupType Automatic
    Start-Service $ServiceName
    Write-Host "[1] $ServiceName is $((Get-Service $ServiceName).Status)"
}

# Runs as your account without storing your password (S4U): enough for local files and
# localhost MySQL, and far less privilege than SYSTEM.
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType S4U -RunLevel Limited

if (-not $SkipApp) {
    # Stop a running copy first (an older task version could leave Python running after a stop).
    if (Get-ScheduledTask -TaskName "EMSE prototype" -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName "EMSE prototype"
    }
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    # Python itself is the task's process, so Stop-ScheduledTask ends the app.
    $action = New-ScheduledTaskAction -Execute (Join-Path $project ".venv\Scripts\python.exe") `
        -Argument "serve.py --log logs\emse.log" -WorkingDirectory $project
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $trigger.Delay = "PT30S"   # give MySQL a head start
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName "EMSE prototype" -Action $action -Trigger $trigger `
        -Settings $settings -Principal $principal -Force | Out-Null
    Start-ScheduledTask -TaskName "EMSE prototype"
    Write-Host "[2] task 'EMSE prototype' registered and started (log: logs\emse.log)"
}

if (-not $SkipBackup) {
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $project 'deploy\backup-emse.ps1')`"" `
        -WorkingDirectory $project
    $trigger = New-ScheduledTaskTrigger -Daily -At 2am
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries
    Register-ScheduledTask -TaskName "EMSE backup" -Action $action -Trigger $trigger `
        -Settings $settings -Principal $principal -Force | Out-Null
    Write-Host "[3] task 'EMSE backup' registered (daily 02:00, or at next boot if missed)"
}

if (-not $SkipFirewall) {
    Get-NetFirewallRule -DisplayName "EMSE prototype (TCP $Port)" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName "EMSE prototype (TCP $Port)" -Direction Inbound -Action Allow `
        -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet -Profile Private | Out-Null
    Write-Host "[4] firewall: TCP $Port allowed from the local subnet on Private networks"
    $public = Get-NetConnectionProfile | Where-Object NetworkCategory -eq "Public"
    if ($public) {
        Write-Warning ("These networks are Public, so the rule does not apply there: " +
            ($public.Name -join ", ") + ". Set your own home/lab Wi-Fi to Private if others should reach the prototype.")
    }
}

# Set up autostart, daily backup and the firewall rule (run as Administrator)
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
        # Stop any MySQL started by hand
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

# Runs as this account without storing the password
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType S4U -RunLevel Limited

if (-not $SkipApp) {
    # Stop a running copy first
    if (Get-ScheduledTask -TaskName "EMSE prototype" -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName "EMSE prototype"
    }
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
    # Run Python directly, so stopping the task stops the app
    $action = New-ScheduledTaskAction -Execute (Join-Path $project ".venv\Scripts\python.exe") `
        -Argument "serve.py --log logs\emse.log" -WorkingDirectory $project
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $trigger.Delay = "PT30S"   # Wait for MySQL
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
        -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $project 'deploy\backup-emse.ps1')`" -IfDue" `
        -WorkingDirectory $project
    # Check every hour; the script backs up at the time chosen in System Settings
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Hours 1)
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries
    Register-ScheduledTask -TaskName "EMSE backup" -Action $action -Trigger $trigger `
        -Settings $settings -Principal $principal -Force | Out-Null
    Write-Host "[3] task 'EMSE backup' registered (checks every hour; the time is set in System Settings, 02:00 unless changed)"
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

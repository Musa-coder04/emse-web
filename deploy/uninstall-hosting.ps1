# Undo deploy\install-hosting.ps1. Run from an ADMINISTRATOR PowerShell:
#
#   powershell -ExecutionPolicy Bypass -File deploy\uninstall-hosting.ps1
#
# Removes the two scheduled tasks, the firewall rule and the MySQL84 service.
# The MySQL data folder, .env, logs and backups are left alone.
param([string]$ServiceName = "MySQL84", [int]$Port = 8000, [switch]$KeepMySqlService)
$ErrorActionPreference = "Stop"

foreach ($t in "EMSE prototype", "EMSE backup") {
    if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $t
        Unregister-ScheduledTask -TaskName $t -Confirm:$false
        Write-Host "removed task '$t'"
    }
}
# Stopping the task does not always end python.exe started under cmd.exe.
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object CommandLine -like "*serve.py*" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

Get-NetFirewallRule -DisplayName "EMSE prototype (TCP $Port)" -ErrorAction SilentlyContinue | Remove-NetFirewallRule

if (-not $KeepMySqlService -and (Get-Service $ServiceName -ErrorAction SilentlyContinue)) {
    Stop-Service $ServiceName
    sc.exe delete $ServiceName | Out-Null
    Write-Host "removed service $ServiceName"
}

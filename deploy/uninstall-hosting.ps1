# Undo install-hosting.ps1 (run as Administrator)
param([string]$ServiceName = "MySQL84", [int]$Port = 8000, [switch]$KeepMySqlService)
$ErrorActionPreference = "Stop"

foreach ($t in "EMSE prototype", "EMSE backup") {
    if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $t
        Unregister-ScheduledTask -TaskName $t -Confirm:$false
        Write-Host "removed task '$t'"
    }
}
# Stop anything still using the port
Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }

Get-NetFirewallRule -DisplayName "EMSE prototype (TCP $Port)" -ErrorAction SilentlyContinue | Remove-NetFirewallRule

if (-not $KeepMySqlService -and (Get-Service $ServiceName -ErrorAction SilentlyContinue)) {
    Stop-Service $ServiceName
    sc.exe delete $ServiceName | Out-Null
    Write-Host "removed service $ServiceName"
}

# Back up the database and model files (.env is not included)
param(
    [string]$Dest = (Join-Path (Split-Path -Parent $PSScriptRoot) "backups"),
    [int]$Keep = 14,
    [string]$MySqlBin = "C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin",
    [string]$User = "root",
    [string]$Password = "",
    [string]$HostName = "127.0.0.1",
    [string]$Database = "emse",
    [switch]$IfDue   # Only back up if the time chosen in System Settings has passed since the last backup
)
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot

# Find the model folder
$artifacts = $env:EMSE_ARTIFACT_ROOT
$envFile = Join-Path $project ".env"
if (-not $artifacts -and (Test-Path $envFile)) {
    $line = Get-Content $envFile | Where-Object { $_ -match '^\s*EMSE_ARTIFACT_ROOT\s*=' } | Select-Object -First 1
    if ($line) { $artifacts = ($line -split '=', 2)[1].Trim().Trim('"', "'") }
}
if (-not $artifacts) { $artifacts = Join-Path $project "app\ml_models\artifacts" }

$auth = @("-u", $User, "-h", $HostName)
if ($Password) { $auth += "-p$Password" }

if ($IfDue) {
    # Hour chosen in System Settings, or 02:00
    $saved = & (Join-Path $MySqlBin "mysql.exe") @auth -N -B -e "SELECT setValue FROM $Database.system_setting WHERE setKey = 'backupHour'"
    $hour = if ("$saved" -match '^(1?\d|2[0-3])$') { [int]"$saved" } else { 2 }
    # The last time a backup should have run
    $due = (Get-Date).Date.AddHours($hour)
    if ($due -gt (Get-Date)) { $due = $due.AddDays(-1) }
    # Stop if a finished backup is newer
    $recent = Get-ChildItem $Dest -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^\d{8}-\d{6}$' -and $_.Name -ge $due.ToString("yyyyMMdd-HHmmss") } |
        Where-Object { (Get-Content (Join-Path $_.FullName "emse.sql") -Tail 3 -ErrorAction SilentlyContinue) -match '^-- Dump completed' }
    if ($recent) { Write-Host "No backup due"; exit 0 }
}

$target = Join-Path $Dest (Get-Date -Format "yyyyMMdd-HHmmss")
New-Item -ItemType Directory -Force $target | Out-Null

$sqlFile = Join-Path $target "emse.sql"
& (Join-Path $MySqlBin "mysqldump.exe") @auth --single-transaction --routines --triggers `
    --default-character-set=utf8mb4 --databases $Database --result-file="$sqlFile"
if ($LASTEXITCODE) {
    # A half-written backup must not push out the good ones
    Remove-Item -Recurse -Force $target
    throw "mysqldump failed (is MySQL running?)"
}

if (Test-Path $artifacts) {
    Compress-Archive -Path (Join-Path $artifacts "*") -DestinationPath (Join-Path $target "artifacts.zip")
} else {
    Write-Warning "no artifact folder at $artifacts; only the database was backed up"
}

Get-ChildItem $Dest -Directory | Where-Object { $_.Name -match '^\d{8}-\d{6}$' } |
    Sort-Object Name -Descending | Select-Object -Skip $Keep | Remove-Item -Recurse -Force
Write-Host "Backup written to $target"

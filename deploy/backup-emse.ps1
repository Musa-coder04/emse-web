# Back up the emse database and the trained model files.
#
#   powershell -ExecutionPolicy Bypass -File deploy\backup-emse.ps1
#   powershell -ExecutionPolicy Bypass -File deploy\backup-emse.ps1 -Dest D:\emse-backups -Keep 30
#
# Writes <Dest>\<yyyyMMdd-HHmmss>\emse.sql (mysqldump: schema, views, triggers and data,
# taken in one consistent transaction) and artifacts.zip (the EMSE_ARTIFACT_ROOT folder),
# then deletes all but the newest -Keep backups. .env is NOT copied: it holds secrets.
# Uses the MySQL root account (the app's emse account cannot dump views and triggers).
param(
    [string]$Dest = (Join-Path (Split-Path -Parent $PSScriptRoot) "backups"),
    [int]$Keep = 14,
    [string]$MySqlBin = "C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin",
    [string]$User = "root",
    [string]$Password = "",
    [string]$HostName = "127.0.0.1"
)
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot

# Same artifact folder the app uses: environment first, then .env, then the default.
$artifacts = $env:EMSE_ARTIFACT_ROOT
$envFile = Join-Path $project ".env"
if (-not $artifacts -and (Test-Path $envFile)) {
    $line = Get-Content $envFile | Where-Object { $_ -match '^\s*EMSE_ARTIFACT_ROOT\s*=' } | Select-Object -First 1
    if ($line) { $artifacts = ($line -split '=', 2)[1].Trim().Trim('"', "'") }
}
if (-not $artifacts) { $artifacts = Join-Path $project "app\ml_models\artifacts" }

$target = Join-Path $Dest (Get-Date -Format "yyyyMMdd-HHmmss")
New-Item -ItemType Directory -Force $target | Out-Null

$auth = @("-u", $User, "-h", $HostName)
if ($Password) { $auth += "-p$Password" }
$sqlFile = Join-Path $target "emse.sql"
& (Join-Path $MySqlBin "mysqldump.exe") @auth --single-transaction --routines --triggers `
    --default-character-set=utf8mb4 --databases emse --result-file="$sqlFile"
if ($LASTEXITCODE) { throw "mysqldump failed (is MySQL running?)" }

if (Test-Path $artifacts) {
    Compress-Archive -Path (Join-Path $artifacts "*") -DestinationPath (Join-Path $target "artifacts.zip")
} else {
    Write-Warning "no artifact folder at $artifacts; only the database was backed up"
}

Get-ChildItem $Dest -Directory | Where-Object { $_.Name -match '^\d{8}-\d{6}$' } |
    Sort-Object Name -Descending | Select-Object -Skip $Keep | Remove-Item -Recurse -Force
Write-Host "Backup written to $target"

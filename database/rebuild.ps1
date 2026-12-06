# Rebuild the EMSE MySQL database from schema.sql and load the demo data.
# DESTRUCTIVE: drops the whole `emse` database and the saved model files.
#
#   powershell -ExecutionPolicy Bypass -File database\rebuild.ps1
#   powershell -ExecutionPolicy Bypass -File database\rebuild.ps1 -NoDemo
#
# -MySqlBin  folder holding mysql.exe (default: the portable copy in C:\Users\Musa\mysql-portable)
# -User      MySQL account (default root, empty password, as created by --initialize-insecure)
# -NoDemo    load the schema only
# -NoTrain   seed demo data but skip training models and running predictions
param(
    [string]$MySqlBin = "C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin",
    [string]$User = "root",
    [string]$Password = "",
    [string]$HostName = "127.0.0.1",
    [switch]$NoDemo,
    [switch]$NoTrain
)
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$mysql = Join-Path $MySqlBin "mysql.exe"
$auth = @("-u", $User, "-h", $HostName)
if ($Password) { $auth += "-p$Password" }

Write-Host "Dropping and recreating database emse..."
& $mysql @auth -e "DROP DATABASE IF EXISTS emse;"
if ($LASTEXITCODE) { throw "mysql failed (is the server running?)" }
Get-Content -Raw (Join-Path $PSScriptRoot "schema.sql") | & $mysql @auth --default-character-set=utf8mb4
if ($LASTEXITCODE) { throw "schema.sql failed" }

# Model files belong to the ml_model rows that were just dropped.
$artifacts = Join-Path $project "app\ml_models\artifacts"
if (Test-Path $artifacts) { Remove-Item -Recurse -Force $artifacts }

$cred = if ($Password) { "${User}:$Password" } else { $User }
$env:EMSE_DATABASE_URL = "mysql+pymysql://$cred@$HostName/emse?charset=utf8mb4"
$py = Join-Path $project ".venv\Scripts\python.exe"
Push-Location $project
try {
    if (-not $NoDemo) {
        $seedArgs = @("-m", "flask", "--app", "wsgi", "seed-demo")
        if ($NoTrain) { $seedArgs += "--no-train" }
        & $py @seedArgs
        if ($LASTEXITCODE) { throw "seed-demo failed" }
    }
} finally { Pop-Location }

& $mysql @auth -D emse -e "SELECT 'users' t, COUNT(*) n FROM user UNION ALL SELECT 'subjects', COUNT(*) FROM subject UNION ALL SELECT 'classes', COUNT(*) FROM subject_offering UNION ALL SELECT 'enrollments', COUNT(*) FROM enrollment UNION ALL SELECT 'dataset records', COUNT(*) FROM dataset_record UNION ALL SELECT 'models', COUNT(*) FROM ml_model UNION ALL SELECT 'predictions', COUNT(*) FROM prediction;"
Write-Host "Done. Start the app with EMSE_DATABASE_URL=$($env:EMSE_DATABASE_URL -replace ':[^:@/]+@', ':***@')"

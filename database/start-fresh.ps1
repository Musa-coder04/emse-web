# WARNING: empties the database and keeps only the admin account
param(
    [string]$MySqlBin = "C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin",
    [string]$User = "root",
    [string]$Password = "",
    [string]$HostName = "127.0.0.1",
    [switch]$NoBackup,
    [switch]$Force,
    [ValidatePattern('^[A-Za-z0-9_]+$')][string]$Database = "emse",
    [string]$Artifacts = "",
    [string]$BackupRoot = ""
)
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$mysql = Join-Path $MySqlBin "mysql.exe"
$mysqldump = Join-Path $MySqlBin "mysqldump.exe"
$auth = @("-u", $User, "-h", $HostName)
if ($Password) { $auth += "-p$Password" }
if (-not $BackupRoot) { $BackupRoot = Join-Path $project "backups" }

# Find the model folder
if (-not $Artifacts) { $Artifacts = $env:EMSE_ARTIFACT_ROOT }
$envFile = Join-Path $project ".env"
if (-not $Artifacts -and (Test-Path $envFile)) {
    $line = Get-Content $envFile | Where-Object { $_ -match '^\s*EMSE_ARTIFACT_ROOT\s*=' } | Select-Object -First 1
    if ($line) { $Artifacts = ($line -split '=', 2)[1].Trim().Trim('"', "'") }
}
if (-not $Artifacts) { $Artifacts = Join-Path $project "app\ml_models\artifacts" }

# Let mysql read the file, to keep its encoding
function Invoke-SqlFile([string]$Path, [string]$Db) {
    $into = if ($Db) { @("-D", $Db) } else { @() }
    & $mysql @auth @into --default-character-set=utf8mb4 -e "source $($Path -replace '\\', '/')"
    if ($LASTEXITCODE) { throw "MySQL could not run $Path" }
}

# 1. Stop if there is no admin
$admins = @(& $mysql @auth -N -B -D $Database -e "SELECT userEmail FROM user WHERE userRole='A' ORDER BY userID")
if ($LASTEXITCODE) { throw "Could not read the database '$Database'. Is MySQL running?" }
if (-not $admins) { throw "No admin account found in '$Database', so nothing was changed." }
$counts = & $mysql @auth -N -B -D $Database -e "SELECT CONCAT((SELECT COUNT(*) FROM user WHERE userRole<>'A'), ' student and lecturer accounts, ', (SELECT COUNT(*) FROM subject), ' subjects, ', (SELECT COUNT(*) FROM enrollment), ' class records, ', (SELECT COUNT(*) FROM dataset), ' datasets, ', (SELECT COUNT(*) FROM ml_model), ' models')"

Write-Host ""
Write-Host "This removes:  $counts"
Write-Host "This keeps:    $($admins -join ', ') (same password)"
Write-Host $(if ($NoBackup) { "Backup:        NONE. This cannot be undone." } else { "Backup:        saved in $BackupRoot first" })
Write-Host ""
if (-not $Force -and (Read-Host "Type YES to continue") -cne "YES") { Write-Host "Cancelled. Nothing was changed."; return }

$work = Join-Path ([IO.Path]::GetTempPath()) ("emse-fresh-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $work | Out-Null
$cleanUp = $true
try {
    # 2. Save the admin and back up the old data
    $adminSql = Join-Path $work "admin.sql"
    & $mysqldump @auth --no-create-info --skip-triggers --complete-insert --default-character-set=utf8mb4 `
        "--where=userRole='A'" "--result-file=$adminSql" $Database user
    if ($LASTEXITCODE) { throw "Could not save the admin account. Nothing was changed." }
    $backup = $null
    if (-not $NoBackup) {
        $backup = Join-Path $BackupRoot ("before-start-fresh-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
        New-Item -ItemType Directory -Force $backup | Out-Null
        & $mysqldump @auth --single-transaction --routines --triggers --default-character-set=utf8mb4 `
            "--result-file=$(Join-Path $backup 'emse.sql')" --databases $Database
        if ($LASTEXITCODE) { throw "The backup failed. Nothing was changed." }
        if (Test-Path $Artifacts) { Copy-Item -Recurse $Artifacts (Join-Path $backup "artifacts") }
    }

    # 3. Recreate the tables and restore the admin
    $schema = [IO.File]::ReadAllText((Join-Path $PSScriptRoot "schema.sql"))
    $schema = $schema.Replace("CREATE DATABASE IF NOT EXISTS emse", "CREATE DATABASE IF NOT EXISTS $Database")
    $schema = $schema -replace '(?m)^USE emse;', "USE $Database;"
    $schemaSql = Join-Path $work "schema.sql"
    [IO.File]::WriteAllText($schemaSql, $schema)
    $cleanUp = $false   # Keep admin.sql if anything fails from here
    & $mysql @auth -e "DROP DATABASE IF EXISTS $Database"
    if ($LASTEXITCODE) { throw "Could not drop the database." }
    Invoke-SqlFile $schemaSql ""
    Invoke-SqlFile $adminSql $Database
    $cleanUp = $true

    # 4. Remove the old model files
    if (Test-Path $Artifacts) { Get-ChildItem -Force $Artifacts | Remove-Item -Recurse -Force }
} finally {
    if ($cleanUp) { Remove-Item -Recurse -Force $work }
    else { Write-Warning "Stopped half way. The admin account is saved in $work\admin.sql" }
}

& $mysql @auth -D $Database -e "SELECT 'admins' item, COUNT(*) n FROM user WHERE userRole='A' UNION ALL SELECT 'students and lecturers', COUNT(*) FROM user WHERE userRole<>'A' UNION ALL SELECT 'subjects', COUNT(*) FROM subject UNION ALL SELECT 'datasets', COUNT(*) FROM dataset UNION ALL SELECT 'models', COUNT(*) FROM ml_model;"
if ($backup) { Write-Host "Old data saved in $backup" }
Write-Host "Done. Log in as $($admins[0]) with the same password as before."

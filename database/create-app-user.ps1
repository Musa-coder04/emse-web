# Create the app's MySQL account and write .env (running it again changes the password)
param(
    [string]$MySqlBin = "C:\Users\Musa\mysql-portable\mysql-8.4.11-winx64\bin",
    [string]$RootUser = "root",
    [string]$RootPassword = "",
    [string]$HostName = "127.0.0.1",
    [string]$AppUser = "emse"
)
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot
$mysql = Join-Path $MySqlBin "mysql.exe"
$auth = @("-u", $RootUser, "-h", $HostName)
if ($RootPassword) { $auth += "-p$RootPassword" }

function New-Hex([int]$bytes) {
    $b = New-Object byte[] $bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    -join ($b | ForEach-Object { $_.ToString("x2") })
}

$pw = New-Hex 24   # Letters and digits only
$sql = ""
foreach ($h in @("localhost", "127.0.0.1")) {
    $sql += "CREATE USER IF NOT EXISTS '$AppUser'@'$h' IDENTIFIED BY '$pw';"
    $sql += "ALTER USER '$AppUser'@'$h' IDENTIFIED BY '$pw';"
    $sql += "GRANT SELECT, INSERT, UPDATE, DELETE ON emse.* TO '$AppUser'@'$h';"
}
& $mysql @auth -e $sql
if ($LASTEXITCODE) { throw "mysql failed (is the server running?)" }
Write-Host "MySQL account $AppUser@localhost / $AppUser@127.0.0.1 ready (rights on emse.* only)."

$envFile = Join-Path $project ".env"
$lines = New-Object System.Collections.Generic.List[string]
if (Test-Path $envFile) { foreach ($l in Get-Content $envFile) { $lines.Add($l) } }
function Set-EnvLine([string]$key, [string]$value, [switch]$KeepExisting) {
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match "^\s*$key\s*=") {
            if (-not $KeepExisting) { $lines[$i] = "$key=$value" }
            return
        }
    }
    $lines.Add("$key=$value")
}
Set-EnvLine "EMSE_DATABASE_URL" "mysql+pymysql://${AppUser}:$pw@$HostName/emse?charset=utf8mb4"
Set-EnvLine "EMSE_SECRET_KEY" (New-Hex 32) -KeepExisting
Set-EnvLine "EMSE_ARTIFACT_ROOT" (Join-Path $project "app\ml_models\artifacts") -KeepExisting
Set-EnvLine "EMSE_HOST" "0.0.0.0" -KeepExisting
Set-EnvLine "EMSE_PORT" "8000" -KeepExisting
# UTF-8 without BOM
[System.IO.File]::WriteAllLines($envFile, [string[]]$lines, (New-Object System.Text.UTF8Encoding $false))
Write-Host "Wrote $envFile (keep it private; it is git-ignored)."

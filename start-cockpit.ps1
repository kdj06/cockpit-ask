# Starts the query API, the ngrok tunnel and the cockpit backend, each in its own window,
# then opens the cockpit in the browser. PostgreSQL runs as a Windows service and is already on.
#
# Secrets stay in files outside the project (default: your Downloads folder):
#   query-api-key.txt        the query API's key (also stored in TRiSM as a credential)
#   trism-cockpit-key.txt    the TRiSM service account's API key
#   cockpit-db-url.txt       postgresql://cockpit_reader:<password>@localhost:5433/cockpit
#   cockpit-session-secret.txt   created on first run; keeps you signed in across restarts
#
# Run from this folder:  .\start-cockpit.ps1

param(
    [string]$SecretsDir  = "$env:USERPROFILE\Downloads",
    [string]$Venv        = "$PSScriptRoot\..\.venv",
    [string]$NgrokDomain = "impolite-cope-upwind.ngrok-free.dev",
    [string]$PgBin       = "C:\Program Files\PostgreSQL\19\bin"
)
$ErrorActionPreference = "Stop"

$queryKey  = Join-Path $SecretsDir "query-api-key.txt"
$trismKey  = Join-Path $SecretsDir "trism-cockpit-key.txt"
$dbUrl     = Join-Path $SecretsDir "cockpit-db-url.txt"
$sessionFile = Join-Path $SecretsDir "cockpit-session-secret.txt"

foreach ($f in @($queryKey, $trismKey, $dbUrl)) {
    if (-not (Test-Path $f)) { throw "Missing file: $f" }
}
if (-not (Test-Path $sessionFile)) {
    $bytes = New-Object byte[] 48
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    [Convert]::ToBase64String($bytes) | Out-File -Encoding ascii -NoNewline $sessionFile
}
$activate = (Resolve-Path (Join-Path $Venv "Scripts\Activate.ps1")).Path

# Each window gets its commands as -EncodedCommand, so paths with spaces need no extra quoting.
function Start-Window([string]$Title, [string]$Commands) {
    $script = "`$Host.UI.RawUI.WindowTitle = '$Title'; $Commands"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($script))
    Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-EncodedCommand", $encoded
}

Start-Window "Query API (port 8800)" (@'
& 'ACTIVATE'
Set-Location 'ROOT\query_api'
$env:PATH = 'PGBIN;' + $env:PATH
$env:PSYCOPG_IMPL = 'python'
$env:QUERY_API_KEY = (Get-Content 'QUERYKEY' -Raw).Trim()
$env:DATABASE_URL = (Get-Content 'DBURL' -Raw).Trim()
python -m uvicorn app:app --host 127.0.0.1 --port 8800
'@).Replace('ACTIVATE', $activate).Replace('ROOT', $PSScriptRoot).Replace('PGBIN', $PgBin).Replace('QUERYKEY', $queryKey).Replace('DBURL', $dbUrl)

Start-Sleep -Seconds 3

Start-Window "ngrok tunnel" "ngrok http --url=$NgrokDomain 127.0.0.1:8800"

Start-Window "Cockpit backend (port 8000)" (@'
& 'ACTIVATE'
Set-Location 'ROOT\backend'
$env:TRISM_API_KEY_FILE = 'TRISMKEY'
$env:SESSION_SECRET = (Get-Content 'SESSIONFILE' -Raw).Trim()
python -m uvicorn app:app_from_env --factory --host 127.0.0.1 --port 8000
'@).Replace('ACTIVATE', $activate).Replace('ROOT', $PSScriptRoot).Replace('TRISMKEY', $trismKey).Replace('SESSIONFILE', $sessionFile)

Start-Sleep -Seconds 5
Start-Process "http://127.0.0.1:8000"
Write-Host "Started. Close the three windows (or press Ctrl+C in each) to stop."
Write-Host "Check the tunnel: https://$NgrokDomain/health"

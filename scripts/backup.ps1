# Run under the service account, using the same SANAD_DATA as the server.
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    & .\.venv\Scripts\python.exe -m server.cli backup
    if ($LASTEXITCODE -ne 0) { throw 'Sanad backup failed.' }
} finally {
    Pop-Location
}

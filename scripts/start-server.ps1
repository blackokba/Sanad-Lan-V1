# Development: no proxy headers. Production: trust only the local HTTPS reverse proxy.
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    $ArgsList = @('-m','uvicorn','server.main:app','--host','127.0.0.1','--port','8000','--workers','1','--no-access-log')
    if ($env:SANAD_BASE_URL -like 'https://*') {
        $ArgsList += @('--proxy-headers','--forwarded-allow-ips','127.0.0.1')
    } else {
        $ArgsList += '--no-proxy-headers'
    }
    & .\.venv\Scripts\python.exe @ArgsList
    if ($LASTEXITCODE -ne 0) { throw 'Check setup and server configuration.' }
} finally {
    Pop-Location
}

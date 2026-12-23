# Build on Windows in an isolated Python environment. Copy the complete output directory.
[CmdletBinding()]
param(
    [string]$PythonVersion = '3.11',
    [string]$Wheelhouse = ''
)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
    & py "-$PythonVersion" -m venv .client-env
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create client venv.' }
    $Python = Join-Path $Root '.client-env\Scripts\python.exe'
    $Install = @('-m', 'pip', 'install', '-r', 'requirements-client.txt')
    if ($Wheelhouse) { $Install += @('--no-index', '--find-links', $Wheelhouse) }
    & $Python @Install
    if ($LASTEXITCODE -ne 0) { throw 'Cannot install the client dependencies.' }
    & $Python -m PyInstaller --noconfirm --clean --onedir --windowed --name SanadClient `
        --paths $Root --collect-all customtkinter --collect-data certifi `
        --hidden-import pystray._win32 --hidden-import win32crypt client\agent.py
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }
    if (-not (Test-Path '.\dist\SanadClient\SanadClient.exe')) { throw 'Missing output.' }
    Write-Host 'Build complete. Test and sign the complete dist\SanadClient folder before distributing.'
} finally {
    Pop-Location
}

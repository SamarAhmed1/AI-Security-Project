$ErrorActionPreference = 'Stop'
Push-Location (Join-Path (Split-Path $PSScriptRoot -Parent) 'frontend')
try {
    if (-not (Test-Path 'node_modules')) { throw 'Run npm.cmd ci inside frontend first.' }
    $existingPage = $null
    try {
        $existingPage = Invoke-WebRequest 'http://127.0.0.1:5173/' -UseBasicParsing -TimeoutSec 2
    } catch { }
    if ($existingPage -and $existingPage.Content -match '<title>Digital Bazaar</title>') {
        Write-Host 'Digital Bazaar frontend is already running: http://127.0.0.1:5173/'
        return
    }
    npm.cmd run dev
    if ($LASTEXITCODE -ne 0) { throw 'Frontend could not start. See the message above.' }
} finally {
    Pop-Location
}

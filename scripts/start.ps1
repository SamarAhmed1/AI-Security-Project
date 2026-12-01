param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8002,
    [switch]$Reload
)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path '.venv\Scripts\python.exe')) {
    throw 'Run .\scripts\setup.ps1 first.'
}

$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
try {
    $listener.Start()
} catch {
    $existingApi = $null
    try {
        $existingApi = Invoke-RestMethod "http://127.0.0.1:$Port/openapi.json" -TimeoutSec 2
    } catch { }
    if ($existingApi -and $existingApi.info.title -like 'Digital Bazaar*') {
        Write-Host "Digital Bazaar API is already running: http://127.0.0.1:$Port/docs"
        Write-Host 'To change its reload mode, stop it in its original terminal first.'
        return
    }
    throw "Port $Port is occupied. If Digital Bazaar is already running, open http://127.0.0.1:$Port/docs. Otherwise use .\scripts\start.ps1 -Port $($Port + 1)."
} finally {
    $listener.Stop()
}

Write-Host "Digital Bazaar API: http://127.0.0.1:$Port/docs"
Write-Host 'Press Ctrl+C to stop. Local development with synthetic data only.'
$serverArgs = @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$Port", '--no-proxy-headers')
if ($Reload) { $serverArgs += '--reload' }
& .\.venv\Scripts\python.exe @serverArgs
exit $LASTEXITCODE

param(
    [ValidateSet('start', 'stop', 'status')][string]$Action = 'start',
    [string]$Model = 'qwen3:1.7b'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path $PSScriptRoot -Parent
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$runtime = Join-Path $projectRoot '.local\stack'
$stateFile = Join-Path $runtime 'processes.json'
New-Item -ItemType Directory -Force -Path $runtime | Out-Null
$services = @()
if (Test-Path -LiteralPath $stateFile) {
    $services = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
}
function Get-TrackedProcess($service) {
    $process = Get-Process -Id $service.pid -ErrorAction SilentlyContinue
    if ($process -and $process.StartTime.ToUniversalTime().ToString('o') -eq $service.started) { return $process }
}
if ($Action -eq 'stop') {
    foreach ($service in $services) {
        if ($service.name -eq 'ollama') { continue }
        $process = Get-TrackedProcess $service
        if ($process) {
            # Windows venv launchers can own a child Python process. Stop the
            # verified process tree so no listener is orphaned.
            & taskkill.exe /PID $process.Id /T /F | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Could not stop $($service.name)." }
            Write-Host "Stopped $($service.name)."
        }
    }
    Set-Content -LiteralPath $stateFile -Value '[]'
    Write-Host 'PostgreSQL and Ollama are left running.'
    return
}
if ($Action -eq 'status') {
    foreach ($service in $services) {
        $running = [bool](Get-TrackedProcess $service)
        Write-Host "$($service.name): running=$running pid=$($service.pid)"
    }
    return
}
function Save-State { ConvertTo-Json -InputObject @($script:services) | Set-Content -LiteralPath $stateFile }
function Start-ServiceProcess($name, $executable, $arguments, $directory, $environment) {
    $existing = $script:services | Where-Object { $_.name -eq $name }
    if ($existing -and (Get-TrackedProcess $existing)) { Write-Host "$name is already running."; return }
    $saved = @{}
    try {
        foreach ($key in $environment.Keys) {
            $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
            [Environment]::SetEnvironmentVariable($key, $environment[$key], 'Process')
        }
        $process = Start-Process -FilePath $executable -ArgumentList $arguments -WorkingDirectory $directory `
            -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtime "$name.out.log") `
            -RedirectStandardError (Join-Path $runtime "$name.err.log")
        $script:services = @($script:services | Where-Object { $_.name -ne $name }) + @(@{
            name = $name; pid = $process.Id; started = $process.StartTime.ToUniversalTime().ToString('o')
        })
        Save-State
        Write-Host "Started $name (PID $($process.Id))."
    } finally {
        foreach ($key in $saved.Keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process') }
    }
}
function Wait-Url($url, $name) {
    for ($attempt = 0; $attempt -lt 45; $attempt++) {
        try { Invoke-WebRequest $url -UseBasicParsing -TimeoutSec 2 | Out-Null; return } catch { Start-Sleep -Seconds 1 }
    }
    throw "$name did not become ready. Check $runtime."
}
function Wait-Port($port, $name) {
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        $connection = [System.Net.Sockets.TcpClient]::new()
        try {
            $pending = $connection.ConnectAsync('127.0.0.1', $port)
            if ($pending.Wait(1000) -and $connection.Connected) { return }
        } catch { } finally { $connection.Dispose() }
        Start-Sleep -Seconds 1
    }
    throw "$name is not listening on $port. Check $runtime."
}
function Assert-FreePort($port, $name) {
    $service = $script:services | Where-Object { $_.name -eq $name }
    if ($service -and (Get-TrackedProcess $service)) { return }
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
    try { $listener.Start() } catch { throw "Port $port is occupied by an unmanaged process; stop it before starting $name." }
    finally { $listener.Stop() }
}
Push-Location $projectRoot
try {
    foreach ($entry in @(@('backend',8002),@('mcp',8100),@('harness',8081),@('frontend',5173))) {
        Assert-FreePort $entry[1] $entry[0]
    }
    & $python scripts/local_postgres.py start
    if ($LASTEXITCODE -ne 0) { throw 'Project PostgreSQL could not start.' }
    try { $models = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5 }
    catch {
        Start-ServiceProcess 'ollama' (Get-Command ollama.exe).Source @('serve') $projectRoot @{}
        Wait-Url 'http://127.0.0.1:11434/api/tags' 'Ollama'
        $models = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'
    }
    if ($Model -notin @($models.models.name)) { throw "Model $Model is missing. Run: ollama pull $Model" }
    Write-Host "Warming $Model before accepting buyer messages..."
    $warmup = @{model=$Model; prompt='Reply with OK'; stream=$false; keep_alive='30m'; options=@{num_predict=4}} | ConvertTo-Json
    Invoke-RestMethod 'http://127.0.0.1:11434/api/generate' -Method Post -ContentType 'application/json' -Body $warmup -TimeoutSec 180 | Out-Null
    & $python -m app.security.agent_identity initialize
    if ($LASTEXITCODE -ne 0) { throw 'Service keys could not be initialized.' }
    $keys = Get-Content '.local/agent-secrets.json' -Raw | ConvertFrom-Json
    $linkKeyFile = Join-Path $runtime 'mcp-link.key'
    if (-not (Test-Path -LiteralPath $linkKeyFile)) {
        & $python -c "import secrets; from pathlib import Path; Path('.local/stack/mcp-link.key').write_text(secrets.token_urlsafe(48))"
    }
    $linkKey = (Get-Content -LiteralPath $linkKeyFile -Raw).Trim()
    Start-ServiceProcess 'backend' $python @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8002','--no-proxy-headers') $projectRoot @{
        AGENT_MODE='harness'; RAG_ENABLED='1'; RAG_EMBEDDER='hash'; COOKIE_SECURE='false'
        ALLOWED_ORIGINS='http://127.0.0.1:5173,http://localhost:5173'
    }
    Wait-Url 'http://127.0.0.1:8002/health' 'Backend'
    Start-ServiceProcess 'mcp' $python @('-m','mcp_server.server') $projectRoot @{
        BACKEND_URL='http://127.0.0.1:8002/api/v1'; MCP_HOST='127.0.0.1'; MCP_PORT='8100'
        MCP_ALLOWED_HOSTS='127.0.0.1:*'; BACKEND_MCP_KEY=$keys.mcp_key; MCP_SERVICE_KEY=$linkKey
    }
    Start-ServiceProcess 'harness' $python @('-B','service.py') (Join-Path $projectRoot 'digital_bazaar_harness') @{
        BACKEND_URL='http://127.0.0.1:8002/api/v1'; MCP_URL='http://127.0.0.1:8100/mcp'
        MODEL_PROVIDER='ollama'; OLLAMA_HOST='http://127.0.0.1:11434'; OLLAMA_MODEL=$Model; HARNESS_MODE='poll'
        HARNESS_SERVICE_KEY=$keys.harness_key; MCP_SERVICE_KEY=$linkKey
        HARNESS_HOST='127.0.0.1'; HARNESS_PORT='8081'
    }
    Start-ServiceProcess 'frontend' (Get-Command node.exe).Source @('node_modules/vite/bin/vite.js','--host','127.0.0.1','--port','5173','--strictPort') (Join-Path $projectRoot 'frontend') @{
        BACKEND_URL='http://127.0.0.1:8002'
    }
    Wait-Url 'http://127.0.0.1:5173/' 'Frontend'
    Wait-Port 8100 'MCP server'
    Wait-Port 8081 'Harness'
    foreach ($service in $script:services) {
        if (-not (Get-TrackedProcess $service)) { throw "$($service.name) exited. Check $runtime." }
    }
    Write-Host 'Digital Bazaar: http://127.0.0.1:5173/'
    Write-Host 'API docs: http://127.0.0.1:8002/docs'
    Write-Host 'Demo credentials: .local/demo-accounts.json'
    Write-Host 'Logs: .local/stack/*.log'
} finally { Pop-Location }

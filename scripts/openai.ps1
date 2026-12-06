param([ValidateSet('prepare', 'configure', 'check', 'start')][string]$Action = 'prepare')
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$pythonPath = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { $pythonPath = 'python' }
Push-Location $repoRoot
try {
    & $pythonPath scripts/compose_secrets.py
    if ($LASTEXITCODE -ne 0) { throw 'Service configuration failed.' }
    if ($Action -eq 'start') {
        # A failed check leaves the currently running Qwen stack untouched.
        & $pythonPath scripts/openai_setup.py check
        if ($LASTEXITCODE -ne 0) { throw 'GPT not activated. Configure a key and API credits first.' }
        & docker compose --env-file .local/compose/openai.env -f docker-compose.yml -f compose.openai.yml up -d --build --wait
        if ($LASTEXITCODE -ne 0) { throw 'Docker startup failed.' }
        Write-Host 'GPT stack running: http://127.0.0.1:8080/'
        Write-Host 'Rebuild product facts after switching providers: docker compose --env-file .local/compose/openai.env -f docker-compose.yml -f compose.openai.yml exec backend python -m app.rag.reindex'
    } else {
        & $pythonPath scripts/openai_setup.py $Action
        if ($LASTEXITCODE -ne 0) { throw 'OpenAI setup did not complete.' }
    }
} finally { Pop-Location }

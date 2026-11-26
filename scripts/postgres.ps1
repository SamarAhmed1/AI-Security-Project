param([ValidateSet('setup', 'start', 'stop', 'status')][string]$Action = 'start')
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
& .\.venv\Scripts\python.exe scripts/local_postgres.py $Action
exit $LASTEXITCODE

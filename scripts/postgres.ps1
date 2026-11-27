param([ValidateSet('setup', 'start', 'stop', 'status', 'migrate')][string]$Action = 'start')
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if ($Action -eq 'migrate') {
    & .\.venv\Scripts\python.exe -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Database migration failed; see the error above.' }
    Write-Host 'Configured database is at the latest migration.'
    return
}
& .\.venv\Scripts\python.exe scripts/local_postgres.py $Action
exit $LASTEXITCODE

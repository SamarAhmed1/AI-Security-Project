param([switch]$Postgres)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path '.venv\Scripts\python.exe')) { throw 'Run .\scripts\setup.ps1 first.' }
$testArgs = @('-m', 'pytest', '-q')
if ($Postgres) { $testArgs += '--postgres' }
& .\.venv\Scripts\python.exe @testArgs
exit $LASTEXITCODE

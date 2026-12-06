$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

uv sync --locked --extra models
if ($LASTEXITCODE) { exit $LASTEXITCODE }

uv run --locked --extra models python init_db.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }

Write-Host 'Start the Flask API and worker using the commands in next_steps.md.'

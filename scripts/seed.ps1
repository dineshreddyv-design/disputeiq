# Create/upgrade the database schema and load synthetic seed data. Safe to run repeatedly.
. "$PSScriptRoot\_common.ps1"
Assert-Venv
New-Item -ItemType Directory -Force (Join-Path $Root 'data') | Out-Null

if (Test-Path (Join-Path $Root 'alembic.ini')) {
    Invoke-Checked 'Apply database migrations' { & $Py -m alembic upgrade head }
} else { Write-Host 'No migrations yet (arrives in step 2).' }

if (Test-Path (Join-Path $Root 'data\seed\load.py')) {
    Invoke-Checked 'Load seed data' { & $Py -m data.seed.load }
} else { Write-Host 'No seed loader yet (arrives in step 3).' }

Write-Host 'Seed complete.' -ForegroundColor Green

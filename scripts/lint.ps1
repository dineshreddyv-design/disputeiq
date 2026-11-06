# Lint and format checks: ruff + black for Python, eslint + prettier for web.
. "$PSScriptRoot\_common.ps1"
Assert-Venv
Invoke-Checked 'ruff' { & $Py -m ruff check services tests data }
Invoke-Checked 'black' { & $Py -m black --check services tests data }

if ((Test-Npm) -and (Test-WebApp)) {
    Push-Location $WebDir
    try { Invoke-Checked 'eslint + prettier' { npm run lint } } finally { Pop-Location }
}
Write-Host 'Lint clean.' -ForegroundColor Green

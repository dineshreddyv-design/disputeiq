# One-time setup: Python venv (3.12), Python packages, .env, web packages, Playwright browser.
. "$PSScriptRoot\_common.ps1"

if (-not (Test-Path $Py)) {
    if (-not (Get-Command py -ErrorAction SilentlyContinue)) { throw "Python launcher 'py' not found. Install Python 3.12 from python.org." }
    Invoke-Checked 'Create .venv with Python 3.12' { py -3.12 -m venv .venv }
}
Invoke-Checked 'Upgrade pip' { & $Py -m pip install --upgrade pip --quiet }
Invoke-Checked 'Install Python packages' { & $Py -m pip install -e ".[dev]" --quiet }

if (-not (Test-Path '.env')) {
    Copy-Item '.env.example' '.env'
    Write-Host '==> Created .env from .env.example' -ForegroundColor Cyan
}

if (-not (Test-Npm)) {
    Write-Warning 'Node.js/npm not found. Install Node 22 LTS, reopen PowerShell, then run setup again for the web app.'
} elseif (Test-WebApp) {
    Push-Location $WebDir
    try {
        Invoke-Checked 'Install web packages' { npm install }
        Invoke-Checked 'Install Playwright browser' { npx playwright install chromium }
    } finally { Pop-Location }
}

Write-Host 'Setup complete.' -ForegroundColor Green

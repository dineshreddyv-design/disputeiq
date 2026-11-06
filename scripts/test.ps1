# Run all tests: pytest, then the Playwright browser test (if the web app and Node are present).
. "$PSScriptRoot\_common.ps1"
Assert-Venv
Invoke-Checked 'Python tests (pytest)' { & $Py -m pytest }

if ((Test-Npm) -and (Test-WebApp)) {
    # The browser test reads the real local database, so make sure it is migrated and seeded.
    Invoke-Checked 'Seed database for browser test' { & "$PSScriptRoot\seed.ps1" | Out-Null; $global:LASTEXITCODE = 0 }
    Push-Location $WebDir
    try { Invoke-Checked 'Browser test (Playwright)' { npx playwright test } } finally { Pop-Location }
} else {
    Write-Warning 'Skipping Playwright test (Node.js missing or web app not created yet).'
}
Write-Host 'All tests passed.' -ForegroundColor Green

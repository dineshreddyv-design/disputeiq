# Run all tests: pytest, then the Playwright browser test (if the web app and Node are present).
. "$PSScriptRoot\_common.ps1"
Assert-Venv
Invoke-Checked 'Python tests (pytest)' { & $Py -m pytest }

if ((Test-Npm) -and (Test-WebApp)) {
    Push-Location $WebDir
    try { Invoke-Checked 'Browser test (Playwright)' { npx playwright test } } finally { Pop-Location }
} else {
    Write-Warning 'Skipping Playwright test (Node.js missing or web app not created yet).'
}
Write-Host 'All tests passed.' -ForegroundColor Green

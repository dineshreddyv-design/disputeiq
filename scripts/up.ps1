# Start API (8000), mocks (8100), payments (8200), the case worker, the hourly deadline check and web (3000), each in its own window. Stop them with .\scripts\down.ps1
. "$PSScriptRoot\_common.ps1"
Assert-Venv
New-Item -ItemType Directory -Force $RunDir | Out-Null
$pidFile = Join-Path $RunDir 'pids.txt'
if (Test-Path $pidFile) { & "$PSScriptRoot\down.ps1" }

function Start-Window([string]$Title, [string]$Dir, [string]$Command) {
    $full = "`$Host.UI.RawUI.WindowTitle = 'DisputeIQ $Title'; Set-Location '$Dir'; $Command"
    $p = Start-Process powershell -ArgumentList '-NoExit', '-ExecutionPolicy', 'Bypass', '-Command', $full -PassThru
    Add-Content -Path $pidFile -Value $p.Id
    Write-Host "Started $Title (window pid $($p.Id))"
}

Start-Window 'api'   $Root "& '$Py' -m uvicorn services.api.main:app --port 8000 --reload"
Start-Window 'mocks' $Root "& '$Py' -m uvicorn services.mocks.main:app --port 8100 --reload"
Start-Window 'payments' $Root "& '$Py' -m uvicorn services.payments.main:app --port 8200 --reload"
Start-Window 'worker' $Root "& '$Py' -m services.agent.worker"
Start-Window 'deadlines' $Root "& '$Py' -m services.scheduler.tat_job"

if ((Test-Npm) -and (Test-WebApp)) {
    Start-Window 'web' $WebDir 'npm run dev'
    Write-Host 'Open http://localhost:3000 and pick who you are (customer, analyst, second analyst or ops)' -ForegroundColor Green
} else {
    Write-Warning 'Web app not started (Node.js missing or web app not created yet).'
}
Write-Host 'API docs: http://localhost:8000/docs   Mocks: http://localhost:8100/docs   Payments: http://localhost:8200/docs' -ForegroundColor Green

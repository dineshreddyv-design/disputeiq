# Stop everything started by up.ps1 (closes the windows and their child processes).
. "$PSScriptRoot\_common.ps1"
$pidFile = Join-Path $RunDir 'pids.txt'
if (-not (Test-Path $pidFile)) { Write-Host 'Nothing running.'; return }
foreach ($id in Get-Content $pidFile) {
    if ($id -and (Get-Process -Id $id -ErrorAction SilentlyContinue)) {
        taskkill /PID $id /T /F | Out-Null
        Write-Host "Stopped pid $id"
    }
}
Remove-Item $pidFile
$global:LASTEXITCODE = 0
Write-Host 'All stopped.' -ForegroundColor Green

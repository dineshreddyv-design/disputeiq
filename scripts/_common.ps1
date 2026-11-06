# Shared helpers. Dot-source from other scripts:  . "$PSScriptRoot\_common.ps1"
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Root '.venv\Scripts\python.exe'
$WebDir = Join-Path $Root 'apps\web'
$RunDir = Join-Path $Root '.run'
Set-Location $Root

function Assert-Venv {
    if (-not (Test-Path $Py)) { throw "Python environment not found. Run .\scripts\setup.ps1 first." }
}

function Test-Npm {
    return [bool](Get-Command npm -ErrorAction SilentlyContinue)
}

function Test-WebApp {
    return (Test-Path (Join-Path $WebDir 'package.json'))
}

function Invoke-Checked([string]$Label, [scriptblock]$Block) {
    Write-Host "==> $Label" -ForegroundColor Cyan
    & $Block
    if ($LASTEXITCODE -ne 0) { throw "$Label failed (exit code $LASTEXITCODE)." }
}

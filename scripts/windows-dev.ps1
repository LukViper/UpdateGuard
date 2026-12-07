#Requires -Version 5.1
<#
.SYNOPSIS
  Starts the UpdateGuard backend and the Tauri desktop app in development mode on Windows.

.PARAMETER BackendOnly
  Start only the FastAPI backend.

.PARAMETER DesktopOnly
  Start only the Tauri desktop app (expects the backend already running).

.PARAMETER Port
  Backend listen port (default 8000).
#>
[CmdletBinding()]
param(
  [switch]$BackendOnly,
  [switch]$DesktopOnly,
  [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Get-Python {
  foreach ($c in @("py", "python")) {
    if (Get-Command $c -ErrorAction SilentlyContinue) { return $c }
  }
  throw "Python 3.11+ is required. Run .\scripts\windows-setup.ps1 first."
}

function Ensure-BackendVenv {
  $venvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"
  if (-not (Test-Path $venvPython)) {
    Write-Host "Creating backend virtualenv..."
    $py = Get-Python
    if ($py -eq "py") {
      & py -3 -m venv (Join-Path $Root "backend\.venv")
    } else {
      & python -m venv (Join-Path $Root "backend\.venv")
    }
    & $venvPython -m pip install -U pip
    Push-Location (Join-Path $Root "backend")
    try {
      & $venvPython -m pip install -e ".[dev]"
    } finally {
      Pop-Location
    }
  }
  return $venvPython
}

$startBackend = -not $DesktopOnly
$startDesktop = -not $BackendOnly

$backendProc = $null
try {
  if ($startBackend) {
    $venvPython = Ensure-BackendVenv
    Write-Host "Starting backend on http://127.0.0.1:$Port ..."
    $backendProc = Start-Process -FilePath $venvPython `
      -ArgumentList @("-m", "app.cli", "serve", "--host", "127.0.0.1", "--port", "$Port") `
      -WorkingDirectory (Join-Path $Root "backend") `
      -PassThru -NoNewWindow
    Start-Sleep -Seconds 2
    try {
      $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 5
      Write-Host "Backend ready: $($health | ConvertTo-Json -Compress)"
    } catch {
      Write-Warning "Backend health check failed; it may still be starting. Continue anyway."
    }
  }

  if ($startDesktop) {
    $desktop = Join-Path $Root "apps\desktop"
    if (-not (Test-Path (Join-Path $desktop "node_modules"))) {
      Write-Host "Installing frontend dependencies..."
      Push-Location $desktop
      npm install
      Pop-Location
    }
    Write-Host "Starting UpdateGuard desktop (tauri dev)..."
    Push-Location $desktop
    try {
      npm run tauri dev
    } finally {
      Pop-Location
    }
  } else {
    Write-Host "Backend running (PID $($backendProc.Id)). Press Ctrl+C to stop."
    Wait-Process -Id $backendProc.Id
  }
} finally {
  if ($backendProc -and -not $backendProc.HasExited) {
    Write-Host "Stopping backend (PID $($backendProc.Id))..."
    Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
  }
}

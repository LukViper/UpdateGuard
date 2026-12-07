#Requires -Version 5.1
<#
.SYNOPSIS
  Builds UpdateGuard Windows installers (NSIS + MSI) with Tauri.

.PARAMETER Debug
  Build a debug binary without packaging installers.

.NOTES
  Output installers are under target\release\bundle\nsis and target\release\bundle\msi
  (relative to the repo root / Cargo target dir).
#>
[CmdletBinding()]
param(
  [switch]$Debug
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
  throw "Rust/cargo not found. Run .\scripts\windows-setup.ps1 first."
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
  throw "npm not found. Run .\scripts\windows-setup.ps1 first."
}

$desktop = Join-Path $Root "apps\desktop"
Push-Location $desktop
try {
  if (-not (Test-Path "node_modules")) {
    npm install
  }
  if ($Debug) {
    Write-Host "Building debug desktop binary..."
    npm run tauri build -- --debug --no-bundle
  } else {
    Write-Host "Building Windows installers (NSIS + MSI)..."
    # Prefer NSIS (current-user, no admin) and MSI for enterprise deployment.
    npm run tauri build -- --bundles nsis,msi
  }
} finally {
  Pop-Location
}

Write-Host ""
Write-Host "Done."
$bundle = Join-Path $Root "target\release\bundle"
if (Test-Path $bundle) {
  Get-ChildItem -Path $bundle -Recurse -Include *.exe,*.msi | ForEach-Object {
    Write-Host ("  " + $_.FullName)
  }
}

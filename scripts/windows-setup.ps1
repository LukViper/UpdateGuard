#Requires -Version 5.1
<#
.SYNOPSIS
  Checks (and optionally installs via winget) the tools needed to build UpdateGuard on Windows.

.NOTES
  Run in an elevated PowerShell only if you want winget to install missing packages.
  Visual Studio Build Tools must still be installed from Microsoft if winget is unavailable.
#>
[CmdletBinding()]
param(
  [switch]$Install
)

$ErrorActionPreference = "Stop"

function Test-Cmd($Name) {
  return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Ensure-Winget($Id, $Label) {
  if (-not $Install) {
    Write-Host "  missing: $Label  (re-run with -Install to use winget)"
    return
  }
  if (-not (Test-Cmd winget)) {
    throw "winget is not available. Install '$Label' manually, then re-run."
  }
  Write-Host "  installing $Label via winget..."
  winget install --id $Id -e --accept-source-agreements --accept-package-agreements
}

Write-Host "UpdateGuard Windows prerequisites"
Write-Host ""

$ok = $true

if (Test-Cmd rustc) {
  Write-Host "  rustc      OK  ($(rustc --version))"
} else {
  $ok = $false
  Write-Host "  rustc      MISSING"
  Ensure-Winget "Rustlang.Rustup" "Rust (rustup)"
}

if (Test-Cmd cargo) {
  Write-Host "  cargo      OK"
} else {
  $ok = $false
  Write-Host "  cargo      MISSING  (install Rust from https://rustup.rs)"
}

if (Test-Cmd node) {
  Write-Host "  node       OK  ($(node --version))"
} else {
  $ok = $false
  Write-Host "  node       MISSING"
  Ensure-Winget "OpenJS.NodeJS.LTS" "Node.js LTS"
}

if (Test-Cmd npm) {
  Write-Host "  npm        OK  ($(npm --version))"
} else {
  $ok = $false
  Write-Host "  npm        MISSING"
}

$py = $null
foreach ($c in @("py", "python")) {
  if (Test-Cmd $c) { $py = $c; break }
}
if ($py) {
  $ver = & $py --version 2>&1 | Out-String
  Write-Host "  python     OK  ($($ver.Trim()))"
} else {
  $ok = $false
  Write-Host "  python     MISSING"
  Ensure-Winget "Python.Python.3.12" "Python 3.12"
}

if (Test-Cmd powershell) {
  Write-Host "  powershell OK"
} else {
  $ok = $false
  Write-Host "  powershell MISSING"
}

# MSVC linker is required by ring / libsqlite3-sys on Windows.
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$hasMsvc = $false
if (Test-Path $vswhere) {
  $inst = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath 2>$null
  if ($inst) { $hasMsvc = $true }
}
if ($hasMsvc) {
  Write-Host "  MSVC       OK"
} else {
  $ok = $false
  Write-Host "  MSVC       MISSING  (install 'Desktop development with C++' Build Tools)"
  Ensure-Winget "Microsoft.VisualStudio.2022.BuildTools" "VS 2022 Build Tools"
}

Write-Host ""
if ($ok) {
  Write-Host "All required tools look present."
  Write-Host "Next:  .\scripts\windows-dev.ps1"
  exit 0
} else {
  Write-Host "One or more tools are missing. Install them, open a new terminal, and re-run."
  exit 1
}

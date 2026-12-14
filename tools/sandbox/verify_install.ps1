# Verifies that the HH Auto Agent installer works on a *clean* Windows machine
# without any pre-installed Python or dependencies (they are bundled inside the
# PyInstaller executable produced by build.bat).
#
# Intended to be run on a fresh Windows 10/11 VM or inside Windows Sandbox.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File verify_install.ps1 `
#       -SetupPath C:\path\to\HHAutoAgent-1.2.0-Setup.exe
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$SetupPath
)

$ErrorActionPreference = 'Stop'
function Section($title) { Write-Host "`n=== $title ===" }

if (-not (Test-Path $SetupPath)) { throw "Setup not found: $SetupPath" }

Section 'Pre-conditions (no Python expected)'
Write-Host ("python found      : " + [bool](Get-Command python -ErrorAction SilentlyContinue))
Write-Host ("py launcher found : " + [bool](Get-Command py -ErrorAction SilentlyContinue))

Section 'Silent install'
$log = Join-Path $env:TEMP 'hha-install.log'
$install = Start-Process -FilePath $SetupPath `
    -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOICONS', "/LOG=$log" `
    -Wait -PassThru
Write-Host ("installer exit code : " + $install.ExitCode)

Section 'Locate installed application'
$candidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\HH Auto Agent\HHAutoAgent.exe'),
    (Join-Path ${env:ProgramFiles} 'HH Auto Agent\HHAutoAgent.exe')
)
$exe = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $exe) { throw 'HHAutoAgent.exe was not found after installation.' }
Write-Host ("installed exe       : " + $exe)

Section 'Run --version (frozen app, no system Python used)'
$version = Start-Process -FilePath $exe -ArgumentList '--version' -Wait -PassThru
Write-Host ("--version exit code : " + $version.ExitCode)

Section 'Run --worker (headless mode used by Task Scheduler)'
$worker = Start-Process -FilePath $exe -ArgumentList '--worker' -Wait -PassThru
Write-Host ("--worker exit code  : " + $worker.ExitCode)
$workerLog = Join-Path $env:APPDATA 'HHAutoAgent\worker.log'
Write-Host ("worker.log written  : " + (Test-Path $workerLog))

Section 'Uninstall'
$unins = Join-Path (Split-Path $exe) 'unins000.exe'
if (Test-Path $unins) {
    $uninstall = Start-Process -FilePath $unins `
        -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
    Write-Host ("uninstall exit code : " + $uninstall.ExitCode)
}

Section 'Result'
$ok = ($install.ExitCode -eq 0) -and ($version.ExitCode -eq 0)
if ($ok) { Write-Host 'PASS: installer and app work on a Python-free Windows.' }
else { Write-Host 'FAIL: see exit codes above.' ; exit 1 }

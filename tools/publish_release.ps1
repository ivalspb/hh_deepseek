# Publishes a GitHub release for HH Auto Agent and uploads its assets.
#
# Prerequisites: build.bat produced dist\HHAutoAgent.exe and
# release\HHAutoAgent-<version>-Setup.exe (+ release\SHA256SUMS.txt).
#
# Authentication (first match wins):
#   * -Token <pat>
#   * $env:GITHUB_TOKEN / $env:GH_TOKEN
#   * credentials cached by Git Credential Manager for github.com
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File tools\publish_release.ps1 -Tag v1.2.0
[CmdletBinding()]
param(
    [string]$Repo = 'ivalspb/hh_deepseek',
    [Parameter(Mandatory = $true)][string]$Tag,
    [string]$Version = ($Tag -replace '^v', ''),
    [string]$Token
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Resolve-Token {
    param([string]$Explicit)
    if ($Explicit) { return $Explicit }
    if ($env:GITHUB_TOKEN) { return $env:GITHUB_TOKEN }
    if ($env:GH_TOKEN) { return $env:GH_TOKEN }
    $prevPrompt = $env:GIT_TERMINAL_PROMPT
    $env:GIT_TERMINAL_PROMPT = '0'
    $env:GCM_INTERACTIVE = 'never'
    $prevEA = $ErrorActionPreference
    # GCM/libsecret may emit a non-fatal warning on stderr; do not let it abort.
    $ErrorActionPreference = 'Continue'
    try {
        $credRequest = "protocol=https`nhost=github.com`npath=$Repo`n`n"
        $raw = $credRequest | git credential fill 2>$null
        $text = ($raw | Out-String)
        $line = $text -split "`n" | Where-Object { $_ -match '^password=' } | Select-Object -First 1
        if ($line) { return ($line -replace '^password=', '').Trim() }
    }
    finally {
        $env:GIT_TERMINAL_PROMPT = $prevPrompt
        $ErrorActionPreference = $prevEA
    }
    throw 'No GitHub token available. Pass -Token or set GITHUB_TOKEN.'
}

$token = Resolve-Token -Explicit $Token
$root = Split-Path $PSScriptRoot -Parent
$headers = @{ Authorization = "token $token"; 'User-Agent' = 'hh-auto-agent-release' }
$api = "https://api.github.com/repos/$Repo"

$notesFile = Join-Path $root 'release\RELEASE_NOTES.md'
# Read as UTF-8: PowerShell 5.1 Get-Content defaults to ANSI and would mangle
# Cyrillic; File.ReadAllText also returns a plain string without PS* note
# properties that ConvertTo-Json would otherwise serialise into the body.
$body = if (Test-Path $notesFile) {
    [System.IO.File]::ReadAllText($notesFile, [System.Text.Encoding]::UTF8)
}
else {
    "HH Auto Agent $Version"
}

try { $release = Invoke-RestMethod -Uri "$api/releases/tags/$Tag" -Headers $headers }
catch { $release = $null }

if ($release) {
    Write-Host "Release $Tag already exists: $($release.html_url)"
    $payload = @{ name = "HH Auto Agent $Version"; body = $body } | ConvertTo-Json -Compress
    $release = Invoke-RestMethod -Method Patch -Uri "$api/releases/$($release.id)" `
        -Headers $headers -Body ([System.Text.Encoding]::UTF8.GetBytes($payload)) `
        -ContentType 'application/json; charset=utf-8'
    Write-Host 'Updated release notes.'
} else {
    $payload = @{
        tag_name         = $Tag
        target_commitish = 'main'
        name             = "HH Auto Agent $Version"
        body             = $body
        draft            = $false
        prerelease       = $false
    } | ConvertTo-Json -Compress
    # PowerShell 5.1 does not send UTF-8 by default, which breaks Cyrillic in the body.
    $payloadBytes = [System.Text.Encoding]::UTF8.GetBytes($payload)
    $release = Invoke-RestMethod -Method Post -Uri "$api/releases" `
        -Headers $headers -Body $payloadBytes -ContentType 'application/json; charset=utf-8'
    Write-Host "Created release: $($release.html_url)"
}

# Re-read the release to get a fresh id and the current asset list.
$release = Invoke-RestMethod -Uri "$api/releases/tags/$Tag" -Headers $headers
$upload = "https://uploads.github.com/repos/$Repo/releases/$($release.id)/assets"
Write-Host "Upload endpoint: $upload"

$assets = @(
    @{ Name = "HHAutoAgent-${Version}-windows-x64-Setup.exe";    Path = (Join-Path $root "release\HHAutoAgent-${Version}-Setup.exe") },
    @{ Name = "HHAutoAgent-${Version}-windows-x64-portable.exe"; Path = (Join-Path $root 'dist\HHAutoAgent.exe') },
    @{ Name = "hh-auto-agent_${Version}-ubuntu24.04_amd64.deb";  Path = (Join-Path $root "release\hh-auto-agent_${Version}_amd64.deb") },
    @{ Name = 'SHA256SUMS.txt';                                  Path = (Join-Path $root 'release\SHA256SUMS.txt') }
)

# Remove every existing asset first (also clears duplicates from earlier runs).
foreach ($item in $release.assets) {
    Invoke-RestMethod -Method Delete -Headers $headers `
        -Uri "https://api.github.com/repos/$Repo/releases/assets/$($item.id)"
    Write-Host "Removed existing asset $($item.name)"
}

foreach ($asset in $assets) {
    if (-not (Test-Path $asset.Path)) { Write-Warning "Skip (missing): $($asset.Path)"; continue }
    try {
        $url = $upload + '?name=' + [uri]::EscapeDataString($asset.Name)
        $result = Invoke-RestMethod -Method Post -Uri $url `
            -Headers $headers -InFile $asset.Path -ContentType 'application/octet-stream'
        Write-Host ("Uploaded {0} ({1} bytes, {2})" -f $result.name, $result.size, $result.state)
    }
    catch {
        $response = $_.Exception.Response
        if ($response) {
            $reader = New-Object System.IO.StreamReader($response.GetResponseStream())
            Write-Warning ("Upload failed for {0}: HTTP {1} {2}" -f $asset.Name, [int]$response.StatusCode, $reader.ReadToEnd())
        }
        else {
            Write-Warning "Upload failed for $($asset.Name): $($_.Exception.Message)"
        }
    }
}

Write-Host "`nRelease assets:"
(Invoke-RestMethod -Uri "$api/releases/tags/$Tag" -Headers $headers).assets |
    Select-Object name, size, state | Format-Table -AutoSize

<#
.SYNOPSIS
  Install the PDF Studio add-in into desktop Word on this Windows computer.

.DESCRIPTION
  1. Starts PDF Studio and the add-in server with Docker Compose (profile "word").
  2. Trusts the local-only HTTPS root certificate for your Windows user. Windows asks you to
     confirm; choose Yes. The root only works for localhost and 127.0.0.1.
  3. Registers the add-in manifest with Word for your Windows user.

  Run it from a PowerShell window in the repository folder:
    powershell -ExecutionPolicy Bypass -File scripts\word-addin\install.ps1

.PARAMETER SkipDocker
  Do not start Docker Compose (use when PDF Studio is already running).
#>
[CmdletBinding()]
param([switch]$SkipDocker)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Manifest = Join-Path $Root 'apps\word-addin\manifest.xml'
$CaFile = Join-Path $Root '.addin-certs\pdfstudio-local-ca.crt'
$DevKey = 'HKCU:\Software\Microsoft\Office\16.0\WEF\Developer'
$AddinUrl = 'https://localhost:3443'

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }

if (-not $SkipDocker) {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw 'Docker was not found. Install Docker Desktop, start it, then run this script again.'
    }
    Write-Step 'Starting PDF Studio and the Word add-in server (the first run builds images and can take several minutes)'
    Push-Location $Root
    try {
        docker compose --profile word up -d --build --wait
        if ($LASTEXITCODE -ne 0) { throw "docker compose failed with exit code $LASTEXITCODE" }
    }
    finally { Pop-Location }
}

Write-Step 'Waiting for the local HTTPS certificate'
$deadline = (Get-Date).AddSeconds(60)
while (-not (Test-Path $CaFile)) {
    if ((Get-Date) -gt $deadline) {
        throw "No certificate at $CaFile. See: docker compose --profile word logs word-addin"
    }
    Start-Sleep -Seconds 1
}

Write-Step 'Trusting the PDF Studio local root certificate for your Windows user'
$ca = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 -ArgumentList $CaFile
# Remove roots from earlier installs, so only the current one is trusted.
Get-ChildItem Cert:\CurrentUser\Root |
    Where-Object { $_.Subject -eq $ca.Subject -and $_.Thumbprint -ne $ca.Thumbprint } |
    ForEach-Object { Remove-Item -Path $_.PSPath }
if (-not (Test-Path "Cert:\CurrentUser\Root\$($ca.Thumbprint)")) {
    Write-Host 'Windows will ask whether to install "PDF Studio local add-in root". Choose Yes.'
    Import-Certificate -FilePath $CaFile -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
}

Write-Step "Checking $AddinUrl"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
try {
    $health = Invoke-RestMethod -Uri "$AddinUrl/api/v1/health" -UseBasicParsing -TimeoutSec 15
}
catch {
    throw "Could not reach $AddinUrl over HTTPS: $($_.Exception.Message)"
}
if (-not $health.engines.office_converter) {
    Write-Warning 'PDF Studio is running, but this version has no document converter yet, so the panel will say so.'
}

Write-Step 'Registering the add-in with Word'
if (-not (Test-Path $DevKey)) { New-Item -Path $DevKey -Force | Out-Null }
New-ItemProperty -Path $DevKey -Name $Manifest -Value $Manifest -PropertyType String -Force | Out-Null

Write-Host ''
Write-Host 'PDF Studio is installed in Word.' -ForegroundColor Green
if (Get-Process -Name WINWORD -ErrorAction SilentlyContinue) {
    Write-Host 'Word is open: close every Word window and open Word again.'
}
Write-Host 'In Word, go to the Home tab and choose PDF Studio.'
Write-Host 'If the button is missing, choose Home > Add-ins > More Add-ins > My Add-ins > Developer Add-ins > PDF Studio.'
Write-Host 'PDF Studio must be running in Docker Desktop whenever you use the add-in.'

<#
.SYNOPSIS
  Remove the PDF Studio add-in from Word on this Windows computer.

.DESCRIPTION
  Unregisters the add-in manifest and removes the PDF Studio local root certificate from your
  Windows user's trusted roots. Close Word first.

  powershell -ExecutionPolicy Bypass -File scripts\word-addin\uninstall.ps1 [-StopDocker]

  If Word still shows the add-in afterwards, clear the Office add-in cache as described in
  Microsoft's "Clear the Office cache" guide.

.PARAMETER StopDocker
  Also stop the add-in server container.
#>
[CmdletBinding()]
param([switch]$StopDocker)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Manifest = Join-Path $Root 'apps\word-addin\manifest.xml'
$DevKey = 'HKCU:\Software\Microsoft\Office\16.0\WEF\Developer'

if (Get-Process -Name WINWORD -ErrorAction SilentlyContinue) {
    throw 'Close every Word window, then run this script again.'
}

if (Test-Path $DevKey) {
    Remove-ItemProperty -Path $DevKey -Name $Manifest -ErrorAction SilentlyContinue
}
Write-Host 'Unregistered the add-in.'

$roots = @(Get-ChildItem Cert:\CurrentUser\Root |
    Where-Object { $_.Subject -like '*CN=PDF Studio local add-in root*' })
foreach ($cert in $roots) { Remove-Item -Path $cert.PSPath }
Write-Host "Removed $($roots.Count) PDF Studio root certificate(s)."

if ($StopDocker) {
    Push-Location $Root
    try { docker compose --profile word stop word-addin }
    finally { Pop-Location }
}
Write-Host 'Done.' -ForegroundColor Green

# start_with_api.ps1 - start the stand-in API (JSON files) and then the app.
#
#   .\start_with_api.ps1                              uses ...\Titanium Analytics\data\JSON
#   .\start_with_api.ps1 -JsonFolder "C:\my\folder"   another folder
#   .\start_with_api.ps1 -Secure                      app with login (server mode)
#
# For demos and testing on this PC, until the real API exists. With the real API, put its
# address and token in config.local.ini ([api_source]) and use .\start.ps1 instead.

param(
    [string]$JsonFolder = "",
    [switch]$Secure
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$py    = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$url   = "http://127.0.0.1:5400/v1"
$token = "demo-token"

function Fail($msg) { Write-Host "`n$msg" -ForegroundColor Red; exit 1 }

# 1. files
if (-not $JsonFolder) { $JsonFolder = Join-Path $PSScriptRoot "..\..\data\JSON" }
if (-not (Test-Path $JsonFolder)) { Fail "Folder not found: $JsonFolder" }
$JsonFolder = (Resolve-Path $JsonFolder).Path.TrimEnd("\")
if (-not (Test-Path $py)) { Fail "No .venv found. Run .\rebuild.ps1 first." }
Write-Host "JSON folder: $JsonFolder" -ForegroundColor Cyan
foreach ($name in "ts_readings", "wl_incidents") {
    if (Test-Path (Join-Path $JsonFolder "$name.json")) { Write-Host "  $name.json" }
    elseif (Test-Path (Join-Path $JsonFolder "$name.sample.json")) { Write-Host "  $name.sample.json (short sample only)" -ForegroundColor Yellow }
    else { Write-Host "  $name.json is missing" -ForegroundColor Yellow }
}

# 2. stop an old stand-in API on port 5400 (only if it is Python)
Get-NetTCPConnection -LocalPort 5400 -State Listen -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object {
        $p = Get-Process -Id $_ -ErrorAction SilentlyContinue
        if ($p -and $p.ProcessName -notlike "python*") { Fail "Port 5400 is used by $($p.ProcessName). Close it and try again." }
        if ($p) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
    }
Start-Sleep -Milliseconds 500

# 3. start it in its own window and wait until it answers
Write-Host "Starting the stand-in API ..." -ForegroundColor Cyan
$api = Start-Process -FilePath $py -PassThru -WorkingDirectory $PSScriptRoot `
    -ArgumentList "tools\mock_api_server.py --json `"$JsonFolder`" --token $token"
$ready = $false
for ($i = 0; $i -lt 60 -and -not $ready; $i++) {
    Start-Sleep -Seconds 1
    if ($api.HasExited) { break }
    try {
        Invoke-RestMethod -Uri "$url/sites?kind=ts" -Headers @{ Authorization = "Bearer $token" } -TimeoutSec 5 | Out-Null
        $ready = $true
    } catch { }
}
if (-not $ready) {
    Fail "The stand-in API did not start. To see why, run:`n.\.venv\Scripts\python.exe tools\mock_api_server.py --json `"$JsonFolder`""
}
Write-Host "Stand-in API is ready: $url (keep its window open)" -ForegroundColor Green

# 4. start the app with the API settings (this window only)
$env:SOURCE_API_URL   = $url
$env:SOURCE_API_TOKEN = $token
if ($Secure) { & (Join-Path $PSScriptRoot "start.ps1") -Secure } else { & (Join-Path $PSScriptRoot "start.ps1") }

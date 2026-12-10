$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$careerpPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $careerpPython)) { return }
$env:PYTHONPATH = Join-Path $PSScriptRoot 'backend'
$careerpData = & $careerpPython -c 'from app.config import DATA_DIR; print(DATA_DIR)'
if ($LASTEXITCODE) { throw 'Could not resolve the CareerPilot data directory.' }
$careerpPid = Join-Path $careerpData 'server.json'
if (-not (Test-Path -LiteralPath $careerpPid)) { return }
$careerpState = Get-Content -Raw -LiteralPath $careerpPid | ConvertFrom-Json
$careerpProcess = Get-Process -Id $careerpState.ProcessId -ErrorAction SilentlyContinue
if ($careerpProcess -and $careerpProcess.StartTime.ToUniversalTime().Ticks.ToString() -eq $careerpState.StartTicks) {
    $careerpState.ProcessId.ToString() | Set-Content -LiteralPath (Join-Path $careerpData 'stop.request') -Encoding Ascii
    if (-not $careerpProcess.WaitForExit(15000)) { throw 'The server is still closing an active task. Retry in a moment.' }
}
Remove-Item -LiteralPath $careerpPid
Write-Host 'CareerPilot AI stopped.'


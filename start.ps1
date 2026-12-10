param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$careerpUrl = 'http://127.0.0.1:8765'
$careerpPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $careerpPython) -or -not (Test-Path -LiteralPath 'frontend/dist/index.html')) {
    throw 'Run setup.bat before starting CareerPilot AI.'
}
$env:PYTHONPATH = Join-Path $PSScriptRoot 'backend'
$careerpData = & $careerpPython -c 'from app.config import DATA_DIR; print(DATA_DIR)'
if ($LASTEXITCODE) { throw 'Could not resolve the CareerPilot data directory.' }
if (-not (Test-Path -LiteralPath (Join-Path $careerpData 'password.json'))) { throw 'Run setup.bat to set your password.' }

$careerpPid = Join-Path $careerpData 'server.json'
if (Test-Path -LiteralPath $careerpPid) {
    $careerpState = Get-Content -Raw -LiteralPath $careerpPid | ConvertFrom-Json
    $careerpPrevious = Get-Process -Id $careerpState.ProcessId -ErrorAction SilentlyContinue
    if ($careerpPrevious -and $careerpPrevious.StartTime.ToUniversalTime().Ticks.ToString() -eq $careerpState.StartTicks) {
        if (-not $NoBrowser) { Start-Process $careerpUrl }
        return
    }
}
if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 8765 is already in use. Stop the other local service and retry.'
}
& $careerpPython -m alembic -c backend/alembic.ini upgrade head
if ($LASTEXITCODE) { throw 'The database migration failed.' }
$careerpProcess = Start-Process -FilePath $careerpPython -WindowStyle Hidden -WorkingDirectory $PSScriptRoot -PassThru -ArgumentList @(
    '-m', 'app.serve'
) -RedirectStandardOutput (Join-Path $careerpData 'stdout.log') -RedirectStandardError (Join-Path $careerpData 'server.log')
@{ ProcessId = $careerpProcess.Id; StartTicks = $careerpProcess.StartTime.ToUniversalTime().Ticks.ToString() } |
    ConvertTo-Json | Set-Content -LiteralPath $careerpPid -Encoding UTF8
for ($careerpAttempt = 0; $careerpAttempt -lt 30; $careerpAttempt++) {
    if ($careerpProcess.HasExited) { break }
    try {
        $careerpHealth = Invoke-RestMethod -Uri "$careerpUrl/health" -TimeoutSec 2
        if ($careerpHealth.status -eq 'ok') {
            $careerpWorker = Get-Process -Id $careerpHealth.pid
            @{ ProcessId = $careerpWorker.Id; StartTicks = $careerpWorker.StartTime.ToUniversalTime().Ticks.ToString() } |
                ConvertTo-Json | Set-Content -LiteralPath $careerpPid -Encoding UTF8
            if (-not $NoBrowser) { Start-Process $careerpUrl }
            Write-Host "CareerPilot AI is running at $careerpUrl"
            return
        }
    } catch { Start-Sleep -Milliseconds 500 }
}
throw "CareerPilot AI did not start. Check $(Join-Path $careerpData 'server.log')."


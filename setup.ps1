$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

foreach ($dependency in @('python', 'node', 'npm.cmd')) {
    if (-not (Get-Command $dependency -ErrorAction SilentlyContinue)) {
        throw "Install $dependency and reopen PowerShell before running setup."
    }
}
python -c "import sys; assert sys.version_info >= (3,11), 'Python 3.11 or later is required'"
if ($LASTEXITCODE) { throw 'Python 3.11 or later is required.' }
node -e "const [major, minor] = process.versions.node.split('.').map(Number); if (!((major === 22 && minor >= 12) || major === 24 || major >= 26)) process.exit(1)"
if ($LASTEXITCODE) { throw 'Install Node.js 22.12 or newer in the 22.x LTS line, or Node.js 24 LTS.' }

if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE) { throw 'Could not create the Python virtual environment.' }
}
$careerpPython = (Resolve-Path -LiteralPath '.venv/Scripts/python.exe').Path
& $careerpPython -m pip install --disable-pip-version-check -r backend/requirements.txt
if ($LASTEXITCODE) { throw 'Python dependencies could not be installed.' }
if (-not (Test-Path -LiteralPath '.env')) { Copy-Item -LiteralPath '.env.example' -Destination '.env' }
$env:PYTHONPATH = (Join-Path $PSScriptRoot 'backend')
& $careerpPython -m app.security
if ($LASTEXITCODE) { throw 'Local password setup did not finish.' }
& $careerpPython -m alembic -c backend/alembic.ini upgrade head
if ($LASTEXITCODE) { throw 'The database migration failed.' }
$careerpLock = node -e "const fs = require('node:fs'); const hash = require('node:crypto').createHash('sha256'); console.log(hash.update(fs.readFileSync('frontend/package-lock.json')).digest('hex'));"
if ($LASTEXITCODE) { throw 'Could not read the frontend dependency lock file.' }
$careerpInstallMarker = 'frontend/node_modules/.careerp-lock-sha256'
$careerpCurrent = (Test-Path -LiteralPath $careerpInstallMarker) -and
    ((Get-Content -LiteralPath $careerpInstallMarker -Raw).Trim() -eq $careerpLock)
if (-not $careerpCurrent) {
    npm.cmd --prefix frontend ci --prefer-offline --no-audit --no-fund
    if ($LASTEXITCODE) {
        throw 'Frontend dependencies could not be installed. If Windows reports a locked file, close Vite and test processes for this project, then run setup again.'
    }
}
npm.cmd --prefix frontend run build
if ($LASTEXITCODE) {
    if (Test-Path -LiteralPath $careerpInstallMarker) { Remove-Item -LiteralPath $careerpInstallMarker }
    throw 'The dashboard could not be built. The next setup run will refresh the frontend dependencies.'
}
$careerpLock | Set-Content -LiteralPath $careerpInstallMarker -Encoding Ascii
& $careerpPython -m playwright install chromium
if ($LASTEXITCODE) { Write-Warning 'Chromium installation failed. The local application fixture needs Chromium. Other features are ready.' }
& $careerpPython -m app.resume_ocr
if ($LASTEXITCODE) { Write-Warning 'English OCR was unavailable. Resumes with selectable text can still be extracted.' }
& (Join-Path $PSScriptRoot 'scripts/install-codex-config.ps1')
Write-Host 'CareerPilot AI is ready. Run start.bat to open the dashboard.'


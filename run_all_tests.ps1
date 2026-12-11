$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

Write-Host "=== Running Task 1 Knowledge Brain Tests ===" -ForegroundColor Cyan
Push-Location "$Root\task1-knowledge-brain"
& .\.venv\Scripts\python.exe -m pytest -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Pop-Location

Write-Host "`n=== Running Task 2 Inbox Agent Tests ===" -ForegroundColor Cyan
Push-Location "$Root\task2-inbox-agent"
npm run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
npm test
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Pop-Location

Write-Host "`n=== Running Task 3 Meeting-to-Scope Tests ===" -ForegroundColor Cyan
Push-Location "$Root\task3-meeting-to-scope"
& .\.venv\Scripts\python.exe -m pytest -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Pop-Location

Write-Host "`n=== Building UI ===" -ForegroundColor Cyan
Push-Location "$Root\ui"
npm run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Pop-Location

Write-Host "`nAll tests and builds passed!" -ForegroundColor Green

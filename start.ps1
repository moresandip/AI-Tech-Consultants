# One-command launcher for all 3 backend services + unified Web UI
param(
    [switch]$Install
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Test-Path "$Root\.env") -and (Test-Path "$Root\.env.example")) {
    Copy-Item "$Root\.env.example" "$Root\.env"
    Write-Host "Created .env from .env.example (add your ANTHROPIC_API_KEY for live Claude calls)." -ForegroundColor Yellow
}

if ($Install) {
    Write-Host "Installing Task 1 dependencies..."
    Push-Location "$Root\task1-knowledge-brain"; uv sync --extra dev; Pop-Location
    Write-Host "Installing Task 2 dependencies..."
    Push-Location "$Root\task2-inbox-agent"; npm install; Pop-Location
    Write-Host "Installing Task 3 dependencies..."
    Push-Location "$Root\task3-meeting-to-scope"; uv sync --extra dev; Pop-Location
    Write-Host "Installing UI dependencies..."
    Push-Location "$Root\ui"; npm install; Pop-Location
}

Write-Host "Starting Task 1 Knowledge Brain on :8001..." -ForegroundColor Cyan
$p1 = Start-Process -FilePath "$Root\task1-knowledge-brain\.venv\Scripts\python.exe" `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001" `
    -WorkingDirectory "$Root\task1-knowledge-brain" -PassThru

Write-Host "Starting Task 2 Inbox Agent on :8002..." -ForegroundColor Cyan
$p2 = Start-Process -FilePath "cmd.exe" `
    -ArgumentList "/c", "npm run start" `
    -WorkingDirectory "$Root\task2-inbox-agent" -PassThru

Write-Host "Starting Task 3 Meeting-to-Scope on :8003..." -ForegroundColor Cyan
$p3 = Start-Process -FilePath "$Root\task3-meeting-to-scope\.venv\Scripts\python.exe" `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8003" `
    -WorkingDirectory "$Root\task3-meeting-to-scope" -PassThru

Write-Host "Starting Unified Web UI on http://localhost:5173 ..." -ForegroundColor Green
$p4 = Start-Process -FilePath "cmd.exe" `
    -ArgumentList "/c", "npm run dev" `
    -WorkingDirectory "$Root\ui" -PassThru

Write-Host "`nAll services started!" -ForegroundColor Green
Write-Host "  UI:                http://localhost:5173"
Write-Host "  Task 1 API docs:   http://localhost:8001/docs"
Write-Host "  Task 2 API health: http://localhost:8002/health"
Write-Host "  Task 3 API docs:   http://localhost:8003/docs"
Write-Host "`nPress Ctrl+C or close window; stopping child processes on exit..."

try {
    Wait-Process -Id $p4.Id
} finally {
    foreach ($p in @($p1, $p2, $p3, $p4)) {
        if ($p -and -not $p.HasExited) {
            Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        }
    }
}

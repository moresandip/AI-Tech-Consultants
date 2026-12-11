# One-command launcher for all 3 backend services + unified Web UI
param(
    [switch]$Install,
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogsDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Path $LogsDir -Force | Out-Null

if (-not (Test-Path "$Root\.env") -and (Test-Path "$Root\.env.example")) {
    Copy-Item "$Root\.env.example" "$Root\.env"
    Write-Host "Created .env from .env.example." -ForegroundColor Yellow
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
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001" `
    -WorkingDirectory "$Root\task1-knowledge-brain" `
    -RedirectStandardOutput "$LogsDir\task1.out.log" `
    -RedirectStandardError "$LogsDir\task1.err.log" `
    -WindowStyle Hidden -PassThru

Write-Host "Starting Task 2 Inbox Agent on :8002..." -ForegroundColor Cyan
$p2 = Start-Process -FilePath "cmd.exe" `
    -ArgumentList "/c", "npm run start" `
    -WorkingDirectory "$Root\task2-inbox-agent" `
    -RedirectStandardOutput "$LogsDir\task2.out.log" `
    -RedirectStandardError "$LogsDir\task2.err.log" `
    -WindowStyle Hidden -PassThru

Write-Host "Starting Task 3 Meeting-to-Scope on :8003..." -ForegroundColor Cyan
$p3 = Start-Process -FilePath "$Root\task3-meeting-to-scope\.venv\Scripts\python.exe" `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8003" `
    -WorkingDirectory "$Root\task3-meeting-to-scope" `
    -RedirectStandardOutput "$LogsDir\task3.out.log" `
    -RedirectStandardError "$LogsDir\task3.err.log" `
    -WindowStyle Hidden -PassThru

Write-Host "Starting Unified Web UI on http://localhost:5173 ..." -ForegroundColor Cyan
$p4 = Start-Process -FilePath "cmd.exe" `
    -ArgumentList "/c", "npm run dev" `
    -WorkingDirectory "$Root\ui" `
    -RedirectStandardOutput "$LogsDir\ui.out.log" `
    -RedirectStandardError "$LogsDir\ui.err.log" `
    -WindowStyle Hidden -PassThru

Write-Host "Waiting for all services to pass health checks..." -ForegroundColor Yellow
$ready = $false
for ($i = 0; $i -lt 35; $i++) {
    try {
        $h1 = Invoke-RestMethod http://127.0.0.1:8001/health -TimeoutSec 2
        $h2 = Invoke-RestMethod http://127.0.0.1:8002/health -TimeoutSec 2
        $h3 = Invoke-RestMethod http://127.0.0.1:8003/health -TimeoutSec 2
        $u  = Invoke-WebRequest http://localhost:5173 -UseBasicParsing -TimeoutSec 2
        if ($h1.status -eq "ok" -and $h2.status -eq "ok" -and $h3.status -eq "ok" -and $u.StatusCode -eq 200) {
            $ready = $true
            break
        }
    } catch {}
    Start-Sleep -Seconds 1
}

if (-not $ready) {
    Write-Host "WARNING: One or more services did not respond within 35s. Check logs in $LogsDir" -ForegroundColor Red
} else {
    Write-Host "`nAll 4 services are ONLINE!" -ForegroundColor Green
    Write-Host "  Web UI:            http://localhost:5173"
    Write-Host "  Task 1 API docs:   http://127.0.0.1:8001/docs"
    Write-Host "  Task 2 API health: http://127.0.0.1:8002/health"
    Write-Host "  Task 3 API docs:   http://127.0.0.1:8003/docs"
    if ($OpenBrowser) { Start-Process "http://localhost:5173" }
}

Write-Host "`nPress Ctrl+C to stop all services..."
try {
    Wait-Process -Id $p4.Id
} finally {
    foreach ($p in @($p1, $p2, $p3, $p4)) {
        if ($p -and -not $p.HasExited) {
            & taskkill /PID $p.Id /T /F *> $null
        }
    }
}

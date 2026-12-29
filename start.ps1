Write-Host "============================================" -ForegroundColor Cyan
Write-Host "     AI Phone Agent - Startup Script" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# Stop any existing processes
Write-Host "[1/6] Stopping existing processes..." -ForegroundColor Yellow
Get-Process -Name python,ollama -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep 2
Write-Host "  Done" -ForegroundColor Green

# Start Ollama
Write-Host "[2/6] Starting Ollama AI..." -ForegroundColor Yellow
Start-Process "ollama" -ArgumentList "serve" -WindowStyle Hidden
Start-Sleep 5
Write-Host "  Done" -ForegroundColor Green

# Start the server
Write-Host "[3/6] Starting AI Phone Agent server..." -ForegroundColor Yellow
$projectPath = $PSScriptRoot
Start-Process python -ArgumentList "main.py" -WorkingDirectory $projectPath -WindowStyle Hidden
Start-Sleep 25
Write-Host "  Done" -ForegroundColor Green

# Check health
Write-Host "[4/6] Checking server health..." -ForegroundColor Yellow
try {
    $health = Invoke-WebRequest -Uri "http://localhost:8000/health" -UseBasicParsing -TimeoutSec 5
    Write-Host "  Server is healthy!" -ForegroundColor Green
} catch {
    Write-Host "  Server failed to start. Check main.py" -ForegroundColor Red
    exit 1
}

# Start ngrok
Write-Host "[5/6] Starting ngrok tunnel..." -ForegroundColor Yellow
Start-Process ngrok -ArgumentList "http 8000 --log=stdout" -WindowStyle Hidden
Start-Sleep 5

try {
    $tunnels = Invoke-WebRequest -Uri "http://localhost:4040/api/tunnels" -UseBasicParsing -TimeoutSec 5
    $ngrokUrl = ($tunnels.Content | ConvertFrom-Json).tunnels[0].public_url
    Write-Host "  ngrok tunnel: $ngrokUrl" -ForegroundColor Green
} catch {
    Write-Host "  ngrok failed to start" -ForegroundColor Red
    $ngrokUrl = "http://localhost:8000"
}

# Show info
Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "     AI Phone Agent is RUNNING!" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "Dashboard:     http://localhost:8000" -ForegroundColor White
Write-Host "Health:        http://localhost:8000/health" -ForegroundColor White
Write-Host "ngrok tunnel:  $ngrokUrl" -ForegroundColor White
Write-Host "Twilio Number: +12602865136" -ForegroundColor White
Write-Host ""
Write-Host "To make a call:" -ForegroundColor Yellow
Write-Host '  $body = @{phone="+919692292496"; purpose="test"} | ConvertTo-Json' -ForegroundColor White
Write-Host '  Invoke-WebRequest -Uri "http://localhost:8000/api/dial" -Method POST -Body $body -ContentType "application/json"' -ForegroundColor White
Write-Host ""
Write-Host "To stop: Close all Python and Ollama windows" -ForegroundColor Yellow
Write-Host ""

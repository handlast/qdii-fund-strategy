Set-Location $PSScriptRoot
Start-Process uvicorn -ArgumentList "api.server:app","--reload","--port","8905" -WindowStyle Normal
Start-Sleep -Seconds 3
Start-Process "http://localhost:8905"

# ExchangePilot 本地前后端热重载开发脚本（后端 :8000 + 前端 Vite :5173）
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "正在新窗口启动 FastAPI 后端（http://127.0.0.1:8000，支持热重载）..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$RepoRoot'; python run.py --reload"

Write-Host "正在启动前端 Vite 开发服务器（http://127.0.0.1:5173，代理 /api 至 :8000）..." -ForegroundColor Cyan
Set-Location "$RepoRoot\frontend"
npm run dev

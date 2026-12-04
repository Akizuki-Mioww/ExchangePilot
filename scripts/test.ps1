# ExchangePilot 自动化测试脚本（Pytest + 前端 TypeScript 校验）
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "[1/2] 运行后端 Pytest 单元测试与接口冒烟测试..." -ForegroundColor Cyan
python -m pytest backend/tests/ -v

if (Test-Path "frontend\node_modules") {
    Write-Host "[2/2] 运行前端 TypeScript 类型检查..." -ForegroundColor Cyan
    Push-Location "frontend"
    try {
        npx tsc --noEmit
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[2/2] 未安装 frontend/node_modules，跳过前端类型检查。" -ForegroundColor Yellow
}

Write-Host "全部检查执行完毕！" -ForegroundColor Green

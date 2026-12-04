# ExchangePilot Windows PowerShell 一键初始化脚本
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "[1/4] 安装 Python 后端依赖..." -ForegroundColor Cyan
python -m pip install -r requirements.txt

Write-Host "[2/4] 检查本地 .env 配置文件..." -ForegroundColor Cyan
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "已根据 .env.example 生成本地 .env（默认留空 Key，以无 Key 样例模式运行）。" -ForegroundColor Yellow
} else {
    Write-Host "检测到已有 .env，跳过覆盖。" -ForegroundColor Green
}

Write-Host "[3/4] 安装前端依赖并预构建到 backend/static/..." -ForegroundColor Cyan
Push-Location "frontend"
try {
    npm install
    npm run build
} finally {
    Pop-Location
}

Write-Host "[4/4] 初始化 SQLite 数据库并验证样例导入..." -ForegroundColor Cyan
python -c "from backend.database import ensure_database_ready; info = ensure_database_ready(); print('DB ready:', info)"

Write-Host "初始化完成！执行 .\scripts\start.ps1 或 python run.py 即可单命令启动。" -ForegroundColor Green

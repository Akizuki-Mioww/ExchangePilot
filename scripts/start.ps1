# ExchangePilot 单命令启动脚本（非开发者试用无需 Node.js）
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

python run.py

# Build ExchangePilot Windows Portable EXE (--onedir) and ZIP package.
# Usage: .\scripts\build_exe.ps1
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "================================================================" -ForegroundColor Cyan
Write-Host " ExchangePilot Windows Portable EXE Build Script (PyInstaller)" -ForegroundColor Cyan
Write-Host "================================================================" -ForegroundColor Cyan

# 1. Verify prebuilt frontend exists
$StaticIndex = Join-Path $RepoRoot "backend\static\index.html"
if (-not (Test-Path $StaticIndex)) {
    throw "未找到预构建前端产物：$StaticIndex。请先在 frontend/ 执行 npm run build。"
}

# 2. Check / install PyInstaller without modifying requirements.txt
Write-Host "[1/5] 检测 PyInstaller 打包工具..."
$prevErrorAction = $ErrorActionPreference
$ErrorActionPreference = "Continue"
python -c "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('PyInstaller') else 1)"
$hasPyInstaller = ($LASTEXITCODE -eq 0)
if (-not $hasPyInstaller) {
    Write-Host "未检测到 PyInstaller，正在自动安装（不会写入 requirements.txt）..." -ForegroundColor Yellow
    python -m pip install --upgrade pyinstaller
    if ($LASTEXITCODE -ne 0) {
        $ErrorActionPreference = $prevErrorAction
        throw "安装 PyInstaller 失败，请检查网络连接与 Python 环境。"
    }
}
python -c "import PyInstaller; print('PyInstaller', PyInstaller.__version__)"

# 3. Clean previous output and run PyInstaller
Write-Host "[2/5] 执行 PyInstaller (--onedir) 打包 ExchangePilot.spec..."
python -m PyInstaller --clean --noconfirm ExchangePilot.spec
$pyInstallerExit = $LASTEXITCODE
$ErrorActionPreference = $prevErrorAction
if ($pyInstallerExit -ne 0) {
    throw "PyInstaller 打包失败（退出码 $pyInstallerExit）。"
}

$DistDir = Join-Path $RepoRoot "dist\ExchangePilot"
$ExePath = Join-Path $DistDir "ExchangePilot.exe"
if (-not (Test-Path $ExePath)) {
    throw "未生成目标可执行文件：$ExePath"
}

# 4. Copy .env.example and write concise UTF-8 user guide alongside ExchangePilot.exe
Write-Host "[3/5] 写入 .env.example 与使用说明.txt..."
Copy-Item -Path (Join-Path $RepoRoot ".env.example") -Destination (Join-Path $DistDir ".env.example") -Force

$UsageGuide = @"
================================================================
 ExchangePilot · 中山大学本科国际交换条件核验与排期工作台
 Windows 绿色免安装便携版使用说明
================================================================

【一、零依赖开箱使用（无需安装 Python 或 Node.js）】
1. 请务必将压缩包完整解压到任意普通目录（如桌面或 D:\ExchangePilot），
   不要在压缩软件预览窗口内直接双击运行。
2. 双击目录内的「ExchangePilot.exe」：
   - 程序会自动初始化本地 SQLite 项目库（内置 20 条人工核验真实中大交换项目）；
   - 自动探测空闲端口（首选 8000，被占用时自动顺延至 8001–8020）；
   - 服务就绪后将自动打开系统默认浏览器访问工作台页面。
3. 使用完毕后，直接关闭弹出的黑色控制台窗口（或按 Ctrl+C）即可安全退出。

【二、无 API Key / 完全离线模式】
- 不配置任何 API Key 即可 100% 使用以下全部确定性功能：
  * 20 条人工核验真实项目四态资格核验与逐字段原文证据核查
  * What-if 情景模拟与分制不一致保护
  * 多项目横向对比（2–4 个项目并排对比）
  * 排期冲突检测、离线 PDF 打印与 .ics 日历导出
  * 新通知页面“加载预存样例解析结果”与会话内人工复核比对

【三、按需开启在线 AI 能力（可选）】
- 方式 A（推荐，仅当前页面内存生效）：打开页面后点击右上角运行模式按钮，
  在弹窗中填写您的 DeepSeek / OpenAI 兼容 API Key、Base URL 与模型名。
- 方式 B（本地配置）：将同目录下的「.env.example」复制改名为「.env」，
  填入您的 DEEPSEEK_API_KEY 后重新双击启动 ExchangePilot.exe。

【四、数据与隐私说明】
- 首次运行会在同级「runtime_data\exchangepilot.db」自动生成本地项目数据库；
- 个人档案严禁收集真实姓名、学号或 NetID 密码；本便携包不含任何密钥或历史数据。
- 免责声明：系统只提供资格核验与决策辅助，不代表学校官方审核结果，不预测最终录取概率。
"@
[System.IO.File]::WriteAllText((Join-Path $DistDir "使用说明.txt"), $UsageGuide, [System.Text.UTF8Encoding]::new($false))

# 5. Strict security audit: assert zero .env (real) and zero .db/.sqlite files inside dist/ExchangePilot
Write-Host "[4/5] 安全红线校验：检查 dist/ExchangePilot 内是否存在 .env 或 .db 文件..."
$ForbiddenFiles = Get-ChildItem -Path $DistDir -Recurse -Force -File | Where-Object {
    $name = $_.Name.ToLowerInvariant()
    ($name -eq ".env") -or
    ($name -like ".env.local*") -or
    ($name -like "*.db") -or
    ($name -like "*.sqlite") -or
    ($name -like "*.sqlite3") -or
    ($name -like "eval_manifest*")
}
if ($ForbiddenFiles) {
    $Paths = ($ForbiddenFiles | ForEach-Object { $_.FullName }) -join "`n  - "
    throw "安全校验失败！打包产物中发现禁止包含的文件：`n  - $Paths"
}
Write-Host "  [PASS] 安全校验通过：dist/ExchangePilot 内无 .env、无 .db、无 eval_manifest。" -ForegroundColor Green

# 6. Compress into release/ExchangePilot-Windows-Portable.zip
Write-Host "[5/5] 压缩生成 release/ExchangePilot-Windows-Portable.zip..."
$ReleaseDir = Join-Path $RepoRoot "release"
if (-not (Test-Path $ReleaseDir)) {
    New-Item -ItemType Directory -Path $ReleaseDir | Out-Null
}
$ZipPath = Join-Path $ReleaseDir "ExchangePilot-Windows-Portable.zip"
if (Test-Path $ZipPath) {
    Remove-Item -Path $ZipPath -Force
}
Compress-Archive -Path $DistDir -DestinationPath $ZipPath -CompressionLevel Optimal

$DistSizeMB = [Math]::Round(((Get-ChildItem -Path $DistDir -Recurse -File | Measure-Object -Property Length -Sum).Sum / 1MB), 2)
$ZipSizeMB = [Math]::Round(((Get-Item $ZipPath).Length / 1MB), 2)

Write-Host ""
Write-Host "================================================================" -ForegroundColor Green
Write-Host " 打包完成！" -ForegroundColor Green
Write-Host " 可执行文件 : $ExePath"
Write-Host " 目录总大小 : $DistSizeMB MB"
Write-Host " 便携压缩包 : $ZipPath ($ZipSizeMB MB)"
Write-Host "================================================================" -ForegroundColor Green

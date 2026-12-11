@echo off
chcp 65001 >nul
setlocal EnableExtensions
title ExchangePilot - 中山大学国际交换核验与排期工作台

cd /d "%~dp0"

echo ================================================================
echo  ExchangePilot · 中山大学本科国际交换条件核验与排期工作台
echo  正在检测 Python 运行环境与核心依赖，请稍候...
echo ================================================================

set "PYTHON_EXE="
if exist "%~dp0.venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
) else if exist "%~dp0venv\Scripts\python.exe" (
    set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if not errorlevel 1 (
        set "PYTHON_EXE=python"
    ) else (
        where py >nul 2>&1
        if not errorlevel 1 (
            set "PYTHON_EXE=py"
        )
    )
)

if "%PYTHON_EXE%"=="" (
    echo.
    echo [错误] 未检测到可用的 Python 环境。
    echo 请先安装 Python 3.10 及以上版本（安装时勾选 "Add python.exe to PATH"）：
    echo   https://www.python.org/downloads/
    echo 安装完成后，重新双击本文件「启动ExchangePilot.bat」即可。
    echo.
    pause
    exit /b 1
)

echo [信息] 使用 Python：%PYTHON_EXE%

"%PYTHON_EXE%" -c "import fastapi, uvicorn, pydantic, httpx" >nul 2>&1
if errorlevel 1 (
    echo.
    echo [提示] 检测到当前 Python 环境尚未安装 ExchangePilot 所需核心依赖。
    echo.
    echo 您可以按以下任一方式完成安装：
    echo   方式一（推荐）：在下方输入 Y 并回车，立即自动执行依赖安装；
    echo   方式二（手动）：在终端运行：
    echo     "%PYTHON_EXE%" -m pip install -r requirements.txt
    echo.
    set /p "DO_INSTALL=是否立即自动安装缺失依赖？[Y/N]（默认 N）： "
    if /i "%DO_INSTALL%"=="Y" (
        echo.
        echo [信息] 正在安装依赖，请保持网络连接畅通...
        "%PYTHON_EXE%" -m pip install -r requirements.txt
        if errorlevel 1 (
            echo.
            echo [错误] 自动安装依赖失败，请检查网络连接或手动执行上述命令。
            echo.
            pause
            exit /b 1
        )
    ) else (
        echo.
        echo 已取消自动安装。安装完成后请再次双击本文件启动。
        echo.
        pause
        exit /b 1
    )
)

echo [信息] 依赖检测通过，正在启动 ExchangePilot（就绪后将自动打开默认浏览器）...
echo.

"%PYTHON_EXE%" "%~dp0run.py" %*
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [错误] ExchangePilot 启动或运行异常退出（退出码：%EXIT_CODE%）。
    echo 如遇端口占用或依赖问题，请查看上方提示信息。
    echo.
    pause
)

exit /b %EXIT_CODE%

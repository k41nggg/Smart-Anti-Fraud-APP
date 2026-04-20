@echo off
chcp 65001 >nul
echo.
echo ========================================
echo   智能反诈助手 - 核心程序
echo ========================================
echo.

REM 检查 Python 是否安装
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo ❌ 错误：未检测到 Python，请先安装 Python！
    pause
    exit
)

echo 请选择要运行的功能:
echo.
echo 1. 启动后端服务
echo.
set /p choice=请输入选项 (1): 

if "%choice%"=="1" goto start_server
goto end

:start_server
echo.
echo 🚀 正在启动后端服务...
echo    API地址: http://127.0.0.1:9300
echo    文档地址: http://127.0.0.1:9300/docs
echo.
python optimized_anti_fraud.py
pause
goto end

:end
echo.
echo 感谢使用！

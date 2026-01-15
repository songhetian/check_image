@echo off
chcp 65001 >nul
echo 正在启动桌面监控工具...
echo.

REM 检查Python是否已安装
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo 错误: 未检测到Python安装
    echo 请先从 https://www.python.org/downloads/ 下载并安装Python 3.6或更高版本
    echo.
    pause
    exit /b 1
)

REM 检查主程序文件是否存在
if not exist "DesktopMonitor.py" (
    echo 错误: DesktopMonitor.py 文件不存在
    echo 请确保该文件位于当前目录中
    echo.
    pause
    exit /b 1
)

REM 安装依赖包
echo 正在检查并安装依赖包...
pip install -r requirements.txt >nul 2>&1
if %errorlevel% neq 0 (
    echo 警告: 依赖包安装失败，程序可能无法正常运行
    echo 请手动运行: pip install -r requirements.txt
    echo.
)

echo 正在启动桌面监控工具...
echo.
python "DesktopMonitor.py"

echo 程序已退出
echo 按任意键退出此启动程序...
pause >nul

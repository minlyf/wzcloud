@echo off
rem Windows 启动脚本（Win7/8/10/11/Server 2008R2~2025，需 Python 3.8+）
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo 未找到 python，请先安装 Python 3.8+ 并加入 PATH
    pause
    exit /b 1
)

python -c "import psutil" >nul 2>nul
if errorlevel 1 python -m pip install psutil

rem 已在运行则先停止
for /f "tokens=2" %%i in ('wmic process where "commandline like '%%wzcloud_agent.py%%' and name like '%%python%%'" get processid ^| findstr /r "[0-9]"') do taskkill /f /pid %%i >nul 2>nul

if not exist log mkdir log
start "wzcloud-agent" /min python wzcloud_agent.py
echo wzcloud-clone agent 已启动（最小化窗口运行，关闭该窗口即停止）
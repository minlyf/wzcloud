@echo off
rem Windows 停止脚本
for /f "tokens=2" %%i in ('wmic process where "commandline like '%%wzcloud_agent.py%%' and name like '%%python%%'" get processid ^| findstr /r "[0-9]"') do (
    taskkill /f /pid %%i
    echo 已停止 PID %%i
)
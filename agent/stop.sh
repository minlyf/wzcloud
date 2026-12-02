#!/bin/sh
# Linux 停止脚本
PID=$(ps -ef | grep "wzcloud_agent.py" | grep -v grep | awk '{print $2}')
if [ -n "$PID" ]; then
    echo "$PID" | xargs kill
    echo "wzcloud-clone agent 已停止: $PID"
else
    echo "agent 未在运行"
fi
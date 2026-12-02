#!/bin/sh
# Linux 启动脚本（兼容 CentOS/Ubuntu/Debian/openEuler/麒麟/统信 等）
cd "$(dirname "$0")" || exit 1
RUN_NAME="wzcloud_agent.py"

# 优先 python3，其次 python
PY=$(command -v python3 || command -v python)
if [ -z "$PY" ]; then
    echo "未找到 python3/python，请先安装 Python 3.6+"
    exit 1
fi

# 依赖检查
"$PY" -c "import psutil" 2>/dev/null || "$PY" -m pip install psutil

PID=$(ps -ef | grep "$RUN_NAME" | grep -v grep | awk '{print $2}')
if [ -n "$PID" ]; then
    echo "已启动，杀掉进程后重启: $PID"
    echo "$PID" | xargs kill
    sleep 1
fi

mkdir -p log
nohup "$PY" "$RUN_NAME" > log/stdout.log 2>&1 &
echo "wzcloud-clone agent 已启动 PID=$!"
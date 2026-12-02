# -*- coding: utf-8 -*-
"""一键远程部署 wzcloud agent 到 Linux 主机（可复用）。

用法：
  python deploy_agent.py --host 192.0.2.10 --user root --password XXX \
      --server-url http://192.0.2.1:9998 --bind-ip 192.0.2.10

流程：建目录 → 上传 agent 文件 → 写配置(显式 bindIp 防多网卡选错) →
      装 psutil → 停旧进程 → 后台启动 → 探测确认。
"""
import argparse
import os
import posixpath
import sys
import time

import paramiko

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENT_DIR = os.path.join(BASE, "agent")
REMOTE_DIR = "/opt/wzcloud_agent"
PY3 = "/usr/bin/python3"  # systemd ExecStart 用绝对路径

FILES = ["wzcloud_agent.py", "soft_inventory.py", "start.sh", "stop.sh", "requirements.txt"]

SYSTEMD_UNIT = """[Unit]
Description=WZCLOUD Monitor Agent
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory={remote_dir}
ExecStart={py} {remote_dir}/wzcloud_agent.py
Restart=always
RestartSec=10
StandardOutput=append:{remote_dir}/log/stdout.log
StandardError=append:{remote_dir}/log/stdout.log

[Install]
WantedBy=multi-user.target
"""

CONFIG_TMPL = """# wzcloud-clone agent 配置（由部署脚本自动生成 {ts}）
serverUrl={server_url}
bindIp={bind_ip}
wgToken={token}
tokenMd5=yes
submitSeconds={submit}
hostAttachSeconds=60
diskSeconds=120
shellGetSeconds=30
shellToRun=yes
exceptionProcess=yes
gatherAllProcess=yes
netInterface=
logCheckSeconds=120
gatherGpuCmd=nvidia-smi
logDays=30
softwareScan=yes
softwareSeconds=3600
"""


def ssh_connect(host, user, password, port=22, retries=4):
    last = None
    for i in range(retries):
        cli = paramiko.SSHClient()
        cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            cli.connect(host, port=port, username=user, password=password,
                        timeout=25, banner_timeout=30, auth_timeout=25,
                        look_for_keys=False, allow_agent=False)
            print(f"[ok] SSH 登录成功 {user}@{host}:{port}（第 {i + 1} 次）")
            return cli
        except Exception as e:
            last = e
            print(f"[retry {i + 1}/{retries}] 连接失败: {str(e)[:90]}")
            try:
                cli.close()
            except Exception:
                pass
            time.sleep(3)
    raise SystemExit(f"SSH 连接失败: {last}")


def run(cli, cmd, timeout=120, quiet=False):
    _, o, e = cli.exec_command(cmd, timeout=timeout)
    out = o.read().decode("utf-8", "replace")
    err = e.read().decode("utf-8", "replace")
    rc = o.channel.recv_exit_status()
    text = (out + err).strip()
    if not quiet:
        show = text[:300].replace("\n", " | ")
        print(f"  $ {cmd[:70]}  (rc={rc}) {show}")
    return rc, text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True)
    ap.add_argument("--user", default="root")
    ap.add_argument("--password", required=True)
    ap.add_argument("--port", type=int, default=22)
    ap.add_argument("--server-url", required=True, help="平台地址，如 http://192.0.2.1:9998")
    ap.add_argument("--bind-ip", required=True, help="目标机上报用 IP（多网卡时必须显式指定）")
    ap.add_argument("--token", default="wzcloud")
    ap.add_argument("--submit", default="30")
    ap.add_argument("--remote-dir", default=REMOTE_DIR)
    ap.add_argument("--software-seconds", default="3600")
    ap.add_argument("--systemd", action="store_true", help="配置 systemd 服务（开机自启+崩溃重拉）")
    args = ap.parse_args()

    cli = ssh_connect(args.host, args.user, args.password, args.port)

    print("\n=== 1. 目标机环境 ===")
    run(cli, "uname -sr && grep PRETTY_NAME /etc/os-release 2>/dev/null | cut -d= -f2")
    _, py3 = run(cli, "command -v python3 || command -v python", quiet=True)
    py3 = py3.strip().splitlines()[0] if py3.strip() else PY3
    run(cli, f"{py3} -V 2>&1")
    run(cli, f"curl -s --max-time 6 -o /dev/null -w 'server可达:%{{http_code}}' {args.server_url}/healthz || echo server不可达")

    print(f"\n=== 2. 建目录 {args.remote_dir} ===")
    run(cli, f"mkdir -p {args.remote_dir}/config {args.remote_dir}/log")

    print("\n=== 3. 上传 agent 文件 ===")
    sftp = cli.open_sftp()
    for f in FILES:
        lp = os.path.join(AGENT_DIR, f)
        rp = posixpath.join(args.remote_dir, f)
        sftp.put(lp, rp)
        print(f"  [up] {f}  ({os.path.getsize(lp)} bytes)")

    print("\n=== 4. 写配置（显式 bindIp 防多网卡选错）===")
    cfg = CONFIG_TMPL.format(ts=time.strftime("%Y-%m-%d %H:%M:%S"), server_url=args.server_url,
                            bind_ip=args.bind_ip, token=args.token, submit=args.submit)
    cfg = cfg.replace("softwareSeconds=3600", f"softwareSeconds={args.software_seconds}")
    with sftp.open(posixpath.join(args.remote_dir, "config", "application.properties"), "w") as fh:
        fh.write(cfg)
    print(f"  serverUrl={args.server_url}  bindIp={args.bind_ip}")
    run(cli, f"grep -E '^(serverUrl|bindIp|wgToken)=' {args.remote_dir}/config/application.properties", quiet=False)

    print("\n=== 5. 安装 psutil 依赖 ===")
    rc, out = run(cli, "python3 -c 'import psutil; print(\"psutil\", psutil.__version__)' 2>/dev/null || echo NEED_INSTALL")
    if "NEED_INSTALL" in out:
        MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"
        # CentOS 7 自带 pip 9.0.3 不认 manylinux 标签、且无 gcc 无法编译 →
        # 先升级到 pip 21.3.1(py3.6 最后支持版)，再装预编译 wheel(--only-binary)
        run(cli, f"python3 -m pip install --user -i {MIRROR} 'pip==21.3.1' 2>&1 | tail -1", timeout=300)
        run(cli, f"python3 -m pip install --user --only-binary=:all: -i {MIRROR} psutil 2>&1 | tail -3", timeout=300)
        run(cli, "python3 -c 'import psutil; print(\"psutil ok\", psutil.__version__)'")

    if args.systemd:
        print("\n=== 6. 配置 systemd 服务（开机自启 + 崩溃重拉）===")
        unit = SYSTEMD_UNIT.format(remote_dir=args.remote_dir, py=py3)
        with sftp.open("/etc/systemd/system/wzcloud-agent.service", "w") as fh:
            fh.write(unit)
        run(cli, f"cd {args.remote_dir} && sh stop.sh 2>/dev/null; pkill -f wzcloud_agent.py 2>/dev/null; sleep 2")
        run(cli, "systemctl daemon-reload && systemctl enable wzcloud-agent.service 2>&1 | tail -1")
        run(cli, "systemctl restart wzcloud-agent.service")
        time.sleep(3)
        run(cli, "echo active=$(systemctl is-active wzcloud-agent.service) enabled=$(systemctl is-enabled wzcloud-agent.service)")
        run(cli, "ps -ef | grep wzcloud_agent.py | grep -v grep | head -2")
    else:
        print("\n=== 6. 停旧进程 + 后台启动 ===")
        run(cli, f"cd {args.remote_dir} && sh stop.sh 2>/dev/null; "
                 f"pkill -f wzcloud_agent.py 2>/dev/null; sleep 1; "
                 f"chmod +x start.sh stop.sh; sh start.sh", timeout=120)
        time.sleep(3)
        run(cli, "ps -ef | grep wzcloud_agent.py | grep -v grep | head -2")

    print("\n=== 7. 启动日志 ===")
    time.sleep(8)
    run(cli, f"tail -12 {args.remote_dir}/log/agent-*.log 2>/dev/null | tail -14; "
             f"echo '--- stdout ---'; tail -6 {args.remote_dir}/log/stdout.log 2>/dev/null")

    sftp.close()
    cli.close()
    print("\n部署完成。")


if __name__ == "__main__":
    main()

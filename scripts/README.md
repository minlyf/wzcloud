# agent 远程部署脚本

`deploy_agent.py` —— 一键把采集 agent 部署到远程 Linux 主机（SSH 密码认证），可复用批量加主机。

## 依赖

本机（运行脚本的一侧）需要 paramiko：

```bash
python -m pip install paramiko
```

## 用法

```bash
python scripts/deploy_agent.py \
    --host 192.0.2.10 \
    --user root \
    --password '密码' \
    --server-url http://192.0.2.1:9998 \
    --bind-ip 192.0.2.10 \
    --systemd
```

## 参数

| 参数 | 必填 | 说明 |
|---|---|---|
| `--host` | 是 | 目标主机 IP |
| `--user` | 否 | SSH 用户，默认 root |
| `--password` | 是 | SSH 密码 |
| `--port` | 否 | SSH 端口，默认 22 |
| `--server-url` | 是 | 平台地址，**必须是目标机能访问到的地址**（不能填 localhost，除非同机） |
| `--bind-ip` | 是 | 目标机上报用 IP。**多网卡机器必须显式指定**，否则 agent 自动探测可能选错网卡 |
| `--token` | 否 | 通信 token，默认 wzcloud，须与平台一致 |
| `--submit` | 否 | 主机指标上报间隔秒，默认 30 |
| `--remote-dir` | 否 | 远程安装目录，默认 /opt/wzcloud_agent |
| `--systemd` | 否 | 加上则配置 systemd 服务（开机自启 + 崩溃重拉），推荐生产使用 |

## 脚本做了什么

1. 探测目标机环境（OS、Python、能否回连平台）
2. 建目录、上传 agent 文件（`wzcloud_agent.py`、`soft_inventory.py`、启动脚本、配置）
3. 写配置（**显式 bindIp**，避免多网卡选错）
4. 装 psutil 依赖
5. `--systemd` → 注册 systemd 服务并 enable；否则用 `start.sh` nohup 启动
6. 打印启动日志确认

## CentOS 7 / Python 3.6 注意事项（踩坑记录）

- CentOS 7 自带 **Python 3.6.8**，`subprocess.run` **不支持** `capture_output`/`text` 参数（3.7+ 才有）。agent 已用兼容封装 `run_cmd` 规避。
- CentOS 7 自带 **pip 9.0.3** 不识别 manylinux 标签、且常无 gcc 无法编译 psutil。脚本已固化解决方案：先升级 `pip==21.3.1`（3.6 最后支持版），再 `--only-binary=:all:` 装预编译 wheel。
- SSH 偶发 `TimeoutError`，脚本已内置 4 次重试。

## systemd 服务管理

```bash
systemctl status wzcloud-agent      # 查看状态
systemctl restart wzcloud-agent     # 重启
journalctl -u wzcloud-agent -n 50   # 看服务日志
tail -f /opt/wzcloud_agent/log/agent-*.log   # 看 agent 业务日志
```

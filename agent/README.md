# wzcloud-clone Agent（跨平台采集端）

单文件 Python 实现（`wzcloud_agent.py`，仅依赖 psutil），**同一份代码兼容 Linux 与 Windows 全系统**，
上报协议与原版 WZCLOUD agent（Go 版 wzcloud-agent-release）对齐。

**可同时对接两种 server（启动时自动探测，无需配置）**：
- **原版 WZCLOUD v4.0.1**（如 http://192.168.1.100:9999）：md5(wgToken) 鉴权、集合字段 {id:obj} map 结构、
  bootTime 毫秒时间戳、agentVer 须为 `v4.0.1`；进程/端口/DOCKER/文件防篡改/日志监控为原版**专业版**功能，
  个人版 server 会拒绝任务拉取（agent 自动跳过，主机指标/磁盘/温度/异常进程/指令下发正常）。
- **复刻平台 wzcloud-clone**（如 http://127.0.0.1:9998）：明文/md5 token 均可、集合字段数组结构，全部功能可用。

## 兼容范围

| 平台 | 支持版本 | 说明 |
|---|---|---|
| Linux | CentOS 6+/RHEL/Ubuntu/Debian/openEuler/麒麟/统信 等，x86_64 / aarch64 | Python 3.6+，负载取 loadavg，系统名读 /etc/os-release |
| Windows | 7 / 8 / 10 / 11 / Server 2008R2 ~ 2025 | Python 3.8+，负载用 CPU 占用近似，连接数受限自动退化 netstat |

原版 Go agent 只有 Linux 二进制（ELF），Windows 需另下载 exe；本 agent 一份代码两平台通用。

## 安装启动

### Linux
```bash
# 拷贝 agent 目录到目标主机后：
vi config/application.properties   # 改 serverUrl 为平台地址
chmod +x start.sh stop.sh
./start.sh                         # 后台运行，日志在 log/
./stop.sh
```

### Windows
```bat
rem 安装 Python 3.8+ 并勾选 Add to PATH，拷贝 agent 目录后：
notepad config\application.properties   rem 改 serverUrl
start.bat                               rem 最小化窗口常驻
stop.bat
```

手动运行 / 调试：`python wzcloud_agent.py --once`（采集上报一次后退出）。

## 配置项（config/application.properties）

| 配置 | 默认 | 说明 |
|---|---|---|
| serverUrl | http://192.168.1.100:9999 | 平台地址（原版或复刻平台均可） |
| bindIp | 空（自动取本机IP） | 上报标识，须与平台主机 IP 一致；新 IP 首次上报自动注册上线 |
| wgToken | wzcloud | 通信 token，与 server 一致 |
| tokenMd5 | yes | 上报发送 md5(token)，原版必需；复刻版明文/md5 均兼容 |
| submitSeconds | 120 | 主机指标上报频率（原版个人版要求 ≥120，复刻版无下限） |
| hostAttachSeconds | 300 | 进程/端口/DOCKER 监控间隔（原版个人版要求 ≥300） |
| diskSeconds | 120 | 磁盘/温度/全量进程/文件防篡改间隔 |
| shellGetSeconds | 30 | 拉取下发指令间隔 |
| shellToRun | yes | 是否允许执行下发指令 |
| exceptionProcess | yes | 异常进程监测（CPU 或内存 >60%） |
| gatherAllProcess | yes | 全量进程快照 |
| netInterface | 空 | 指定监控网卡，空=所有物理网卡 |
| gatherGpuCmd | nvidia-smi | GPU 采集指令，no 关闭 |

## 采集与上报能力

- **主机指标** `/agentGo/minTask`：CPU%、内存%、总内存、核数、进程数、连接数、1/5/15 分钟负载、网卡上下行速率(KB/s)与包量
- **扩展信息** `/agentGo/minTaskHostExt`：系统版本、内核、架构、启动时间、运行时长、CPU 型号/主频、交换内存、agent 版本
- **磁盘** `/agentDiskGo/minTask`：分区容量/使用率（自动汇总磁盘总使用率）、磁盘 IO 速率、CPU 温度、GPU、异常进程、全量进程快照、文件防篡改（MD5 比对）
- **任务监控** `/agentGo/minTaskChild`：从平台拉取本机的进程（PID/PID文件/命令行关键字 3 种匹配）、端口（TCP connect / UDP）、DOCKER（docker inspect）任务并回报状态；状态翻转自动产生**告警/恢复通知**
- **日志监控** `/agentLogGo/minTask`：增量扫描日志文件关键字（支持目录+前缀+后缀过滤，记录偏移防重复）
- **指令下发** `/shellInfo/agentList` + `shellCallback`：拉取→执行（Linux sh / Windows cmd）→回传输出，危险指令拦截（rm -rf / 、mkfs、fork 炸弹等）
- **离线判定**：server 端 5 分钟未收到上报自动标记主机离线并告警

## 与原版 agent 的差异

1. Python 实现（原版 Go 二进制），无需按平台下载不同二进制，源码可审计可定制。
2. 上报频率无个人版限制（原版个人版 ≥120s）。
3. DOCKER 监控走 docker CLI（原版走 docker API），需目标机装有 docker 命令。
4. Windows 系统负载为近似值（Windows 无 loadavg 概念）。
5. SMART 检测、IPMI、SNMP 等由 server 端/独立组件负责，不在本 agent 范围（与原版一致）。
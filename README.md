# WZCLOUD 复刻平台（wzcloud-clone）

对 `http://192.168.1.100:9999`（WZCLOUD 4.0.1 个人版）的 1:1 功能与外观复刻。
前端静态资源直接镜像原平台（AdminLTE 3 + Bootstrap 4 + jQuery + AntV G2/G6，107+ 文件），
后端以 FastAPI + Jinja2 服务端渲染 + SQLite 重新实现全部页面协议。

## 快速启动

```bash
cd server
python -m pip install -r requirements.txt
python run.py --port 9998            # 默认 127.0.0.1
python run.py --port 9998 --host 0.0.0.0   # 局域网访问
```

- 访问：`http://127.0.0.1:9998`（自动跳转登录页）
- 账号：`admin` / `111111`（与原平台一致，前端 MD5 后提交，Cookie 名 `wzcloud-server`）
- 首次启动自动建库 `server/wgclone.db`，**默认不写演示数据**，平台数据全部来自 agent 真实上报
- 需要演示数据时：设置环境变量 `WGCLONE_SEED=1` 后启动（空库时写入 12 台主机、数据库、中间件、K8S 等演示数据）
- 重置全部数据：停止服务后删除 `wgclone.db*` 再启动

## 功能覆盖（与原平台逐页自动化对照通过）

| 类别 | 内容 |
|---|---|
| 菜单 | 51 个入口 / 7 个分组，名称、图标、顺序与原平台完全一致 |
| 列表页 | 37 张列表 + 主机列表 + 中间件列表 + K8S 6 页签，表头/工具栏按钮逐字一致 |
| 编辑页 | 18 个编辑页字段名/类型/选项完整；进程、端口、DOCKER、文件防篡改、PING 支持"添加一行"动态多行 |
| 仪表盘 | 8 渐变卡片 + 4 info-box + 7 个 G2 图表；公众看板 `?dashView=1` |
| 拓扑图 | 主机/PING/SNMP/SNMP深度 4 种，G6 流动边动画 |
| 大屏 | 12 个数据大屏（v1~v12）全部真实可用，对齐原版企业版：ECharts/G2 图表、TOP 榜、max/avg/min、系统类型分布、日志滚动、10 分钟趋势；免登录投屏，默认 10 分钟自动刷新（settings `daping_refresh_ms` 可调），支持 `?state=1/2` 在线/离线过滤 |
| 通用协议 | `list/edit/save/del/view/updateActive/updateGroupId/testHeath/excelExport/editBatch/saveBatch`，排序/分页(20条)/标签/状态/类型过滤 |
| 主题 | 7 套主题切换（`/warnInfo/switchTheme`），类名与原平台实测一致 |
| 专业版限制 | customInfo/snmpDeepInfo/taskJobInfo 编辑 302→`list?liceFlage=1`；testHeath 返回 `noPro`；设置管理员菜单返回 `error` |
| 其它 | 邮件告警、脚本告警、Nginx 日志检测、AI 助手（规则应答）、Web SSH 页、AI-LLM 7 种导出、自动发现、IPMI、工作笔记 |

## 采集 Agent（Linux / Windows 全系统）

`agent/` 目录为跨平台采集端（Python + psutil 单文件实现，协议对齐原版 Go agent）：
- Linux：`./start.sh` / `./stop.sh`（CentOS/Ubuntu/openEuler/麒麟/统信等，x86_64/aarch64）
- Windows：`start.bat` / `stop.bat`（Win7~11 / Server 2008R2~2025）
- 配置 `agent/config/application.properties`（serverUrl / bindIp / wgToken / 采集频率）
- 能力：主机指标、磁盘/IO/温度、进程/端口/DOCKER 任务监控、日志关键字扫描、文件防篡改 MD5、指令下发执行、离线判定与告警恢复、软件资产版本探测
- 新主机首次上报自动注册上线；详见 `agent/README.md`

### 远程一键部署（scripts/deploy_agent.py）

把 agent 部署到远程 Linux 主机（SSH 密码认证），支持批量加主机：

```bash
python -m pip install paramiko          # 本机装依赖
python scripts/deploy_agent.py \
    --host 192.0.2.10 --user root --password '密码' \
    --server-url http://192.0.2.1:9998 --bind-ip 192.0.2.10 --systemd
```

- `--server-url` 须填目标机能访问的平台地址（非 localhost）；`--bind-ip` 多网卡机器必须显式指定
- `--systemd` 配置开机自启 + 崩溃重拉（生产推荐）
- 已内置 CentOS 7 / Python 3.6 兼容处理（pip 升级 + psutil 预编译 wheel）；详见 `scripts/README.md`

## 软件资产版本探测（编译安装/安装包均可扫到）

agent 自动扫描 9 类中间件/数据库软件及版本，平台「资源管理 → 软件资产」页面展示（`/softInfo/list`）。

**支持软件**：nginx、mysql、sqlserver、java、tomcat、kafka、redis、rabbitmq、rocketmq

**多信号交叉探测**（覆盖各种安装方式，全部只读、单项限时、失败静默跳过）：

| 信号 | 适用场景 | 说明 |
|---|---|---|
| 进程 → exe → 版本命令 | 软件在运行 | 找进程可执行路径，执行 `-v`/`--version` 解析（nginx/mysql/redis 等） |
| jar manifest | Tomcat/RocketMQ | 直读 `catalina.jar`/`rocketmq-namesrv.jar` 的 `Implementation-Version`，无需执行程序 |
| 包管理 (rpm/dpkg) | Linux 安装包 | `rpm -qa`/`dpkg-query` 登记版本 |
| Windows 注册表 (winreg) | SQL Server | 原生 `winreg` 读 `Instance Names\SQL` 实例清单 + `CurrentVersion`，内部版本自动映射产品名（15→2019、16→2022、10.5→2008 R2） |
| 文件系统扫描 | **编译安装/绿色目录** | 常见安装目录（`/usr/local/*`、`C:\*`）找特征文件（`release`、`bin/version.sh`、`conf/server.xml`、jar 包名）—— 无包登记、甚至无进程也能扫到 |
| PATH 命令 | 已入 PATH 未运行 | 兜底 |

**关键设计**：
- Tomcat/Kafka/RocketMQ 进程名都是 `java`，按命令行特征（`CATALINA_HOME`、`kafka.Kafka`、`NamesrvStartup`）区分识别
- 一台机器多实例（多版本 JDK、多套 Tomcat）分别输出记录
- 编译安装无包管理登记时，靠 jar manifest 和 release 文件精确取版本号（已用 fixture 验证 tomcat 10.1.16 / kafka 3.6.0 / rocketmq 4.9.4 / jdk 17.0.2 均扫到）
- **RabbitMQ 特殊处理**：其进程是通用 Erlang VM（`beam.smp`），exe 版本是 ERTS 而非 RabbitMQ，故禁止从 exe 取版本，改走 rpm/dpkg → `lib/rabbitmq_server-*` 目录 → `rabbitmqctl`（实测正确识别 3.6.16）

**配置**（`agent/config/application.properties`）：
- `softwareScan=yes` 是否探测
- `softwareSeconds=3600` 探测周期（版本不常变，默认 1 小时）

**上报链路**：agent `submit_software()` → `POST /softInfo/report`（整表替换 + 内容 hash 去抖，未变则跳过写库，1000 台不重复写）→ `softInfo` 资源表。

**SQL Server 探测用原生 winreg 而非 reg.exe 子进程**：更快、无子进程开销、不受终端程序黑名单限制。

## 千台规模支撑（1000 台设备容量改造）

当前架构经实测可支撑 **1000 台设备**（30s 采集间隔，总负载 ≈183 QPS，实测吞吐 ≈350 QPS，余量约 2 倍）：

| 优化项 | 改造前 | 改造后 |
|---|---|---|
| 单次上报耗时（1000 台库） | 38.5ms（全表扫描） | **5.9ms**（表达式索引直达） |
| 运行统计列表页 | 2907ms（全表 UPDATE） | **15ms**（增量结算 + 惰性计算） |
| 端到端吞吐（并发30） | ~125 QPS | **~365 QPS**（WAL synchronous=NORMAL） |
| 历史趋势 | 无（模拟回推） | **VictoriaMetrics 真实历史** |

关键机制：
- **主机索引**：`records(res, json_extract(data,'$.hostname'))` 表达式索引；`db.find_by/list_for_host/list_like` 直达；任务拉取带 30s TTL 缓存（写操作即时失效）。
- **增量时长结算**：上报只结算本机一条；离线翻转时结算一次；列表/导出用 `run_state_view` 纯内存惰性计算，不写库。离线后恢复上报时，停机间隙正确计入离线（`_split_gap`）。
- **历史时序**：`server/app/tsdb.py` 内存缓冲 + 后台 5s 批量写入 VictoriaMetrics `/api/v1/import`；VM 不可达时丢弃最旧缓冲，主功能不受影响。

### VictoriaMetrics 部署（历史存储，必选）

```bash
cd tsdb
# Windows 单机版已随仓库提供（v1.157.0）；Linux 从官网下载对应版本
./victoria-metrics-windows-amd64-prod.exe -storageDataPath=./vmdata -retentionPeriod=12 -httpListenAddr=127.0.0.1:8428
```

- 保留 12 个月；1000 台 × ~13 指标 × 30s ≈ **3 GB/月、35 GB/年**（~1 字节/采样点）
- 环境变量：`WG_TSDB_URL`（默认 `http://127.0.0.1:8428`）、`WG_TSDB=0` 关闭时序写入
- 查询 API：`/metrics/history?hostname=<ip>&metric=wzcloud_cpu_percent&minutes=60&points=60`、`/metrics/tsdbStatus`
- 指标名：`wzcloud_cpu_percent / mem_percent / disk_percent / load1/5/15 / net_rx_kbs / net_tx_kbs / net_connections / procs / disk_read_mbs / disk_write_mbs / cpu_temperature / disk_part_percent{disk=...}`
- 大屏 v4/v9 的 10 分钟趋势自动使用真实历史（无数据时回退模拟）
- **VM 未启动时平台仍可正常运行**，仅历史曲线不可用（healthz 中 `tsdb.healthy=false`）

### 容量边界

- 快照库（SQLite）：1000 台 ≈ 7 MB，一年不变（覆盖写）
- 超过 ~2000 台或采集间隔 <15s：需将 SQLite 换 PostgreSQL/MySQL 并多 worker 部署（写串行是单进程 SQLite 的硬边界）
- 全量进程快照（settings 键）每台截断 200KB，1000 台极端上限 ≈1GB

## 与原平台的差异（有意为之）

1. 默认只有 agent 真实数据（演示种子需 `WGCLONE_SEED=1` 显式开启）；"测试连接/测试接口"为模拟探测。
2. AI 助手为规则引擎应答（原版对接大模型）。
3. 邮件发送、脚本告警执行为协议模拟（保存/测试接口返回与原平台一致，但不真正外发）。
4. 导出为 CSV 内容（Excel 可直接打开），原平台为 xlsx 二进制。
5. 专业版功能保持与个人版原平台相同的受限行为。

## 测试

```bash
cd wzcloud-clone
python -m pytest tests -q     # 154 个用例：登录协议/52菜单页/CRUD/动态行/批量/排序分页/主题/专业版限制/导出/拓扑/12大屏/运行时长/索引/时序/软件资产探测
```

## 目录结构

```
wzcloud-clone/
├── docs/需求与页面规格.md      # 逆向产出的完整复刻规格（菜单/URL契约/41张表列/21编辑页/仪表盘定义）
├── server/
│   ├── run.py                  # 启动入口
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py             # 全部路由（通用资源路由工厂 + 专用页面）
│   │   ├── resources.py        # 资源注册表：一份 schema 驱动 50+ 资源
│   │   ├── engine.py           # 查询/过滤/排序/分页/单元格渲染引擎
│   │   ├── dashboard.py        # 仪表盘数据聚合
│   │   ├── auth.py             # MD5 登录 + Cookie 会话 + 7 主题
│   │   ├── db.py               # SQLite JSON 记录存储
│   │   ├── seed.py             # 演示数据
│   │   ├── menu.json           # 菜单树（与原平台一致）
│   │   └── templates/          # 18 个 Jinja2 模板
│   └── static/                 # 原平台静态资源镜像（7.4MB）
└── tests/                      # pytest 112 用例
```
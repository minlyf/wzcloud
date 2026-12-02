"""资源注册表：一份 schema 驱动 50+ 资源的列表/编辑/详情/批量操作。

列定义 col: (标题, 数据键, 渲染类型, 排序DB列名)
渲染类型: text/badge_state/badge_active/badge_warn/badge_log/pct/bytes/link_host/op
字段定义 field: dict(name,label,type,required,options,placeholder,help)
"""

WARN_LEVEL = [("ERROR", "重要告警"), ("WARN", "一般告警"), ("INFO", "信息告警")]
ACTIVE = [("1", "启用监控"), ("2", "停止监控")]
YESNO = [("yes", "开启告警"), ("no", "停止告警")]


def f(name, label, typ="text", required=False, options=None, placeholder="", help=""):
    return {"name": name, "label": label, "type": typ, "required": required,
            "options": options or [], "placeholder": placeholder, "help": help}


def warn_active_fields():
    return [
        f("warnLevel", "告警级别", "radio", True, WARN_LEVEL),
        f("active", "监控状态", "radio", True, ACTIVE),
    ]


# 主机下拉选项由引擎在渲染时注入（hosts_options）
HOST_SELECT = f("hostname", "监控主机", "select_host", True, [], "请选择")

RESOURCES = {}


def reg(key, **kw):
    RESOURCES[key] = kw
    return kw


# ---------------- 资源管理 ----------------
reg("systemInfo",
    title="主机管理", icon="fas fa-desktop", url="/systemInfo/systemInfoList",
    list_url="/systemInfo/systemInfoList",
    columns=[("系统", "osName", "os"), ("IP", "hostname", "link_host"), ("主机名称", "hostName", "text"),
             ("内存%", "memPer", "pct", "MEM_PER"), ("CPU%", "cpuPer", "pct", "CPU_PER"),
             ("磁盘%", "diskPer", "pct", "DISK_PER"), ("CPU核数", "cpuCoreNum", "text", "CPU_CORE_NUM"),
             ("内存", "totalMem", "text", "TOTAL_MEM"), ("下行速率", "rxbyt", "bytes", "RXBYT"),
             ("上行速率", "txbyt", "bytes", "TXBYT"), ("系统负载", "fiveLoad", "text", "FIVE_LOAD"),
             ("连接数量", "netConnections", "text", "NET_CONNECTIONS"), ("进程数量", "procs", "text", "PROCS"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"), ("备注", "remark", "text")],
    search=[("hostname", "IP/主机名称")], state_filter=True, group_filter=True,
    ops=["remark", "ssh", "view", "del"], toolbar=["state", "delChecks", "setGroup", "export", "refresh"],
    edit_fields=[f("remark", "备注", "text", False, [], "输入完成请点击保存")],
    editable=False,  # 主机由 agent 上报，仅备注可编辑(modal)
    view_title="查看主机监控数据",
    order_map={"HOST_NAME": "hostName", "MEM_PER": "memPer", "CPU_PER": "cpuPer", "DISK_PER": "diskPer",
               "CPU_CORE_NUM": "cpuCoreNum", "TOTAL_MEM": "totalMem", "RXBYT": "rxbyt", "TXBYT": "txbyt",
               "FIVE_LOAD": "fiveLoad", "NET_CONNECTIONS": "netConnections", "PROCS": "procs"})

reg("appExceptionInfo",
    title="主机异常进程", icon="fa fa-umbrella", url="/appExceptionInfo/list",
    columns=[("IP", "hostname", "link_host"), ("进程名称", "appName", "text"), ("PID", "gatherPid", "text", "GATHER_PID"),
             ("内存", "memPer", "pct", "MEM_PER"), ("CPU%", "cpuPer", "pct", "CPU_PER"),
             ("启动时间", "appTimes", "text", "APP_TIMES"), ("读取", "readBytes", "bytes", "READ_BYTES"),
             ("写入", "writesBytes", "bytes", "WRITES_BYTES"), ("线程数", "threadsNum", "text", "THREADS_NUM"),
             ("连接数", "netConnections", "text", "NET_CONNECTIONS"), ("所有者", "owner", "text"),
             ("状态", "state", "badge_state"), ("添加时间", "createTime", "text")],
    search=[("hostname", "IP/进程名称")], ops=["del"], toolbar=["delChecks"],
    order_map={"HOST_NAME": "hostname", "GATHER_PID": "gatherPid", "MEM_PER": "memPer", "CPU_PER": "cpuPer",
               "APP_TIMES": "appTimes", "READ_BYTES": "readBytes", "WRITES_BYTES": "writesBytes",
               "THREADS_NUM": "threadsNum", "NET_CONNECTIONS": "netConnections"})

reg("appInfo",
    title="进程监测", icon="fas fa-tasks", url="/appInfo/list",
    columns=[("IP", "hostname", "link_host"), ("进程名称", "appName", "text"), ("PID", "gatherPid", "text", "GATHER_PID"),
             ("内存", "memPer", "pct", "MEM_PER"), ("CPU%", "cpuPer", "pct", "CPU_PER"),
             ("启动时间", "appTimes", "text", "APP_TIMES"), ("读取", "readBytes", "bytes", "READ_BYTES"),
             ("写入", "writesBytes", "bytes", "WRITES_BYTES"), ("线程数", "threadsNum", "text", "THREADS_NUM"),
             ("连接数", "netConnections", "text", "NET_CONNECTIONS"), ("所有者", "owner", "text"),
             ("监控状态", "active", "badge_active"), ("更新时间", "updateTime", "text"),
             ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "IP/进程名称")], state_filter=True, group_filter=True,
    ops=["view", "edit", "del"], toolbar=["state", "monitor", "delChecks", "setGroup", "add", "batch"],
    edit_fields=[HOST_SELECT,
                 f("appType", "获取进程方法", "radio", True, [("1", "进程ID号"), ("2", "PID文件路径"), ("3", "进程命令行的关键字符或进程名称")]),
                 f("appPid", "进程ID号", "text", True, [], "进程ID或PID文件路径或命令行关键字"),
                 f("appName", "进程名称", "text", True),
                 f("customShell", "自动恢复指令（多条指令请换行输入）", "textarea")] + warn_active_fields(),
    batch=True, data_rows=[("appPid", "进程ID号"), ("appName", "进程名称")],
    order_map={"HOST_NAME": "hostname", "GATHER_PID": "gatherPid", "MEM_PER": "memPer", "CPU_PER": "cpuPer",
               "APP_TIMES": "appTimes", "READ_BYTES": "readBytes", "WRITES_BYTES": "writesBytes",
               "THREADS_NUM": "threadsNum", "NET_CONNECTIONS": "netConnections"})

reg("portInfo",
    title="端口监测", icon="fas fa-leaf", url="/portInfo/list",
    columns=[("IP", "hostname", "link_host"), ("Telnet IP", "telnetIp", "text"), ("Telnet端口", "port", "text"),
             ("端口类型", "portType", "text"), ("名称", "portName", "text"),
             ("端口状态", "state", "badge_state"), ("监控状态", "active", "badge_active"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "IP/名称")], state_filter=True, group_filter=True,
    ops=["view", "edit", "del"], toolbar=["state", "monitor", "delChecks", "setGroup", "add", "batch"],
    edit_fields=[HOST_SELECT,
                 f("portType", "监控端口类型", "radio", True, [("TCP", "TCP"), ("UDP", "UDP")]),
                 f("telnetIp", "Telnet IP", "text", True, [], "如：192.168.1.2"),
                 f("port", "Telnet端口", "text", True, [], "如：9999"),
                 f("portName", "名称", "text", True)] + warn_active_fields(),
    batch=True, data_rows=[("telnetIp", "Telnet IP"), ("port", "Telnet端口"), ("portName", "名称")],
    order_map={"HOST_NAME": "hostname"})

reg("fileWarnInfo",
    title="日志监控", icon="fa-solid fa-file-circle-check", url="/fileWarnInfo/list",
    columns=[("IP", "hostname", "link_host"), ("日志文件", "filePath", "text"), ("告警记录", "warnDatas", "text", "warnDatas"),
             ("体积", "fileSize", "bytes"), ("扫描行数", "scanLines", "text"),
             ("监控状态", "active", "badge_active"), ("备注", "remark", "text"),
             ("更新时间", "updateTime", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "IP/日志文件")], ops=["view", "edit", "del"],
    toolbar=["monitor", "delChecks", "add", "batch"],
    edit_fields=[HOST_SELECT,
                 f("filePath", "日志文件或文件夹完整路径", "text", True),
                 f("warnChars", "告警关键字（多个关键字用英文逗号隔开，不区分大小写）", "textarea", True),
                 f("fileNamePrefix", "日志文件名称需包含的关键字", "text"),
                 f("fileType", "日志文件类型（当监控日志文件夹时，此处设置才会生效）", "radio", False,
                   [(".log", ".log"), (".txt", ".txt"), (".out", ".out"), (".json", ".json"), (".xml", ".xml"), ("无后缀", "无后缀")]),
                 f("remark", "备注", "text"),
                 f("customShell", "自动处理指令（多条指令请换行输入）", "textarea")] + warn_active_fields(),
    batch=True, order_map={"HOST_NAME": "hostname", "warnDatas": "warnDatas"})

reg("fileSafe",
    title="文件防篡改", icon="fas fa-shield-alt", url="/fileSafe/list",
    columns=[("IP", "hostname", "link_host"), ("文件名称", "fileName", "text"), ("文件类型", "fileIsDir", "text"),
             ("文件路径", "filePath", "text"), ("最后修改时间", "fileModifyTime", "text"),
             ("文件状态", "state", "badge_state"), ("监控状态", "active", "badge_active"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "IP/文件名称")], state_filter=True, group_filter=True,
    ops=["view", "edit", "del"], toolbar=["state", "monitor", "delChecks", "setGroup", "add", "batch"],
    edit_fields=[HOST_SELECT,
                 f("fileIsDir", "监控文件类型", "radio", True, [("2", "文件夹"), ("1", "文件")]),
                 f("fileName", "文件名称", "text", True, [], "添加完成10分钟后，系统开始持续监控文件"),
                 f("filePath", "文件或文件夹完整路径", "text", True),
                 f("fileSign", "文件的MD5字符串（大小写均可）", "text"),
                 f("customShell", "自动恢复指令（多条指令请换行输入）", "textarea")] + warn_active_fields(),
    batch=True, data_rows=[("fileName", "文件名称"), ("filePath", "文件完整路径"), ("fileSign", "文件的MD5字符串")],
    order_map={"HOST_NAME": "hostname"})

reg("dockerInfo",
    title="DOCKER监测", icon="fab fa-docker", url="/dockerInfo/list",
    columns=[("IP", "hostname", "link_host"), ("DOCKER名称", "dockerName", "text"), ("内存使用", "memPer", "pct", "MEM_PER"),
             ("容器NAMES", "containerNames", "text"), ("创建时间", "containerCreateTime", "text"),
             ("容器大小", "containerSize", "bytes"), ("容器端口", "containerPorts", "text"),
             ("容器状态", "state", "badge_state"), ("监控状态", "active", "badge_active"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "IP/DOCKER名称")], state_filter=True, group_filter=True,
    ops=["view", "edit", "del"], toolbar=["allDocker", "state", "monitor", "delChecks", "setGroup", "add", "batch"],
    edit_fields=[HOST_SELECT,
                 f("appType", "获取DOCKER方法", "radio", True, [("1", "CONTAINER ID"), ("2", "CONTAINER NAME")]),
                 f("dockerId", "CONTAINER ID", "text", True, [], "请输入docker容器的完整ID，查看命令：docker ps --no-trunc"),
                 f("dockerName", "DOCKER名称", "text", True)] + warn_active_fields(),
    batch=True, data_rows=[("dockerId", "CONTAINER ID"), ("dockerName", "DOCKER名称")],
    order_map={"HOST_NAME": "hostname", "MEM_PER": "memPer"})

reg("customInfo",
    title="自定义监控项", icon="fa-brands fa-pix", url="/customInfo/list",
    columns=[("IP", "hostname", "link_host"), ("监控项名称", "customName", "text"), ("监控项指令", "customShell", "text"),
             ("告警表达式", "resultExp", "text"), ("结果值", "customValue", "text", "CUSTOM_VALUE"),
             ("监控项状态", "state", "badge_state"), ("监控状态", "active", "badge_active"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "IP/监控项名称")], state_filter=True, group_filter=True,
    ops=["view", "del"], toolbar=["statePro", "monitor", "delChecks", "setGroup", "addPro", "batchPro"],
    pro=True,  # 专业版：编辑受限
    order_map={"HOST_NAME": "hostname", "CUSTOM_VALUE": "customValue"})

# ---------------- 数据监控 ----------------
reg("dbInfo",
    title="数据库管理", icon="fas fa-database", url="/dbInfo/list",
    columns=[("数据库类型", "dbType", "text"), ("数据库名称", "aliasName", "text"),
             ("连接状态", "state", "badge_state"), ("连接用时", "resTimes", "ms", "RES_TIMES"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"),
             ("告警级别", "warnLevel", "badge_warn"), ("监控状态", "active", "badge_active")],
    search=[("aliasName", "数据库名称")], state_filter=True, state_param="dbState", group_filter=True,
    ops=["testHeath", "viewTables", "view", "edit", "del"],
    toolbar=["state", "monitor", "delChecks", "setGroup", "add"],
    edit_fields=[f("aliasName", "数据库名称", "text", True),
                 f("dbType", "数据库类型", "select", True,
                   [("mysql", "MySQL"), ("oracle", "Oracle"), ("postgresql", "PostgreSQL"), ("sqlserver", "SQLServer"),
                    ("mariadb", "MariaDB"), ("redis", "Redis"), ("mongodb", "MongoDB"), ("db2", "DB2"),
                    ("sqlite", "SQLite"), ("clickhouse", "ClickHouse"), ("dameng", "达梦"), ("influxdb", "InfluxDB 2"), ("other", "其他数据库")],
                   help="监控OpenGauss、Kingbase、Highgo数据库，请选择PostgreSQL。监控OceanBase、万里数据库、PolarDB、TiDB数据库，请选择MySQL。"),
                 f("driverName", "驱动名称", "text"),
                 f("dbUrl", "JDBC连接字符串（请替换IP，端口，数据库名称）", "textarea", True),
                 f("userName", "用户名", "text", False, [], "输入数据库用户名"),
                 f("passwd", "密码", "password", False, [], "输入数据库密码"),
                 f("testQuerySql", "测试SQL（一个简单的SQL，用来测试数据库是否能连接成功）", "text", True, [], "select version()")] + warn_active_fields(),
    view_title="查看数据库配置", order_map={"RES_TIMES": "resTimes"})

reg("dbTable",
    title="数据表监测", icon="fas fa-table", url="/dbTable/list",
    columns=[("数据库", "dbAliasName", "text"), ("数据表名称", "remark", "text"), ("监控结果", "tableCount", "text", "TABLE_COUNT"),
             ("告警表达式", "resultExp", "text"), ("SQL执行用时", "resTimes", "ms", "RES_TIMES"),
             ("数据状态", "state", "badge_state"), ("监控状态", "active", "badge_active"),
             ("更新时间", "updateTime", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("remark", "数据表名称")], state_filter=True,
    extra_filter=("dbInfoId", "db"), ops=["view", "edit", "del"],
    toolbar=["state", "monitor", "delChecks", "add"],
    edit_fields=[f("dbInfoId", "数据库", "select_db", True),
                 f("remark", "数据表名称", "text", True),
                 f("whereVal", "统计SQL语句（不能输入sql敏感字符：execute,update,delete,insert,create,drop,alter,rename,modify）", "textarea", True),
                 f("tableName", "SQL执行结果的取值列名（多列名请用英文逗号隔开）", "text"),
                 f("resultExp", "告警表达式（如：(result + 10)>=100，result为SQL执行结果值）", "text"),
                 f("remarkExt", "备注", "text")] + warn_active_fields(),
    order_map={"TABLE_COUNT": "tableCount", "RES_TIMES": "resTimes"})

reg("heathMonitor",
    title="服务接口监测", icon="fas fa-link", url="/heathMonitor/list",
    columns=[("服务名称", "appName", "text", "APP_NAME"), ("请求方式", "method", "text"),
             ("响应状态", "heathStatus", "badge_state"), ("响应时间", "resTimes", "ms", "RES_TIMES"),
             ("响应Body", "resBody", "text"), ("监控状态", "active", "badge_active"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("appName", "服务名称")], state_filter=True, state_param="heathStatus", group_filter=True,
    ops=["testHeath", "view", "edit", "del"], toolbar=["monitor", "delChecks", "setGroup", "add"],
    edit_fields=[f("appName", "服务接口名称", "text", True),
                 f("heathUrl", "服务接口URL（URL需为http或https接口）", "text", True),
                 f("method", "接口请求方式", "radio", True, [("GET", "GET"), ("POST", "POST")]),
                 f("headerKey", "请求头Key", "text"), f("headerValue", "请求头Value", "text"),
                 f("headerKey2", "请求头Key2", "text"), f("headerValue2", "请求头Value2", "text"),
                 f("headerKey3", "请求头Key3", "text"), f("headerValue3", "请求头Value3", "text"),
                 f("headerKey4", "请求头Key4", "text"), f("headerValue4", "请求头Value4", "text"),
                 f("headerKey5", "请求头Key5", "text"), f("headerValue5", "请求头Value5", "text"),
                 f("postStr", "POST Body（JSON字符串）", "textarea"),
                 f("formKey", "表单Key", "text"), f("formValue", "表单Value", "text"),
                 f("formKey2", "表单Key2", "text"), f("formValue2", "表单Value2", "text"),
                 f("formKey3", "表单Key3", "text"), f("formValue3", "表单Value3", "text"),
                 f("formKey4", "表单Key4", "text"), f("formValue4", "表单Value4", "text"),
                 f("formKey5", "表单Key5", "text"), f("formValue5", "表单Value5", "text"),
                 f("resKeyword", "响应内容需包含的关键字（含此关键字才判定接口正常）", "text"),
                 f("resNoKeyword", "响应内容不能包含的关键字（多个用英文逗号隔开）", "text")] + warn_active_fields(),
    order_map={"APP_NAME": "appName", "RES_TIMES": "resTimes"})

# ---------------- 网络设备监测 ----------------
reg("dceInfo",
    title="PING监测", icon="fas fa-route", url="/dceInfo/list",
    columns=[("IP", "hostname", "link_host", "HOST_NAME"), ("响应时间", "resTimes", "ms", "RES_TIMES"),
             ("备注", "remark", "text"), ("监控状态", "active", "badge_active"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "IP")], state_filter=True, group_filter=True,
    ops=["view", "edit", "del"], toolbar=["importHost", "tuopuSt", "state", "monitor", "delChecks", "setGroup", "add", "export"],
    edit_fields=[f("hostname", "IP", "text", True),
                 f("remark", "备注", "text"),
                 f("orderNum", "排序序号（可选，默认从大到小排序）", "text")] + warn_active_fields(),
    data_rows=[("hostname", "IP"), ("remark", "备注"), ("orderNum", "排序序号")],
    order_map={"HOST_NAME": "hostname", "RES_TIMES": "resTimes"})

reg("snmpInfo",
    title="SNMP监测", icon="fas fa-ethernet", url="/snmpInfo/list",
    columns=[("设备IP", "hostname", "link_host", "HOST_NAME"), ("上行流量", "txbyt", "bytes"), ("下行流量", "rxbyt", "bytes"),
             ("CPU%", "cpuPer", "pct"), ("内存%", "memPer", "pct"), ("运行温度", "temperature", "text"),
             ("运行时间", "runTime", "text"), ("磁盘%", "diskPer", "pct"), ("接口状态", "ifOperStatus", "text"),
             ("监控状态", "active", "badge_active"), ("备注", "remark", "text"),
             ("更新时间", "updateTime", "text"), ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "设备IP")], state_filter=True, group_filter=True,
    ops=["view", "edit", "del"], toolbar=["tuopuSnmp", "state", "monitor", "delChecks", "setGroup", "add"],
    edit_fields=[f("hostname", "设备IP", "text", True),
                 f("snmpPort", "SNMP端口", "text", True, [], "161"),
                 f("snmpVersion", "SNMP版本", "radio", True, [("1", "version1"), ("2", "version2c"), ("3", "version3")]),
                 f("securityName", "SNMP v3用户名", "text"),
                 f("authPass", "SNMP v3认证密码（认证协议默认MD5，可指定 密码:SHA 等）", "text"),
                 f("privPass", "SNMP v3加密密码（加密协议DES，可指定 密码:3DES 等）", "text"),
                 f("snmpCommunity", "SNMP团体名称（community）", "text", True, [], "public"),
                 f("sentOID", "上行流量的OID（一般为1.3.6.1.2.1.2.2.1.16.X，多个请换行填写）", "textarea"),
                 f("recvOID", "下行流量的OID（一般为1.3.6.1.2.1.2.2.1.10.X，多个请换行填写）", "textarea"),
                 f("sysDescOid", "系统基本信息OID（一般为1.3.6.1.2.1.1.1.0）", "text"),
                 f("diskPerOid", "磁盘占用率OID（支持表达式，如：100 - [oid]）", "text"),
                 f("cpuPerOID", "CPU使用率OID（支持表达式，如：100 - [oid]）", "text"),
                 f("memSizeOID", "内存使用率OID（支持表达式，如：[oid1]/[oid2]*100）", "text"),
                 f("temperatureOid", "设备运行温度OID", "text"),
                 f("ifOperStatusOid", "接口状态OID（一般为1.3.6.1.2.1.2.2.1.8）", "text"),
                 f("voltageOid", "设备运行时间OID（返回时间单位为秒）", "text"),
                 f("remark", "备注", "text")] + warn_active_fields(),
    order_map={"HOST_NAME": "hostname"})

reg("snmpDeepInfo",
    title="SNMP深度监控", icon="fa-solid fa-seedling", url="/snmpDeepInfo/list",
    columns=[("设备IP", "hostname", "link_host", "HOST_NAME"), ("团体名称", "snmpCommunity", "text"),
             ("SNMP端口", "snmpPort", "text"), ("监控状态", "active", "badge_active"), ("备注", "remark", "text"),
             ("OID数量", "oidCount", "text"), ("更新时间", "updateTime", "text"),
             ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("hostname", "设备IP")], state_filter=True, group_filter=True,
    ops=["view", "del"], toolbar=["tuopuSnmpDeep", "statePro", "copy", "monitor", "delChecks", "setGroup", "addPro"],
    pro=True, order_map={"HOST_NAME": "hostname"})

reg("ftpInfo",
    title="FTP/SFTP监测", icon="fas fa-cloud-upload-alt", url="/ftpInfo/list",
    columns=[("IP", "ftpHost", "text", "FTP_HOST"), ("类型", "ftpType", "text"), ("端口", "port", "text"),
             ("连接耗时", "resTimes", "ms", "RES_TIMES"), ("名称", "ftpName", "text"),
             ("监控状态", "active", "badge_active"), ("更新时间", "updateTime", "text"),
             ("标签", "groupName", "text"), ("告警级别", "warnLevel", "badge_warn")],
    search=[("ftpHost", "IP/名称")], state_filter=True, group_filter=True,
    ops=["view", "edit", "del"], toolbar=["state", "monitor", "delChecks", "setGroup", "add"],
    edit_fields=[f("ftpName", "名称（FTP/SFTP名称）", "text", True),
                 f("ftpHost", "IP（FTP/SFTP服务器IP）", "text", True),
                 f("ftpType", "FTP/SFTP类型", "radio", True, [("1", "FTP"), ("2", "SFTP")]),
                 f("port", "端口（FTP/SFTP端口）", "text", True, [], "21"),
                 f("userName", "用户名（FTP/SFTP用户名）", "text"),
                 f("passwd", "密码", "password")] + warn_active_fields(),
    order_map={"FTP_HOST": "ftpHost", "RES_TIMES": "resTimes"})

# ---------------- 中间件监测（server-backup 上报，只读列表） ----------------
reg("redisMonitor",
    title="Redis性能监测列表", icon="fa-brands fa-delicious", url="/redisMonitor/list",
    help="此资源需要部署server-backup监控，已经停止监控的Redis，系统每天会自动清理",
    columns=[("名称", "name", "text"), ("节点信息", "nodeInfo", "text"), ("端口", "port", "text"),
             ("更新时间", "updateTime", "text")],
    ops=["view"], toolbar=[], readonly=True, simple_footer=True)

reg("tomcatMonitor",
    title="Tomcat性能监测列表", icon="fa-solid fa-cat", url="/tomcatMonitor/list",
    help="此资源需要部署server-backup监控",
    columns=[("Tomcat名称", "name", "text"), ("JVM空闲内存", "jvmFreeMem", "bytes"), ("JVM总内存", "jvmTotalMem", "bytes"),
             ("JVM最大内存", "jvmMaxMem", "bytes"), ("当前线程数", "threadsNum", "text"), ("最大线程数", "maxThreads", "text"),
             ("繁忙线程数", "busyThreads", "text"), ("请求总数", "requestCount", "text"),
             ("最大处理时间", "maxProcessTime", "ms"), ("更新时间", "updateTime", "text")],
    ops=[], toolbar=[], readonly=True, simple_footer=True)

reg("powerEnvMonitor",
    title="动环监测列表", icon="fa-solid fa-temperature-arrow-down", url="/powerEnvMonitor/list",
    help="此资源需要部署server-backup监控",
    columns=[("名称", "name", "text"), ("监测结果数据", "resultData", "text"), ("更新时间", "updateTime", "text")],
    ops=["view"], toolbar=[], readonly=True, simple_footer=True)

reg("kafkaMonitor",
    title="Kafka性能监测列表", icon="fa-solid fa-plate-wheat", url="/kafkaMonitor/list",
    help="此资源需要部署server-backup监控",
    columns=[("名称", "name", "text"), ("Bootstrap Servers", "bootstrapServers", "text"), ("更新时间", "updateTime", "text")],
    ops=["view"], toolbar=[], readonly=True, simple_footer=True)

reg("rabbitmqMonitor",
    title="RabbitMQ性能监测列表", icon="fa-solid fa-carrot", url="/kafkaMonitor/rabbitmqList",
    help="此资源需要部署server-backup监控",
    columns=[("自定义名称", "name", "text"), ("服务器IP", "hostname", "text"), ("端口", "port", "text"),
             ("用户名", "userName", "text"), ("密码", "passwd", "text"), ("更新时间", "updateTime", "text")],
    ops=["view"], toolbar=[], readonly=True, simple_footer=True)

reg("activemqMonitor",
    title="ActiveMQ性能监测列表", icon="far fa-circle", url="/kafkaMonitor/activemqList",
    help="此资源需要部署server-backup监控",
    columns=[("自定义名称", "name", "text"), ("版本", "version", "text"), ("brokerUrl", "brokerUrl", "text"),
             ("队列名称", "queueName", "text"), ("堆积消息数量", "pendingCount", "text"), ("更新时间", "updateTime", "text")],
    ops=[], toolbar=[], readonly=True, simple_footer=True)

reg("rocketmqMonitor",
    title="RocketMQ性能监测列表", icon="far fa-circle", url="/kafkaMonitor/rocketMQList",
    help="此资源需要部署server-backup监控",
    columns=[("自定义名称", "name", "text"), ("服务器", "nameserver", "text"), ("更新时间", "updateTime", "text")],
    ops=["view"], toolbar=[], readonly=True, simple_footer=True)

K8S_COLS = {
    "node": [("NodeName", "name", "text"), ("IP", "ip", "text"), ("CPU", "cpu", "text"), ("Memory", "memory", "text"),
             ("Pods", "pods", "text"), ("Images", "images", "text"), ("Version", "version", "text"),
             ("Storage", "storage", "text"), ("集群名称", "k8sName", "text"), ("更新时间", "updateTime", "text")],
    "deployment": [("DeploymentName", "name", "text"), ("CreateTime", "createTimeK8s", "text"),
                   ("Namespace", "namespace", "text"), ("集群名称", "k8sName", "text"), ("更新时间", "updateTime", "text")],
    "namespace": [("NamespaceName", "name", "text"), ("CreateTime", "createTimeK8s", "text"),
                  ("集群名称", "k8sName", "text"), ("更新时间", "updateTime", "text")],
    "pod": [("PodName", "name", "text"), ("IP", "ip", "text"), ("CreateTime", "createTimeK8s", "text"),
            ("Namespace", "namespace", "text"), ("Node", "node", "text"), ("Status", "status", "text"),
            ("集群名称", "k8sName", "text"), ("更新时间", "updateTime", "text")],
    "service": [("ServiceName", "name", "text"), ("CreateTime", "createTimeK8s", "text"),
                ("Namespace", "namespace", "text"), ("集群名称", "k8sName", "text"), ("更新时间", "updateTime", "text")],
    "container": [("ContainerName", "name", "text"), ("Image", "image", "text"), ("RestartCount", "restartCount", "text"),
                  ("StartedTime", "startedTime", "text"), ("Namespace", "namespace", "text"), ("PodName", "podName", "text"),
                  ("Node", "node", "text"), ("集群名称", "k8sName", "text"), ("更新时间", "updateTime", "text")],
}
for dt, cols in K8S_COLS.items():
    reg(f"k8s_{dt}",
        title=f"K8S{dt.capitalize()}列表", icon="fa-brands fa-kubernetes", url=f"/k8sMonitor/list?dataType={dt}",
        help="此资源需要部署server-backup监控",
        columns=cols, ops=["del"] if dt == "container" else [],
        toolbar=["delChecks"], readonly=True, k8s_type=dt,
        search=[("k8sName", "集群名称")])

reg("serverBackupMonitor",
    title="Server-Backup监测列表", icon="fas fa-fan", url="/serverBackupMonitor/list",
    help="此资源需要部署server-backup监控",
    columns=[("IP", "hostname", "text"), ("运行状态", "state", "badge_state"), ("更新时间", "updateTime", "text")],
    ops=[], toolbar=[], readonly=True, simple_footer=True)

# ---------------- 拓扑/报告/任务 ----------------
reg("report",
    title="巡检报告列表", icon="far fa-calendar-alt", url="/report/list",
    columns=[("报告摘要", "timePart", "text"), ("标签", "groupName", "text"), ("报告类型", "reportType", "badge_report"),
             ("添加时间", "createTime", "text")],
    search=[("groupName", "标签"), ("timePart", "报告摘要")],
    ops=["view", "del"], toolbar=["reportType"], type_param="reportType",
    type_buttons=[("", "全部"), ("2", "月报"), ("1", "周报"), ("3", "日报")],
    view_title="巡检报告详情")

reg("taskJobInfo",
    title="计划任务", icon="fa-solid fa-clock", url="/taskJobInfo/list",
    columns=[("IP", "hostname", "link_host", "HOST_NAME"), ("计划任务名称", "taskName", "text"), ("执行时间", "taskTime", "text"),
             ("执行指令", "shell", "text"), ("执行状态", "state", "badge_state"), ("最新执行时间", "lastExecTime", "text"),
             ("是否启用", "active", "badge_active"), ("添加时间", "createTime", "text"), ("标签", "groupName", "text")],
    search=[("hostname", "IP/任务名称")], group_filter=True,
    ops=["view", "del"], toolbar=["monitorTask", "delChecks", "setGroup", "addPro", "batchPro"],
    pro=True, order_map={"HOST_NAME": "hostname"})

# ---------------- 系统管理 ----------------
reg("log",
    title="系统日志", icon="fas fa-copy", url="/log/list",
    columns=[("摘要", "summary", "text"), ("日志类型", "logType", "badge_log"), ("添加时间", "createTime", "text")],
    search=[("hostname", "摘要/主机"), ("startTime", "开始时间")],
    ops=["view"], toolbar=["logType", "export"], type_param="state",
    type_buttons=[("", "全部"), ("3", "第三方告警"), ("1", "业务告警"), ("2", "告警恢复"), ("4", "系统操作")],
    view_title="日志详情", no_checkall=True)

reg("shellInfo",
    title="指令下发", icon="fas fa-terminal", url="/shellInfo/list",
    columns=[("指令名称", "shellName", "text"), ("指令内容", "shell", "text"), ("指令状态", "state", "badge_shell"),
             ("已执行/下发中", "execInfo", "text"), ("下发时间", "shellTime", "text"), ("更新时间", "updateTime", "text")],
    search=[("shellName", "指令名称")], ops=["view", "del"],
    toolbar=["shellState", "delChecks", "add"], type_param="state",
    type_buttons=[("", "全部"), ("1", "正常"), ("2", "已取消")],
    edit_fields=[f("hostnames", "监控主机（请将需要执行指令的主机移到右侧）", "duallist", True),
                 f("shellName", "指令名称", "text", True),
                 f("shell", "下发指令（多条指令请换行输入）", "textarea", True),
                 f("shellType", "下发时间", "radio", True, [("1", "立即下发"), ("2", "定时下发")]),
                 f("shellTime", "选择执行时间（客户端将在此时间后的5分钟内执行完成）", "text"),
                 f("continueDays", "连续多少天执行指令（不能超过30天，若为空则只执行一次）", "text")],
    view_title="查看指令")

reg("hostGroup",
    title="标签管理", icon="fas fa-tags", url="/hostGroup/list",
    columns=[("标签名称", "groupName", "text"), ("备注", "remark", "text"), ("创建时间", "createTime", "text")],
    search=[("groupName", "标签名称")], ops=["edit", "del"], toolbar=["delChecks", "add"],
    edit_fields=[f("groupName", "标签名称（建议名称中不要包含空格字符）", "text", True),
                 f("remark", "备注", "text")])

# ---------------- 告警设置 ----------------
reg("hostWarnDiy",
    title="自定义告警", icon="far fa-map", url="/hostWarnDiy/list",
    columns=[("IP", "hostname", "link_host"), ("主机离线告警", "hostDownWarnMail", "onoff"), ("CPU告警", "cpuWarnMail", "onoff"),
             ("内存告警", "memWarnMail", "onoff"), ("磁盘告警", "diskWarnMail", "onoff"),
             ("上行速率告警", "upSpeedMail", "onoff"), ("下行速率告警", "downSpeedMail", "onoff"),
             ("是否停止所有告警", "hostBlockAllWarn", "onoff_rev"), ("是否启用配置", "active", "badge_active"),
             ("添加时间", "createTime", "text")],
    search=[("hostname", "IP")], ops=["edit", "del"],
    toolbar=["serverConfig", "copy", "enable", "disable", "delChecks", "add", "batch"],
    edit_fields=[HOST_SELECT] + [
        f("memWarnMail", "内存使用率的告警开关", "radio", False, YESNO),
        f("memWarnLevel", "内存使用率的告警级别", "radio", False, WARN_LEVEL),
        f("memWarnVal", "内存使用率%的告警值（超过此值即发送告警）", "text"),
        f("cpuWarnMail", "CPU使用率的告警开关", "radio", False, YESNO),
        f("cpuWarnLevel", "CPU使用率的告警级别", "radio", False, WARN_LEVEL),
        f("cpuWarnVal", "CPU使用率%告警值（超过此值即发送告警）", "text"),
        f("netConnectionsWarnMail", "主机连接数量的告警开关", "radio", False, YESNO),
        f("netConnectionsWarnLevel", "主机连接数量的告警级别", "radio", False, WARN_LEVEL),
        f("netConnectionsWarnVal", "主机连接数量告警值（超过此值即发送告警）", "text"),
        f("upSpeedMail", "上行速率的告警开关", "radio", False, YESNO),
        f("speedWarnLevel", "上行和下行传输速率的告警级别", "radio", False, WARN_LEVEL),
        f("upSpeedVal", "上行速率最大告警值（单位KB/s，高于此值时发送告警）", "text"),
        f("upSpeedMinVal", "上行速率最小告警值（单位KB/s，低于此值时发送告警）", "text"),
        f("downSpeedMail", "下行速率告警开关", "radio", False, YESNO),
        f("downSpeedVal", "下行速率最大告警值（单位KB/s，高于此值时发送告警）", "text"),
        f("downSpeedMinVal", "下行速率最小告警值（单位KB/s，低于此值时发送告警）", "text"),
        f("cpuTemperatureWarnMail", "CPU温度的告警开关", "radio", False, YESNO),
        f("cpuTemperatureWarnLevel", "CPU温度的告警级别", "radio", False, WARN_LEVEL),
        f("cpuTemperatureWarnVal", "CPU温度告警值（单位℃，高于此值即发送告警）", "text"),
        f("diskWarnMail", "磁盘使用率的告警开关", "radio", False, YESNO),
        f("diskWarnLevel", "磁盘使用率的告警级别", "radio", False, WARN_LEVEL),
        f("diskBlock", "不需要告警的磁盘（多个盘符用,隔开，如/boot,/dev。支持Ant路径匹配规则，如/dev/**）", "text"),
        f("diskWarnVal", "磁盘使用率%告警值（高于此值即发送告警，针对单个盘符设置）", "text"),
        f("diskBlockSave", "不需要采集和保存的磁盘（多个盘符用,隔开，如/boot,/dev。支持Ant路径匹配规则）", "text"),
        f("diskIoSpeedWarnMail", "磁盘IO读写速率的告警开关", "radio", False, YESNO),
        f("diskIoSpeedWarnVal", "磁盘IO读写速率的告警值（MB/s）（告警级别和磁盘使用率告警级别一致）", "text"),
        f("smartWarnMail", "磁盘SMART检测的告警开关", "radio", False, YESNO),
        f("smartWarnLevel", "磁盘SMART的告警级别", "radio", False, WARN_LEVEL),
        f("sysLoadWarnMail", "系统负载告警开关", "radio", False, YESNO),
        f("sysLoadWarnLevel", "系统负载的告警级别", "radio", False, WARN_LEVEL),
        f("sysLoadWarnVal", "系统负载告警值（以5分钟系统负载值为准进行告警，超过此值即发送告警）", "text"),
        f("hostDownWarnMail", "主机离线告警开关", "radio", False, YESNO),
        f("hostDownWarnLevel", "主机离线的告警级别", "radio", False, WARN_LEVEL),
        f("hostLoginWarnMail", "主机登录提醒通知开关", "radio", False, YESNO),
        f("hostLoginWarnLevel", "主机登录提醒的告警级别", "radio", False, WARN_LEVEL),
        f("customWarnMail", "告警接收邮箱", "text", False, [], "可为空",
          "多个邮箱用分号;隔开，配置此处邮箱后，主机相关告警将只会发给此处设置的邮箱"),
        f("customWarnAccountKey", "告警用户标识", "text", False, [], "可为空",
          "第三方的用户标识，用来在发送告警脚本时候，发给指定用户"),
        f("hostBlockAllWarn", "是否停止该主机所有告警", "radio", False, [("no", "开启告警"), ("yes", "停止告警")]),
        f("hostDownWarnCount", "主机连续几次不上报监控数据，判定离线", "text"),
        f("active", "是否启用以上自定义配置", "radio", True, [("1", "启用"), ("2", "停止")]),
        f("remark", "备注", "text"),
    ], batch=True)

# ---------------- 资产/账号/统计 ----------------
reg("equipment",
    title="资产管理", icon="fas fa-server", url="/equipment/list",
    columns=[("资产名称", "name", "text"), ("规格说明", "xinghao", "text"), ("标签", "groupName", "text"),
             ("资产编码", "code", "text"), ("采购日期", "caigouDate", "text"), ("维保到期", "weibaoDate", "text"),
             ("使用部门", "dept", "text"), ("使用人员", "person", "text"), ("添加时间", "createTime", "text")],
    search=[("name", "资产名称")], group_filter=True,
    ops=["copy", "edit", "del"], toolbar=["copy", "delChecks", "setGroup", "add", "export"],
    edit_fields=[f("name", "资产名称", "text", True),
                 f("xinghao", "规格说明", "text"), f("person", "使用人员", "text"),
                 f("gongyingshang", "供应商", "text"), f("weibaoDate", "维保到期时间", "text"),
                 f("code", "资产编码", "text"), f("dept", "使用部门", "text"),
                 f("caigouDate", "采购日期", "text"), f("price", "采购价格(元)", "text"),
                 f("remark", "备注", "textarea"),
                 f("file", "附件（jpg,png,zip,doc,docx,xls,xlsx,pdf,txt等，≤100MB）", "file"),
                 f("hostname", "监控主机（可选，用于和监控主机进行关联）", "select_host")])

reg("passwdInfo",
    title="设备账号管理", icon="fa fa-lock", url="/passwdInfo/list",
    columns=[("设备名称", "hostname", "text"), ("标识", "hostMark", "text"), ("账号", "hostAccount", "text"),
             ("密码", "hostPasswd", "text"), ("标签", "groupName", "text"), ("备注", "hostRemark", "text"),
             ("添加时间", "createTime", "text")],
    search=[("hostname", "设备名称/标识")], group_filter=True,
    ops=["copy", "edit", "del"], toolbar=["copy", "delChecks", "setGroup", "add", "export"],
    edit_fields=[f("hostname", "设备名称", "text", True),
                 f("hostMark", "标识（比如可以填写设备的IP，与监控主机IP相同会自动关联）", "text"),
                 f("hostAccount", "账号", "text"), f("hostPasswd", "密码", "text"),
                 f("hostRemark", "备注", "textarea")])

reg("softInfo",
    title="软件资产", icon="fa-solid fa-cube", url="/softInfo/list",
    help="agent 自动扫描主机上的中间件/数据库软件及版本（编译安装、安装包均可），每小时上报一次",
    columns=[("系统", "osName", "os"), ("IP", "hostname", "link_host", "HOST_NAME"),
             ("主机名称", "hostName", "text", "APP_NAME"), ("软件", "name", "badge_soft", "SOFT_NAME"),
             ("版本", "version", "text", "SOFT_VERSION"),
             ("PID", "pid", "text", "PID"), ("安装路径/来源", "path", "text"),
             ("探测方式", "source", "badge_source"), ("更新时间", "updateTime", "text"),
             ("标签", "groupName", "text")],
    search=[("hostname", "IP/主机名称"), ("name", "软件名称")], group_filter=True,
    ops=["del"], toolbar=["delChecks", "export", "refresh"],
    order_map={"HOST_NAME": "hostname", "APP_NAME": "hostName", "SOFT_NAME": "name",
               "SOFT_VERSION": "version", "PID": "pid"})


reg("agentRunState",
    title="终端运行统计", icon="fas fa-snowflake", url="/agentRunState/list",
    columns=[("系统", "osName", "os"), ("IP", "hostname", "link_host", "HOST_NAME"), ("主机名称", "hostName", "text"),
             ("累计在线时长", "onlineTime", "text", "ONLINE_TIME"), ("累计离线时长", "downTime", "text", "DOWN_TIME"),
             ("最后在线时间", "lastOnlineTime", "text"), ("标签", "groupName", "text"), ("统计开始时间", "statStartTime", "text")],
    search=[("hostname", "IP/主机名称")], state_filter=True, group_filter=True,
    ops=["del"], toolbar=["batchConfig", "export", "state", "delChecks"],
    order_map={"HOST_NAME": "hostName", "ONLINE_TIME": "onlineTime", "DOWN_TIME": "downTime"})

reg("largeModel",
    title="AI-LLM文件列表", icon="fa-solid fa-cubes", url="/largeModel/list",
    help="您可以将这些Excel文件下载，然后投喂给大模型使用",
    columns=[("日期", "dateStr", "text"), ("主机基础监控数据", "fileHost", "filelink"),
             ("主机磁盘使用率", "fileDisk", "filelink"), ("主机全量进程", "fileProc", "filelink"),
             ("PING监控数据", "filePing", "filelink")],
    ops=[], toolbar=["llmExport"], readonly=True, no_checkall=False)

reg("scanIPMonitor",
    title="自动发现设备列表", icon="fa-brands fa-bluesky", url="/scanIPMonitor/list",
    help="此资源需要部署server-backup监控",
    columns=[("设备IP", "hostname", "text"), ("响应时间", "resTimes", "ms"), ("更新时间", "updateTime", "text"),
             ("网络名称", "scanName", "text")],
    ops=[], toolbar=["scanName"], readonly=True, simple_footer=True, back_button=True)

reg("ipmiTaskInfo",
    title="IPMI监控", icon="fa-solid fa-atom", url="/ipmiTaskInfo/list",
    columns=[("IP", "hostname", "link_host", "HOST_NAME"), ("IPMI监控名称", "taskName", "text"), ("备注", "taskRemark", "text"),
             ("监控状态", "active", "badge_active"), ("更新时间", "updateTime", "text"), ("标签", "groupName", "text")],
    search=[("hostname", "IP/名称")], group_filter=True,
    ops=["view", "edit", "del"], toolbar=["monitor", "delChecks", "setGroup", "add", "batch"],
    edit_fields=[f("taskName", "IPMI监控名称", "text", True),
                 f("hostname", "监控主机（请选择执行IPMI指令的主机，需安装ipmitool工具）", "select_host", True),
                 f("shell", "IPMI指令（多条指令请换行输入）", "textarea", True),
                 f("taskRemark", "备注", "text"),
                 f("active", "是否启用监控（启用后任务开始执行，停用后任务不再执行）", "radio", True, ACTIVE)],
    batch=True, order_map={"HOST_NAME": "hostname"})

reg("shellNoteInfo",
    title="工作笔记", icon="fas fa-edit", url="/shellNoteInfo/list",
    columns=[("标题", "shellTitle", "text"), ("添加时间", "createTime", "text")],
    search=[("shellTitle", "标题")], ops=["view", "edit", "del"], toolbar=["delChecks", "add"],
    edit_fields=[f("shellTitle", "标题", "text", True),
                 f("shellContent", "正文（支持粘贴/拖拽上传图片）", "richtext")],
    view_title="查看笔记")

# 菜单中 URL → 资源 key 映射（含特殊路由）
URL_MAP = {r["url"]: k for k, r in RESOURCES.items()}

PAGE_SIZE = 20

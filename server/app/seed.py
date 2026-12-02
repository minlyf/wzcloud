"""演示种子数据：模拟 agent/server-backup 上报后的平台状态。"""
import random
import time

from . import db

random.seed(42)

HOSTS = [
    ("192.168.0.10", "erp-app-01", "CentOS 7.9", 16, 64, 500, "生产环境"),
    ("192.168.0.11", "erp-app-02", "CentOS 7.9", 16, 64, 500, "生产环境"),
    ("192.168.0.12", "erp-db-01", "RedHat 8.6", 32, 128, 2000, "生产环境"),
    ("192.168.0.13", "oa-app-01", "Ubuntu 22.04", 8, 32, 300, "生产环境"),
    ("192.168.0.14", "oa-db-01", "Windows Server 2019", 16, 64, 1000, "生产环境"),
    ("192.168.0.15", "mes-app-01", "CentOS 7.9", 8, 32, 400, "生产环境"),
    ("192.168.0.16", "test-app-01", "Ubuntu 20.04", 4, 16, 200, "测试环境"),
    ("192.168.0.17", "backup-01", "Debian 12", 8, 32, 4000, "生产环境"),
    ("192.168.0.18", "k8s-node-01", "Ubuntu 22.04", 16, 64, 800, "生产环境"),
    ("192.168.0.19", "k8s-node-02", "Ubuntu 22.04", 16, 64, 800, "生产环境"),
    ("192.168.0.20", "monitor-01", "CentOS 7.9", 8, 32, 500, "运维管理"),
    ("192.168.0.21", "dev-app-01", "Windows Server 2016", 8, 16, 300, "开发环境"),
]


def _t(minutes_ago=0):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - minutes_ago * 60))


def seed_all():
    if db.count_records("systemInfo") > 0:
        return
    groups = {}
    for gname, remark in [("生产环境", "生产业务主机"), ("测试环境", "测试主机"), ("开发环境", "开发主机"), ("运维管理", "运维支撑主机")]:
        gid = db.insert_record("hostGroup", {"groupName": gname, "remark": remark, "createTime": _t(60 * 24 * 30)})
        groups[gname] = gid

    host_ids = {}
    for i, (ip, name, osname, cores, mem, disk, gname) in enumerate(HOSTS):
        cpu = round(random.uniform(5, 88), 1)
        memp = round(random.uniform(20, 93), 1)
        diskp = round(random.uniform(30, 85), 1)
        hid = db.insert_record("systemInfo", {
            "hostname": ip, "hostName": name, "osName": osname,
            "cpuCoreNum": cores, "totalMem": mem, "totalDisk": disk,
            "cpuPer": cpu, "memPer": memp, "diskPer": diskp,
            "txbyt": round(random.uniform(10, 2000), 1), "rxbyt": round(random.uniform(10, 3000), 1),
            "fiveLoad": round(random.uniform(0.1, cores * 0.8), 2), "fifteenLoad": round(random.uniform(0.1, cores * 0.6), 2),
            "netConnections": random.randint(30, 600), "procs": random.randint(120, 350),
            "state": "1" if i != 6 else "2", "groupId": groups[gname], "groupName": gname,
            "remark": "", "updateTime": _t(random.randint(0, 2)), "createTime": _t(60 * 24 * 20),
        })
        host_ids[ip] = hid
        # 运行统计账本：在线+离线 == 统计跨度（30天），避免时长与统计开始时间不符
        _span = 60 * 24 * 30 * 60
        _down = random.randint(0, 5) * 3600
        _on = _span - _down
        from .agent_api import fmt_duration
        db.insert_record("agentRunState", {
            "hostname": ip, "hostName": name, "osName": osname,
            "onlineTime": fmt_duration(_on), "downTime": fmt_duration(_down),
            "lastOnlineTime": _t(random.randint(0, 10)), "statStartTime": _t(60 * 24 * 30),
            "groupId": groups[gname], "groupName": gname, "state": "1" if i != 6 else "2",
            "_onlineSec": _on, "_downSec": _down, "_lastTick": time.time(),
        })

    # 进程监测
    procs = [
        ("192.168.0.10", "java", 21001, "erp-tomcat"), ("192.168.0.10", "nginx", 1201, "nginx-master"),
        ("192.168.0.11", "java", 21002, "erp-tomcat-2"), ("192.168.0.12", "oracle", 3301, "ora_pmon_ERP"),
        ("192.168.0.13", "java", 22001, "oa-tomcat"), ("192.168.0.14", "sqlservr", 4401, "MSSQLSERVER"),
        ("192.168.0.15", "python3", 23001, "mes-api"), ("192.168.0.17", "rsync", 5501, "backup-rsync"),
        ("192.168.0.20", "java", 24001, "wzcloud-server"), ("192.168.0.20", "mysqld", 3306, "mysql-monitor"),
    ]
    for ip, pname, pid, desc in procs:
        db.insert_record("appInfo", {
            "hostname": ip, "hostId": host_ids[ip], "appName": pname, "gatherPid": pid,
            "appType": "1", "appPid": str(pid), "memPer": round(random.uniform(0.5, 18), 1),
            "cpuPer": round(random.uniform(0.1, 25), 1), "appTimes": _t(60 * 24 * random.randint(1, 30)),
            "readBytes": random.randint(1024, 1024 * 1024 * 500), "writesBytes": random.randint(1024, 1024 * 1024 * 200),
            "threadsNum": random.randint(10, 200), "netConnections": random.randint(0, 300),
            "owner": "root", "state": "1", "active": "1", "warnLevel": "ERROR",
            "groupId": groups["生产环境"], "groupName": "生产环境", "updateTime": _t(1),
        })
    # 异常进程
    for ip, pname in [("192.168.0.15", "defunct-worker"), ("192.168.0.16", "zombie-test")]:
        db.insert_record("appExceptionInfo", {
            "hostname": ip, "appName": pname, "gatherPid": random.randint(30000, 60000),
            "memPer": 0.0, "cpuPer": 0.0, "appTimes": _t(60 * 5), "readBytes": 0, "writesBytes": 0,
            "threadsNum": 1, "netConnections": 0, "owner": "root", "state": "2", "createTime": _t(30),
        })

    # 端口
    ports = [
        ("192.168.0.10", "192.168.0.10", 8080, "TCP", "ERP应用端口", "1"),
        ("192.168.0.10", "192.168.0.10", 443, "TCP", "ERP-HTTPS", "1"),
        ("192.168.0.12", "192.168.0.12", 1521, "TCP", "Oracle监听", "1"),
        ("192.168.0.14", "192.168.0.14", 1433, "TCP", "SQLServer", "1"),
        ("192.168.0.13", "192.168.0.13", 8081, "TCP", "OA应用端口", "1"),
        ("192.168.0.15", "192.168.0.15", 8000, "TCP", "MES-API", "2"),
        ("192.168.0.20", "192.168.0.20", 3306, "TCP", "MySQL监控库", "1"),
        ("192.168.0.20", "192.168.0.20", 9999, "TCP", "WZCLOUD-Server", "1"),
    ]
    for ip, tip, port, ptype, pname, st in ports:
        db.insert_record("portInfo", {
            "hostname": ip, "hostId": host_ids[ip], "telnetIp": tip, "port": port, "portType": ptype,
            "portName": pname, "state": st, "active": "1", "warnLevel": "ERROR",
            "groupId": groups["生产环境"], "groupName": "生产环境", "updateTime": _t(1),
        })

    # 日志监控
    for ip, path, chars in [("192.168.0.10", "/opt/erp/logs/catalina.out", "ERROR,OutOfMemory"),
                            ("192.168.0.13", "/opt/oa/logs/app.log", "ERROR,Exception"),
                            ("192.168.0.15", "/var/log/mes/api.log", "ERROR,Timeout")]:
        db.insert_record("fileWarnInfo", {
            "hostname": ip, "filePath": path, "warnChars": chars, "warnDatas": random.randint(0, 12),
            "fileSize": random.randint(1024 * 1024, 1024 * 1024 * 800), "scanLines": random.randint(1000, 90000),
            "active": "1", "warnLevel": "WARN", "remark": "", "state": "1", "updateTime": _t(2),
        })
    # 文件防篡改
    for ip, fn, fp in [("192.168.0.10", "nginx.conf", "/etc/nginx/nginx.conf"),
                       ("192.168.0.12", "listener.ora", "/u01/oracle/network/admin/listener.ora"),
                       ("192.168.0.20", "server.yml", "/opt/wzcloud/server.yml")]:
        db.insert_record("fileSafe", {
            "hostname": ip, "fileName": fn, "filePath": fp, "fileIsDir": "1",
            "fileSign": "d41d8cd98f00b204e9800998ecf8427e", "fileModifyTime": _t(60 * 24 * 3),
            "state": "1", "active": "1", "warnLevel": "ERROR",
            "groupId": groups["生产环境"], "groupName": "生产环境", "updateTime": _t(5),
        })
    # DOCKER
    for ip, dn, names in [("192.168.0.18", "k8s_etcd", "etcd-master"), ("192.168.0.18", "k8s_kube-apiserver", "apiserver"),
                          ("192.168.0.19", "k8s_kubelet", "kubelet-node2"), ("192.168.0.15", "mes-redis", "redis-cache")]:
        db.insert_record("dockerInfo", {
            "hostname": ip, "dockerName": dn, "containerNames": names, "dockerId": f"{random.getrandbits(128):032x}",
            "memPer": round(random.uniform(1, 30), 1), "containerCreateTime": _t(60 * 24 * 10),
            "containerSize": random.randint(1024 * 1024 * 10, 1024 * 1024 * 900),
            "containerPorts": "0.0.0.0:6379->6379/tcp", "state": "1", "active": "1", "warnLevel": "WARN",
            "groupId": groups["生产环境"], "groupName": "生产环境", "updateTime": _t(1),
        })
    # 自定义监控项
    for ip, cn, shell, exp, val in [("192.168.0.10", "ERP在线用户数", "curl -s http://localhost:8080/api/online | wc -l", "result>500", "128"),
                                    ("192.168.0.17", "备份文件数量", "ls /backup | wc -l", "result<3", "15")]:
        db.insert_record("customInfo", {
            "hostname": ip, "customName": cn, "customShell": shell, "resultExp": exp, "customValue": val,
            "state": "1", "active": "1", "warnLevel": "WARN",
            "groupId": groups["生产环境"], "groupName": "生产环境", "updateTime": _t(2),
        })

    # 数据库
    dbs = [
        ("ERP-Oracle", "oracle", "jdbc:oracle:thin:@192.168.0.12:1521:ERP", "system", "select 1 from dual", "1", 35),
        ("OA-SQLServer", "sqlserver", "jdbc:sqlserver://192.168.0.14:1433;databaseName=OA", "sa", "select 1", "1", 12),
        ("Monitor-MySQL", "mysql", "jdbc:mysql://192.168.0.20:3306/wzcloud", "wzcloud", "select version()", "1", 8),
        ("MES-MySQL", "mysql", "jdbc:mysql://192.168.0.15:3306/mes", "mes", "select 1", "2", 0),
        ("报表-PostgreSQL", "postgresql", "jdbc:postgresql://192.168.0.17:5432/report", "report", "select 1", "1", 22),
    ]
    db_ids = {}
    for alias, dtype, url, user, sql, st, ms in dbs:
        did = db.insert_record("dbInfo", {
            "aliasName": alias, "dbType": dtype, "dbUrl": url, "userName": user, "passwd": "******",
            "driverName": {"oracle": "oracle.jdbc.OracleDriver", "sqlserver": "com.microsoft.sqlserver.jdbc.SQLServerDriver",
                           "mysql": "com.mysql.cj.jdbc.Driver", "postgresql": "org.postgresql.Driver"}[dtype],
            "testQuerySql": sql, "state": st, "resTimes": ms, "active": "1", "warnLevel": "ERROR",
            "groupId": groups["生产环境"], "groupName": "生产环境", "updateTime": _t(1),
        })
        db_ids[alias] = did
    for alias, tname, sql, exp, cnt, st in [
        ("ERP-Oracle", "订单表行数", "select count(*) from ORDERS", "result>1000000", "856231", "1"),
        ("ERP-Oracle", "今日新增订单", "select count(*) from ORDERS where CREATE_TIME>trunc(sysdate)", "result<10", "326", "1"),
        ("OA-SQLServer", "待办公文数", "select count(*) from OA_DOC where STATUS=0", "result>500", "128", "1"),
        ("Monitor-MySQL", "告警日志行数", "select count(*) from warn_log", "result>100000", "5230", "1"),
    ]:
        db.insert_record("dbTable", {
            "dbInfoId": db_ids[alias], "dbAliasName": alias, "remark": tname, "whereVal": sql,
            "tableName": "", "resultExp": exp, "tableCount": cnt, "resTimes": random.randint(3, 60),
            "state": st, "active": "1", "warnLevel": "WARN", "remarkExt": "", "updateTime": _t(2),
        })

    # 服务接口
    heaths = [
        ("ERP登录接口", "http://192.168.0.10:8080/api/login", "GET", "200", 45, '{"code":0}'),
        ("OA首页", "http://192.168.0.13:8081/", "GET", "200", 32, "<html>"),
        ("MES健康检查", "http://192.168.0.15:8000/healthz", "GET", "500", 3005, "timeout"),
        ("报表服务", "http://192.168.0.17:8088/api/ping", "GET", "200", 18, "pong"),
        ("统一认证", "https://sso.example.com/health", "POST", "200", 88, '{"status":"UP"}'),
    ]
    for name, url, method, st, ms, body in heaths:
        db.insert_record("heathMonitor", {
            "appName": name, "heathUrl": url, "method": method, "heathStatus": st, "resTimes": ms,
            "resBody": body, "active": "1", "warnLevel": "ERROR", "state": "1" if st == "200" else "2",
            "groupId": groups["生产环境"], "groupName": "生产环境", "updateTime": _t(1),
        })

    # PING
    for ip, remark, ms, st in [("192.168.0.1", "核心网关", 1, "1"), ("192.168.0.2", "汇聚交换机", 2, "1"),
                               ("192.168.0.254", "出口防火墙", 3, "1"), ("192.168.1.1", "分支路由器", 15, "1"),
                               ("192.168.1.100", "监控服务器", 1, "1"), ("192.168.2.100", "异地机房网关", 0, "2")]:
        db.insert_record("dceInfo", {
            "hostname": ip, "remark": remark, "resTimes": ms, "state": st, "active": "1",
            "warnLevel": "ERROR", "orderNum": 0,
            "groupId": groups["运维管理"], "groupName": "运维管理", "updateTime": _t(1),
        })
    # SNMP
    for ip, community, remark in [("192.168.0.2", "public", "核心交换机S5720"), ("192.168.0.254", "public", "出口防火墙USG6000"),
                                  ("192.168.1.1", "public", "分支路由器AR2200")]:
        db.insert_record("snmpInfo", {
            "hostname": ip, "snmpPort": 161, "snmpVersion": "2", "snmpCommunity": community,
            "txbyt": round(random.uniform(100, 9000), 1), "rxbyt": round(random.uniform(100, 12000), 1),
            "cpuPer": round(random.uniform(5, 40), 1), "memPer": round(random.uniform(20, 60), 1),
            "temperature": random.randint(35, 55), "runTime": f"{random.randint(30, 400)}天",
            "diskPer": round(random.uniform(10, 50), 1), "ifOperStatus": "up", "state": "1", "active": "1",
            "warnLevel": "WARN", "remark": remark,
            "groupId": groups["运维管理"], "groupName": "运维管理", "updateTime": _t(2),
        })
    db.insert_record("snmpDeepInfo", {
        "hostname": "192.168.0.2", "snmpCommunity": "public", "snmpPort": 161, "oidCount": 24,
        "state": "1", "active": "1", "warnLevel": "WARN", "remark": "核心交换机深度监控",
        "groupId": groups["运维管理"], "groupName": "运维管理", "updateTime": _t(3),
    })
    # FTP
    for name, ip, ftype, port, ms, st in [("备份FTP", "192.168.0.17", "1", 21, 25, "1"),
                                         ("配置SFTP", "192.168.0.20", "2", 22, 18, "1")]:
        db.insert_record("ftpInfo", {
            "ftpName": name, "ftpHost": ip, "ftpType": ftype, "port": port, "userName": "backup",
            "passwd": "******", "resTimes": ms, "state": st, "active": "1", "warnLevel": "WARN",
            "groupId": groups["运维管理"], "groupName": "运维管理", "updateTime": _t(2),
        })

    # 中间件（server-backup 上报）
    db.insert_record("redisMonitor", {"name": "MES-Redis", "nodeInfo": "192.168.0.15:6379 master", "port": 6379, "updateTime": _t(1)})
    db.insert_record("redisMonitor", {"name": "ERP-Redis", "nodeInfo": "192.168.0.10:6380 slave", "port": 6380, "updateTime": _t(1)})
    db.insert_record("tomcatMonitor", {
        "name": "ERP-Tomcat", "jvmFreeMem": 1024 * 1024 * 512, "jvmTotalMem": 1024 * 1024 * 2048,
        "jvmMaxMem": 1024 * 1024 * 4096, "threadsNum": 86, "maxThreads": 200, "busyThreads": 12,
        "requestCount": 152360, "maxProcessTime": 3200, "updateTime": _t(1)})
    db.insert_record("powerEnvMonitor", {"name": "机房UPS", "resultData": "输入电压220V 负载35% 电池100%", "updateTime": _t(2)})
    db.insert_record("powerEnvMonitor", {"name": "机房温湿度", "resultData": "温度23.5℃ 湿度45%", "updateTime": _t(2)})
    db.insert_record("kafkaMonitor", {"name": "日志Kafka", "bootstrapServers": "192.168.0.18:9092,192.168.0.19:9092", "updateTime": _t(1)})
    db.insert_record("rabbitmqMonitor", {"name": "OA-RabbitMQ", "hostname": "192.168.0.13", "port": 5672, "userName": "oa", "passwd": "******", "updateTime": _t(1)})
    db.insert_record("activemqMonitor", {"name": "MES-ActiveMQ", "version": "5.16.5", "brokerUrl": "tcp://192.168.0.15:61616", "queueName": "mes.task", "pendingCount": 23, "updateTime": _t(1)})
    db.insert_record("rocketmqMonitor", {"name": "报表-RocketMQ", "nameserver": "192.168.0.17:9876", "updateTime": _t(1)})
    db.insert_record("serverBackupMonitor", {"hostname": "192.168.0.17", "state": "1", "updateTime": _t(1)})

    # K8S
    for dt, rows in {
        "node": [{"name": "k8s-node-01", "ip": "192.168.0.18", "cpu": "16核", "memory": "64G", "pods": 28, "images": 35, "version": "v1.28.2", "storage": "800G"},
                 {"name": "k8s-node-02", "ip": "192.168.0.19", "cpu": "16核", "memory": "64G", "pods": 24, "images": 31, "version": "v1.28.2", "storage": "800G"}],
        "namespace": [{"name": "default"}, {"name": "kube-system"}, {"name": "erp"}, {"name": "monitoring"}],
        "deployment": [{"name": "erp-web", "namespace": "erp"}, {"name": "erp-api", "namespace": "erp"},
                       {"name": "coredns", "namespace": "kube-system"}, {"name": "grafana", "namespace": "monitoring"}],
        "pod": [{"name": "erp-web-7d9f8b6c5-x2k4p", "ip": "10.244.1.12", "namespace": "erp", "node": "k8s-node-01", "status": "Running"},
                {"name": "erp-api-6c8d7e5f4-m9n2q", "ip": "10.244.2.8", "namespace": "erp", "node": "k8s-node-02", "status": "Running"},
                {"name": "grafana-5f7c9d8e6-h4j6l", "ip": "10.244.1.20", "namespace": "monitoring", "node": "k8s-node-01", "status": "Running"}],
        "service": [{"name": "erp-web-svc", "namespace": "erp"}, {"name": "erp-api-svc", "namespace": "erp"},
                    {"name": "grafana-svc", "namespace": "monitoring"}],
        "container": [{"name": "erp-web", "image": "erp/web:2.3.1", "restartCount": 0, "namespace": "erp", "podName": "erp-web-7d9f8b6c5-x2k4p", "node": "k8s-node-01"},
                      {"name": "erp-api", "image": "erp/api:2.3.0", "restartCount": 1, "namespace": "erp", "podName": "erp-api-6c8d7e5f4-m9n2q", "node": "k8s-node-02"}],
    }.items():
        for r in rows:
            r.update({"dataType": dt, "k8sName": "生产K8S集群", "createTimeK8s": _t(60 * 24 * 15),
                      "startedTime": _t(60 * 24 * 15), "updateTime": _t(2)})
            db.insert_record(f"k8s_{dt}", r)

    # 巡检报告
    for i, (rtype, part) in enumerate([("3", "2026-11-24 日报"), ("3", "2026-11-23 日报"), ("1", "2026年第47周 周报"), ("2", "2026年10月 月报")]):
        db.insert_record("report", {
            "timePart": part, "reportType": rtype, "groupName": "生产环境",
            "createTime": _t(60 * 24 * i), "summary": f"主机12台 在线11 告警{random.randint(0, 8)}条",
        })
    # 计划任务
    db.insert_record("taskJobInfo", {
        "hostname": "192.168.0.17", "taskName": "每日数据库备份", "taskTime": "02:00",
        "shell": "/opt/scripts/backup_db.sh", "state": "1", "lastExecTime": _t(60 * 8),
        "active": "1", "groupId": groups["生产环境"], "groupName": "生产环境", "createTime": _t(60 * 24 * 20),
    })
    # 系统日志
    logs = [
        ("账号admin登录系统成功，登录IP：192.168.0.100", "4"),
        ("主机192.168.0.16离线告警", "1"),
        ("数据库MES-MySQL连接失败告警", "1"),
        ("服务接口MES健康检查响应500告警", "1"),
        ("端口192.168.0.15:8000离线告警", "1"),
        ("主机192.168.0.16恢复正常", "2"),
        ("第三方告警：Zabbix推送 ERP表空间使用率92%", "3"),
        ("添加数据库信息：报表-PostgreSQL", "4"),
        ("修改主机备注：192.168.0.12", "4"),
        ("删除进程监测记录：test-proc", "4"),
    ]
    for i, (summary, lt) in enumerate(logs):
        db.insert_record("log", {"summary": summary, "logType": lt, "createTime": _t(i * 25),
                                 "detail": summary + "\n处理建议：请检查相关资源运行状态。"})
    # 指令下发
    db.insert_record("shellInfo", {
        "shellName": "清理ERP临时文件", "shell": "find /opt/erp/tmp -mtime +7 -name '*.tmp' -delete",
        "hostnames": "192.168.0.10,192.168.0.11", "state": "1", "execInfo": "2/0",
        "shellType": "1", "shellTime": _t(60), "updateTime": _t(55),
    })
    db.insert_record("shellInfo", {
        "shellName": "重启MES服务", "shell": "systemctl restart mes-api",
        "hostnames": "192.168.0.15", "state": "2", "execInfo": "0/1",
        "shellType": "2", "shellTime": _t(-120), "updateTime": _t(30),
    })
    # 自定义告警配置
    db.insert_record("hostWarnDiy", {
        "hostname": "192.168.0.12", "memWarnMail": "yes", "cpuWarnMail": "yes", "diskWarnMail": "yes",
        "hostDownWarnMail": "yes", "upSpeedMail": "no", "downSpeedMail": "no",
        "memWarnVal": "90", "cpuWarnVal": "85", "diskWarnVal": "85", "hostBlockAllWarn": "no",
        "memWarnLevel": "ERROR", "cpuWarnLevel": "WARN", "diskWarnLevel": "WARN", "hostDownWarnLevel": "ERROR",
        "active": "1", "remark": "ERP数据库主机重点告警", "createTime": _t(60 * 24 * 10),
    })
    # 资产
    assets = [
        ("Dell R740服务器", "2*至强金牌6248/128G/4*1.2T SAS", "张伟", "戴尔中国", "2027-06-30", "ZC-2023-001", "信息部", "2023-06-15", "85000", "192.168.0.12"),
        ("华为S5720交换机", "48口千兆+4万兆", "李娜", "华为技术", "2028-03-31", "ZC-2023-002", "信息部", "2023-03-20", "32000", ""),
        ("UPS电源", "山特C10K 10KVA", "王强", "山特电子", "2026-12-31", "ZC-2022-015", "后勤部", "2022-11-10", "18000", ""),
        ("联想ThinkStation", "i9/64G/RTX4000", "赵敏", "联想集团", "2027-09-30", "ZC-2024-008", "研发部", "2024-09-01", "26000", "192.168.0.21"),
    ]
    for name, xh, person, gys, wb, code, dept, cg, price, hip in assets:
        db.insert_record("equipment", {
            "name": name, "xinghao": xh, "person": person, "gongyingshang": gys, "weibaoDate": wb,
            "code": code, "dept": dept, "caigouDate": cg, "price": price, "remark": "",
            "hostname": hip, "groupId": groups["运维管理"], "groupName": "运维管理", "createTime": _t(60 * 24 * 60),
        })
    # 设备账号
    for dev, mark, acc, pwd, remark in [("ERP数据库服务器", "192.168.0.12", "root", "Erp@2023", "Oracle主机"),
                                        ("核心交换机", "192.168.0.2", "admin", "Sw@2023", "Console口"),
                                        ("出口防火墙", "192.168.0.254", "admin", "Fw@2023", "")]:
        db.insert_record("passwdInfo", {
            "hostname": dev, "hostMark": mark, "hostAccount": acc, "hostPasswd": pwd, "hostRemark": remark,
            "groupId": groups["运维管理"], "groupName": "运维管理", "createTime": _t(60 * 24 * 45),
        })
    # AI-LLM 文件
    for d in range(3):
        day = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400 * d))
        db.insert_record("largeModel", {
            "dateStr": day, "fileHost": f"host_{day}.xlsx", "fileDisk": f"disk_{day}.xlsx",
            "fileProc": f"proc_{day}.xlsx", "filePing": f"ping_{day}.xlsx",
        })
    # 自动发现
    for ip in ["192.168.0.30", "192.168.0.31", "192.168.0.32", "192.168.1.10", "192.168.1.11"]:
        db.insert_record("scanIPMonitor", {
            "hostname": ip, "resTimes": random.randint(1, 20), "scanName": "192.168.0.0/24" if ip.startswith("192.168.0") else "192.168.1.0/24",
            "updateTime": _t(60),
        })
    # IPMI
    db.insert_record("ipmiTaskInfo", {
        "taskName": "ERP物理机带外巡检", "hostname": "192.168.0.20",
        "shell": "ipmitool -I lanplus -H 192.168.0.12 -U admin -P admin sensor list",
        "taskRemark": "每日采集温度/风扇/电源状态", "active": "1",
        "groupId": groups["运维管理"], "groupName": "运维管理", "updateTime": _t(10),
    })
    # 工作笔记
    db.insert_record("shellNoteInfo", {
        "shellTitle": "ERP数据库巡检要点", "shellContent": "1. 检查表空间使用率\n2. 检查归档日志空间\n3. 检查RMAN备份结果\n4. 检查AWR报告TOP SQL",
        "createTime": _t(60 * 24 * 5),
    })
    db.insert_record("shellNoteInfo", {
        "shellTitle": "机房断电应急预案", "shellContent": "1. UPS供电后优先关闭测试环境\n2. 数据库执行shutdown immediate\n3. 来电后按 存储→网络→数据库→应用 顺序启动",
        "createTime": _t(60 * 24 * 12),
    })
    # 邮件设置默认
    db.set_setting("mail_from", "")

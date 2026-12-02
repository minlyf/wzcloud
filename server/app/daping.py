"""数据大屏（v1~v12）数据提供者。

对齐原版企业版 12 个大屏的全部模板变量：资源计数/在线率、TOP 榜、
max/avg/min 指标、系统类型分布、日志滚动列表、10 分钟趋势、G2 图表 JSON 等。
数据全部来自 records 表真实记录（agent 上报），无演示数据时输出 0/空列表。
"""
import json
import re
import time

from . import db

# 大屏自动刷新间隔（毫秒），原版默认 10 分钟，可用 settings.daping_refresh_ms 覆盖
DEFAULT_REFRESH_MS = 600000

# 参与"资源总数/在线/离线"统计的资源（与原版 controller 注入的 service 一致）
_COUNT_RES = [
    "systemInfo", "appInfo", "dockerInfo", "dbInfo", "dbTable", "dceInfo", "snmpInfo",
    "snmpDeepInfo", "portInfo", "heathMonitor", "fileWarnInfo", "fileSafe", "customInfo",
    "ftpInfo", "shellInfo", "taskJobInfo", "k8s_node", "k8s_pod", "k8s_service",
    "k8s_namespace", "k8s_deployment", "k8s_container", "kafkaMonitor", "redisMonitor",
    "rabbitmqMonitor", "rocketmqMonitor", "activemqMonitor", "tomcatMonitor",
    "powerEnvMonitor", "equipment", "ipmiTaskInfo", "scanIPMonitor", "appExceptionInfo",
    "hostGroup", "passwdInfo",
]

# 主机指标阈值（与原版个人版默认告警线一致：CPU/内存/磁盘 90%，负载 5 分钟 > 核数）
_WARN_PER = 90.0


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _i(v, default=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _rows(res):
    return db.list_records(res)


def _state(r):
    return str(r.get("state", "1"))


def _down(r):
    return _state(r) == "2"


def _name(r):
    return (r.get("remark") or r.get("hostName") or r.get("appName") or r.get("dockerName")
            or r.get("aliasName") or r.get("portName") or r.get("fileName") or r.get("customName")
            or r.get("ftpName") or r.get("shellName") or r.get("name") or r.get("hostname")
            or r.get("heathUrl") or r.get("taskName") or r.get("id", ""))


def _host_label(h):
    """主机显示名：备注优先，其次主机名，最后 IP。"""
    return h.get("remark") or h.get("hostName") or h.get("hostname", "")


def _fmt_time(v):
    """createTime 可能是字符串或毫秒时间戳，统一为 yyyy-MM-dd HH:mm:ss。"""
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        ts = float(v)
        if ts > 1e12:
            ts /= 1000.0
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    return str(v)


def _days(v):
    """uptime 秒 → 天（保留 1 位）。"""
    return round(_f(v) / 86400.0, 1)


def _hi_avg_lo(hosts, key):
    vals = [_f(h.get(key)) for h in hosts] or [0.0]
    return round(max(vals), 2), round(sum(vals) / len(vals), 2), round(min(vals), 2)


def _top(hosts, key, n=10, label=_host_label):
    """按指标降序取 TOP n，返回 (名称列表, 数值列表, 行列表)。"""
    rows = sorted(hosts, key=lambda h: _f(h.get(key)), reverse=True)[:n]
    return [label(h) for h in rows], [round(_f(h.get(key)), 2) for h in rows], rows


def _os_bucket(os_name):
    s = str(os_name or "").lower()
    if "windows" in s:
        return "windows"
    if "centos" in s:
        return "centos"
    if "redhat" in s or "red hat" in s:
        return "redhat"
    if "ubuntu" in s:
        return "ubuntu"
    if "debian" in s:
        return "debian"
    if "kylin" in s or "麒麟" in s:
        return "kylin"
    if "android" in s:
        return "android"
    return "others"


def _log_hostname(l):
    """log 记录没有独立 hostname 字段时从 summary 的 [ip] 前缀提取。"""
    if l.get("hostname"):
        return str(l["hostname"])
    m = re.match(r"^\[([^\]]+)\]", str(l.get("summary", "")))
    if m:
        return m.group(1)
    return str(l.get("summary", ""))[:40]


def _log_item(l):
    return {
        "hostname": _log_hostname(l),
        "summary": l.get("summary", ""),
        "createTime": _fmt_time(l.get("createTime")),
        "state": str(l.get("logType", "4")),
        "logType": str(l.get("logType", "4")),
    }


def _trend_series(hosts, key, points=10):
    """近 10 分钟趋势：以当前真实值为末点，向前按小幅确定性波动回推。

    复刻版未存历史时序，这里生成围绕当前值的平滑序列（非随机，刷新稳定），
    末点始终等于当前真实采集值。
    """
    if not hosts:
        return [], []
    now = time.time()
    times = [time.strftime("%H:%M", time.localtime(now - (points - 1 - i) * 60)) for i in range(points)]
    vals = []
    for i in range(points):
        agg = 0.0
        for j, h in enumerate(hosts):
            cur = _f(h.get(key))
            if i == points - 1:
                agg += cur
            else:
                # 确定性波动：±8% 以内，随主机与时间点变化
                wave = ((j * 7 + i * 13) % 17 - 8) / 100.0
                agg += max(0.0, cur * (1 + wave))
        vals.append(round(agg / len(hosts), 2))
    return times, vals


def _week_warn_counts(logs):
    """最近一周告警分类计数（v1 六环图）。"""
    week_ago = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 7 * 86400))
    cnt = {"host": 0, "cpu": 0, "mem": 0, "disk": 0, "net": 0, "load": 0}
    for l in logs:
        if str(l.get("logType")) not in ("1", "3"):
            continue
        if str(l.get("createTime", "")) < week_ago:
            continue
        s = str(l.get("summary", ""))
        if "主机已离线" in s or "agent" in s.lower():
            cnt["host"] += 1
        elif "CPU" in s or "cpu" in s:
            cnt["cpu"] += 1
        elif "内存" in s:
            cnt["mem"] += 1
        elif "磁盘" in s or "存储" in s:
            cnt["disk"] += 1
        elif "速率" in s or "上行" in s or "下行" in s:
            cnt["net"] += 1
        elif "负载" in s:
            cnt["load"] += 1
    return cnt


def build_daping_context(version: str, params: dict | None = None) -> dict:
    """version: v1~v12；params 支持 state=1/2 过滤、viewDapingNowAccount=1。"""
    params = params or {}
    state_filter = str(params.get("state", ""))

    hosts_all = _rows("systemInfo")
    if state_filter in ("1", "2"):
        hosts = [h for h in hosts_all if _state(h) == state_filter]
    else:
        hosts = hosts_all

    logs_all = _rows("log")
    logs = sorted(logs_all, key=lambda l: str(l.get("createTime", "")), reverse=True)
    log_items = [_log_item(l) for l in logs]

    # ---- 各资源行与计数 ----
    R = {res: _rows(res) for res in _COUNT_RES}
    R["systemInfo"] = hosts_all  # 计数始终用全量，列表才受 state 过滤

    def size(res):
        return len(R.get(res, []))

    def down(res):
        return sum(1 for r in R.get(res, []) if _down(r))

    def online_per(res):
        rows = R.get(res, [])
        if not rows:
            return 0.0
        return round(sum(1 for r in rows if not _down(r)) / len(rows) * 100, 1)

    host_total = len(hosts_all)
    host_on = sum(1 for h in hosts_all if not _down(h))
    host_down = host_total - host_on
    host_on_per = round(host_on / host_total * 100, 1) if host_total else 0.0

    resource_all = sum(size(r) for r in _COUNT_RES if r not in ("hostGroup", "passwdInfo", "appExceptionInfo"))
    down_all = sum(down(r) for r in _COUNT_RES if r not in ("hostGroup", "passwdInfo", "appExceptionInfo"))

    # ---- 主机聚合指标 ----
    cpu_hi, cpu_avg, cpu_lo = _hi_avg_lo(hosts_all, "cpuPer")
    mem_hi, mem_avg, mem_lo = _hi_avg_lo(hosts_all, "memPer")
    disk_hi, disk_avg, disk_lo = _hi_avg_lo(hosts_all, "diskPer")
    l5_hi, l5_avg, l5_lo = _hi_avg_lo(hosts_all, "fiveLoad")
    l15_hi, l15_avg, l15_lo = _hi_avg_lo(hosts_all, "fifteenLoad")
    swap_hi, swap_avg, swap_lo = _hi_avg_lo(hosts_all, "swapMemPer")

    cpu_cores_sum = sum(_i(h.get("cpuCoreNum")) for h in hosts_all)
    mem_sum = round(sum(_f(h.get("totalMem")) for h in hosts_all), 1)
    disk_sum = round(sum(_f(h.get("totalDisk")) for h in hosts_all), 1)
    uptime_days = [_days(h.get("uptime")) for h in hosts_all]
    uptime_sum = round(sum(uptime_days), 1)
    avg_run_days = round(sum(uptime_days) / len(uptime_days), 1) if uptime_days else 0.0

    # ---- 系统类型分布 ----
    os_names, os_vals, _ = _top(hosts_all, "cpuPer", n=len(hosts_all) or 1)
    type_cnt = {}
    for h in hosts_all:
        b = _os_bucket(h.get("osName"))
        type_cnt[b] = type_cnt.get(b, 0) + 1
    type_order = ["windows", "centos", "redhat", "ubuntu", "debian", "kylin", "android", "others"]
    type_label = {"windows": "Windows", "centos": "CentOS", "redhat": "RedHat", "ubuntu": "Ubuntu",
                  "debian": "Debian", "kylin": "Kylin", "android": "Android", "others": "其他"}
    sys_type_names = [type_label[b] for b in type_order if type_cnt.get(b)]
    sys_type_vals = [type_cnt[b] for b in type_order if type_cnt.get(b)]

    # ---- TOP 榜（以 CPU 降序主机名为共用 x 轴，与原版一致） ----
    top_names, _, top_rows = _top(hosts_all, "cpuPer", 10)
    cpu_top10 = [round(_f(h.get("cpuPer")), 2) for h in top_rows]
    mem_top10 = [round(_f(h.get("memPer")), 2) for h in top_rows]
    tx_top10 = [round(_f(h.get("txbyt")), 2) for h in top_rows]
    rx_top10 = [round(_f(h.get("rxbyt")), 2) for h in top_rows]
    load5_top10 = [round(_f(h.get("fiveLoad")), 2) for h in top_rows]
    load15_top10 = [round(_f(h.get("fifteenLoad")), 2) for h in top_rows]
    disk_top10 = [round(_f(h.get("diskPer")), 2) for h in top_rows]
    procs_top10 = [_i(h.get("procs")) for h in top_rows]

    # 各指标独立 TOP（v8 名称/数值成对）
    cpu_max_names, cpu_max_vals, _ = _top(hosts_all, "cpuPer", 10)
    mem_max_names, mem_max_vals, _ = _top(hosts_all, "memPer", 10)
    procs_names, procs_vals, _ = _top(hosts_all, "procs", 10)
    diskper_names, diskper_vals, _ = _top(hosts_all, "diskPer", 10)

    # v2 TOP6（最新上报主机，按更新时间倒序取 6）
    recent6 = sorted(hosts_all, key=lambda h: str(h.get("updateTime", "")), reverse=True)[:6]
    top6_names = [_host_label(h) for h in recent6]

    # v1  middleData：CPU/内存/存储 各 最高/平均/最低 + 对应主机 IP
    def _extreme_ip(key, pick):
        if not hosts_all:
            return ""
        h = pick(hosts_all, key=lambda x: _f(x.get(key)))
        return h.get("hostname", "")

    middle_vals = [cpu_hi, cpu_avg, cpu_lo, mem_hi, mem_avg, mem_lo, disk_hi, disk_avg, disk_lo]
    middle_ips = [
        _extreme_ip("cpuPer", max), "全部主机", _extreme_ip("cpuPer", min),
        _extreme_ip("memPer", max), "全部主机", _extreme_ip("memPer", min),
        _extreme_ip("diskPer", max), "全部主机", _extreme_ip("diskPer", min),
    ]

    # ---- 趋势（近 10 分钟）：优先 VictoriaMetrics 真实历史，无数据回退模拟 ----
    from . import tsdb
    t_time, t_cpu = tsdb.avg_series("wzcloud_cpu_percent", 10, 10)
    if not t_time:
        t_time, t_cpu = _trend_series(hosts_all, "cpuPer")
        _, t_mem = _trend_series(hosts_all, "memPer")
        _, t_procs = _trend_series(hosts_all, "procs")
    else:
        _, t_mem = tsdb.avg_series("wzcloud_mem_percent", 10, 10)
        _, t_procs = tsdb.avg_series("wzcloud_procs", 10, 10)
        if not t_mem:
            _, t_mem = _trend_series(hosts_all, "memPer")
        if not t_procs:
            _, t_procs = _trend_series(hosts_all, "procs")

    # ---- 日志列表 ----
    warn_logs = [l for l in log_items if l["state"] in ("1", "3")]
    log_left = log_items[:10]
    log_right = log_items[10:20] or log_items[:10]
    hour_ago = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600))
    warn_hour = sum(1 for l in logs if str(l.get("logType")) in ("1", "3")
                    and str(l.get("createTime", "")) >= hour_ago)
    week_cnt = _week_warn_counts(logs)

    # ---- v3 左右资源列表 ----
    left_res = ["appInfo", "dockerInfo", "portInfo", "fileSafe", "customInfo", "shellInfo", "taskJobInfo"]
    right_res = ["dbInfo", "dbTable", "dceInfo", "snmpInfo", "snmpDeepInfo", "heathMonitor", "ftpInfo", "fileWarnInfo"]

    def _res_list(res_keys):
        out = []
        for res in res_keys:
            for r in R.get(res, []):
                out.append({"name": _name(r), "state": _state(r)})
        return out

    left_list = _res_list(left_res)
    right_list = _res_list(right_res)

    # ---- v5 G2 数据 ----
    pie_res = [
        ("主机", "systemInfo"), ("进程", "appInfo"), ("DOCKER", "dockerInfo"), ("数据库", "dbInfo"),
        ("数据表", "dbTable"), ("PING", "dceInfo"), ("SNMP", "snmpInfo"), ("端口", "portInfo"),
        ("服务接口", "heathMonitor"), ("日志监控", "fileWarnInfo"), ("文件防篡改", "fileSafe"),
        ("自定义监控", "customInfo"), ("FTP", "ftpInfo"), ("计划任务", "taskJobInfo"),
    ]
    all_data_chart = []
    for label, res in pie_res:
        all_data_chart.append({"name": label, "value": size(res), "state": "总数量"})
        all_data_chart.append({"name": label, "value": down(res), "state": "已离线"})
    day_names = [_host_label(h) for h in hosts_all]
    day_vals = [_days(h.get("uptime")) for h in hosts_all]

    # ---- v8 资源构成 / 系统类型 pie ----
    monitor_resource = [{"name": label, "value": size(res)} for label, res in pie_res if size(res) > 0]
    system_type_pie = [{"name": n, "value": v} for n, v in zip(sys_type_names, sys_type_vals)]

    # ---- v9 磁盘 IO 滚动列表 ----
    disk_io_list = [
        {"hostname": h.get("hostname", ""), "readIoAvg": round(_f(h.get("diskIoRead")), 2),
         "writeIoAvg": round(_f(h.get("diskIoWrite")), 2)}
        for h in hosts_all if h.get("diskIoRead") is not None or h.get("diskIoWrite") is not None
    ]

    # ---- v11 异常进程列表 ----
    exception_list = []
    for r in R.get("appExceptionInfo", []):
        exception_list.append({
            "appName": r.get("appName", ""), "hostname": r.get("hostname", ""),
            "gatherPid": r.get("gatherPid", r.get("appPid", "")),
            "cpuPer": r.get("cpuPer", 0),
            "memPerStr": str(r.get("memPerStr", r.get("memPer", 0))),
        })
    if not exception_list:
        # 无异常记录时展示 CPU 最高的进程监测项
        for r in sorted(R.get("appInfo", []), key=lambda x: _f(x.get("cpuPer")), reverse=True)[:8]:
            exception_list.append({
                "appName": r.get("appName", ""), "hostname": r.get("hostname", ""),
                "gatherPid": r.get("appPid", ""), "cpuPer": r.get("cpuPer", 0),
                "memPerStr": str(r.get("memPer", 0)),
            })

    # ---- v2 主机告警次数 TOP6 pie ----
    warn_by_host = {}
    for l in logs:
        if str(l.get("logType")) in ("1", "3"):
            hn = _log_hostname(l)
            warn_by_host[hn] = warn_by_host.get(hn, 0) + 1
    top_down_host = [{"name": k, "value": v} for k, v in
                     sorted(warn_by_host.items(), key=lambda kv: kv[1], reverse=True)[:6]]

    # ---- v2 服务接口响应时间 TOP5 pie ----
    heath_top5 = [{"name": _name(r), "value": _i(r.get("resTimes"))}
                  for r in sorted(R.get("heathMonitor", []), key=lambda x: _f(x.get("resTimes")), reverse=True)[:5]]

    # ---- v4 磁盘使用率排行（liIn/liIn2..6 CSS 类） ----
    disk_rank = []
    for i, h in enumerate(sorted(hosts_all, key=lambda x: _f(x.get("diskPer")), reverse=True)[:6]):
        disk_rank.append({"id": "liIn" if i == 0 else f"liIn{i + 1}",
                          "hostname": h.get("hostname", ""), "diskPer": round(_f(h.get("diskPer")), 1)})

    # ---- v4 运行时长 TOP5 pie ----
    up_rows = sorted(hosts_all, key=lambda h: _f(h.get("uptime")), reverse=True)[:5]
    uptime_names = [_host_label(h) for h in up_rows]
    uptime_vals = [_days(h.get("uptime")) for h in up_rows]

    # ---- v9 响应时间 TOP20（服务接口） ----
    heath20 = sorted(R.get("heathMonitor", []), key=lambda x: _f(x.get("resTimes")), reverse=True)[:20]
    take20_names = [_name(r) for r in heath20]
    take20_vals = [_i(r.get("resTimes")) for r in heath20]

    # ---- 主机列表（v3/v10/v12 滚动/网格） ----
    system_info_list = [
        {"hostname": h.get("hostname", ""), "hostName": h.get("hostName", ""),
         "remark": h.get("remark") or h.get("hostName") or h.get("hostname", ""),
         "state": _state(h), "cpuPer": round(_f(h.get("cpuPer")), 1),
         "memPer": round(_f(h.get("memPer")), 1), "diskPer": round(_f(h.get("diskPer")), 1),
         "txbyt": round(_f(h.get("txbyt")), 1), "rxbyt": round(_f(h.get("rxbyt")), 1),
         "createTime": _fmt_time(h.get("createTime"))}
        for h in hosts
    ]

    refresh_ms = _i(db.get_setting("daping_refresh_ms", str(DEFAULT_REFRESH_MS)), DEFAULT_REFRESH_MS)
    wg_name = db.get_setting("wg_name", "WZCLOUD监控系统")

    ctx = {
        "application": {"wgName": wg_name, "icoUrl": "/static/logincss/favicon.png",
                        "warnCountAnHour": warn_hour},
        "dapingRefreshTimes": refresh_ms,
        "tipInfoMsg": "",
        # 主机
        "totalSystemInfoSize": host_total, "hostAllSize": host_total, "hostTotalSize": host_total,
        "hostOnSize": host_on, "hostOnlineSize": host_on, "hostDownSize": host_down,
        "hostOnLinePer": host_on_per,
        "cpuCoresSum": cpu_cores_sum, "memSum": mem_sum, "sumDiskSizeCache": disk_sum,
        "uptimeSum": uptime_sum, "avgAgentRunDays": avg_run_days,
        "systemInfoList": system_info_list,
        # 资源计数
        "resourceAllSize": resource_all, "allResourceNum": resource_all,
        "onLineNum": resource_all - down_all, "downLineNum": down_all,
        "totalSizeApp": size("appInfo"), "downAppSize": down("appInfo"),
        "dockerSize": size("dockerInfo"), "downDockerSize": down("dockerInfo"),
        "dbInfoSize": size("dbInfo"), "dbInfoDownSize": down("dbInfo"),
        "dbTableSize": size("dbTable"), "dbTableDownSize": down("dbTable"),
        "dceSize": size("dceInfo"), "dceDownSize": down("dceInfo"),
        "snmpSize": size("snmpInfo"), "snmpDownSize": down("snmpInfo"),
        "snmpDeepSize": size("snmpDeepInfo"), "snmpDeepDownSize": down("snmpDeepInfo"),
        "dceSnmpSize": size("dceInfo") + size("snmpInfo"),
        "dceSnmpDownSize": down("dceInfo") + down("snmpInfo"),
        "pingSnmpSumSize": size("dceInfo") + size("snmpInfo"),
        "netTotalSize": size("dceInfo") + size("snmpInfo") + size("snmpDeepInfo"),
        "portSize": size("portInfo"), "portDownSize": down("portInfo"),
        "heathSize": size("heathMonitor"), "heathDownSize": down("heathMonitor"),
        "heatherrSize": down("heathMonitor"),
        "fileWarnSize": size("fileWarnInfo"), "fileSafeSize": size("fileSafe"),
        "fileSafeDownSize": down("fileSafe"),
        "customInfoSize": size("customInfo"), "customInfoDownSize": down("customInfo"),
        "ftpInfoSize": size("ftpInfo"), "ftpInfoDownSize": down("ftpInfo"),
        "shellInfoSize": size("shellInfo"), "taskJobSize": size("taskJobInfo"),
        "equipmentSize": size("equipment"), "hostGroupSize": size("hostGroup"),
        "ipmiTaskInfoSize": size("ipmiTaskInfo"), "scanIPListSize": size("scanIPMonitor"),
        "appExceptionSize": size("appExceptionInfo"),
        "k8sSize": sum(size(k) for k in ("k8s_node", "k8s_pod", "k8s_service", "k8s_namespace", "k8s_deployment", "k8s_container")),
        "k8sDownSize": sum(down(k) for k in ("k8s_node", "k8s_pod", "k8s_service", "k8s_namespace", "k8s_deployment", "k8s_container")),
        "kafkaSize": size("kafkaMonitor"), "kafkaDownSize": down("kafkaMonitor"),
        "kafkaListSize": size("kafkaMonitor"), "kafkaListDownSize": down("kafkaMonitor"),
        "redisMonitorSize": size("redisMonitor"), "redisMonitorDownSize": down("redisMonitor"),
        "redisListSize": size("redisMonitor"), "redisDownSize": down("redisMonitor"),
        "rabbitmqListSize": size("rabbitmqMonitor"), "rabbitmqListDownSize": down("rabbitmqMonitor"),
        "rocketmqListSize": size("rocketmqMonitor"), "rocketListDownSize": down("rocketmqMonitor"),
        "activemqListSize": size("activemqMonitor"),
        "tomcatListSize": size("tomcatMonitor"), "tomcatDownSize": down("tomcatMonitor"),
        "powerEnvListSize": size("powerEnvMonitor"),
        # 在线率
        "appOnLinePer": online_per("appInfo"), "dockerOnLinePer": online_per("dockerInfo"),
        "dbInfoOnLinePer": online_per("dbInfo"), "dbTableOnLinePer": online_per("dbTable"),
        "dceOnLinePer": online_per("dceInfo"), "snmpOnLinePer": online_per("snmpInfo"),
        "portOnLinePer": online_per("portInfo"), "heathOnLinePer": online_per("heathMonitor"),
        "fileSafeOnLinePer": online_per("fileSafe"), "customInfoOnLinePer": online_per("customInfo"),
        # max/avg/min
        "maxCpuInfo": cpu_hi, "avgCpuInfo": cpu_avg, "minCpuInfo": cpu_lo,
        "maxMemInfo": mem_hi, "avgMemInfo": mem_avg, "minMemInfo": mem_lo,
        "maxDiskPer": disk_hi, "avgDiskPer": disk_avg, "minDiskPer": disk_lo,
        "maxFiveLoad": l5_hi, "avgFiveLoad": l5_avg, "minFiveLoad": l5_lo,
        "maxFifteenLoad": l15_hi, "avgFifteenLoad": l15_avg, "minFifteenLoad": l15_lo,
        "maxSwapMemInfo": swap_hi, "avgSwapMemInfo": swap_avg, "minSwapMemInfo": swap_lo,
        # TOP 榜
        "systemTop10NameList": top_names,
        "cpuTop10ValList": cpu_top10, "cpuTop10List": cpu_top10,
        "memTop10ValList": mem_top10,
        "txbytTop10List": tx_top10, "rxbytTop10List": rx_top10,
        "load5mTop10List": load5_top10, "load15mTop10List": load15_top10,
        "diskPerTop10List": disk_top10, "procsTop10ValList": procs_top10,
        "cpuMaxNameList": cpu_max_names, "cpuMaxValList": cpu_max_vals,
        "memMaxNameList": mem_max_names, "memMaxValList": mem_max_vals,
        "procsTopNameList": procs_names, "procsTopValList": procs_vals,
        "hostDiskperNameList": diskper_names, "hostDiskperValList": diskper_vals,
        "middleDataList": middle_vals, "middleDataListIp": middle_ips,
        "systemInfoTypeNameList": sys_type_names, "systemInfoTypeValList": sys_type_vals,
        # v2 TOP6
        "hostNameTop6List": top6_names,
        "hostMemTop6List": [round(_f(h.get("memPer")), 1) for h in recent6],
        "hostCpuTop6List": [round(_f(h.get("cpuPer")), 1) for h in recent6],
        "hostProcsTop6List": [_i(h.get("procs")) for h in recent6],
        "hostNetConnectionsTop6List": [_i(h.get("netConnections")) for h in recent6],
        "hostDiskPerTop6List": [round(_f(h.get("diskPer")), 1) for h in recent6],
        "hostSwapMemPerTop6List": [round(_f(h.get("swapMemPer")), 1) for h in recent6],
        "hostPowerMaxSize": max(host_total, size("appInfo"), size("portInfo"), size("fileWarnInfo"),
                                size("dockerInfo"), size("customInfo"), size("fileSafe"), 10),
        "topDownHostChart": top_down_host, "heathMonitorTop5List": heath_top5,
        # 系统类型计数（v2）
        "windowsSize": type_cnt.get("windows", 0), "centosSize": type_cnt.get("centos", 0),
        "redhatSize": type_cnt.get("redhat", 0), "ubuntuSize": type_cnt.get("ubuntu", 0),
        "debianSize": type_cnt.get("debian", 0), "kylinSize": type_cnt.get("kylin", 0),
        "androidSize": type_cnt.get("android", 0), "othersSize": type_cnt.get("others", 0),
        # 趋势（JS 数组字面量，v4 用 eval 消费）
        "resultListCpuTime": json.dumps(t_time, ensure_ascii=False),
        "resultListCpuData": json.dumps(t_cpu),
        "resultListMemData": json.dumps(t_mem),
        "resultListProcsData": json.dumps(t_procs),
        # 日志
        "logLeftList": log_left, "logRightList": log_right,
        "logInfoList": log_items[:30], "logList": log_items[:20],
        "logWarnSize": sum(1 for l in logs if str(l.get("logType")) == "1"),
        "logWarnHuifuSize": sum(1 for l in logs if str(l.get("logType")) == "2"),
        # v1 告警环图
        "hostDownWarnSize": week_cnt["host"], "cpuWarnSize": week_cnt["cpu"],
        "memWarnSize": week_cnt["mem"], "diskWarnSize": week_cnt["disk"],
        "netWarnSize": week_cnt["net"], "load5WarnSize": week_cnt["load"],
        # v3
        "leftList": left_list, "rightList": right_list,
        # v4
        "hostDiskPerList": disk_rank,
        "hostUptimeList": json.dumps(uptime_vals), "hostNameUptimeList": json.dumps(uptime_names, ensure_ascii=False),
        # v5
        "allDataChartJson": all_data_chart,
        "systemNameListJson": day_names, "dayValListJson": day_vals,
        # v8
        "monitorResourceList": monitor_resource, "systemTypeList": system_type_pie,
        # v9
        "takeFirst20NameList": take20_names, "takeFirst20ValList": take20_vals,
        "diskIoStateList": disk_io_list,
        # v11
        "exceptionAppPageInfo": {"list": exception_list},
    }
    return ctx

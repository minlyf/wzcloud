"""仪表盘聚合统计（/dash/main 内联数据）。"""
from . import db


def _pct_buckets(rows, key, label):
    buckets = [
        {"item": f"{label}>=90%", "min": 90, "max": 101},
        {"item": f"{label}>=70%且<90%", "min": 70, "max": 90},
        {"item": f"{label}>=40%且<70%", "min": 40, "max": 70},
        {"item": f"{label}<40%", "min": -1, "max": 40},
    ]
    total = len(rows) or 1
    out = []
    for b in buckets:
        cnt = sum(1 for r in rows if b["min"] <= _f(r.get(key)) < b["max"])
        out.append({"item": b["item"], "count": cnt, "percent": round(cnt / total, 4), "page": 1, "pageSize": 20})
    return out


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _online_rate(res):
    rows = db.list_records(res)
    if not rows:
        return 0.0
    on = sum(1 for r in rows if str(r.get("state", "1")) == "1")
    return round(on / len(rows), 4)


def build_dashboard() -> dict:
    hosts = db.list_records("systemInfo")
    apps = db.list_records("appInfo")
    dockers = db.list_records("dockerInfo")
    dbs = db.list_records("dbInfo")
    pings = db.list_records("dceInfo")
    ports = db.list_records("portInfo")
    heaths = db.list_records("heathMonitor")
    filewarns = db.list_records("fileWarnInfo")

    def box(rows):
        total = len(rows)
        on = sum(1 for r in rows if str(r.get("state", "1")) == "1")
        return {"total": total, "online": on, "percent": round(on / total * 100, 1) if total else 0.0}

    boxes = [
        {"heading": "进程", "sub": "监控业务进程、中间件", "url": "/appInfo/list", "cls": "bg-happy-green", **box(apps)},
        {"heading": "DOCKER", "sub": "容器监测", "url": "/dockerInfo/list", "cls": "bg-arielle-smile", **box(dockers)},
        {"heading": "数据库", "sub": "数据监测", "url": "/dbInfo/list", "cls": "bg-arielle-smile", **box(dbs)},
        {"heading": "PING", "sub": "网络设备、网关链路监测", "url": "/dceInfo/list", "cls": "bg-arielle-smile", **box(pings)},
        {"heading": "端口", "sub": "Telnet监控端口", "url": "/portInfo/list", "cls": "bg-arielle-smile", **box(ports)},
        {"heading": "服务接口", "sub": "监控主机/服务器", "url": "/heathMonitor/list", "cls": "bg-strong-bliss", **box(heaths)},
        {"heading": "主机", "sub": "主机/服务器监控", "url": "/systemInfo/systemInfoList", "cls": "bg-happy-itmeo", **box(hosts)},
        {"heading": "日志监控", "sub": "日志文件监控", "url": "/fileWarnInfo/list", "cls": "bg-mixed-hopes", **box(filewarns)},
    ]

    total_mem = sum(_f(h.get("totalMem")) for h in hosts)
    total_cores = sum(int(_f(h.get("cpuCoreNum"))) for h in hosts)
    total_disk = sum(_f(h.get("totalDisk")) for h in hosts)
    total_tx = sum(_f(h.get("txbyt")) for h in hosts)
    total_rx = sum(_f(h.get("rxbyt")) for h in hosts)

    # 资源占比环图
    res_counts = [
        ("主机", len(hosts)), ("进程", len(apps)), ("DOCKER", len(dockers)), ("数据库", len(dbs)),
        ("PING", len(pings)), ("端口", len(ports)), ("服务接口", len(heaths)), ("日志监控", len(filewarns)),
        ("SNMP", db.count_records("snmpInfo")), ("FTP", db.count_records("ftpInfo")),
    ]
    total_res = sum(c for _, c in res_counts) or 1
    huantu = [{"item": n, "count": c, "percent": round(c / total_res, 4)} for n, c in res_counts if c > 0]

    down_per = [
        {"item": "自定义监控项在线%", "percent": _online_rate("customInfo")},
        {"item": "文件防篡改在线%", "percent": _online_rate("fileSafe")},
        {"item": "数据表在线%", "percent": _online_rate("dbTable")},
        {"item": "SNMP在线%", "percent": _online_rate("snmpInfo")},
        {"item": "FTP在线%", "percent": _online_rate("ftpInfo")},
        {"item": "服务接口在线%", "percent": _online_rate("heathMonitor")},
        {"item": "数据库在线%", "percent": _online_rate("dbInfo")},
    ]

    def hi_avg_lo(key):
        vals = [_f(h.get(key)) for h in hosts] or [0.0]
        return max(vals), round(sum(vals) / len(vals), 2), min(vals)

    tx_hi, tx_avg, tx_lo = hi_avg_lo("txbyt")
    rx_hi, rx_avg, rx_lo = hi_avg_lo("rxbyt")
    data_byte = [
        {"name": "最高", "type": "主机上行传输速率KB/s", "value": tx_hi},
        {"name": "平均", "type": "主机上行传输速率KB/s", "value": tx_avg},
        {"name": "最低", "type": "主机上行传输速率KB/s", "value": tx_lo},
        {"name": "最高", "type": "主机下行传输速率KB/s", "value": rx_hi},
        {"name": "平均", "type": "主机下行传输速率KB/s", "value": rx_avg},
        {"name": "最低", "type": "主机下行传输速率KB/s", "value": rx_lo},
    ]
    l5_hi, l5_avg, l5_lo = hi_avg_lo("fiveLoad")
    l15_hi, l15_avg, l15_lo = hi_avg_lo("fifteenLoad")
    data_load = [
        {"name": "最高", "type": "主机5分钟系统负载", "value": l5_hi},
        {"name": "平均", "type": "主机5分钟系统负载", "value": l5_avg},
        {"name": "最低", "type": "主机5分钟系统负载", "value": l5_lo},
        {"name": "最高", "type": "主机15分钟系统负载", "value": l15_hi},
        {"name": "平均", "type": "主机15分钟系统负载", "value": l15_avg},
        {"name": "最低", "type": "主机15分钟系统负载", "value": l15_lo},
    ]
    cpu_hi, cpu_avg, cpu_lo = hi_avg_lo("cpuPer")
    mem_hi, mem_avg, mem_lo = hi_avg_lo("memPer")
    disk_hi, disk_avg, disk_lo = hi_avg_lo("diskPer")
    data_cpu_mem = [
        {"name": "最高", "type": "主机CPU使用率%", "value": cpu_hi},
        {"name": "平均", "type": "主机CPU使用率%", "value": cpu_avg},
        {"name": "最低", "type": "主机CPU使用率%", "value": cpu_lo},
        {"name": "最高", "type": "主机内存使用率%", "value": mem_hi},
        {"name": "平均", "type": "主机内存使用率%", "value": mem_avg},
        {"name": "最低", "type": "主机内存使用率%", "value": mem_lo},
        {"name": "最高", "type": "磁盘总使用率%", "value": disk_hi},
        {"name": "平均", "type": "磁盘总使用率%", "value": disk_avg},
        {"name": "最低", "type": "磁盘总使用率%", "value": disk_lo},
    ]

    # 最近1小时告警数（业务告警+第三方告警日志）
    import time
    hour_ago = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 3600))
    logs = db.list_records("log")
    warn_count = sum(1 for l in logs if str(l.get("logType")) in ("1", "3") and l.get("createTime", "") >= hour_ago)

    return {
        "boxes": boxes,
        "info": {"totalMem": round(total_mem, 1), "totalCores": total_cores,
                 "totalDisk": round(total_disk, 1), "totalTx": round(total_tx, 1), "totalRx": round(total_rx, 1)},
        "stats": {"warnCount": warn_count, "avgMonitorSec": 120.0, "keepDays": 30,
                  "warnNotify": "未设置" if not db.get_setting("mail_from") else "邮件",
                  "defaultLevel": "信息", "publicDash": "已关闭", "pwdExpire": "2099-11-10"},
        "data1": _pct_buckets(hosts, "memPer", "内存"),
        "data2": _pct_buckets(hosts, "cpuPer", "CPU"),
        "huantu": huantu, "huantuTotal": sum(c for _, c in res_counts),
        "downPer": down_per,
        "dataByte": data_byte, "dataLoad": data_load, "dataCpuMemPer": data_cpu_mem,
        "maxByte": max(tx_hi, rx_hi, 1), "maxLoad": max(l5_hi, l15_hi, 1), "maxPer": max(cpu_hi, mem_hi, disk_hi, 1),
    }

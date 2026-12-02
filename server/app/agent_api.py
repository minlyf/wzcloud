# -*- coding: utf-8 -*-
"""Agent 数据上报 API（协议对齐原版 WZCLOUD agent）。

端点：
  POST /agentGo/minTask          主机核心指标（CPU/内存/负载/网络/连接数/进程数）
  POST /agentGo/minTaskHostExt   主机扩展信息（系统版本/内核/启动时间/网卡/交换内存/CPU型号）
  POST /agentGo/minTaskChild     进程/端口/DOCKER 监控结果
  POST /agentDiskGo/minTask      磁盘分区/磁盘IO/CPU温度/全量进程/异常进程/文件防篡改/登录用户
  POST /shellInfo/agentList      拉取待执行指令
  POST /softInfo/report          软件资产版本清单（nginx/mysql/java 等 9 类）
  POST /shellInfo/shellCallback  指令执行结果回调
  POST /portInfo/agentList       拉取本机端口监控任务
  POST /appInfo/agentList        拉取本机进程监控任务
  POST /fileSafe/agentList       拉取本机文件防篡改任务
  POST /dockerInfo/agentList     拉取本机 DOCKER 监控任务
  POST /fileWarnInfo/agentList   拉取本机日志监控任务

鉴权：JSON 体内 wgToken（与 server 配置一致，默认 wzcloud），或 query 参数 wgToken（md5）。
响应：{"result": "success"} / {"result": "error", "msg": ...}，任务拉取附带数据数组。
"""
import hashlib
import json
import re
import threading
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import db

router = APIRouter()

AGENT_VERSION = "4.0.1-clone"


def _token():
    return db.get_setting("wg_token", "wzcloud")


def _check(data: dict, request: Request) -> bool:
    t = str(data.get("wgToken", ""))
    md5t = hashlib.md5(_token().encode()).hexdigest()
    # 兼容原版协议：JSON 体内可传明文 token 或 md5(token)
    if t and (t == _token() or t.lower() == md5t):
        return True
    q = request.query_params.get("wgToken", "")
    return bool(q) and q.lower() == md5t


def _ok(**kw):
    return JSONResponse({"result": "success", **kw})


def _err(msg="Token is error"):
    return JSONResponse({"result": "error", "msg": msg})


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _host(hostname: str):
    """按 IP 找主机记录（表达式索引直达），不存在则自动注册。"""
    h = db.find_by("systemInfo", "hostname", hostname)
    if h is not None:
        return h
    rid = db.insert_record("systemInfo", {
        "hostname": hostname, "hostName": hostname, "osName": "", "state": "1",
        "cpuPer": 0, "memPer": 0, "diskPer": 0, "cpuCoreNum": 0, "totalMem": 0, "totalDisk": 0,
        "txbyt": 0, "rxbyt": 0, "fiveLoad": 0, "fifteenLoad": 0, "netConnections": 0, "procs": 0,
        "remark": "", "groupId": "", "groupName": "",
    })
    db.insert_record("log", {"summary": f"主机{hostname}的agent首次上线，自动注册", "logType": "4",
                             "detail": "", "createTime": db.now_str()})
    return db.get_record("systemInfo", rid) and {"id": rid, **db.get_record("systemInfo", rid)["data"]}


# ---------------- 终端运行统计（累计在线/离线时长） ----------------
# 账本字段（内部）：_onlineSec/_downSec 累计秒数，_lastTick 上次结算时刻（epoch 秒）。
# 不变式：_onlineSec + _downSec == now - statStartTime，即两项时长之和等于统计跨度。
OFFLINE_TIMEOUT = 300  # 超过该秒数未上报判定离线（与 mark_offline_hosts 一致）


def _num(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _parse_ts(s) -> float:
    """'yyyy-MM-dd HH:mm:ss' → epoch 秒；无法解析返回 0。"""
    try:
        return time.mktime(time.strptime(str(s)[:19], "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return 0.0


def fmt_duration(seconds) -> str:
    """秒 → 中文时长，如 '2天3小时15分钟'；不足 1 分钟显示 '不足1分钟'。"""
    s = max(0, int(_num(seconds)))
    if s < 60:
        return "不足1分钟"
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    out = ""
    if d:
        out += f"{d}天"
    if h:
        out += f"{h}小时"
    if m:
        out += f"{m}分钟"
    return out or "不足1分钟"


def parse_duration(text) -> float:
    """中文时长 → 秒（兼容历史数据 '3小时'/'20小时'/'1天2小时30分钟'）。"""
    s = str(text or "")
    total = 0.0
    for pat, unit in ((r"([\d.]+)\s*天", 86400), (r"([\d.]+)\s*小时", 3600),
                      (r"(?<!不足)([\d.]+)\s*分钟", 60), (r"([\d.]+)\s*秒", 1)):
        for m in re.finditer(pat, s):
            total += _num(m.group(1)) * unit
    return total


def _run_init(hostname: str, now: float) -> dict:
    """首次上线：以当前时刻为统计起点建立账本。"""
    rid = db.insert_record("agentRunState", {
        "hostname": hostname, "hostName": hostname,
        "onlineTime": "不足1分钟", "downTime": "0分钟",
        "lastOnlineTime": db.now_str(), "statStartTime": db.now_str(), "state": "1",
        "_onlineSec": 0, "_downSec": 0, "_lastTick": now,
    })
    return {"id": rid, **db.get_record("agentRunState", rid)["data"]}


def _run_row(hostname: str):
    return db.find_by("agentRunState", "hostname", hostname)


def _run_settle(rec: dict, now: float, online: bool) -> dict:
    """把上次结算点到现在的间隔计入在线或离线时长，返回待写入的字段。

    历史数据（无账本字段）按已有中文时长回填，统计起点缺失时以创建时间兜底。
    """
    start = _parse_ts(rec.get("statStartTime")) or _parse_ts(rec.get("createTime")) or now
    if now < start:
        now = start
    on = _num(rec.get("_onlineSec"), -1)
    down = _num(rec.get("_downSec"), -1)
    if on < 0 or down < 0:
        on = parse_duration(rec.get("onlineTime"))
        down = parse_duration(rec.get("downTime"))
    tick = _num(rec.get("_lastTick"), 0) or start
    delta = max(0.0, now - tick)
    if online:
        on += delta
    else:
        down += delta
    # 自洽校正：两项之和不得超过统计跨度（时钟回拨/历史脏数据兜底）
    span = max(0.0, now - start)
    if on + down > span:
        scale = span / (on + down) if (on + down) > 0 else 0
        on, down = on * scale, down * scale
    return {"_onlineSec": round(on, 3), "_downSec": round(down, 3), "_lastTick": now,
            "onlineTime": fmt_duration(on), "downTime": fmt_duration(down)}


def _split_gap(rec: dict, now: float, last_report: float = 0.0):
    """把上次结算点到现在的间隔按在线/离线拆分（恢复上线时用）。

    以主机最后上报时刻 + OFFLINE_TIMEOUT 为离线起点：
    停机间隙计入离线，其余计入在线，避免恢复时把离线时长误记为在线。
    last_report 须传入本次上报前的旧值（min_task 已刷新库中时间戳）。
    无主机上报信息（演示数据）时全部计入在线。
    """
    tick = _num(rec.get("_lastTick"), 0) or now
    last = _num(last_report)
    if not last:
        h = db.find_by("systemInfo", "hostname", rec.get("hostname", ""))
        last = _num(h.get("_lastReport")) if h else 0.0
    if last and last + OFFLINE_TIMEOUT < now:
        off_start = min(now, max(tick, last + OFFLINE_TIMEOUT))
        return max(0.0, off_start - tick), max(0.0, now - off_start)
    if str(rec.get("state", "1")) == "2":
        # 已判离线但无上报时间戳（演示/历史数据）：间隙全部计离线
        return 0.0, max(0.0, now - tick)
    return max(0.0, now - tick), 0.0


def settle_host_run(hostname: str, now: float = 0.0, online: bool = True) -> dict | None:
    """结算单台主机的运行时长（增量写库，O(1) 索引直达）。"""
    now = now or time.time()
    rec = _run_row(hostname)
    if rec is None:
        return None
    upd = _run_settle(rec, now, online)
    upd["state"] = "1" if online else "2"
    db.update_record("agentRunState", rec["id"], upd)
    return upd


def run_state_view(rec: dict, now: float = 0.0) -> dict:
    """惰性计算显示用时长（纯内存，不写库）——列表/导出读取时调用。

    1000 台规模下避免每次列表访问触发全表 UPDATE（原实现 3.2 秒/次）。
    """
    now = now or time.time()
    online = str(rec.get("state", "1")) == "1"
    vals = _run_settle(rec, now, online)
    out = dict(rec)
    out.update({k: vals[k] for k in ("onlineTime", "downTime", "_onlineSec", "_downSec")})
    return out


def refresh_run_states() -> int:
    """全量结算并写库（仅管理/修复场景使用；常规路径已改增量+惰性）。"""
    now = time.time()
    hosts = {h.get("hostname"): h for h in db.list_records("systemInfo")}
    changed = 0
    for r in db.list_records("agentRunState"):
        hn = r.get("hostname", "")
        h = hosts.get(hn)
        if h is not None and (h.get("_agent") or h.get("agentVer")):
            last = _num(h.get("_lastReport"))
            online = bool(h.get("state") == "1" and last and now - last <= OFFLINE_TIMEOUT)
        else:
            online = str(r.get("state", "")) == "1"
        upd = _run_settle(r, now, online)
        upd["state"] = "1" if online else "2"
        if h is not None:
            if h.get("osName"):
                upd["osName"] = h["osName"]
            if h.get("hostName"):
                upd["hostName"] = h["hostName"]
            for k in ("groupId", "groupName"):
                if h.get(k):
                    upd[k] = h[k]
        db.update_record("agentRunState", r["id"], upd)
        changed += 1
    return changed


def _touch_online(hostname: str, hid: str, host: dict | None = None):
    """agent 上报：增量累加在线时长并刷新最后在线时间（只动本机一条记录）。"""
    now = time.time()
    rec = _run_row(hostname)
    if rec is None:
        _run_init(hostname, now)
        return
    was_online = str((host or {}).get("state", rec.get("state", "1"))) == "1"
    if was_online:
        upd = _run_settle(rec, now, online=True)
    else:
        # 离线后恢复：停机间隙计入离线，避免误记在线（用上报前的旧时间戳）
        on_gap, off_gap = _split_gap(rec, now, _num((host or {}).get("_lastReport")))
        start = _parse_ts(rec.get("statStartTime")) or _parse_ts(rec.get("createTime")) or now
        on = _num(rec.get("_onlineSec"), -1)
        down = _num(rec.get("_downSec"), -1)
        if on < 0 or down < 0:
            on = parse_duration(rec.get("onlineTime"))
            down = parse_duration(rec.get("downTime"))
        on += on_gap
        down += off_gap
        span = max(0.0, now - start)
        if on + down > span:
            scale = span / (on + down) if (on + down) > 0 else 0
            on, down = on * scale, down * scale
        upd = {"_onlineSec": round(on, 3), "_downSec": round(down, 3), "_lastTick": now,
               "onlineTime": fmt_duration(on), "downTime": fmt_duration(down)}
    upd.update({"lastOnlineTime": db.now_str(), "state": "1"})
    db.update_record("agentRunState", rec["id"], upd)


def _warn(hostname: str, summary: str, detail: str = ""):
    db.insert_record("log", {"summary": f"[{hostname}] {summary}", "logType": "1",
                             "detail": detail, "createTime": db.now_str()})


def _recover(hostname: str, summary: str):
    db.insert_record("log", {"summary": f"[{hostname}] {summary}", "logType": "2",
                             "detail": "", "createTime": db.now_str()})


# ---------------- 主机核心指标 ----------------
@router.post("/agentGo/minTask")
async def min_task(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or data.get("hostname") or "").strip()
    if not hostname:
        return _err("bindIp is empty")
    host = _host(hostname)
    cpu = data.get("cpuPercent") or {}
    mem = data.get("virtualMemory") or {}
    load = data.get("load") or {}
    net = data.get("netIOCounters") or {}
    upd = {
        "state": "1",
        "cpuPer": round(_f(cpu.get("cpuPercent", cpu if not isinstance(cpu, dict) else 0)), 1),
        "memPer": round(_f(mem.get("usedPercent")), 1),
        "totalMem": round(_f(mem.get("total")) / 1024 / 1024 / 1024, 1),
        "cpuCoreNum": int(_f(data.get("cpuCoresNum"))),
        "procs": int(_f(data.get("hostProcsNum"))),
        "netConnections": int(_f(data.get("netConnections"))),
        "oneLoad": round(_f(load.get("load1")), 2),
        "fiveLoad": round(_f(load.get("load5")), 2),
        "fifteenLoad": round(_f(load.get("load15")), 2),
        "rxbyt": round(_f(net.get("res_recv_bytes")), 1),
        "txbyt": round(_f(net.get("res_sent_bytes")), 1),
        "rxpck": int(_f(net.get("res_recv_packets"))),
        "txpck": int(_f(net.get("res_sent_packets"))),
        "dropin": int(_f(net.get("res_dropin_packets"))),
        "dropout": int(_f(net.get("res_dropout_packets"))),
        "hostName": data.get("hostName") or host.get("hostName") or hostname,
        "updateTime": db.now_str(),
    }
    upd["_agent"] = "1"
    upd["_lastReport"] = time.time()
    db.update_record("systemInfo", host["id"], upd)
    _touch_online(hostname, host["id"], host)
    # 历史时序入库（内存缓冲，后台批量写 VictoriaMetrics，不阻塞上报）
    try:
        from . import tsdb
        tsdb.record_host(hostname, upd)
    except Exception:
        pass
    return _ok()


# ---------------- 主机扩展信息 ----------------
@router.post("/agentGo/minTaskHostExt")
async def min_task_host_ext(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or "").strip()
    if not hostname:
        return _err("bindIp is empty")
    host = _host(hostname)
    hi = data.get("hostInfo") or {}
    cpu_info = data.get("cpuInfo") or []
    swap = data.get("swapMemoryStat") or {}
    cpu0 = cpu_info[0] if isinstance(cpu_info, list) and cpu_info else {}
    os_name = hi.get("platform", "")
    if hi.get("platformVersion"):
        os_name = f"{os_name} {hi['platformVersion']}".strip()
    upd = {
        "osName": os_name or host.get("osName", ""),
        "kernelArch": hi.get("kernelArch", ""),
        "kernelVersion": hi.get("kernelVersion", ""),
        "bootTime": hi.get("bootTime", ""),
        "uptime": hi.get("uptime", ""),
        "cpuXh": cpu0.get("modelName", ""),
        "cpuMhz": cpu0.get("mhz", 0),
        "netInterfaceName": data.get("netInterface", ""),
        "agentVer": data.get("agentVer", ""),
        "submitSeconds": data.get("submitSeconds", 120),
        "totalSwapMem": round(_f(swap.get("total")) / 1024 / 1024 / 1024, 1),
        "swapMemPer": round(_f(swap.get("usedPercent")), 1),
        "updateTime": db.now_str(),
    }
    db.update_record("systemInfo", host["id"], upd)
    return _ok()


# ---------------- 进程 / 端口 / DOCKER ----------------
@router.post("/agentGo/minTaskChild")
async def min_task_child(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or "").strip()
    host = _host(hostname)
    hid = host["id"]
    now = db.now_str()

    # 进程监控结果：[{id, state, vals:[pid,mem,cpu,startTime,read,write,threads,conns,user,cmdline]}]
    for p in data.get("processList") or []:
        rid = str(p.get("id", ""))
        rec = db.get_record("appInfo", rid)
        if rec is None:
            continue
        vals = p.get("vals") or []

        def gv(i, d=""):
            return vals[i] if len(vals) > i else d
        state = str(p.get("state", "1"))
        old = rec["data"].get("state", "1")
        db.update_record("appInfo", rid, {
            "state": state, "gatherPid": gv(0), "memPer": round(_f(gv(1, 0)), 1),
            "cpuPer": round(_f(gv(2, 0)), 1), "appTimes": gv(3), "readBytes": gv(4, 0),
            "writesBytes": gv(5, 0), "threadsNum": gv(6, 0), "netConnections": gv(7, 0),
            "owner": gv(8), "appCmdLine": gv(9), "hostname": hostname, "hostId": hid,
            "updateTime": now,
        })
        if state == "2" and old == "1":
            _warn(hostname, f"进程【{rec['data'].get('appName', '')}】已离线")
        elif state == "1" and old == "2":
            _recover(hostname, f"进程【{rec['data'].get('appName', '')}】恢复正常")

    # 端口监控结果：[{id, state}]
    for p in data.get("portInfos") or []:
        rid = str(p.get("id", ""))
        rec = db.get_record("portInfo", rid)
        if rec is None:
            continue
        state = str(p.get("state", "1"))
        old = rec["data"].get("state", "1")
        db.update_record("portInfo", rid, {"state": state, "hostname": hostname,
                                           "hostId": hid, "updateTime": now})
        if state == "2" and old == "1":
            _warn(hostname, f"端口【{rec['data'].get('telnetIp', '')}:{rec['data'].get('port', '')}】连接失败")
        elif state == "1" and old == "2":
            _recover(hostname, f"端口【{rec['data'].get('telnetIp', '')}:{rec['data'].get('port', '')}】恢复正常")

    # DOCKER 监控结果
    for d in data.get("dockers") or []:
        rid = str(d.get("id", ""))
        rec = db.get_record("dockerInfo", rid)
        if rec is None:
            continue
        state = str(d.get("state", "1"))
        old = rec["data"].get("state", "1")
        db.update_record("dockerInfo", rid, {
            "state": state, "containerState": d.get("containerState", ""),
            "containerNames": d.get("gatherDockerNames", ""),
            "containerCreateTime": d.get("created", ""), "containerSize": d.get("sizeRootFs", 0),
            "containerPorts": d.get("portStr", ""), "dockerImage": d.get("image", ""),
            "memPer": round(_f(d.get("memToM")), 1), "hostname": hostname, "hostId": hid,
            "updateTime": now,
        })
        if state == "2" and old == "1":
            _warn(hostname, f"DOCKER【{rec['data'].get('dockerName', '')}】已停止")
        elif state == "1" and old == "2":
            _recover(hostname, f"DOCKER【{rec['data'].get('dockerName', '')}】恢复运行")
    return _ok()


# ---------------- 磁盘 / 温度 / 全量进程 / 文件防篡改 ----------------
@router.post("/agentDiskGo/minTask")
async def disk_min_task(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or "").strip()
    host = _host(hostname)
    hid = host["id"]
    now = db.now_str()

    # 磁盘分区
    disks = data.get("diskInfoList") or []
    if disks:
        total = sum(_f(d.get("total")) for d in disks)
        used = sum(_f(d.get("used")) for d in disks)
        disk_per = round(used / total * 100, 1) if total else 0.0
        db.update_record("systemInfo", host["id"], {
            "diskPer": disk_per, "totalDisk": round(total / 1024 / 1024 / 1024, 1),
            "updateTime": now,
        })
        # 分区明细存 settings（主机详情页展示）
        db.set_setting(f"disks_{hostname}", json.dumps(disks, ensure_ascii=False))
        # 历史时序：分区使用率入缓冲
        try:
            from . import tsdb
            tsdb.record_disk(hostname, disks)
        except Exception:
            pass

    # 磁盘IO速率
    io = data.get("diskIo") or {}
    if io:
        db.update_record("systemInfo", host["id"], {
            "diskIoRead": round(_f(io.get("readMbAvg")), 2),
            "diskIoWrite": round(_f(io.get("writeMbAvg")), 2),
        })

    # CPU 温度
    temps = data.get("temperatures") or []
    if temps:
        tmax = max(_f(t.get("temperature")) for t in temps)
        db.update_record("systemInfo", host["id"], {"cpuTemperature": round(tmax, 1)})

    # 全量进程快照（供 AI-LLM / 主机详情）
    pall = data.get("processListAll") or []
    if pall:
        db.set_setting(f"procs_{hostname}", json.dumps(pall[:2000], ensure_ascii=False))

    # 异常进程（CPU 或内存 > 60%）：整表替换该主机的记录
    exc = data.get("processList") or []
    old_exc = db.list_for_host("appExceptionInfo", hostname)
    if old_exc:
        db.delete_records("appExceptionInfo", [r["id"] for r in old_exc])
    for p in exc:
        db.insert_record("appExceptionInfo", {
            "hostname": hostname, "hostId": hid, "appName": p.get("name", ""),
            "gatherPid": p.get("pid", ""), "memPer": round(_f(p.get("memPer")), 1),
            "cpuPer": round(_f(p.get("cpuPer")), 1), "appTimes": p.get("appTimes", ""),
            "readBytes": p.get("readBytes", 0), "writesBytes": p.get("writesBytes", 0),
            "threadsNum": p.get("threadsNum", 0), "netConnections": p.get("netConnections", 0),
            "owner": p.get("user", ""), "state": "1", "createTime": now,
        })

    # 文件防篡改结果
    for fs in data.get("fileSafes") or []:
        rid = str(fs.get("id", ""))
        rec = db.get_record("fileSafe", rid)
        if rec is None:
            continue
        state = str(fs.get("state", "1"))
        old = rec["data"].get("state", "1")
        db.update_record("fileSafe", rid, {
            "state": state, "fileModtime": fs.get("fileModtime", ""),
            "fileSize": fs.get("fileSize", 0), "hostname": hostname, "hostId": hid,
            "updateTime": now,
        })
        if state == "2" and old == "1":
            _warn(hostname, f"文件【{rec['data'].get('fileName', '')}】发生篡改或丢失")
        elif state == "1" and old == "2":
            _recover(hostname, f"文件【{rec['data'].get('fileName', '')}】恢复正常")

    # 登录用户
    users = data.get("hostUsers") or []
    if users:
        db.set_setting(f"users_{hostname}", json.dumps(users, ensure_ascii=False))

    # 监听端口全量 / 防火墙 / GPU / crontab 等快照
    for key, setting in [("portListAll", "ports"), ("fireWallData", "firewall"),
                         ("gpuData", "gpu"), ("crontabData", "crontab"), ("winServices", "winservices")]:
        v = data.get(key)
        if v:
            db.set_setting(f"{setting}_{hostname}", json.dumps(v, ensure_ascii=False)[:200000])
    return _ok()


# ---------------- 任务拉取 ----------------
# 任务索引缓存：任务表只经 UI 低频变更，agent 高频拉取（1000台×5任务/60s）不再全表扫描。
# 失效策略：db 写操作按资源前缀失效 + 30s TTL 兜底（外部直改库也能自愈）。
_task_cache: dict = {}
_task_cache_lock = threading.Lock()
_TASK_TTL = 30.0


def invalidate_task_cache(res: str = ""):
    with _task_cache_lock:
        if not res:
            _task_cache.clear()
        else:
            for k in [k for k in _task_cache if k[0] == res]:
                _task_cache.pop(k, None)
    if res in ("", "shellInfo"):
        with _shell_pending_lock:
            _shell_pending.clear()  # 新指令下发/取消后立即可被 agent 拉取


def _tasks_for(res: str, hostname: str, fields: list[str]):
    key = (res, hostname, tuple(fields))
    now = time.time()
    with _task_cache_lock:
        hit = _task_cache.get(key)
        if hit and now - hit[0] < _TASK_TTL:
            return [dict(x) for x in hit[1]]
    # 索引直达：本机任务 + 未绑定主机任务（全局）+ 多主机逗号列表任务（LIKE 索引扫描）
    rows = {}
    for r in db.list_for_host(res, hostname) + db.list_for_host(res, ""):
        rows[r["id"]] = r
    for r in db.list_like(res, "hostname", f"%,{hostname},%"):
        rows.setdefault(r["id"], r)
    out = []
    for r in rows.values():
        if str(r.get("active", "1")) != "1":
            continue
        hs = str(r.get("hostname", ""))
        if hs and hs != hostname and hostname not in hs.split(","):
            continue
        item = {"id": r["id"]}
        for fd in fields:
            item[fd] = r.get(fd, "")
        out.append(item)
    with _task_cache_lock:
        if len(_task_cache) > 20000:
            _task_cache.clear()
        _task_cache[key] = (now, out)
    return [dict(x) for x in out]


@router.post("/portInfo/agentList")
async def port_agent_list(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or data.get("hostname") or "")
    return _ok(portInfoList=_tasks_for("portInfo", hostname, ["telnetIp", "port", "portType"]))


@router.post("/appInfo/agentList")
async def app_agent_list(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or data.get("hostname") or "")
    return _ok(appInfoList=_tasks_for("appInfo", hostname, ["appType", "appPid", "appName", "customShell"]))


@router.post("/fileSafe/agentList")
async def filesafe_agent_list(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or data.get("hostname") or "")
    return _ok(fileSafeList=_tasks_for("fileSafe", hostname, ["fileName", "filePath", "fileSign", "fileIsDir"]))


@router.post("/dockerInfo/agentList")
async def docker_agent_list(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or data.get("hostname") or "")
    return _ok(dockerInfoList=_tasks_for("dockerInfo", hostname, ["appType", "dockerId", "dockerName"]))


@router.post("/fileWarnInfo/agentList")
async def filewarn_agent_list(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or data.get("hostname") or "")
    return _ok(fileWarnInfoList=_tasks_for("fileWarnInfo", hostname,
                                           ["filePath", "warnChars", "fileNamePrefix", "fileType"]))


# ---------------- 日志监控结果上报 ----------------
@router.post("/agentLogGo/minTask")
async def log_min_task(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or "").strip()
    host = _host(hostname)
    for fw in data.get("fileWarnInfos") or []:
        rid = str(fw.get("fileWarnInfoId") or fw.get("id", ""))
        rec = db.get_record("fileWarnInfo", rid)
        if rec is None:
            continue
        content = str(fw.get("warnContent", ""))
        db.update_record("fileWarnInfo", rid, {
            "warnDatas": content[:2000], "fileSize": fw.get("fileSize", 0),
            "scanLines": fw.get("rowsGatherCount", fw.get("rowsCount", 0)),
            "hostname": hostname, "hostId": host["id"], "updateTime": db.now_str(),
        })
        if content:
            _warn(hostname, f"日志文件【{rec['data'].get('filePath', '')}】命中告警关键字", content[:500])
    return _ok()


# ---------------- 软件资产上报 ----------------
@router.post("/softInfo/report")
async def soft_report(request: Request):
    """agent 软件版本清单上报：每主机整表替换；内容 hash 未变则跳过写库。"""
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or data.get("hostname") or "").strip()
    if not hostname:
        return _err("bindIp is empty")
    items = data.get("softList")
    if not isinstance(items, list):
        return _err("softList is not list")
    items = items[:100]
    host = _host(hostname)
    digest = hashlib.md5(json.dumps(
        [(i.get("name"), i.get("version"), i.get("path")) for i in items]
        + [["__host__", host.get("osName", ""), host.get("groupName", "")]],
        ensure_ascii=False).encode()).hexdigest()
    if db.get_setting("softHash_" + hostname) == digest and db.list_for_host("softInfo", hostname):
        return _ok(count=len(items), unchanged=True)
    old = db.list_for_host("softInfo", hostname)
    if old:
        db.delete_records("softInfo", [r["id"] for r in old])
    for it in items:
        if not isinstance(it, dict):
            continue
        db.insert_record("softInfo", {
            "hostname": hostname, "hostId": host["id"],
            "hostName": host.get("hostName", hostname),
            "name": str(it.get("name", ""))[:64],
            "version": str(it.get("version", ""))[:64],
            "path": str(it.get("path", ""))[:500],
            "source": str(it.get("source", ""))[:32],
            "pid": int(_f(it.get("pid"))),
            "groupName": host.get("groupName", ""), "groupId": host.get("groupId", ""),
            "osName": host.get("osName", ""),
            "updateTime": db.now_str(),
        })
    db.set_setting("softHash_" + hostname, digest)
    return _ok(count=len(items))


# ---------------- 指令下发 ----------------
_shell_pending_lock = threading.Lock()
_shell_pending: dict = {}  # hostname -> (ts, [待下发指令])；1000台广播时只扫一次全表


def _shell_scan_pending(hostname: str) -> list:
    """全表扫描待下发指令（低频：每主机 TTL 内只扫一次）。"""
    out = []
    for r in db.list_records("shellInfo"):
        if str(r.get("state", "1")) != "1":  # 1 正常（2 已取消）
            continue
        if r.get("execInfo") == "已执行" and not r.get("continueDays"):
            continue  # 一次性指令执行完不再下发
        hs = str(r.get("hostnames", ""))
        if hostname and hs and hostname not in hs.split(","):
            continue
        out.append({"id": r["id"], "shell": r.get("shell", ""), "shellName": r.get("shellName", "")})
    return out


@router.post("/shellInfo/agentList")
async def shell_agent_list(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or data.get("hostname") or "")
    now = time.time()
    with _shell_pending_lock:
        hit = _shell_pending.get(hostname)
        if hit and now - hit[0] < _TASK_TTL:
            return _ok(shellInfoList=[])  # TTL 内已下发过，避免重复执行
        pending = _shell_scan_pending(hostname)
        _shell_pending[hostname] = (now, pending)
        if len(_shell_pending) > 20000:
            _shell_pending.clear()
    for t in pending:
        db.update_record("shellInfo", t["id"], {"execInfo": "下发中", "updateTime": db.now_str()})
    return _ok(shellInfoList=pending)


@router.post("/shellInfo/shellCallback")
async def shell_callback(request: Request):
    data = await request.json()
    if not _check(data, request):
        return _err()
    hostname = str(data.get("bindIp") or "")
    rid = str(data.get("id", ""))
    rec = db.get_record("shellInfo", rid)
    if rec is None:
        return _err("shell not found")
    result = str(data.get("shellResult", ""))
    db.update_record("shellInfo", rid, {
        "execInfo": "已执行",
        "shellResult": result[:5000], "updateTime": db.now_str(),
    })
    db.insert_record("log", {"summary": f"[{hostname}] 指令【{rec['data'].get('shellName', '')}】执行完成",
                             "logType": "4", "detail": result[:500], "createTime": db.now_str()})
    return _ok()


# ---------------- 版本握手 ----------------
@router.post("/license/getServerVersion")
async def server_version(request: Request):
    return _ok(version=AGENT_VERSION, license="personal")


def mark_offline_hosts(timeout_seconds: int = OFFLINE_TIMEOUT):
    """由后台线程周期调用：超时未上报的主机标记离线并告警。

    只在状态翻转时结算该主机时长（增量）；在线主机的时长由上报增量结算，
    列表读取时惰性计算，不再全表 UPDATE。
    """
    now = time.time()
    for h in db.list_records("systemInfo"):
        if not h.get("agentVer") and not h.get("_agent"):
            continue  # 演示种子主机不做离线判定
        last = h.get("_lastReport", 0)
        if h.get("state") == "1" and last and now - _f(last) > timeout_seconds:
            db.update_record("systemInfo", h["id"], {"state": "2"})
            _warn(h.get("hostname", ""), "主机已离线（agent停止上报）")
            settle_host_run(h.get("hostname", ""), now, online=False)
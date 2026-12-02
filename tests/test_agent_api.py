# -*- coding: utf-8 -*-
"""Agent 上报 API 协议测试（鉴权/上线注册/指标/任务拉取/指令回调/告警恢复/运行时长）。"""
import json
import time

import pytest

from app import db
from app import agent_api
from app.agent_api import fmt_duration, parse_duration, refresh_run_states, mark_offline_hosts

TOKEN = "wzcloud"
IP = "10.99.99.99"


def _post(client, path, payload):
    return client.post(path, json=payload)


def test_agent_token_reject(client):
    r = _post(client, "/agentGo/minTask", {"wgToken": "wrong", "bindIp": IP})
    assert r.json()["result"] == "error"


def test_agent_min_task_registers_host(client):
    r = _post(client, "/agentGo/minTask", {
        "wgToken": TOKEN, "bindIp": IP, "hostname": "pytest-host", "hostName": "pytest-host",
        "cpuCoresNum": 8, "hostProcsNum": 200, "netConnections": 50,
        "cpuPercent": {"cpuPercent": 33.3},
        "virtualMemory": {"total": 16 * 1024 ** 3, "usedPercent": 62.5},
        "load": {"load1": 1.0, "load5": 0.8, "load15": 0.5},
        "netIOCounters": {"res_recv_bytes": 100.5, "res_sent_bytes": 50.2},
    })
    assert r.json()["result"] == "success"
    hosts = [h for h in db.list_records("systemInfo") if h["hostname"] == IP]
    assert hosts, "agent 首次上报应自动注册主机"
    h = hosts[0]
    assert h["cpuPer"] == 33.3 and h["memPer"] == 62.5
    assert h["totalMem"] == 16.0 and h["cpuCoreNum"] == 8
    assert h["fiveLoad"] == 0.8 and h["state"] == "1"
    assert h["rxbyt"] == 100.5


def test_agent_host_ext(client):
    r = _post(client, "/agentGo/minTaskHostExt", {
        "wgToken": TOKEN, "bindIp": IP,
        "hostInfo": {"platform": "openEuler", "platformVersion": "22.03", "kernelArch": "aarch64",
                     "bootTime": "2026-11-01 08:00:00", "uptime": "500小时"},
        "cpuInfo": [{"modelName": "Kunpeng-920", "mhz": 2600}],
        "swapMemoryStat": {"total": 2 * 1024 ** 3, "usedPercent": 10},
        "agentVer": "4.0.1-clone-py", "submitSeconds": 30,
    })
    assert r.json()["result"] == "success"
    h = [x for x in db.list_records("systemInfo") if x["hostname"] == IP][0]
    assert h["osName"] == "openEuler 22.03"
    assert h["cpuXh"] == "Kunpeng-920" and h["agentVer"] == "4.0.1-clone-py"


def test_agent_disk(client):
    r = _post(client, "/agentDiskGo/minTask", {
        "wgToken": TOKEN, "bindIp": IP,
        "diskInfoList": [{"diskname": "/", "total": 100 * 1024 ** 3, "used": 40 * 1024 ** 3, "usedPercent": 40}],
        "diskIo": {"readMbAvg": 1.5, "writeMbAvg": 0.8},
        "temperatures": [{"sensorKey": "coretemp", "temperature": 55}],
        "processList": [{"pid": 999, "name": "hog", "memPer": 80, "cpuPer": 70, "user": "root"}],
        "processListAll": [{"pid": 1, "name": "systemd"}],
    })
    assert r.json()["result"] == "success"
    h = [x for x in db.list_records("systemInfo") if x["hostname"] == IP][0]
    assert h["diskPer"] == 40.0 and h["totalDisk"] == 100.0
    assert h["cpuTemperature"] == 55
    exc = [e for e in db.list_records("appExceptionInfo") if e["hostname"] == IP]
    assert exc and exc[0]["appName"] == "hog"


def test_task_pull_and_port_alarm_recover(client):
    hid = [x for x in db.list_records("systemInfo") if x["hostname"] == IP][0]["id"]
    pid = db.insert_record("portInfo", {"hostname": IP, "hostId": hid, "telnetIp": IP,
                                        "port": "12345", "portType": "TCP", "portName": "pytest-agent端口",
                                        "active": "1", "state": "1", "warnLevel": "WARN"})
    # 任务拉取
    r = _post(client, "/portInfo/agentList", {"wgToken": TOKEN, "bindIp": IP})
    body = r.json()
    assert body["result"] == "success"
    assert any(t["id"] == pid and t["port"] == "12345" for t in body["portInfoList"])
    # 离线 → 告警
    _post(client, "/agentGo/minTaskChild", {"wgToken": TOKEN, "bindIp": IP,
                                            "portInfos": [{"id": pid, "state": "2"}]})
    assert db.get_record("portInfo", pid)["data"]["state"] == "2"
    warns = [l for l in db.list_records("log") if l.get("logType") == "1" and "12345" in l["summary"]]
    assert warns, "端口离线应产生业务告警"
    # 恢复 → 恢复通知
    _post(client, "/agentGo/minTaskChild", {"wgToken": TOKEN, "bindIp": IP,
                                            "portInfos": [{"id": pid, "state": "1"}]})
    recovers = [l for l in db.list_records("log") if l.get("logType") == "2" and "12345" in l["summary"]]
    assert recovers, "端口恢复应产生恢复通知"
    db.delete_records("portInfo", [pid])


def test_shell_dispatch_callback(client):
    sid = db.insert_record("shellInfo", {"hostnames": IP, "shellName": "pytest-agent指令",
                                         "shell": "echo hello", "shellType": "1", "state": "1"})
    r = _post(client, "/shellInfo/agentList", {"wgToken": TOKEN, "bindIp": IP})
    tasks = r.json()["shellInfoList"]
    assert any(t["id"] == sid for t in tasks)
    assert db.get_record("shellInfo", sid)["data"]["execInfo"] == "下发中"
    r2 = _post(client, "/shellInfo/shellCallback", {"wgToken": TOKEN, "bindIp": IP,
                                                    "id": sid, "shellResult": "hello"})
    assert r2.json()["result"] == "success"
    d = db.get_record("shellInfo", sid)["data"]
    assert d["execInfo"] == "已执行" and d["shellResult"] == "hello"
    # 一次性指令不再重复下发
    r3 = _post(client, "/shellInfo/agentList", {"wgToken": TOKEN, "bindIp": IP})
    assert not any(t["id"] == sid for t in r3.json()["shellInfoList"])
    db.delete_records("shellInfo", [sid])


def test_filewarn_report(client):
    fid = db.insert_record("fileWarnInfo", {"hostname": IP, "filePath": "/var/log/app.log",
                                            "warnChars": "error", "active": "1"})
    r = _post(client, "/agentLogGo/minTask", {"wgToken": TOKEN, "bindIp": IP,
                                              "fileWarnInfos": [{"fileWarnInfoId": fid,
                                                                 "warnContent": "ERROR boom", "fileSize": 1024,
                                                                 "rowsGatherCount": 10}]})
    assert r.json()["result"] == "success"
    d = db.get_record("fileWarnInfo", fid)["data"]
    assert "ERROR boom" in d["warnDatas"]
    db.delete_records("fileWarnInfo", [fid])


def test_agent_runstate_online(client):
    rows = [r for r in db.list_records("agentRunState") if r["hostname"] == IP]
    assert rows and rows[0]["state"] == "1"


# ---------- 累计在线/离线时长与统计开始时间自洽 ----------

def _run(hostname):
    rows = [r for r in db.list_records("agentRunState") if r["hostname"] == hostname]
    return rows[0] if rows else None


def _span(rec):
    return time.time() - time.mktime(time.strptime(rec["statStartTime"], "%Y-%m-%d %H:%M:%S"))


def test_runstate_duration_fresh_host(client):
    """新主机首次上报即建立统计起点，时长从 0 开始累加而非恒为 0小时。"""
    ip = "10.99.99.101"
    r = _post(client, "/agentGo/minTask", {"wgToken": TOKEN, "bindIp": ip})
    assert r.json()["result"] == "success"
    rec = _run(ip)
    assert rec and rec["statStartTime"] and rec["_lastTick"] > 0
    assert rec["_onlineSec"] >= 0 and rec["_downSec"] >= 0
    assert rec["onlineTime"] != "0小时", "在线时长不应再是写死的 0小时"
    db.delete_records("agentRunState", [rec["id"]])
    db.delete_records("systemInfo", [h["id"] for h in db.list_records("systemInfo") if h["hostname"] == ip])


def test_runstate_online_accumulates(client):
    """连续上报按经过时间累加在线时长，离线时长保持 0，且两项之和等于统计跨度。"""
    ip = "10.99.99.102"
    _post(client, "/agentGo/minTask", {"wgToken": TOKEN, "bindIp": ip})
    rec = _run(ip)
    # 模拟 2 小时前开始统计（上次结算点前移）
    db.update_record("agentRunState", rec["id"], {
        "_lastTick": time.time() - 7200, "_onlineSec": 0, "_downSec": 0,
        "statStartTime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 7200))})
    _post(client, "/agentGo/minTask", {"wgToken": TOKEN, "bindIp": ip})
    rec = _run(ip)
    assert 7100 <= rec["_onlineSec"] <= 7300
    assert rec["_downSec"] < 5
    assert "2小时" in rec["onlineTime"]
    assert abs(rec["_onlineSec"] + rec["_downSec"] - _span(rec)) < 5
    db.delete_records("agentRunState", [rec["id"]])
    db.delete_records("systemInfo", [h["id"] for h in db.list_records("systemInfo") if h["hostname"] == ip])


def test_runstate_offline_accumulates(client):
    """agent 停止上报超时后标记离线，离线时长按经过时间累加。"""
    ip = "10.99.99.103"
    _post(client, "/agentGo/minTask", {"wgToken": TOKEN, "bindIp": ip})
    host = [h for h in db.list_records("systemInfo") if h["hostname"] == ip][0]
    rec = _run(ip)
    old = time.time() - 3600
    db.update_record("systemInfo", host["id"], {"_lastReport": old})
    db.update_record("agentRunState", rec["id"], {
        "_lastTick": old, "_onlineSec": 600, "_downSec": 0,
        "statStartTime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(old - 600))})
    mark_offline_hosts(300)
    host = [h for h in db.list_records("systemInfo") if h["hostname"] == ip][0]
    rec = _run(ip)
    assert host["state"] == "2" and rec["state"] == "2"
    assert 3500 <= rec["_downSec"] <= 3700
    assert "1小时" in rec["downTime"]
    assert abs(rec["_onlineSec"] + rec["_downSec"] - _span(rec)) < 5
    db.delete_records("agentRunState", [rec["id"]])
    db.delete_records("systemInfo", [host["id"]])


def test_runstate_legacy_record_backfill(client):
    """历史数据（无账本字段、时长写死 0小时）按统计开始时间重新结算。"""
    ip = "10.99.99.104"
    start = time.time() - 86400
    rid = db.insert_record("agentRunState", {
        "hostname": ip, "hostName": ip, "onlineTime": "0小时", "downTime": "0小时",
        "lastOnlineTime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start)),
        "statStartTime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(start)), "state": "1"})
    refresh_run_states()
    rec = db.get_record("agentRunState", rid)["data"]
    assert rec["_onlineSec"] + rec["_downSec"] > 86000, "一天前的统计起点应结算出约 24 小时"
    assert abs(rec["_onlineSec"] + rec["_downSec"] - (time.time() - start)) < 5
    assert "1天" in rec["onlineTime"]
    db.delete_records("agentRunState", [rid])


def test_duration_format_parse_roundtrip():
    assert fmt_duration(0) == "不足1分钟"
    assert fmt_duration(59) == "不足1分钟"
    assert fmt_duration(60) == "1分钟"
    assert fmt_duration(3600) == "1小时"
    assert fmt_duration(90000) == "1天1小时"
    assert parse_duration("3小时") == 10800
    assert parse_duration("1天2小时30分钟") == 86400 + 7200 + 1800
    assert parse_duration("不足1分钟") == 0
    for sec in (0, 61, 3661, 90061, 86400 * 30):
        assert abs(parse_duration(fmt_duration(sec)) - sec) < 60

# ---------- 1000 台规模改造：索引直达 / 增量结算 / 离线恢复 ----------

def test_indexed_lookup():
    """find_by/list_for_host 走表达式索引，结果与全表过滤一致。"""
    ip = "10.77.77.77"
    rid = db.insert_record("systemInfo", {"hostname": ip, "hostName": "idx-test", "state": "1"})
    try:
        h = db.find_by("systemInfo", "hostname", ip)
        assert h and h["id"] == rid
        assert db.find_by("systemInfo", "hostname", "10.77.77.78") is None
        rows = db.list_for_host("systemInfo", ip)
        assert len(rows) == 1 and rows[0]["id"] == rid
    finally:
        db.delete_records("systemInfo", [rid])


def test_task_cache_invalidation(client):
    """任务拉取缓存：新增任务后立即可见（db 写操作触发失效）。"""
    ip = "10.77.77.80"
    r1 = _post(client, "/portInfo/agentList", {"wgToken": TOKEN, "bindIp": ip})
    assert r1.json()["portInfoList"] == []
    pid = db.insert_record("portInfo", {"hostname": ip, "port": 8080, "telnetIp": ip,
                                        "portName": "cache-test", "active": "1"})
    try:
        r2 = _post(client, "/portInfo/agentList", {"wgToken": TOKEN, "bindIp": ip})
        assert any(t["id"] == pid for t in r2.json()["portInfoList"]), "缓存未随写入失效"
        # 多主机逗号列表也能命中
        pid2 = db.insert_record("portInfo", {"hostname": f"10.0.0.1,{ip},10.0.0.2",
                                             "port": 9090, "telnetIp": ip, "active": "1"})
        r3 = _post(client, "/portInfo/agentList", {"wgToken": TOKEN, "bindIp": ip})
        assert any(t["id"] == pid2 for t in r3.json()["portInfoList"])
        db.delete_records("portInfo", [pid2])
    finally:
        db.delete_records("portInfo", [pid])


def test_runstate_recovery_gap_to_offline(client):
    """离线后恢复上报：停机间隙计入离线而非在线。"""
    ip = "10.77.77.81"
    _post(client, "/agentGo/minTask", {"wgToken": TOKEN, "bindIp": ip})
    host = [h for h in db.list_records("systemInfo") if h["hostname"] == ip][0]
    rec = _run(ip)
    now = time.time()
    # 模拟：1 小时前最后上报，账本结算到 1 小时前，主机已被标记离线
    db.update_record("systemInfo", host["id"], {"_lastReport": now - 3600, "state": "2"})
    db.update_record("agentRunState", rec["id"], {
        "_lastTick": now - 3600, "_onlineSec": 600, "_downSec": 0, "state": "2",
        "statStartTime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 4200))})
    # 恢复上报（直接调 handler，保留旧主机 state=2 供 _touch_online 判定恢复场景）
    import asyncio
    from fastapi import Request as _Req
    scope = {"type": "http", "method": "POST", "path": "/agentGo/minTask", "query_string": b"", "headers": []}
    req = _Req(scope)
    payload = {"wgToken": TOKEN, "bindIp": ip}

    async def _recv():
        return {"type": "http.request", "body": json.dumps(payload).encode(), "more_body": False}

    req._receive = _recv
    asyncio.new_event_loop().run_until_complete(agent_api.min_task(req))
    rec = _run(ip)
    assert rec["state"] == "1"
    # 3600s 间隙中：300s 宽限计在线，3300s 计离线
    assert 3200 <= rec["_downSec"] <= 3400, f"离线间隙未正确计入: {rec['_downSec']}"
    assert 800 <= rec["_onlineSec"] <= 1000
    db.delete_records("agentRunState", [rec["id"]])
    db.delete_records("systemInfo", [host["id"]])


def test_runstate_lazy_view_no_write(client):
    """列表惰性计算：显示值自洽但不写库（_lastTick 不变）。"""
    from app.agent_api import run_state_view
    ip = "10.77.77.82"
    now = time.time()
    rid = db.insert_record("agentRunState", {
        "hostname": ip, "hostName": ip, "state": "1",
        "onlineTime": "1小时", "downTime": "0分钟",
        "statStartTime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - 3600)),
        "lastOnlineTime": db.now_str(), "_onlineSec": 3600, "_downSec": 0, "_lastTick": now - 1800})
    try:
        before = db.get_record("agentRunState", rid)["data"]
        view = run_state_view(before, now + 1800)  # 模拟 30 分钟后读取列表
        assert view["_onlineSec"] >= 5300  # 3600 + 1800 惰性累加
        assert "1小时3" in view["onlineTime"] or "1小时2" in view["onlineTime"]
        after = db.get_record("agentRunState", rid)["data"]
        assert after["_lastTick"] == before["_lastTick"], "惰性计算不应写库"
    finally:
        db.delete_records("agentRunState", [rid])


# ---------- 软件资产上报 ----------

def test_soft_report(client):
    """/softInfo/report：鉴权、入库、整表替换、hash 去抖。"""
    ip = "10.77.88.10"
    r = _post(client, "/softInfo/report", {"wgToken": "bad", "bindIp": ip, "softList": []})
    assert r.json()["result"] == "error"
    r1 = _post(client, "/softInfo/report", {"wgToken": TOKEN, "bindIp": ip, "softList": [
        {"name": "nginx", "version": "1.24.0", "path": "/usr/local/nginx", "source": "进程", "pid": 100},
        {"name": "java", "version": "21.0.8", "path": "C://java", "source": "PATH命令", "pid": 0},
    ]})
    assert r1.json()["result"] == "success" and r1.json()["count"] == 2
    rows = db.list_for_host("softInfo", ip)
    assert {r["name"] for r in rows} == {"nginx", "java"}
    assert rows[0]["hostName"]
    # 相同内容再报：hash 未变，跳过写库
    r2 = _post(client, "/softInfo/report", {"wgToken": TOKEN, "bindIp": ip, "softList": [
        {"name": "nginx", "version": "1.24.0", "path": "/usr/local/nginx", "source": "进程", "pid": 100},
        {"name": "java", "version": "21.0.8", "path": "C://java", "source": "PATH命令", "pid": 0},
    ]})
    assert r2.json().get("unchanged") is True
    # 内容变化：整表替换（升级 nginx 版本）
    _post(client, "/softInfo/report", {"wgToken": TOKEN, "bindIp": ip, "softList": [
        {"name": "nginx", "version": "1.26.1", "path": "/usr/local/nginx", "source": "进程", "pid": 200}]})
    rows = db.list_for_host("softInfo", ip)
    assert len(rows) == 1 and rows[0]["version"] == "1.26.1"
    db.delete_records("softInfo", [x["id"] for x in rows])
    db.delete_records("systemInfo", [h["id"] for h in db.list_records("systemInfo") if h["hostname"] == ip])

# -*- coding: utf-8 -*-
"""历史时序存储：VictoriaMetrics 单机版对接。

设计（1000 台规模关键路径）：
  - agent 上报 → record_host()/record_disk() 只写内存缓冲（微秒级，不阻塞上报）
  - 后台线程每 5s 批量 flush 到 VM /api/v1/import（JSON lines，~1 字节/采样点）
  - VM 不可达时丢弃最旧缓冲（有界内存），平台主功能不受影响（先稳后优）
  - 查询走 /api/v1/query_range（PromQL），大屏趋势/历史曲线使用真实数据

环境变量：
  WG_TSDB_URL   VM 地址，默认 http://127.0.0.1:8428
  WG_TSDB       设为 0 关闭时序写入（测试默认关闭）
"""
import json
import os
import threading
import time
import urllib.request

VM_URL = os.environ.get("WG_TSDB_URL", "http://127.0.0.1:8428").rstrip("/")
ENABLED = os.environ.get("WG_TSDB", "1") != "0"
FLUSH_INTERVAL = 5.0
MAX_BUFFER = 300000  # 有界缓冲：约 1000 台 × 12 指标 × 25 个周期

# 主机核心指标：记录字段 → 时序指标名
HOST_METRICS = {
    "cpuPer": "wzcloud_cpu_percent",
    "memPer": "wzcloud_mem_percent",
    "diskPer": "wzcloud_disk_percent",
    "oneLoad": "wzcloud_load1",
    "fiveLoad": "wzcloud_load5",
    "fifteenLoad": "wzcloud_load15",
    "rxbyt": "wzcloud_net_rx_kbs",
    "txbyt": "wzcloud_net_tx_kbs",
    "netConnections": "wzcloud_net_connections",
    "procs": "wzcloud_procs",
    "diskIoRead": "wzcloud_disk_read_mbs",
    "diskIoWrite": "wzcloud_disk_write_mbs",
    "cpuTemperature": "wzcloud_cpu_temperature",
}

_lock = threading.Lock()
_buffer: list = []
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 内网直连，绕过系统代理
_flusher_started = False
_last_flush_ok = 0.0
_last_error = ""


def _num(v):
    try:
        f = float(v)
        return f if f == f else None  # 排除 NaN
    except (TypeError, ValueError):
        return None


def _push(metric: str, hostname: str, value, ts_ms: int, extra: dict | None = None):
    labels = {"__name__": metric, "hostname": hostname}
    if extra:
        labels.update(extra)
    _buffer.append({"metric": labels, "values": [float(value)], "timestamps": [ts_ms]})


def record_host(hostname: str, upd: dict, ts: float | None = None):
    """主机核心指标入缓冲（minTask 上报钩子）。"""
    if not ENABLED or not hostname:
        return
    ts_ms = int((ts or time.time()) * 1000)
    with _lock:
        for field, metric in HOST_METRICS.items():
            v = _num(upd.get(field))
            if v is not None:
                _push(metric, hostname, v, ts_ms)
        _trim()


def record_disk(hostname: str, disks: list, io: dict | None = None, ts: float | None = None):
    """磁盘分区使用率入缓冲（disk minTask 上报钩子）。"""
    if not ENABLED or not hostname:
        return
    ts_ms = int((ts or time.time()) * 1000)
    with _lock:
        for d in disks or []:
            name = str(d.get("diskname") or d.get("name") or "")
            v = _num(d.get("usedPercent"))
            if name and v is not None:
                _push("wzcloud_disk_part_percent", hostname, v, ts_ms, {"disk": name})
        _trim()


def _trim():
    if len(_buffer) > MAX_BUFFER:
        del _buffer[:len(_buffer) - MAX_BUFFER]


def flush() -> int:
    """把缓冲批量写入 VM；返回写入点数。失败保留缓冲（有界）。"""
    global _last_flush_ok, _last_error
    with _lock:
        if not _buffer:
            return 0
        batch = _buffer[:]
        _buffer.clear()
    body = "\n".join(json.dumps(x, ensure_ascii=False) for x in batch).encode()
    req = urllib.request.Request(VM_URL + "/api/v1/import", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        _opener.open(req, timeout=10).read()
        _last_flush_ok = time.time()
        _last_error = ""
        return len(batch)
    except Exception as e:
        _last_error = str(e)[:200]
        with _lock:
            _buffer[:0] = batch  # 回填重试
            _trim()
        return 0


def start_flusher():
    """启动后台批量写入线程（幂等）。"""
    global _flusher_started
    if _flusher_started or not ENABLED:
        return
    _flusher_started = True

    def _loop():
        while True:
            time.sleep(FLUSH_INTERVAL)
            try:
                flush()
            except Exception:
                pass

    threading.Thread(target=_loop, daemon=True, name="tsdb-flusher").start()


def healthy() -> bool:
    """最近 60s 内 flush 成功过（或缓冲为空且从未失败）。"""
    if _last_flush_ok and time.time() - _last_flush_ok < 60:
        return True
    return not _last_error and not _buffer


def query_range(promql: str, start: float, end: float, step: float) -> list:
    """PromQL 区间查询 → [{"metric": {...}, "values": [[ts, "v"], ...]}]；失败返回 []。"""
    from urllib.parse import urlencode
    qs = urlencode({"query": promql, "start": f"{start:.0f}", "end": f"{end:.0f}", "step": f"{step:.0f}"})
    try:
        r = _opener.open(VM_URL + "/api/v1/query_range?" + qs, timeout=5)
        d = json.loads(r.read())
        if d.get("status") == "success":
            return d.get("data", {}).get("result", [])
    except Exception:
        pass
    return []


def avg_series(metric: str, minutes: int = 10, points: int = 10, hostname: str = ""):
    """大屏趋势：近 N 分钟全网（或单主机）均值序列 → (times, values)；无数据返回 ([], [])。"""
    if not ENABLED:
        return [], []
    now = time.time()
    step = max(1, int(minutes * 60 / max(1, points - 1)))
    sel = f'{metric}{{hostname="{hostname}"}}' if hostname else metric
    res = query_range(f"avg({sel})", now - minutes * 60, now, step)
    if not res or not res[0].get("values"):
        return [], []
    vals = res[0]["values"][-points:]
    times = [time.strftime("%H:%M", time.localtime(float(t))) for t, _ in vals]
    values = [round(float(v), 2) if v not in ("NaN", None) else 0.0 for _, v in vals]
    return times, values


def host_history(hostname: str, metric: str, minutes: int = 60, points: int = 60):
    """单主机历史曲线（/metrics/history API 用）。"""
    now = time.time()
    step = max(1, int(minutes * 60 / max(1, points)))
    res = query_range(f'{metric}{{hostname="{hostname}"}}', now - minutes * 60, now, step)
    if not res:
        return [], []
    vals = res[0]["values"]
    return [float(t) for t, _ in vals], [float(v) if v not in ("NaN", None) else None for _, v in vals]


def stats() -> dict:
    return {"enabled": ENABLED, "vm_url": VM_URL, "buffered": len(_buffer),
            "healthy": healthy(), "last_flush_ok": _last_flush_ok, "last_error": _last_error}

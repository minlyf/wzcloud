# -*- coding: utf-8 -*-
"""wzcloud-clone 跨平台采集 Agent（Linux / Windows 全系统通用）。

单文件 Python 实现，依赖 psutil，协议与原版 WZCLOUD agent 对齐：
  - /agentGo/minTask          主机核心指标（CPU/内存/负载/网络速率/连接数/进程数）
  - /agentGo/minTaskHostExt   系统版本/内核/启动时间/CPU型号/交换内存
  - /agentGo/minTaskChild     进程/端口/DOCKER 监控结果
  - /agentDiskGo/minTask      磁盘分区/IO/CPU温度/全量进程/异常进程/文件防篡改
  - /agentLogGo/minTask       日志文件关键字扫描结果
  - /shellInfo/agentList + /shellInfo/shellCallback   指令下发与执行回调
  - /{portInfo|appInfo|fileSafe|dockerInfo|fileWarnInfo}/agentList  任务拉取

兼容系统：
  Linux  内核 2.6+（CentOS 6+/RHEL/Ubuntu/Debian/openEuler/麒麟/统信 等，x86_64/aarch64）
  Windows 7 / 8 / 10 / 11 / Server 2008R2 ~ 2025（Python 3.8+ 与 psutil 支持的全部版本）

用法：python wzcloud_agent.py [--config config/application.properties] [--once]
"""
import argparse
import hashlib
import json
import logging
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

try:
    import psutil
except ImportError:
    print("缺少依赖 psutil，请先执行: python -m pip install psutil")
    sys.exit(1)

AGENT_VER = "v4.0.1"  # 原版 server 按字符串比较版本，须与 server 版本一致（v4.0.1）
IS_WIN = platform.system() == "Windows"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def run_cmd(cmd, timeout=20, text=True):
    """subprocess.run 的 Python 3.6 兼容封装。

    capture_output/text 是 3.7+ 参数，CentOS 7 自带 Python 3.6.8 不支持，
    统一用 stdout/stderr=PIPE + universal_newlines 实现等价行为。
    返回 CompletedProcess（含 returncode/stdout/stderr）。
    """
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=text, timeout=timeout)


# ---------------- 配置 ----------------
def load_config(path):
    cfg = {
        "serverUrl": "http://127.0.0.1:9998", "bindIp": "", "wgToken": "wzcloud",
        "tokenMd5": "yes",
        "submitSeconds": "30", "hostAttachSeconds": "60", "diskSeconds": "120",
        "shellGetSeconds": "30", "shellToRun": "yes", "exceptionProcess": "yes",
        "gatherAllProcess": "yes", "netInterface": "", "logCheckSeconds": "120",
        "gatherGpuCmd": "nvidia-smi", "logDays": "30",
        "softwareScan": "yes", "softwareSeconds": "3600",
    }
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    return cfg


def local_ip():
    """取本机对外 IP（与原版 agent 一致：UDP connect 探测，不真正发包）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


# ---------------- 日志 ----------------
def setup_logger(days):
    log_dir = os.path.join(BASE_DIR, "log")
    os.makedirs(log_dir, exist_ok=True)
    # 清理过期日志
    cutoff = time.time() - int(days or 30) * 86400
    for fn in os.listdir(log_dir):
        fp = os.path.join(log_dir, fn)
        if os.path.isfile(fp) and os.path.getmtime(fp) < cutoff:
            try:
                os.remove(fp)
            except OSError:
                pass
    lg = logging.getLogger("agent")
    lg.setLevel(logging.INFO)
    fh = logging.FileHandler(os.path.join(log_dir, time.strftime("agent-%Y-%m-%d.log")), encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    lg.addHandler(fh)
    lg.addHandler(sh)
    return lg


# ---------------- HTTP ----------------
class Client:
    def __init__(self, cfg, log):
        self.base = cfg["serverUrl"].rstrip("/")
        # 不走系统代理（localhost/内网直连，避免代理返回 502）
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        # 原版 WZCLOUD server 校验的是 md5(wgToken)；复刻版兼容明文。
        # tokenMd5=yes（默认）时发送 md5，两种 server 均可通过。
        self.token = cfg["wgToken"]
        if cfg.get("tokenMd5", "yes") == "yes":
            self.token = hashlib.md5(self.token.encode("utf-8")).hexdigest()
        self.bind_ip = cfg["bindIp"] or local_ip()
        self.host_name = socket.gethostname()
        self.log = log
        self.is_clone = None  # None 未探测 / True 复刻版 / False 原版

    def post(self, path, payload, timeout=15):
        payload = dict(payload)
        payload.setdefault("wgToken", self.token)
        payload.setdefault("bindIp", self.bind_ip)
        payload.setdefault("hostname", self.host_name)
        payload.setdefault("hostName", self.host_name)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with self._opener.open(req, timeout=timeout) as r:
                text = r.read().decode("utf-8", "replace")
                return json.loads(text) if text.strip() else {}
        except (urllib.error.URLError, OSError, ValueError) as e:
            self.log.warning("POST %s 失败: %s", path, e)
            return None

    def detect_server(self):
        """探测 server 类型：复刻版返回 JSON {result:success,...}；原版返回纯文本 v4.0.1。"""
        try:
            body = json.dumps({"wgToken": self.token}).encode("utf-8")
            req = urllib.request.Request(self.base + "/license/getServerVersion", data=body,
                                         headers={"Content-Type": "application/json"})
            with self._opener.open(req, timeout=10) as r:
                text = r.read().decode("utf-8", "replace").strip()
            try:
                self.is_clone = isinstance(json.loads(text), dict)
            except ValueError:
                self.is_clone = False
        except (urllib.error.URLError, OSError) as e:
            self.log.warning("server 类型探测失败（稍后重试）: %s", e)
            self.is_clone = None
        if self.is_clone is not None:
            self.log.info("server 类型: %s", "复刻版(wzcloud-clone)" if self.is_clone else "原版 WZCLOUD")
        return self.is_clone

    @staticmethod
    def as_map(items, key="id"):
        """原版协议集合字段为 {id: obj} map；复刻版为数组。按 server 类型转换。"""
        return {str(it.get(key, i)): it for i, it in enumerate(items)}


# ---------------- 采集 ----------------
def cpu_percent():
    return psutil.cpu_percent(interval=1)


def net_rates(prev, interval, interfaces):
    """返回 (每秒速率 dict, 当前计数器)。速率单位 KB/s，与原版一致。"""
    cur = psutil.net_io_counters(pernic=True)
    names = [n for n in cur if not interfaces or n in interfaces]
    if not interfaces:  # 未指定网卡时排除回环
        names = [n for n in names if not n.lower().startswith(("lo", "loopback"))]
    agg = {k: sum(getattr(cur[n], k) for n in names)
           for k in ("bytes_recv", "bytes_sent", "packets_recv", "packets_sent", "dropin", "dropout")}
    out = {"res_recv_bytes": 0.0, "res_sent_bytes": 0.0, "res_recv_packets": 0,
           "res_sent_packets": 0, "res_dropin_packets": 0, "res_dropout_packets": 0}
    if prev and interval > 0:
        p = prev[0]
        out = {
            "res_recv_bytes": round(max(0, agg["bytes_recv"] - p["bytes_recv"]) / interval / 1024, 1),
            "res_sent_bytes": round(max(0, agg["bytes_sent"] - p["bytes_sent"]) / interval / 1024, 1),
            "res_recv_packets": int(max(0, agg["packets_recv"] - p["packets_recv"]) / interval),
            "res_sent_packets": int(max(0, agg["packets_sent"] - p["packets_sent"]) / interval),
            "res_dropin_packets": agg["dropin"], "res_dropout_packets": agg["dropout"],
        }
    return out, (agg, time.time())


def sys_load():
    """Linux 取 loadavg；Windows 无 loadavg，用 CPU 队列近似（就绪线程数/核数）。"""
    if hasattr(os, "getloadavg"):
        l1, l5, l15 = os.getloadavg()
        return {"load1": round(l1, 2), "load5": round(l5, 2), "load15": round(l15, 2)}
    cores = psutil.cpu_count() or 1
    approx = round(cpu_percent() / 100.0 * cores, 2)
    return {"load1": approx, "load5": approx, "load15": approx}


def net_connections_count():
    try:
        return len(psutil.net_connections(kind="inet"))
    except (psutil.AccessDenied, PermissionError):
        # Windows 非管理员 / 部分 Linux 受限环境：退化为命令行统计
        try:
            if IS_WIN:
                out = run_cmd(["netstat", "-an"], timeout=20).stdout
                return len([l for l in out.splitlines() if "ESTABLISHED" in l or "LISTENING" in l])
            out = run_cmd(["ss", "-ant"], timeout=20).stdout
            return max(0, len(out.splitlines()) - 1)
        except Exception:
            return 0


def host_info():
    """原版协议：bootTime 毫秒时间戳、uptime 秒数、platform 为系统名（Windows/openEuler 等）。"""
    uname = platform.uname()
    boot = psutil.boot_time()
    hi = {
        "platform": platform.system(),
        "platformFamily": "",
        "platformVersion": platform.release(),
        "kernelVersion": uname.release,
        "kernelArch": uname.machine,
        "bootTime": int(boot * 1000),
        "uptime": int(time.time() - boot),
    }
    if not IS_WIN:
        try:
            with open("/etc/os-release", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("PRETTY_NAME="):
                        hi["platform"] = line.split("=", 1)[1].strip().strip('"')
                        break
        except OSError:
            pass
    return hi


def cpu_info():
    freq = psutil.cpu_freq()
    name = platform.processor() or platform.machine()
    if not IS_WIN:
        try:
            with open("/proc/cpuinfo", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("model name"):
                        name = line.split(":", 1)[1].strip()
                        break
        except OSError:
            pass
    return [{"modelName": name, "cores": psutil.cpu_count(logical=True),
             "mhz": round(freq.current, 0) if freq else 0,
             "physicalId": "0", "family": "", "vendorId": ""}]


def disk_list():
    out = []
    for p in psutil.disk_partitions(all=False):
        if IS_WIN and "cdrom" in p.opts:
            continue
        if not IS_WIN and (p.mountpoint.startswith(("/snap", "/var/lib/docker", "/run"))
                           or p.fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay")):
            continue
        try:
            u = psutil.disk_usage(p.mountpoint)
        except (PermissionError, OSError):
            continue
        out.append({"diskname": p.mountpoint, "fstype": p.fstype, "total": u.total,
                    "used": u.used, "free": u.free, "usedPercent": u.percent})
    return out


def disk_io_rates(prev, interval):
    try:
        cur = psutil.disk_io_counters()
    except (RuntimeError, OSError):
        return {}, None
    if cur is None:
        return {}, None
    now = time.time()
    out = {}
    if prev and interval > 0:
        p, pt = prev
        dt = now - pt
        if dt > 0:
            out = {"readMbAvg": round(max(0, cur.read_bytes - p.read_bytes) / dt / 1024 / 1024, 2),
                   "writeMbAvg": round(max(0, cur.write_bytes - p.write_bytes) / dt / 1024 / 1024, 2),
                   "readCountAvg": round(max(0, cur.read_count - p.read_count) / dt, 1),
                   "writeCountAvg": round(max(0, cur.write_count - p.write_count) / dt, 1)}
    return out, (cur, now)


def temperatures():
    out = []
    fn = getattr(psutil, "sensors_temperatures", None)
    if fn:
        try:
            for chip, entries in (fn() or {}).items():
                for e in entries:
                    if e.current:
                        out.append({"sensorKey": f"{chip}:{e.label or 'temp'}",
                                    "temperature": e.current, "sensorHigh": e.high or 0,
                                    "sensorCritical": e.critical or 0})
        except (OSError, AttributeError):
            pass
    return out


def _proc_detail(p):
    """单个进程详情（异常进程 / 全量进程共用）。"""
    try:
        with p.oneshot():
            mem = p.memory_percent()
            cpu = p.cpu_percent(interval=None)
            try:
                io = p.io_counters()
                rb, wb = io.read_bytes, io.write_bytes
            except (psutil.AccessDenied, AttributeError, OSError):
                rb = wb = 0
            try:
                threads = p.num_threads()
            except (psutil.AccessDenied, OSError):
                threads = 0
            try:
                conns = len(p.net_connections(kind="inet"))
            except (psutil.AccessDenied, AttributeError, OSError):
                conns = 0
            try:
                user = p.username()
            except (psutil.AccessDenied, OSError):
                user = ""
            try:
                start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.create_time()))
            except (psutil.AccessDenied, OSError):
                start = ""
            return {"pid": p.pid, "name": p.name(), "memPer": round(mem, 1),
                    "cpuPer": round(cpu, 1), "readBytes": rb, "writesBytes": wb,
                    "threadsNum": threads, "netConnections": conns, "user": user,
                    "appTimes": start}
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return None


def all_processes(with_exception=True):
    procs, exc = [], []
    for p in psutil.process_iter():
        d = _proc_detail(p)
        if d is None:
            continue
        procs.append(d)
        if with_exception and (d["memPer"] > 60 or d["cpuPer"] > 60):
            exc.append(d)
    return procs, exc


def match_process(task):
    """按 appType 匹配进程：1 PID / 2 PID文件 / 3 命令行关键字或名称。"""
    app_type = str(task.get("appType", "1"))
    key = str(task.get("appPid", "")).strip()
    if app_type == "2":
        try:
            with open(key, encoding="utf-8") as f:
                key = f.read().strip()
        except OSError:
            return None
    try:
        pid = int(key)
        if app_type in ("1", "2"):
            p = psutil.Process(pid)
            return p if p.is_running() else None
    except (ValueError, psutil.NoSuchProcess):
        if app_type in ("1", "2"):
            return None
    # appType=3：命令行关键字 / 进程名
    for p in psutil.process_iter():
        try:
            if key.lower() in p.name().lower():
                return p
            cmdline = " ".join(p.cmdline() or [])
            if key.lower() in cmdline.lower():
                return p
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return None


def process_result(task):
    p = match_process(task)
    if p is None:
        return {"id": task["id"], "state": "2", "vals": []}
    d = _proc_detail(p)
    if d is None:
        return {"id": task["id"], "state": "2", "vals": []}
    try:
        cmdline = " ".join(p.cmdline() or [])[:200]
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        cmdline = ""
    return {"id": task["id"], "state": "1",
            "vals": [d["pid"], d["memPer"], d["cpuPer"], d["appTimes"], d["readBytes"],
                     d["writesBytes"], d["threadsNum"], d["netConnections"], d["user"], cmdline]}


def port_result(task):
    ip = str(task.get("telnetIp", "")).strip()
    port = int(task.get("port", 0) or 0)
    proto = str(task.get("portType", "TCP")).upper()
    if not ip or not port:
        return {"id": task["id"], "state": "2"}
    try:
        if proto == "UDP":
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(3)
            s.sendto(b"\x00", (ip, port))
            try:
                s.recvfrom(1024)
            except socket.timeout:
                pass  # UDP 无响应视为可达（无 ICMP 拒绝）
            s.close()
            return {"id": task["id"], "state": "1"}
        s = socket.create_connection((ip, port), timeout=3)
        s.close()
        return {"id": task["id"], "state": "1"}
    except OSError:
        return {"id": task["id"], "state": "2"}


def docker_result(task):
    """通过 docker CLI 查询容器（无 docker 环境返回离线）。"""
    key = str(task.get("dockerId") or task.get("dockerName") or "").strip()
    if not key:
        return {"id": task["id"], "state": "2"}
    try:
        out = run_cmd(["docker", "inspect", key], timeout=15)
        if out.returncode != 0:
            return {"id": task["id"], "state": "2"}
        info = json.loads(out.stdout)[0]
        st = info.get("State", {})
        running = st.get("Running", False)
        ports = info.get("HostConfig", {}).get("PortBindings") or {}
        port_str = ",".join(f"{k}->{v[0].get('HostPort', '')}" for k, v in ports.items() if v)
        return {"id": task["id"], "state": "1" if running else "2",
                "containerState": st.get("Status", ""),
                "gatherDockerNames": info.get("Name", "").lstrip("/"),
                "created": info.get("Created", "")[:19].replace("T", " "),
                "sizeRootFs": info.get("SizeRootFs") or 0,
                "image": info.get("Config", {}).get("Image", ""),
                "portStr": port_str, "memToM": 0}
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return {"id": task["id"], "state": "2"}


def filesafe_result(task):
    path = str(task.get("filePath", "")).strip()
    name = str(task.get("fileName", "")).strip()
    full = path if os.path.isabs(path) else os.path.join(path, name)
    if os.path.isdir(full):
        return {"id": task["id"], "state": "1", "fileModtime": "", "fileSize": 0}
    try:
        st = os.stat(full)
        mod = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))
        sign = str(task.get("fileSign", "")).strip().lower()
        if sign:
            md5 = hashlib.md5()
            with open(full, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    md5.update(chunk)
            if md5.hexdigest().lower() != sign:
                return {"id": task["id"], "state": "2", "fileModtime": mod, "fileSize": st.st_size}
        return {"id": task["id"], "state": "1", "fileModtime": mod, "fileSize": st.st_size}
    except OSError:
        return {"id": task["id"], "state": "2", "fileModtime": "", "fileSize": 0}


def scan_logfile(task, offsets):
    """增量扫描日志文件关键字，返回命中行。offsets 记录上次读取位置。"""
    path = str(task.get("filePath", "")).strip()
    chars = [c.strip().lower() for c in str(task.get("warnChars", "")).split(",") if c.strip()]
    prefix = str(task.get("fileNamePrefix", "")).strip()
    ftype = str(task.get("fileType", "")).strip()
    files = []
    if os.path.isdir(path):
        for fn in os.listdir(path):
            if prefix and prefix not in fn:
                continue
            if ftype and ftype != "无后缀" and not fn.endswith(ftype):
                continue
            files.append(os.path.join(path, fn))
    elif os.path.isfile(path):
        files = [path]
    hits, total_lines, total_size = [], 0, 0
    for fp in files:
        try:
            size = os.path.getsize(fp)
            total_size += size
            pos = offsets.get(fp, 0)
            if pos > size:
                pos = 0  # 文件被轮转
            with open(fp, "r", encoding="utf-8", errors="replace") as f:
                f.seek(pos)
                for line in f:
                    total_lines += 1
                    low = line.lower()
                    if any(c in low for c in chars):
                        hits.append(f"{os.path.basename(fp)}: {line.strip()[:300]}")
                offsets[fp] = f.tell()
        except OSError:
            continue
    return {"fileWarnInfoId": task["id"], "warnContent": "\n".join(hits[-50:]),
            "fileSize": total_size, "rowsGatherCount": total_lines}


def gpu_data(cmd):
    if not cmd or cmd == "no":
        return ""
    try:
        out = run_cmd(cmd.split(), timeout=15)
        return out.stdout[:5000] if out.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def run_shell(shell, log):
    """执行下发指令（多条换行），返回合并输出。危险指令拦截与原版一致。"""
    block = ["rm -rf /", "mkfs", ":(){:|:&};:", "format c:", "del /s /q c:\\", "rd/s/q c:\\"]
    low = shell.lower()
    for b in block:
        if b in low:
            return f"指令包含危险字符已被拦截: {b}"
    outputs = []
    for line in shell.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            if IS_WIN:
                r = run_cmd(["cmd", "/c", line], timeout=120, text=False)
            else:
                r = run_cmd(["/bin/sh", "-c", line], timeout=120, text=False)
            out = (r.stdout or b"").decode("utf-8", "replace") + (r.stderr or b"").decode("utf-8", "replace")
            outputs.append(f"$ {line}\n{out.strip()}")
        except subprocess.TimeoutExpired:
            outputs.append(f"$ {line}\n[执行超时120s]")
        except OSError as e:
            outputs.append(f"$ {line}\n[执行失败]{e}")
    return "\n".join(outputs)[:5000]


# ---------------- 主循环 ----------------
class Agent:
    def __init__(self, cfg, log):
        self.cfg = cfg
        self.log = log
        self.cli = Client(cfg, log)
        self.net_prev = None
        self.io_prev = None
        self.last_net_t = 0
        self.log_offsets = {}
        self.tasks = {"appInfoList": [], "portInfoList": [], "dockerInfoList": [],
                      "fileSafeList": [], "fileWarnInfoList": []}
        self._cpu_primed = False

    def prime(self):
        """预热 psutil 的 CPU 采样（首次调用返回 0）。"""
        psutil.cpu_percent(interval=None)
        for p in psutil.process_iter():
            try:
                p.cpu_percent(interval=None)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        self._cpu_primed = True

    # ---- 各周期任务 ----
    def submit_sys(self):
        interval = float(self.cfg["submitSeconds"])
        now = time.time()
        dt = now - self.last_net_t if self.last_net_t else interval
        interfaces = [n.strip() for n in self.cfg["netInterface"].split(",") if n.strip()]
        rates, self.net_prev = net_rates(self.net_prev, dt, interfaces)
        self.last_net_t = now
        vm = psutil.virtual_memory()
        payload = {
            "hostname": socket.gethostname(),
            "hostName": socket.gethostname(),
            "cpuCoresNum": psutil.cpu_count(logical=True),
            "hostProcsNum": len(psutil.pids()),
            "netConnections": net_connections_count(),
            "cpuPercent": {"cpuPercent": cpu_percent()},
            "virtualMemory": {"total": vm.total, "used": vm.used, "usedPercent": vm.percent},
            "load": sys_load(),
            "netIOCounters": rates,
        }
        r = self.cli.post("/agentGo/minTask", payload)
        if r and r.get("result") == "success":
            self.log.info("主机指标上报成功 CPU=%.1f%% MEM=%.1f%%", payload["cpuPercent"]["cpuPercent"], vm.percent)
        return r

    def submit_ext(self):
        sm = psutil.swap_memory()
        self.cli.post("/agentGo/minTaskHostExt", {
            "hostInfo": host_info(), "cpuInfo": cpu_info(),
            "swapMemoryStat": {"total": sm.total, "usedPercent": sm.percent},
            "netInterface": self.cfg["netInterface"],
            "agentVer": AGENT_VER, "submitSeconds": int(self.cfg["submitSeconds"]),
        })

    def submit_software(self):
        """软件资产版本探测上报（编译/安装/绿色目录均扫到；失败静默跳过）。"""
        if self.cfg.get("softwareScan", "yes") != "yes":
            return
        try:
            import soft_inventory
            items = soft_inventory.scan_software()
        except Exception as e:
            self.log.warning("软件资产探测失败: %s", e)
            return
        if items:
            r = self.cli.post("/softInfo/report", {"softList": items})
            if r and r.get("result") == "success":
                self.log.info("软件资产上报: %d 项 %s", len(items),
                              ",".join("%s=%s" % (i["name"], i.get("version") or "?") for i in items[:6]))

    def _coll(self, items, key="id"):
        """集合字段自适应：原版 server 要 {id:obj} map，复刻版要数组。"""
        if self.cli.is_clone is False:
            return self.cli.as_map(items, key)
        return items

    def pull_tasks(self):
        for path, key in [("/appInfo/agentList", "appInfoList"), ("/portInfo/agentList", "portInfoList"),
                          ("/dockerInfo/agentList", "dockerInfoList"), ("/fileSafe/agentList", "fileSafeList"),
                          ("/fileWarnInfo/agentList", "fileWarnInfoList")]:
            r = self.cli.post(path, {})
            if not r:
                continue
            if r.get("result") == "success":  # 复刻版
                self.tasks[key] = r.get(key, [])
            elif str(r.get("code")) == "0":  # 原版 {code:0, data:[...]}
                self.tasks[key] = r.get("data") or []
            elif r.get("code") and "professional" in str(r.get("msg", "")):
                self.tasks[key] = []  # 原版个人版不支持该模块

    def submit_child(self):
        self.pull_tasks()
        procs = [process_result(t) for t in self.tasks["appInfoList"]]
        ports = [port_result(t) for t in self.tasks["portInfoList"]]
        dockers = [docker_result(t) for t in self.tasks["dockerInfoList"]] if self.tasks["dockerInfoList"] else []
        self.cli.post("/agentGo/minTaskChild", {
            "processList": self._coll(procs), "portInfos": self._coll(ports), "dockers": self._coll(dockers)})
        self.log.info("进程/端口/DOCKER 上报: %d/%d/%d", len(procs), len(ports), len(dockers))

    def submit_disk(self):
        io, self.io_prev = disk_io_rates(self.io_prev, float(self.cfg["diskSeconds"]))
        gather_all = self.cfg["gatherAllProcess"] == "yes"
        exc_on = self.cfg["exceptionProcess"] == "yes"
        pall, exc = all_processes(exc_on) if (gather_all or exc_on) else ([], [])
        filesafes = [filesafe_result(t) for t in self.tasks["fileSafeList"]]
        disks = disk_list()
        payload = {
            "diskInfoList": self._coll(disks, "diskname"), "diskIo": io,
            "temperatures": temperatures(),  # 两种 server 均为数组
            "processList": self._coll(exc, "pid"),
            "processListAll": self._coll(pall if gather_all else [], "pid"),
            "fileSafes": self._coll(filesafes),
            "gpuData": gpu_data(self.cfg["gatherGpuCmd"]),
        }
        self.cli.post("/agentDiskGo/minTask", payload)
        self.log.info("磁盘/进程快照上报: 分区%d 全量进程%d 异常%d", len(disks), len(pall), len(exc))

    def submit_logs(self):
        results = [scan_logfile(t, self.log_offsets) for t in self.tasks["fileWarnInfoList"]]
        if results:
            self.cli.post("/agentLogGo/minTask", {"fileWarnInfos": self._coll(results, "fileWarnInfoId")})

    def poll_shell(self):
        if self.cfg["shellToRun"] != "yes":
            return
        r = self.cli.post("/shellInfo/agentList", {})
        if not r:
            return
        if r.get("result") == "success":  # 复刻版
            tasks = r.get("shellInfoList", [])
            id_key, cb_id_key = "id", "id"
        elif str(r.get("code")) == "0":  # 原版：data 为 ShellState 列表
            tasks = r.get("data") or []
            id_key, cb_id_key = "id", "shellStateId"
        else:
            return
        for task in tasks:
            self.log.info("执行下发指令【%s】", task.get("shellName") or task.get("shell", "")[:40])
            result = run_shell(str(task.get("shell", "")), self.log)
            self.cli.post("/shellInfo/shellCallback",
                          {cb_id_key: task[id_key], "id": task[id_key], "shellResult": result})

    def run_forever(self):
        self.log.info("wzcloud-clone agent 启动 ver=%s server=%s bindIp=%s os=%s",
                      AGENT_VER, self.cli.base, self.cli.bind_ip, platform.system())
        while self.cli.detect_server() is None:
            time.sleep(10)
        self.prime()
        self.submit_ext()
        self.pull_tasks()
        timers = {"sys": 0, "child": 0, "disk": 0, "shell": 0, "log": 0, "ext": 0, "soft": 0}
        periods = {
            "sys": float(self.cfg["submitSeconds"]),
            "child": float(self.cfg["hostAttachSeconds"]),
            "disk": float(self.cfg["diskSeconds"]),
            "shell": float(self.cfg["shellGetSeconds"]),
            "log": float(self.cfg["logCheckSeconds"]),
            "ext": 3600,
            "soft": float(self.cfg.get("softwareSeconds", 3600)),
        }
        jobs = {"sys": self.submit_sys, "child": self.submit_child, "disk": self.submit_disk,
                "shell": self.poll_shell, "log": self.submit_logs, "ext": self.submit_ext,
                "soft": self.submit_software}
        while True:
            now = time.time()
            for name, fn in jobs.items():
                if now - timers[name] >= periods[name]:
                    timers[name] = now
                    try:
                        fn()
                    except Exception as e:
                        self.log.error("任务 %s 异常: %s", name, e)
            time.sleep(1)

    def run_once(self):
        """单次全量采集上报（调试用）。"""
        self.cli.detect_server()
        self.prime()
        time.sleep(1)
        self.submit_sys()
        self.submit_ext()
        self.submit_child()
        self.submit_disk()
        self.submit_logs()
        self.submit_software()
        self.poll_shell()


def main():
    ap = argparse.ArgumentParser(description="wzcloud-clone agent (Linux/Windows)")
    ap.add_argument("--config", default=os.path.join(BASE_DIR, "config", "application.properties"))
    ap.add_argument("--once", action="store_true", help="只采集上报一次后退出")
    args = ap.parse_args()
    cfg = load_config(args.config)
    log = setup_logger(cfg.get("logDays", 30))
    agent = Agent(cfg, log)
    if args.once:
        agent.run_once()
    else:
        try:
            agent.run_forever()
        except KeyboardInterrupt:
            log.info("agent 已停止")


if __name__ == "__main__":
    main()
# -*- coding: utf-8 -*-
"""软件资产版本探测：nginx / mysql / sqlserver / java / tomcat / kafka / redis / rabbitmq / rocketmq。

多信号交叉探测（编译安装 / 安装包 / 绿色目录都能扫到）：
  1. 进程视角   运行中进程的可执行路径 + 完整命令行（Tomcat/Kafka/RocketMQ 靠 cmdline 特征识别）
  2. 版本命令   exe 路径或 PATH 命中后执行 -v/--version 解析版本号
  3. 服务注册   Windows 服务 / 注册表（SQL Server 主信号，含实例名与 CurrentVersion）
  4. 包管理登记 rpm -qa / dpkg -l（安装包场景）
  5. 文件系统   常见安装目录 + 特征文件（编译安装无包登记时兜底）
  6. jar manifest  Tomcat catalina.jar、RocketMQ namesrv/broker jar 的 Implementation-Version

原则：全部只读、单项限时、失败静默跳过，绝不影响上报主流程。
一台机器多个实例（多版本 JDK、多套 Tomcat）分别输出记录。
"""
import glob as _glob
import os
import platform
import re
import subprocess
import time

IS_WIN = platform.system() == "Windows"
VER = r"\d+\.\d+(?:\.\d+)?(?:_\d+)?"

# 软件定义：procs 进程名关键字 | cmdline_pat 命令行特征 | bins 版本命令候选
# vcmds 版本参数 | vregex 版本提取正则 | dirs 扫描目录 | markers 目录特征文件 | pkg 包名
SOFTWARE = {
    "nginx": {
        "procs": ["nginx"],
        "bins": ["nginx", "/usr/sbin/nginx", "/usr/local/nginx/sbin/nginx",
                 "/usr/local/openresty/nginx/sbin/nginx"],
        "vcmds": [["-v"], ["-V"]],
        "vregex": [r"nginx[/:]\s*(" + VER + r")", r"nginx version:\s*[^/\s]+/(" + VER + r")"],
        "dirs": ["/usr/local/nginx", "/usr/local/openresty", "/opt/nginx", "C:\\nginx",
                 "C:\\Program Files\\nginx", "D:\\nginx", "E:\\nginx"],
        "markers": ["nginx.exe", "conf/nginx.conf", "sbin/nginx"],
        "pkg": ["nginx", "openresty"],
    },
    "mysql": {
        "procs": ["mysqld", "mariadbd"],
        "bins": ["mysqld", "mysql", "/usr/sbin/mysqld", "/usr/local/mysql/bin/mysqld"],
        "vcmds": [["--version"], ["-V"]],
        "vregex": [r"Distrib\s+(" + VER + r")", r"Ver\s+(" + VER + r")", r"Server version\s+(" + VER + r")"],
        "dirs": ["/usr/local/mysql", "/opt/mysql", "/usr/local/mariadb", "C:\\Program Files\\MySQL"],
        "markers": ["bin/mysqld.exe", "bin/mysqld"],
        "pkg": ["mysql-community-server", "mysql-server", "mariadb-server",
                "Percona-Server-server-57"],
    },
    "sqlserver": {  # 特殊：注册表驱动，见 _probe_sqlserver
        "bins": ["sqlcmd", "/opt/mssql-tools/bin/sqlcmd"],
        "vcmds": [["-?"]],
        "vregex": [r"SQL Server\s+(" + VER + r")", r"Version\s+(" + VER + r")"],
        "dirs": ["C:\\Program Files\\Microsoft SQL Server"],
        "markers": [],
        "pkg": ["mssql-server"],
    },
    "java": {
        "procs": ["java", "javaw"],
        "bins": ["java", "JAVA_HOME"],
        "vcmds": [["-version"]],
        "vregex": [r'version "([^"]+)"'],
        "dirs": ["/usr/lib/jvm", "/usr/java", "/opt/java", "/usr/local/java",
                 "C:\\Program Files\\Java", "C:\\Program Files\\Eclipse Adoptium",
                 "C:\\Program Files\\Zulu", "C:\\Program Files\\Amazon Corretto",
                 "C:\\Program Files (x86)\\Java"],
        "markers": ["release", "bin/java.exe", "bin/java"],
        "pkg": ["java-1.8.0-openjdk-devel", "java-11-openjdk-devel", "java-17-openjdk-devel",
                "java-1.8.0-openjdk", "java-11-openjdk", "java-17-openjdk",
                "openjdk-8-jdk", "openjdk-17-jdk"],
    },
    "tomcat": {  # 无独立进程名：java 进程 cmdline 含 tomcat 特征
        "cmdline_pat": [r"CATALINA_HOME", r"apache-tomcat", r"catalina\.bootstrap",
                        r"[\\/]tomcat[\d.\-]*[\\/]"],
        "vregex": [r"Server version:\s*Apache Tomcat/(" + VER + r")"],
        "dirs": ["/usr/local/tomcat", "/usr/local/apache-tomcat", "/opt/tomcat",
                 "/usr/share/tomcat", "/var/lib/tomcat", "C:\\tomcat", "C:\\apache-tomcat",
                 "C:\\Program Files\\Apache Software Foundation", "D:\\tomcat", "E:\\tomcat"],
        "markers": ["bin/version.sh", "bin/version.bat", "conf/server.xml"],
        "pkg": ["tomcat9", "tomcat", "tomcat-9.0", "tomcat10"],
    },
    "kafka": {
        "cmdline_pat": [r"kafka\.Kafka", r"kafka-server-start", r"kafka-run-class.*Kafka"],
        "lib_glob": ["libs/kafka_*.jar", "share/java/kafka/kafka_*.jar"],
        "dirs": ["/opt/kafka", "/usr/local/kafka", "/var/kafka", "C:\\kafka", "D:\\kafka", "E:\\kafka"],
        "markers": ["config/server.properties", "bin/kafka-server-start.sh", "bin/kafka-server-start.bat"],
        "pkg": ["kafka"],
        "bins": [],
        "vcmds": [],
        "vregex": [],
    },
    "redis": {
        "procs": ["redis-server"],
        "bins": ["redis-server", "redis-cli", "/usr/local/redis/bin/redis-server", "/usr/bin/redis-server"],
        "vcmds": [["--version"]],
        "vregex": [r"Redis server v=(" + VER + r")", r"redis-cli\s+(" + VER + r")"],
        "dirs": ["/usr/local/redis", "/opt/redis", "C:\\redis", "C:\\Program Files\\Redis", "D:\\redis"],
        "markers": ["redis-server.exe", "redis.windows.conf"],
        "pkg": ["redis-server", "redis"],
    },
    "rabbitmq": {
        "procs": ["beam.smp", "beam", "rabbitmq-server"],
        "bins": ["rabbitmq-server", "rabbitmqctl", "/usr/lib/rabbitmq/bin/rabbitmq-server",
                 "/usr/sbin/rabbitmq-server"],
        "vcmds": [["-v"], ["--version"]],
        "vregex": [r"(\d+\.\d+\.\d+)"],
        "dirs": ["/usr/lib/rabbitmq", "/usr/local/rabbitmq", "/opt/rabbitmq", "C:\\Program Files\\RabbitMQ"],
        "markers": ["sbin/rabbitmq-server.bat", "sbin/rabbitmq-server"],
        "pkg": ["rabbitmq-server"],
        # beam.smp 是通用 Erlang VM，其版本(ERTS)≠RabbitMQ 版本，禁止从 exe 取版本
        "no_exe_version": True,
    },
    "rocketmq": {
        "cmdline_pat": [r"NamesrvStartup", r"BrokerStartup", r"rocketmq"],
        "dirs": ["/opt/rocketmq", "/usr/local/rocketmq", "/usr/local/apache-rocketmq",
                 "C:\\rocketmq", "D:\\rocketmq", "E:\\rocketmq"],
        "markers": ["bin/mqnamesrv.cmd", "bin/mqnamesrv", "bin/mqbroker"],
        "pkg": ["rocketmq"],
        "bins": [],
        "vcmds": [],
        "vregex": [],
    },
}

_ORDER = ["nginx", "mysql", "sqlserver", "java", "tomcat", "kafka", "redis", "rabbitmq", "rocketmq"]


# ---------------- 基础工具 ----------------

def _run(cmd, timeout=6):
    """执行命令返回 stdout+stderr；异常/超时返回 ""。（Python 3.6 兼容，不用 capture_output）"""
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        return ((r.stdout or b"") + (r.stderr or b"")).decode("utf-8", "replace").strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _which(name):
    """PATH + 常见目录找可执行文件。"""
    if not name:
        return ""
    if os.path.isabs(name):
        return name if os.path.isfile(name) else ""
    exts = (".exe", ".bat", ".cmd", "") if IS_WIN else ("",)
    search = os.environ.get("PATH", "").split(os.pathsep)
    search += ["/usr/local/bin", "/usr/bin", "/usr/sbin", "/sbin", "/bin"]
    for d in search:
        if not d:
            continue
        for e in exts:
            p = os.path.join(d, name + e)
            if os.path.isfile(p):
                return p
    return ""


def parse_version(text, patterns):
    """按正则序列提取版本号；兜底抓第一个 x.y[.z]。"""
    if not text:
        return ""
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return m.group(1).strip()
    m = re.search(r"(" + VER + r")", text)
    return m.group(1) if m else ""


def iter_procs():
    """[(pid, name_lower, exe, cmdline)]；psutil 不可用时返回 []。"""
    out = []
    try:
        import psutil
    except ImportError:
        return out
    for p in psutil.process_iter():
        try:
            with p.oneshot():
                out.append((p.pid, p.name().lower(), p.exe() or "", " ".join(p.cmdline() or [])))
        except Exception:
            continue
    return out


# ---------------- 版本提取实现 ----------------

def _bin_version(exe, defn):
    """对 exe 依次尝试版本参数，返回版本号。"""
    if not exe:
        return ""
    base = os.path.splitext(os.path.basename(exe))[0].lower()
    if base in ("java", "javaw"):
        return parse_version(_run([exe, "-version"], timeout=8), defn.get("vregex") or [r'version "([^"]+)"'])
    for args in defn.get("vcmds") or [["--version"]]:
        v = parse_version(_run([exe] + list(args), timeout=8), defn.get("vregex", []))
        if v:
            return v
    return ""


def _resolve_bin(defn):
    """版本命令路径：bins 候选（含 JAVA_HOME 展开）→ PATH。"""
    for b in defn.get("bins", []):
        if b == "JAVA_HOME":
            jh = os.environ.get("JAVA_HOME", "")
            if jh:
                p = os.path.join(jh, "bin", "java.exe" if IS_WIN else "java")
                if os.path.isfile(p):
                    return p
            continue
        p = _which(b)
        if p:
            return p
    return ""


def _jar_manifest_version(jar):
    """jar 内 MANIFEST.MF 的 Implementation-Version（zipfile 直读，不依赖 java）。"""
    try:
        import zipfile
        with zipfile.ZipFile(jar) as z:
            if "META-INF/MANIFEST.MF" not in z.namelist():
                return ""
            txt = z.read("META-INF/MANIFEST.MF").decode("utf-8", "replace")
        m = re.search(r"Implementation-Version:\s*(" + VER + r")", txt)
        return m.group(1) if m else ""
    except (OSError, ValueError):
        return ""


def _tomcat_dir_version(path):
    """bin/version.* 输出优先，其次 lib/catalina.jar manifest（无需执行任何程序）。"""
    for vb in ("bin/version.sh", "bin/version.bat", "bin/version"):
        p = os.path.join(path, vb.replace("/", os.sep))
        if os.path.isfile(p):
            v = parse_version(_run([p], timeout=8), SOFTWARE["tomcat"]["vregex"])
            if v:
                return v
    for j in ("lib/catalina.jar", "server/lib/catalina.jar"):
        v = _jar_manifest_version(os.path.join(path, *j.split("/")))
        if v:
            return v
    return ""


def _kafka_dir_version(path):
    for g in SOFTWARE["kafka"]["lib_glob"]:
        for f in _glob.glob(os.path.join(path, *g.split("/"))):
            m = re.search(r"kafka_[23]\.\d+-(\d+\.\d+(?:\.\d+)?)\.jar", os.path.basename(f))
            if m:
                return m.group(1)
    return ""


def _rocketmq_version(base):
    for sub in ("namesrv", "broker"):
        for pat in (os.path.join(base, "lib", "rocketmq-%s-*.jar" % sub),
                    os.path.join(base, "lib", "rocketmq-all-*.jar")):
            for f in _glob.glob(pat):
                v = _jar_manifest_version(f)
                if not v:
                    m = re.search(r"[-_](\d+\.\d+(?:\.\d+)?)\.jar", os.path.basename(f))
                    v = m.group(1) if m else ""
                if v:
                    return v
    return ""


def _java_dir_version(path):
    """JDK 目录版本：release 文件 JAVA_VERSION，否则 bin/java -version。"""
    rf = os.path.join(path, "release")
    if os.path.isfile(rf):
        try:
            m = re.search(r'JAVA_VERSION="([^"]+)"', open(rf, encoding="utf-8", errors="replace").read())
            if m:
                return m.group(1)
        except OSError:
            pass
    exe = os.path.join(path, "bin", "java.exe" if IS_WIN else "java")
    if os.path.isfile(exe):
        return parse_version(_run([exe, "-version"], timeout=8), SOFTWARE["java"]["vregex"])
    return ""


def _marker_hit(path, markers):
    for mk in markers or []:
        if os.path.exists(os.path.join(path, mk.replace("/", os.sep))):
            return True
    return False


def _dir_soft_version(key, path):
    """按软件类型取目录版本。"""
    if key == "tomcat":
        return _tomcat_dir_version(path)
    if key == "kafka":
        return _kafka_dir_version(path)
    if key == "rocketmq":
        return _rocketmq_version(path)
    if key == "java":
        return _java_dir_version(path)
    # 其余：目录内特征 exe → 版本命令
    defn = SOFTWARE[key]
    for mk in defn.get("markers", []):
        if mk.endswith(".exe"):
            p = os.path.join(path, mk)
            if os.path.isfile(p):
                v = _bin_version(p, defn)
                if v:
                    return v
    exe = _resolve_bin(defn)
    return _bin_version(exe, defn)


def _dir_probe(key, out, max_hits=6):
    """文件系统扫描：dirs 顶层 + 一层子目录找特征文件（编译/绿色安装兜底）。"""
    defn = SOFTWARE[key]
    for d in defn.get("dirs", []):
        if len(out.get(key + "_list", [])) >= max_hits:
            return
        if not os.path.isdir(d):
            continue
        cands = []
        if _marker_hit(d, defn.get("markers", [])):
            cands.append(d)
        try:
            for x in sorted(os.listdir(d))[:40]:
                c = os.path.join(d, x)
                if os.path.isdir(c) and _marker_hit(c, defn.get("markers", [])):
                    cands.append(c)
        except OSError:
            pass
        for c in cands:
            _add(out, key, _dir_soft_version(key, c), c, "文件扫描")


def _pkg_version(key):
    """查 rpm/dpkg 登记版本（Linux），返回 (version, source)；无则 ("", "")。"""
    pkgs = SOFTWARE[key].get("pkg", [])
    if not pkgs or IS_WIN:
        return "", ""
    rpm = _run(["rpm", "-qa", "--queryformat", "%{NAME} %{VERSION}\\n"], timeout=10)
    if rpm and "package" not in rpm[:40].lower():
        for p in pkgs:
            m = re.search(r"^" + re.escape(p) + r"\s+(" + VER + r")", rpm, re.M)
            if m:
                return m.group(1), "包管理(rpm)"
    dk = _run(["dpkg-query", "-f", "${Package} ${Version}\n", "-W"], timeout=10)
    if dk:
        for p in pkgs:
            m = re.search(r"^" + re.escape(p) + r"\s+(\S+)", dk, re.M)
            if m:
                mv = re.match(VER, m.group(1))
                return (mv.group(0) if mv else m.group(1)), "包管理(dpkg)"
    return "", ""


def _rabbitmq_version():
    """RabbitMQ 真实版本（beam.smp 是通用 Erlang VM，其版本≠RabbitMQ 版本）。

    优先级：rpm/dpkg → lib/rabbitmq_server-* 目录名 → rabbitmqctl。
    """
    v, src = _pkg_version("rabbitmq")
    if v:
        return v, src
    for d in ("/usr/lib/rabbitmq/lib", "/usr/lib64/rabbitmq/lib", "/usr/local/rabbitmq/lib"):
        for sub in _glob.glob(os.path.join(d, "rabbitmq_server-*")):
            m = re.search(r"rabbitmq_server-(\d+\.\d+(?:\.\d+)?)", os.path.basename(sub))
            if m:
                return m.group(1), "文件扫描"
    out = _run(["rabbitmqctl", "version"], timeout=8)
    m = re.search(r"(\d+\.\d+\.\d+)", out)
    if m:
        return m.group(1), "rabbitmqctl"
    return "", ""


def _pkg_probe(key, out):
    """rpm / dpkg 登记版本（Linux）；命中返回 True。"""
    v, src = _pkg_version(key)
    if v:
        _add(out, key, v, "", src)
        return True
    return False


# SQL Server 内部版本 → 商用产品版本（RTM 主版本；SP/CU 保留内部号区分）
SQLSERVER_BUILD = {
    "16": "SQL Server 2022", "15": "SQL Server 2019", "14": "SQL Server 2017",
    "13": "SQL Server 2016", "12": "SQL Server 2014", "11": "SQL Server 2012",
    "10.5": "SQL Server 2008 R2", "10": "SQL Server 2008", "9": "SQL Server 2005",
}


def _sqlserver_product(build):
    """内部版本号 → 产品名。15.0.x→2019，10.50.x→2008 R2（主版本前缀特判）。"""
    if not build:
        return ""
    b = str(build)
    if b.startswith("10.5"):
        return SQLSERVER_BUILD["10.5"]
    m = re.match(r"(\d+)", b)
    if m:
        return SQLSERVER_BUILD.get(m.group(1), "SQL Server (build " + b + ")")
    return b


def _win_reg_read(root_key, subkey, values):
    """原生 winreg 读取一个 key 下多个值；返回 dict，失败返回 {}。"""
    try:
        import winreg
    except ImportError:
        return {}
    out = {}
    try:
        with winreg.OpenKey(root_key, subkey) as k:
            for v in values:
                try:
                    out[v] = winreg.QueryValueEx(k, v)[0]
                except OSError:
                    pass
    except OSError:
        return {}
    return out


def _probe_sqlserver(out):
    """SQL Server：Windows 用原生 winreg 读实例注册表（无子进程、不受程序黑名单限制）；
    Linux 走包管理 / sqlcmd。"""
    if IS_WIN:
        try:
            import winreg
        except ImportError:
            winreg = None
        if winreg is not None:
            # winreg 是 Windows 权威源：读到 0 实例即未安装，不再回退子进程
            base = r"SOFTWARE\Microsoft\Microsoft SQL Server"
            inst_names = {}
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base + r"\Instance Names\SQL") as k:
                    i = 0
                    while True:
                        try:
                            nm, inst, _t = winreg.EnumValue(k, i)
                            inst_names[nm] = inst
                            i += 1
                        except OSError:
                            break
            except OSError:
                pass
            for name, inst in inst_names.items():
                cv = _win_reg_read(winreg.HKEY_LOCAL_MACHINE,
                                   base + "\\" + inst + r"\MSSQLServer\CurrentVersion",
                                   ["CurrentVersion"])
                ver = cv.get("CurrentVersion", "")
                setup = _win_reg_read(winreg.HKEY_LOCAL_MACHINE,
                                      base + "\\" + inst + r"\Setup",
                                      ["ProductName", "Version", "InstallPath"])
                prod = str(setup.get("ProductName", "")).strip()
                build = ver or str(setup.get("Version", ""))
                if build:
                    label = prod or _sqlserver_product(build)
                    _add(out, "sqlserver", build,
                         (setup.get("InstallPath") or label) + ((" [" + name + "]") if name else ""),
                         "服务/注册表", extra={"instance": name, "product": label})
            return
        # winreg 不可用（非 CPython 等极少场景）→ 回退 reg.exe
        reg = _run(["reg", "query",
                    r"HKLM\SOFTWARE\Microsoft\Microsoft SQL Server\Instance Names\SQL"], timeout=8)
        for name, inst in re.findall(r"\s+(\S+)\s+REG_SZ\s+(\S+)", reg):
            cv = _run(["reg", "query",
                       r"HKLM\SOFTWARE\Microsoft\Microsoft SQL Server" + "\\" + inst + r"\MSSQLServer\CurrentVersion",
                       "/v", "CurrentVersion"], timeout=6)
            m = re.search(r"CurrentVersion\s+REG_SZ\s+(" + VER + r")", cv)
            if m:
                _add(out, "sqlserver", m.group(1), "实例 " + name, "服务/注册表",
                     extra={"instance": name, "product": _sqlserver_product(m.group(1))})
        return
    if _pkg_probe("sqlserver", out):
        return
    exe = _resolve_bin(SOFTWARE["sqlserver"])
    v = _bin_version(exe, SOFTWARE["sqlserver"])
    if v:
        _add(out, "sqlserver", v, exe, "PATH命令")


def _add(out, key, version, path, source, pid=0, extra=None):
    """登记发现结果（同软件多实例保留列表）。"""
    if not version and not path:
        return
    item = {"name": key, "version": version or "", "path": (path or "")[:500],
            "source": source, "pid": int(pid or 0),
            "updateTime": time.strftime("%Y-%m-%d %H:%M:%S")}
    if extra:
        item.update(extra)
    out.setdefault(key + "_list", []).append(item)


def _extract_base_from_cmdline(cmdline, key):
    """从 java 进程命令行提取安装根目录（CATALINA_HOME=、-D 参数或 classpath 段）。"""
    # 1) 显式环境变量/属性
    m = re.search(r"CATALINA_HOME[=:]\s*([^\s;\"']+)", cmdline, re.I)
    if m and os.path.isdir(m.group(1)):
        return m.group(1)
    # 2) 命令行里的绝对路径段（含软件名）
    for seg in re.split(r"[;:\s\"]+", cmdline):
        seg = seg.strip("'\"\\")
        if not seg:
            continue
        low = seg.lower()
        if (key in low) and (len(seg) >= 3 and (seg[1:3] in (":\\", ":/") or seg[0] == "/")):
            # 逐级上溯找安装根（bin/classes/lib 截断）
            p = seg.replace("/", os.sep).replace("\\", os.sep)
            while p and os.path.isdir(p):
                base_name = os.path.basename(p).lower()
                if base_name in ("bin", "classes", "lib", "conf", "config", "target"):
                    parent = os.path.dirname(p)
                    if parent and parent != p:
                        p = parent
                        continue
                break
            if os.path.isdir(p) and key in p.lower():
                return p
    # 3) 兜底：正则抓含软件名的绝对路径
    pat = r"([A-Za-z]:[\\/][^\s\"';]*" + key + r"[^\s\"';]*|/[^\s\"';]*" + key + r"[^\s\"';]*)"
    m = re.search(pat, cmdline, re.I)
    if m:
        p = m.group(1).rstrip(".;\\" + os.sep)
        while p and not os.path.isdir(p):
            p = os.path.dirname(p)
        if p:
            return p
    return ""


# ---------------- 主入口 ----------------

def scan_software(verbose=False):
    """扫描本机 → 软件实例列表 [{name,version,path,source,pid,updateTime}]。"""
    out = {}
    try:
        procs = iter_procs()
    except Exception:
        procs = []

    for key in _ORDER:
        try:
            defn = SOFTWARE[key]
            if key == "sqlserver":
                _probe_sqlserver(out)
                continue

            got = False
            if defn.get("cmdline_pat"):  # tomcat/kafka/rocketmq：java 进程按命令行特征
                for pid, pname, _exe, cmdline in procs:
                    if pname not in ("java", "javaw") or not cmdline:
                        continue
                    if not any(re.search(p, cmdline, re.I) for p in defn["cmdline_pat"]):
                        continue
                    base = _extract_base_from_cmdline(cmdline, key)
                    v = _dir_soft_version(key, base) if base and os.path.isdir(base) else ""
                    _add(out, key, v, base or cmdline[:300], "进程", pid=pid)
                    got = True
                    if len(out.get(key + "_list", [])) >= 10:
                        break
            elif defn.get("procs"):
                seen = set()
                for pid, pname, exe, _c in procs:
                    if not any(k in pname for k in defn["procs"]) or (exe and exe in seen):
                        continue
                    seen.add(exe)
                    if defn.get("no_exe_version"):
                        # beam.smp 等通用 VM：版本不能用 exe，走专用探测
                        v, vsrc = _rabbitmq_version()
                        _add(out, key, v, exe or pname, ("进程+" + vsrc) if v else "进程", pid=pid)
                    else:
                        v = _bin_version(exe, defn) or _bin_version(_resolve_bin(defn), defn)
                        _add(out, key, v, exe or pname, "进程", pid=pid)
                    got = True
                    if len(out.get(key + "_list", [])) >= 5:
                        break

            has_ver = bool(out.get(key + "_list")) and any(i["version"] for i in out[key + "_list"])
            if got and has_ver and key not in ("java", "tomcat"):
                # java/tomcat 常多实例，继续目录扫描补充
                continue

            if not got:
                _pkg_probe(key, out)
                if not out.get(key + "_list"):
                    exe = _resolve_bin(defn)
                    v = _bin_version(exe, defn)
                    if v:
                        _add(out, key, v, exe, "PATH命令")

            _dir_probe(key, out)  # 目录扫描：编译/绿色安装 + 多实例补充
        except Exception as e:
            if verbose:
                import traceback
                print("[%s] 探测异常: %s" % (key, e))
                traceback.print_exc()
            continue

    # 归并去重（同 name+version+安装目录尾段 只留一条，保留版本非空优先）
    items = []
    seen = set()
    lst = []
    for key in _ORDER:
        lst += out.get(key + "_list", [])
    lst.sort(key=lambda x: (0 if x["version"] else 1, x["name"]))
    for it in lst:
        dk = (it["name"], it["version"], os.path.basename(it["path"].rstrip("\\/")) if it["path"] else "")
        if dk in seen:
            continue
        seen.add(dk)
        items.append(it)
    return items


if __name__ == "__main__":  # 本地实扫调试：python soft_inventory.py [-v]
    import json
    import sys
    verbose = "-v" in sys.argv
    t0 = time.time()
    data = scan_software(verbose=verbose)
    print(json.dumps(data, ensure_ascii=False, indent=1))
    print("耗时 %.1fs 共 %d 条" % (time.time() - t0, len(data)))

"""通用资源引擎：列表查询/过滤/排序/分页 + 单元格渲染。"""
import math
import re
import time

from . import db
from .resources import RESOURCES, PAGE_SIZE


def query_list(res_key: str, params: dict) -> dict:
    """按原平台 URL 契约过滤：groupId/state/关键词/orderBy/orderType/page。"""
    schema = RESOURCES[res_key]
    rows = db.list_records(res_key)
    if res_key == "agentRunState":
        # 惰性计算显示用时长（纯内存 O(N)，不写库），保证与统计开始时间自洽
        from .agent_api import run_state_view
        now = time.time()
        rows = [run_state_view(r, now) for r in rows]

    # 标签过滤
    gid = params.get("groupId", "")
    if gid:
        rows = [r for r in rows if str(r.get("groupId", "")) == gid]

    # 状态过滤（在线/离线）
    state_param = schema.get("state_param", "state")
    st = params.get(state_param, "")
    if st and schema.get("state_filter"):
        rows = [r for r in rows if str(r.get("state", "")) == st]

    # 类型过滤（日志/报告/指令）
    tp = schema.get("type_param")
    if tp and params.get(tp):
        rows = [r for r in rows if str(r.get("logType" if res_key == "log" else "reportType" if res_key == "report" else "state", "")) == params[tp]]

    # 额外过滤（dbTable 按数据库）
    ef = schema.get("extra_filter")
    if ef and params.get(ef[0]):
        rows = [r for r in rows if str(r.get(ef[0], "")) == params[ef[0]]]

    # K8S dataType
    if schema.get("k8s_type"):
        rows = [r for r in rows if r.get("dataType") == schema["k8s_type"]]

    # 关键词搜索（第一个搜索框）
    searches = schema.get("search", [])
    if searches:
        kw_name = searches[0][0]
        kw = params.get(kw_name, "").strip()
        if kw:
            keys = _search_keys(res_key, kw_name)
            rows = [r for r in rows if any(kw.lower() in str(r.get(k, "")).lower() for k in keys)]
        # 第二个搜索框（report: timePart；log: startTime）
        if len(searches) > 1:
            kw2_name = searches[1][0]
            kw2 = params.get(kw2_name, "").strip()
            if kw2:
                if kw2_name == "startTime":
                    rows = [r for r in rows if str(r.get("createTime", "")) >= kw2]
                else:
                    rows = [r for r in rows if kw2.lower() in str(r.get(kw2_name, "")).lower()]

    # 排序
    order_by = params.get("orderBy", "")
    order_type = params.get("orderType", "ASC")
    omap = schema.get("order_map", {})
    if order_by and order_by in omap:
        key = omap[order_by]
        rows.sort(key=lambda r: _sort_val(r.get(key), key), reverse=(order_type.upper() == "DESC"))

    total = len(rows)
    pages = max(1, math.ceil(total / PAGE_SIZE))
    try:
        page = int(params.get("page", 1))
    except (TypeError, ValueError):
        page = 1
    page = max(1, min(page, pages))
    start = (page - 1) * PAGE_SIZE
    page_rows = rows[start:start + PAGE_SIZE]
    for i, r in enumerate(page_rows, start=start + 1):
        r["_seq"] = i
    return {"rows": page_rows, "total": total, "pages": pages, "page": page,
            "order_by": order_by, "order_type": order_type}


def _search_keys(res_key: str, kw_name: str) -> list[str]:
    if kw_name == "hostname":
        if res_key in ("systemInfo", "agentRunState", "softInfo"):
            return ["hostname", "hostName", "osName"]
        if res_key == "appInfo" or res_key == "appExceptionInfo":
            return ["hostname", "appName"]
        if res_key == "portInfo":
            return ["hostname", "portName", "telnetIp"]
        if res_key == "fileWarnInfo":
            return ["hostname", "filePath"]
        if res_key == "fileSafe":
            return ["hostname", "fileName", "filePath"]
        if res_key == "dockerInfo":
            return ["hostname", "dockerName"]
        if res_key == "customInfo":
            return ["hostname", "customName"]
        if res_key == "taskJobInfo":
            return ["hostname", "taskName"]
        if res_key == "ipmiTaskInfo":
            return ["hostname", "taskName"]
        if res_key == "passwdInfo":
            return ["hostname", "hostMark"]
        if res_key == "log":
            return ["summary"]
        return ["hostname"]
    return [kw_name]


def _sort_val(v, key: str = ""):
    # 时长按秒数排序（中文时长字符串直接比较会出错：'10小时' < '2小时'）
    if key in ("onlineTime", "downTime"):
        from .agent_api import parse_duration
        return (1, parse_duration(v), "")
    if v is None:
        return (0, 0.0, "")
    s = str(v)
    m = re.match(r"^([\d.]+)", s)
    if m:
        try:
            return (1, float(m.group(1)), s)
        except ValueError:
            pass
    return (0, 0.0, s)


# ---------- 单元格渲染 ----------

def render_cell(col: tuple, row: dict, res_key: str) -> str:
    """返回单元格 HTML（与原平台 badge/链接风格一致）。"""
    title, key, typ = col[0], col[1], col[2]
    v = row.get(key, "")
    if v is None:
        v = ""
    esc = _esc(str(v))
    if typ == "text":
        return esc
    if typ == "link_host":
        return f'<a href="/systemInfo/view?id={row.get("hostId", "")}" onclick="goHrefLogInfo(\'{esc}\');return false;" style="cursor:pointer">{esc}</a>' if esc else ""
    if typ == "os":
        icon = "fab fa-windows" if "windows" in str(v).lower() else "fab fa-linux"
        return f'<i class="{icon}"></i> {esc}' if esc else ""
    if typ == "pct":
        try:
            fv = float(v)
        except (TypeError, ValueError):
            return esc
        color = "#dc3545" if fv >= 90 else "#fd7e14" if fv >= 70 else "#28a745"
        return f'<span style="color:{color};font-weight:600">{fv:.1f}%</span>'
    if typ == "bytes":
        return _fmt_bytes(v)
    if typ == "ms":
        try:
            return f'{float(v):.0f}ms'
        except (TypeError, ValueError):
            return esc
    if typ == "badge_state":
        s = str(v)
        if s == "1":
            return '<span class="badge bg-success">在线</span>'
        if s == "2":
            return '<span class="badge bg-danger">已离线</span>'
        if s in ("200", "OK"):
            return '<span class="badge bg-success">200</span>'
        if s:
            return f'<span class="badge bg-danger">{esc}</span>'
        return ""
    if typ == "badge_active":
        return '<span class="badge bg-primary">启用</span>' if str(v) == "1" else '<span class="badge bg-secondary">停止</span>'
    if typ == "badge_warn":
        m = {"ERROR": ("bg-danger", "重要告警"), "WARN": ("bg-warning", "一般告警"), "INFO": ("bg-info", "信息告警")}
        cls, lbl = m.get(str(v), ("bg-secondary", str(v)))
        return f'<span class="badge {cls}">{lbl}</span>' if v else ""
    if typ == "badge_log":
        m = {"1": ("bg-danger", "业务告警"), "2": ("bg-success", "告警恢复"),
             "3": ("bg-danger-log", "第三方告警"), "4": ("bg-primary", "系统操作")}
        cls, lbl = m.get(str(v), ("bg-secondary", str(v)))
        return f'<span class="badge {cls}">{lbl}</span>'
    if typ == "badge_report":
        m = {"1": "周报", "2": "月报", "3": "日报"}
        return f'<span class="badge bg-primary">{m.get(str(v), esc)}</span>'
    if typ == "badge_shell":
        s = str(v)
        if s == "1":
            return '<span class="badge bg-success">正常</span>'
        if s == "2":
            return '<span class="badge bg-secondary">已取消</span>'
        return f'<span class="badge bg-primary">{esc}</span>'
    if typ == "onoff":
        return '<span class="badge bg-success">开启</span>' if str(v) in ("1", "yes") else '<span class="badge bg-secondary">停止</span>'
    if typ == "badge_soft":
        colors = {"nginx": "bg-dark", "mysql": "bg-primary", "sqlserver": "bg-info",
                  "java": "bg-danger", "tomcat": "bg-warning", "kafka": "bg-dark",
                  "redis": "bg-danger", "rabbitmq": "bg-success", "rocketmq": "bg-primary"}
        icon = {"nginx": "fa-globe", "mysql": "fa-database", "sqlserver": "fa-database",
                "java": "fa-mug-hot", "tomcat": "fa-cat", "kafka": "fa-stream",
                "redis": "fa-bolt", "rabbitmq": "fa-random", "rocketmq": "fa-rocket"}
        cls = colors.get(str(v), "bg-secondary")
        ic = icon.get(str(v), "fa-cube")
        return f'<span class="badge {cls}"><i class="fas {ic}"></i> {esc}</span>' if v else ""
    if typ == "badge_source":
        m = {"进程": "bg-success", "服务/注册表": "bg-info", "包管理(rpm)": "bg-primary",
             "包管理(dpkg)": "bg-primary", "PATH命令": "bg-warning", "文件扫描": "bg-secondary"}
        lbl = {"包管理(rpm)": "包管理", "包管理(dpkg)": "包管理"}.get(str(v), str(v))
        return f'<span class="badge {m.get(str(v), "bg-secondary")}">{_esc(lbl)}</span>' if v else ""
    if typ == "onoff_rev":
        return '<span class="badge bg-danger">是</span>' if str(v) in ("1", "yes") else '<span class="badge bg-success">否</span>'
    if typ == "filelink":
        return f'<a href="/largeModel/download?file={esc}" class="btn btn-primary btn-sm"><i class="fa-solid fa-file-excel"></i> 下载</a>' if esc else ""
    return esc


def _fmt_bytes(v) -> str:
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return _esc(str(v))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if fv < 1024 or unit == "TB":
            return f"{fv:.1f}{unit}"
        fv /= 1024
    return f"{fv:.1f}TB"


def _esc(s: str) -> str:
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;").replace("'", "&#39;"))


def row_ops(schema: dict, row: dict, res_key: str) -> str:
    """行操作按钮（与原平台 btn-sm 风格一致）。"""
    rid = row.get("id", "")
    name = _esc(str(row.get("aliasName") or row.get("appName") or row.get("portName") or row.get("hostname") or row.get("name") or row.get("shellTitle") or row.get("timePart") or row.get("summary") or ""))
    btns = []
    for op in schema.get("ops", []):
        if op == "view":
            btns.append(f'<button type="button" onclick="view(\'{rid}\')" class="btn btn-primary btn-sm">查看</button>')
        elif op == "edit":
            btns.append(f'<button type="button" onclick="edit(\'{rid}\')" class="btn btn-primary btn-sm">编辑</button>')
        elif op == "del":
            btns.append(f'<button type="button" onclick="del(\'{rid}\')" class="btn bg-danger btn-sm">删除</button>')
        elif op == "copy":
            btns.append(f'<button type="button" onclick="copyRecord(\'{rid}\')" class="btn btn-primary btn-sm">复制</button>')
        elif op == "testHeath":
            btns.append(f'<button type="button" onclick="testHeath(\'{rid}\',\'{name}\')" class="btn btn-primary btn-sm">测试</button>')
        elif op == "viewTables":
            btns.append(f'<button type="button" onclick="viewTables(\'{rid}\')" class="btn btn-primary btn-sm">数据表</button>')
        elif op == "remark":
            btns.append(f'<button type="button" onclick="showRemark(\'{rid}\',\'{_esc(str(row.get("remark", "")))}\')" class="btn btn-primary btn-sm">备注</button>')
        elif op == "ssh":
            btns.append(f'<button type="button" onclick="openNewPage(\'/ssh2/view?hostname={_esc(str(row.get("hostname", "")))}\')" class="btn btn-primary btn-sm">连接</button>')
    return " ".join(btns)


def build_query_url(base: str, params: dict, **override) -> str:
    """保留当前过滤参数构建 URL（分页/排序用）。"""
    p = {k: v for k, v in params.items() if v not in ("", None) and k not in ("page",)}
    p.update({k: v for k, v in override.items() if v not in ("", None)})
    if not p:
        return base
    from urllib.parse import urlencode
    return base + "?" + urlencode(p)

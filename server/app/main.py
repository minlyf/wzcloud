"""WZCLOUD 复刻平台 — FastAPI 主应用。

路由协议与原平台一致：/{res}/list|edit|save|del|view|updateActive|updateGroupId|testHeath|excelExport
"""
import csv
import io
import json
import os
import time

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import auth, db, engine
from .dashboard import build_dashboard
from .resources import RESOURCES, URL_MAP

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(BASE_DIR)

app = FastAPI(title="WZCLOUD Clone", docs_url=None, redoc_url=None)
from .agent_api import router as agent_router, mark_offline_hosts
app.include_router(agent_router)
app.mount("/static", StaticFiles(directory=os.path.join(SERVER_DIR, "static")), name="static")
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))
templates.env.globals.update(render_cell=engine.render_cell, row_ops=engine.row_ops)
from .daping import build_daping_context, _fmt_time
templates.env.globals.update(fmt_time=_fmt_time)

MENU = json.load(open(os.path.join(BASE_DIR, "menu.json"), encoding="utf-8"))
SERVER_ID = db.new_id()

# 免登录路径（agent 上报走 wgToken 鉴权，不走会话）
PUBLIC_PATHS = ("/login/toLogin", "/login/login", "/static/", "/healthz", "/favicon.ico",
                "/agentGo/", "/agentDiskGo/", "/agentLogGo/", "/license/",
                "/portInfo/agentList", "/appInfo/agentList", "/fileSafe/agentList",
                "/dockerInfo/agentList", "/fileWarnInfo/agentList",
                "/shellInfo/agentList", "/shellInfo/shellCallback", "/softInfo/report",
                # 数据大屏免登录（与原版一致，可投屏直接访问）
                "/daping/index", "/dapingNew/index", "/dapingThree/index", "/dapingFour/index",
                "/dapingFive/index", "/dapingSix/index", "/dapingSeven/index", "/dapingEight/index",
                "/dapingNine/index", "/dapingTen/index", "/dapingEleven/index", "/dapingTwelve/index")


@app.on_event("startup")
def startup():
    db.init_db()
    auth.ensure_admin()
    # 演示种子数据默认关闭（生产只保留 agent 真实数据）；测试/演示用 WGCLONE_SEED=1 开启
    if os.environ.get("WGCLONE_SEED") == "1":
        from .seed import seed_all
        seed_all()
    # 主机离线判定后台线程（agent 超过 5 分钟未上报 → 离线 + 告警）
    import threading

    def _offline_loop():
        while True:
            time.sleep(60)
            try:
                mark_offline_hosts(300)
            except Exception:
                pass

    threading.Thread(target=_offline_loop, daemon=True).start()
    # 历史时序：启动 VictoriaMetrics 批量写入线程 + 确保主机索引存在（旧库升级）
    from . import tsdb
    tsdb.start_flusher()


@app.middleware("http")
async def session_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith(PUBLIC_PATHS) or path == "/":
        if path == "/":
            return RedirectResponse("/dash/main", status_code=302)
        return await call_next(request)
    token = request.cookies.get(auth.COOKIE_NAME)
    sess = auth.get_session(token)
    if sess is None:
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return PlainTextResponse("notLogin", status_code=401)
        return RedirectResponse("/login/toLogin", status_code=302)
    request.state.sess = sess
    return await call_next(request)


def ctx(request: Request, active_url: str = "", **kw) -> dict:
    sess = getattr(request.state, "sess", None) or {"user_name": "admin", "theme": "1", "menu_open": 1}
    menu = json.loads(json.dumps(MENU))
    for g in menu:
        g["active"] = False
        for it in g["items"]:
            it["active"] = (it["url"] == active_url)
            if it["active"]:
                g["active"] = True
    base = {
        "request": request, "menu": menu, "user": sess["user_name"],
        "theme_cls": auth.THEME_CLASSES.get(sess["theme"], ""),
        "menu_open": sess["menu_open"], "server_id": SERVER_ID,
        "params": dict(request.query_params),
    }
    base.update(kw)
    return base


def tpl(request: Request, name: str, active_url: str = "", **kw) -> HTMLResponse:
    return templates.TemplateResponse(request, name, ctx(request, active_url, **kw))


# ---------------- 登录 ----------------
@app.get("/login/toLogin", response_class=HTMLResponse)
def login_page(request: Request, error: str = ""):
    return templates.TemplateResponse(request, "login.html", {"request": request, "error": error})


@app.post("/login/login")
async def do_login(request: Request):
    form = await request.form()
    user = form.get("userName", "")
    md5pwd = form.get("md5pwd", "")
    token = auth.login(user, md5pwd)
    if token is None:
        db.insert_record("log", {"summary": f"账号{user}登录系统失败", "logType": "4",
                                 "detail": "用户名或密码错误", "createTime": db.now_str()})
        return templates.TemplateResponse(request, "login.html",
                                          {"request": request, "error": "账号或密码错误"})
    db.insert_record("log", {"summary": f"账号{user}登录系统成功，登录IP：{request.client.host if request.client else '127.0.0.1'}",
                             "logType": "4", "detail": "登录成功", "createTime": db.now_str()})
    resp = RedirectResponse("/dash/main", status_code=302)
    resp.set_cookie(auth.COOKIE_NAME, token, httponly=True, max_age=auth.SESSION_TTL)
    return resp


@app.get("/login/logout")
def logout(request: Request):
    auth.logout(request.cookies.get(auth.COOKIE_NAME, ""))
    resp = RedirectResponse("/login/toLogin", status_code=302)
    resp.delete_cookie(auth.COOKIE_NAME)
    return resp


@app.post("/login/ajaxSwapMenuState")
def swap_menu(request: Request):
    auth.swap_menu(request.cookies.get(auth.COOKIE_NAME, ""))
    return PlainTextResponse("success")


@app.post("/warnInfo/switchTheme")
def switch_theme(request: Request, themeName: str = "1"):
    ok = auth.set_theme(request.cookies.get(auth.COOKIE_NAME, ""), themeName)
    return PlainTextResponse("success" if ok else "主题参数错误")


@app.get("/healthz")
def healthz():
    from . import tsdb
    return {"status": "ok", "version": "4.0.1-clone", "tsdb": tsdb.stats()}


# ---------------- 历史时序查询 API ----------------
@app.get("/metrics/history")
def metrics_history(hostname: str = "", metric: str = "wzcloud_cpu_percent",
                    minutes: int = 60, points: int = 60):
    """单主机历史曲线（数据源 VictoriaMetrics）。metric 须为 wzcloud_ 前缀白名单。"""
    from . import tsdb
    allowed = set(tsdb.HOST_METRICS.values()) | {"wzcloud_disk_part_percent"}
    if metric not in allowed:
        return JSONResponse({"error": "unknown metric", "allowed": sorted(allowed)}, status_code=400)
    minutes = max(1, min(int(minutes), 60 * 24 * 30))
    points = max(2, min(int(points), 2000))
    ts, vals = tsdb.host_history(hostname, metric, minutes, points)
    return {"hostname": hostname, "metric": metric, "timestamps": ts, "values": vals,
            "tsdb_healthy": tsdb.healthy()}


@app.get("/metrics/tsdbStatus")
def metrics_tsdb_status():
    from . import tsdb
    return tsdb.stats()


# ---------------- 仪表盘 ----------------
@app.get("/dash/main", response_class=HTMLResponse)
def dash_main(request: Request, dashView: str = ""):
    dash = build_dashboard()
    if dashView == "1":
        # 公众看板：无侧栏纯净版
        return templates.TemplateResponse(request, "dash_public.html",
                                          {"request": request, "dash": dash, "user": "公众看板"})
    return tpl(request, "dash.html", "/dash/main", dash=dash)


# ---------------- 拓扑图 ----------------
TUOPU_CFG = {
    "tuopuListHost": ("systemInfo", "host", "主机拓扑图", "far fa-circle text-info"),
    "tuopuListSt": ("dceInfo", "ping", "PING拓扑图", "far fa-circle"),
    "tuopuListSnmp": ("snmpInfo", "snmp", "SNMP拓扑图", "far fa-circle"),
    "tuopuListSnmpDeep": ("snmpDeepInfo", "snmpdeep", "SNMP深度拓扑", "fas fa-seedling"),
}


@app.get("/tuopu/{page}", response_class=HTMLResponse)
def tuopu(request: Request, page: str):
    if page not in TUOPU_CFG:
        return RedirectResponse("/dash/main", status_code=302)
    res, flag, title, icon = TUOPU_CFG[page]
    params = dict(request.query_params)
    rows = db.list_records(res)
    if params.get("groupId"):
        rows = [r for r in rows if str(r.get("groupId", "")) == params["groupId"]]
    if params.get("state"):
        rows = [r for r in rows if str(r.get("state", "1")) == params["state"]]
    nodes = [{"id": "server", "label": "Server", "img": "/static/js/tuopu/img/server_database.png", "size": 50}]
    edges = []
    for r in rows:
        label = r.get("hostname") or r.get("hostName") or r.get("name", "")
        nodes.append({
            "id": r["id"], "label": label, "img": "/static/js/tuopu/img/server_database.png", "size": 30,
            "cpuPer": r.get("cpuPer", r.get("resTimes", 0)), "memPer": r.get("memPer", 0),
            "txbyt": r.get("txbyt", 0), "rxbyt": r.get("rxbyt", 0),
            "fiveLoad": r.get("fiveLoad", 0), "procs": r.get("procs", 0),
            "netConnections": r.get("netConnections", 0),
        })
        edges.append({"source": "server", "target": r["id"]})
    groups = db.list_records("hostGroup")
    return tpl(request, "tuopu.html", f"/tuopu/{page}", title=title, icon=icon, flag=flag,
               graph_data={"nodes": nodes, "edges": edges}, groups=groups)


# ---------------- 展示看板（12 个数据大屏，对齐原版企业版，全部真实数据） ----------------
DAPING_PATHS = ["/daping/index", "/dapingNew/index", "/dapingThree/index", "/dapingFour/index",
                "/dapingFive/index", "/dapingSix/index", "/dapingSeven/index", "/dapingEight/index",
                "/dapingNine/index", "/dapingTen/index", "/dapingEleven/index", "/dapingTwelve/index"]


@app.get("/daping/list", response_class=HTMLResponse)
def daping_list(request: Request):
    return tpl(request, "daping_list.html", "/daping/list")


for _i, _p in enumerate(DAPING_PATHS):
    def _make(idx=_i):
        async def _handler(request: Request):
            version = f"v{idx + 1}"
            data = build_daping_context(version, dict(request.query_params))
            data["request"] = request
            return templates.TemplateResponse(request, f"daping/{version}.html", data)
        return _handler
    app.add_api_route(_p, _make(), methods=["GET"], response_class=HTMLResponse)


# ---------------- 邮件告警 ----------------
@app.get("/mailset/list", response_class=HTMLResponse)
def mailset_page(request: Request):
    cfg = {
        "id": db.get_setting("mail_id", ""), "fromMailName": db.get_setting("mail_from", ""),
        "fromPwd": db.get_setting("mail_pwd", ""), "smtpHost": db.get_setting("mail_smtp", ""),
        "smtpPort": db.get_setting("mail_port", "465"), "smtpSSL": db.get_setting("mail_ssl", "1"),
        "toMail": db.get_setting("mail_to", ""), "javaxMail": db.get_setting("mail_javax", "1"),
    }
    return tpl(request, "mailset.html", "/mailset/list", cfg=cfg)


@app.post("/mailset/save")
async def mailset_save(request: Request):
    form = await request.form()
    for k, setting in [("fromMailName", "mail_from"), ("fromPwd", "mail_pwd"), ("smtpHost", "mail_smtp"),
                       ("smtpPort", "mail_port"), ("smtpSSL", "mail_ssl"), ("toMail", "mail_to"), ("javaxMail", "mail_javax")]:
        db.set_setting(setting, form.get(k, ""))
    db.insert_record("log", {"summary": "修改告警邮件设置", "logType": "4", "detail": "邮件设置已更新", "createTime": db.now_str()})
    return RedirectResponse("/mailset/list", status_code=302)


@app.post("/mailset/testSend")
async def mailset_test(request: Request):
    form = await request.form()
    if not form.get("fromMailName") or not form.get("toMail"):
        return PlainTextResponse("请先填写发送邮箱和接收邮箱")
    return PlainTextResponse("success")


@app.post("/mailset/pause")
def mailset_pause():
    db.set_setting("mail_paused", "1")
    return PlainTextResponse("success")


# ---------------- 脚本告警 ----------------
@app.get("/warnScript/list", response_class=HTMLResponse)
def warnscript_page(request: Request):
    return tpl(request, "warnscript.html", "/warnScript/list",
               warn_script=db.get_setting("warn_script", ""), recover_script=db.get_setting("recover_script", ""))


@app.post("/warnScript/test")
async def warnscript_test(request: Request):
    form = await request.form()
    content = form.get("scriptContent", "")
    db.insert_record("log", {"summary": f"告警脚本测试：{content[:60]}", "logType": "4",
                             "detail": content, "createTime": db.now_str()})
    return PlainTextResponse("success")


# ---------------- Nginx 日志检测 ----------------
@app.get("/nginxMonitor/toAddView", response_class=HTMLResponse)
def nginx_page(request: Request):
    return tpl(request, "nginx.html", "/nginxMonitor/toAddView", result="")


@app.post("/nginxMonitor/upload")
async def nginx_upload(request: Request):
    form = await request.form()
    f = form.get("file")
    result = ""
    if f is not None and hasattr(f, "read"):
        content = (await f.read()).decode("utf-8", errors="ignore")
        lines = [l for l in content.splitlines() if l.strip()]
        codes = {}
        for l in lines:
            parts = l.split('"')
            if len(parts) >= 3:
                code = parts[2].strip().split(" ")[0]
                codes[code] = codes.get(code, 0) + 1
        result = f"共分析 {len(lines)} 行日志\n状态码分布：\n" + "\n".join(f"  {k}: {v} 次" for k, v in sorted(codes.items()))
        if not codes:
            result = f"共 {len(lines)} 行，未识别到标准 Nginx combined 格式，请检查日志格式。"
    else:
        result = "请选择日志文件"
    return tpl(request, "nginx.html", "/nginxMonitor/toAddView", result=result)


# ---------------- AI 助手 ----------------
@app.get("/AIPage/list", response_class=HTMLResponse)
def ai_page(request: Request):
    return tpl(request, "aipage.html", "", question="", answer="")


@app.post("/AIPage/analyze")
async def ai_analyze(request: Request):
    form = await request.form()
    q = form.get("questionContent", "")
    hosts = db.list_records("systemInfo")
    warns = [l for l in db.list_records("log") if str(l.get("logType")) in ("1", "3")]
    answer = (
        f"【运维分析助手】\n问题：{q}\n\n"
        f"当前平台概况：\n"
        f"- 监控主机 {len(hosts)} 台，在线 {sum(1 for h in hosts if h.get('state') == '1')} 台\n"
        f"- 数据库 {db.count_records('dbInfo')} 个，服务接口 {db.count_records('heathMonitor')} 个\n"
        f"- 近期告警 {len(warns)} 条\n\n"
        f"建议：\n1. 优先处理离线主机与连接失败的数据库\n2. 关注CPU/内存使用率超过90%的主机\n3. 检查告警关键字命中的日志文件\n\n（复刻版为规则引擎应答，原版对接大模型）"
    )
    return tpl(request, "aipage.html", "", question=q, answer=answer)


# ---------------- Web SSH ----------------
@app.get("/ssh2/view", response_class=HTMLResponse)
def ssh_view(request: Request, hostname: str = ""):
    return tpl(request, "ssh.html", "", hostname=hostname)


# ---------------- AI-LLM 下载 ----------------
@app.get("/largeModel/download")
def llm_download(request: Request, file: str = ""):
    rows = db.list_records("systemInfo")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["IP", "主机名称", "系统", "CPU%", "内存%", "磁盘%", "更新时间"])
    for r in rows:
        w.writerow([r.get("hostname"), r.get("hostName"), r.get("osName"), r.get("cpuPer"), r.get("memPer"), r.get("diskPer"), r.get("updateTime")])
    return StreamingResponse(io.BytesIO(buf.getvalue().encode("utf-8-sig")),
                             media_type="application/vnd.ms-excel",
                             headers={"Content-Disposition": f"attachment; filename={file or 'export.csv'}"})


@app.get("/largeModel/zipDownLoad")
def llm_zip(request: Request):
    return RedirectResponse("/largeModel/list", status_code=302)


def _csv_response(header, rows, filename):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return StreamingResponse(io.BytesIO(buf.getvalue().encode("utf-8-sig")),
                             media_type="application/vnd.ms-excel",
                             headers={"Content-Disposition": f"attachment; filename={filename}"})


@app.get("/systemInfo/hostListExcel")
def host_list_excel():
    rows = db.list_records("systemInfo")
    return _csv_response(
        ["IP", "主机名称", "系统", "CPU%", "内存%", "磁盘%", "更新时间"],
        [[r.get("hostname"), r.get("hostName"), r.get("osName"), r.get("cpuPer"),
          r.get("memPer"), r.get("diskPer"), r.get("updateTime")] for r in rows],
        "hostList.csv")


@app.get("/largeModel/hostMacListExcel")
def host_mac_excel():
    rows = db.list_records("systemInfo")
    return _csv_response(["IP", "主机名称", "MAC地址"],
                         [[r.get("hostname"), r.get("hostName"), r.get("mac", "")] for r in rows],
                         "hostMacList.csv")


@app.get("/largeModel/hostNetworkNameListExcel")
def host_network_excel():
    rows = db.list_records("systemInfo")
    return _csv_response(["IP", "主机名称", "网卡名称", "上行速率", "下行速率"],
                         [[r.get("hostname"), r.get("hostName"), r.get("networkName", "eth0"),
                           r.get("upSpeed", ""), r.get("downSpeed", "")] for r in rows],
                         "hostNetworkList.csv")


@app.get("/largeModel/hostCpuTemperListExcel")
def host_cpu_temper_excel():
    rows = db.list_records("systemInfo")
    return _csv_response(["IP", "主机名称", "CPU温度", "更新时间"],
                         [[r.get("hostname"), r.get("hostName"), r.get("cpuTemperature", ""),
                           r.get("updateTime")] for r in rows],
                         "hostCpuTemperList.csv")


@app.get("/largeModel/hostDiskPerListExcel")
def host_disk_per_excel():
    rows = db.list_records("systemInfo")
    return _csv_response(["IP", "主机名称", "磁盘总使用率%", "更新时间"],
                         [[r.get("hostname"), r.get("hostName"), r.get("diskPer"),
                           r.get("updateTime")] for r in rows],
                         "hostDiskPerList.csv")


@app.get("/largeModel/hostDiskIoStateListExcel")
def host_disk_io_excel():
    rows = db.list_records("systemInfo")
    return _csv_response(["IP", "主机名称", "磁盘读取速率", "磁盘写入速率", "更新时间"],
                         [[r.get("hostname"), r.get("hostName"), r.get("diskIoRead", ""),
                           r.get("diskIoWrite", ""), r.get("updateTime")] for r in rows],
                         "hostDiskIoStateList.csv")


@app.get("/largeModel/zipDownload")
def llm_zip_download(request: Request, id: str = ""):
    import zipfile
    buf = io.BytesIO()
    ids = [x for x in id.split(",") if x]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for rid in ids:
            rec = db.get_record("largeModel", rid)
            if rec:
                z.writestr(f"largeModel_{rec.get('dateStr', rid)}.txt",
                           json.dumps(rec, ensure_ascii=False, indent=2))
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": "attachment; filename=largeModel.zip"})


@app.post("/hostWarnDiy/saveAdminMenus")
def save_admin_menus():
    # 与原平台一致：个人版返回 error，前端提示需升级专业版
    return PlainTextResponse("error")


# ---------------- 通用资源路由 ----------------
def _fix_encoding(v: str) -> str:
    """部分客户端以 latin-1 字节提交 UTF-8 表单，检测并还原。"""
    try:
        raw = v.encode("latin-1")
    except UnicodeEncodeError:
        return v
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return v
    # 仅当原串含 latin-1 高位字符且还原后出现 CJK 时才替换
    if any(ord(c) > 127 for c in v) and any('\u4e00' <= c <= '\u9fff' for c in decoded):
        return decoded
    return v


def _res_base(res_key: str) -> str:
    url = RESOURCES[res_key]["url"]
    return url.split("/list")[0].split("/systemInfoList")[0].split("?")[0]


def _list_base(res_key: str) -> str:
    return RESOURCES[res_key]["url"].split("?")[0]


def _groups():
    return db.list_records("hostGroup")


def _hosts():
    return db.list_records("systemInfo")


def _render_list(request: Request, res_key: str):
    schema = RESOURCES[res_key]
    params = dict(request.query_params)
    result = engine.query_list(res_key, params)
    extra_filter = schema.get("extra_filter")
    extra_options = db.list_records("dbInfo") if extra_filter else []
    scan_names = sorted({r.get("scanName", "") for r in db.list_records("scanIPMonitor")}) if res_key == "scanIPMonitor" else []
    page_range = list(range(1, result["pages"] + 1))
    if len(page_range) > 9:
        p = result["page"]
        page_range = sorted(set([1, 2, p - 1, p, p + 1, result["pages"] - 1, result["pages"]]))
        page_range = [x for x in page_range if 1 <= x <= result["pages"]]

    def page_url(p):
        return engine.build_query_url(_list_base(res_key), params, page=p)

    active = schema["url"] if schema.get("k8s_type") else schema["url"]
    return tpl(request, "list.html", active,
               schema=schema, res_key=res_key, res_base=_res_base(res_key), list_base=_list_base(res_key),
               result=result, groups=_groups(), extra_filter=extra_filter, extra_options=extra_options,
               scan_names=scan_names, toolbar=schema.get("toolbar", []),
               order_by=result["order_by"], order_type=result["order_type"],
               page_range=page_range, page_url=page_url)


def _render_edit(request: Request, res_key: str, rid: str = "", copy_id: str = ""):
    schema = RESOURCES[res_key]
    if schema.get("pro"):
        return RedirectResponse(f"{_list_base(res_key)}?liceFlage=1", status_code=302)
    record = None
    if rid:
        rec = db.get_record(res_key, rid)
        if rec:
            record = {"id": rid, **rec["data"]}
    elif copy_id:
        rec = db.get_record(res_key, copy_id)
        if rec:
            record = {**rec["data"]}
            record.pop("createTime", None)
    fields = schema.get("edit_fields", [])
    return tpl(request, "edit.html", schema["url"],
               schema=schema, res_key=res_key, res_base=_res_base(res_key),
               fields=fields, record=record, hosts=_hosts(), dbs=db.list_records("dbInfo"))


def _render_view(request: Request, res_key: str, rid: str):
    schema = RESOURCES[res_key]
    rec = db.get_record(res_key, rid)
    if rec is None:
        return RedirectResponse(_list_base(res_key), status_code=302)
    data = rec["data"]
    if res_key == "report":
        hosts = db.list_records("systemInfo")
        stats = {"hosts": len(hosts), "online": sum(1 for h in hosts if h.get("state") == "1"),
                 "warns": sum(1 for l in db.list_records("log") if str(l.get("logType")) in ("1", "3")),
                 "dbs": db.count_records("dbInfo")}
        items = [
            ("主机在线率", f"{stats['online']}/{stats['hosts']}", '<span class="badge bg-success">正常</span>'),
            ("CPU使用率>90%主机", str(sum(1 for h in hosts if float(h.get("cpuPer", 0)) >= 90)), '<span class="badge bg-warning">关注</span>'),
            ("内存使用率>90%主机", str(sum(1 for h in hosts if float(h.get("memPer", 0)) >= 90)), '<span class="badge bg-warning">关注</span>'),
            ("数据库连接", f"{sum(1 for d in db.list_records('dbInfo') if d.get('state') == '1')}/{stats['dbs']} 在线", '<span class="badge bg-success">正常</span>'),
            ("告警处理", f"近期告警 {stats['warns']} 条", '<span class="badge bg-primary">已记录</span>'),
        ]
        chart_data = [{"item": "主机", "count": stats["hosts"]}, {"item": "进程", "count": db.count_records("appInfo")},
                      {"item": "数据库", "count": stats["dbs"]}, {"item": "端口", "count": db.count_records("portInfo")},
                      {"item": "服务接口", "count": db.count_records("heathMonitor")}]
        return tpl(request, "report_view.html", schema["url"], record={"id": rid, **data},
                   stats=stats, items=items, chart_data=chart_data)
    # 通用详情：字段标签映射
    labels = {f["name"]: f["label"] for f in schema.get("edit_fields", [])}
    for col in schema.get("columns", []):
        labels.setdefault(col[1], col[0])
    labels.update({"createTime": "添加时间", "updateTime": "更新时间", "state": "状态", "groupName": "标签"})
    items = [(labels.get(k, k), v) for k, v in data.items() if not k.startswith("_") and k not in ("passwd", "hostPasswd")]
    if "passwd" in data:
        items.append(("密码", "******"))
    return tpl(request, "view.html", schema["url"],
               view_title=schema.get("view_title", f"查看{schema['title']}"), items=items)


async def _save(request: Request, res_key: str):
    schema = RESOURCES[res_key]
    form = await request.form()
    data = {}
    for k in form.keys():
        if k in ("id", "file"):
            continue
        v = form.get(k)
        if isinstance(v, str):
            data[k] = _fix_encoding(v)
    rid = form.get("id", "")
    # 动态行模式下，行字段在 xxx_{num} 中，跳过对应基础字段的必填校验
    row_names = {dn for dn, _ in schema.get("data_rows", [])}
    has_rows = any("_" in k and k.rsplit("_", 1)[-1].isdigit()
                   and k.rsplit("_", 1)[0] in row_names and data.get(k) for k in data)
    # 必填校验
    for fd in schema.get("edit_fields", []):
        if has_rows and fd["name"] in row_names:
            continue
        if fd.get("required") and not data.get(fd["name"]):
            return tpl(request, "edit.html", schema["url"], schema=schema, res_key=res_key,
                       res_base=_res_base(res_key), fields=schema.get("edit_fields", []),
                       record={"id": rid, **data}, hosts=_hosts(), dbs=db.list_records("dbInfo"),
                       error=f"请填写{fd['label']}")
    # 关联名称补全
    if res_key == "dbTable" and data.get("dbInfoId"):
        dbr = db.get_record("dbInfo", data["dbInfoId"])
        if dbr:
            data["dbAliasName"] = dbr["data"].get("aliasName", "")
    if data.get("groupId"):
        for g in _groups():
            if g["id"] == data["groupId"]:
                data["groupName"] = g["groupName"]
    # 动态行（添加一行）：收集 xxx_{num} 字段为独立记录，与原平台一致
    extra_rows = []
    if row_names:
        nums = sorted({int(k.rsplit("_", 1)[-1]) for k in data
                       if "_" in k and k.rsplit("_", 1)[-1].isdigit()
                       and k.rsplit("_", 1)[0] in row_names})
        base_data = {k: v for k, v in data.items()
                     if not ("_" in k and k.rsplit("_", 1)[-1].isdigit()
                             and k.rsplit("_", 1)[0] in row_names)}
        base_data.pop("dataFromIndex", None)
        for n in nums:
            row = dict(base_data)
            for dn in row_names:
                if data.get(f"{dn}_{n}"):
                    row[dn] = data[f"{dn}_{n}"]
            if any(row.get(dn) for dn in row_names):
                extra_rows.append(row)
        data = base_data
    # 新记录默认状态
    def _defaults(d):
        d.setdefault("state", "1")
        d.setdefault("active", "1")
        if res_key == "log":
            d.setdefault("logType", "4")
        return d
    if not rid:
        if extra_rows:
            for row in extra_rows:
                db.insert_record(res_key, _defaults(row))
            db.insert_record("log", {"summary": f"添加{schema['title']}记录 {len(extra_rows)} 条", "logType": "4",
                                     "detail": json.dumps(extra_rows, ensure_ascii=False)[:500], "createTime": db.now_str()})
        else:
            rid = db.insert_record(res_key, _defaults(data))
            db.insert_record("log", {"summary": f"添加{schema['title']}记录", "logType": "4",
                                     "detail": json.dumps(data, ensure_ascii=False)[:500], "createTime": db.now_str()})
    else:
        db.update_record(res_key, rid, data)
        for row in extra_rows:
            db.insert_record(res_key, _defaults(row))
        db.insert_record("log", {"summary": f"修改{schema['title']}记录", "logType": "4",
                                 "detail": json.dumps(data, ensure_ascii=False)[:500], "createTime": db.now_str()})
    return RedirectResponse(_list_base(res_key), status_code=302)


def _register_resource_routes(res_key: str):
    schema = RESOURCES[res_key]
    base = _res_base(res_key)
    list_path = schema["url"].split("?")[0]

    async def list_handler(request: Request):
        return _render_list(request, res_key)

    async def edit_handler(request: Request, id: str = "", copyId: str = ""):
        return _render_edit(request, res_key, id, copyId)

    async def save_handler(request: Request):
        return await _save(request, res_key)

    async def del_handler(request: Request, id: str = ""):
        if request.method == "POST" and not id:
            form = await request.form()
            id = form.get("id", "")
        ids = [x for x in id.split(",") if x]
        if ids:
            db.delete_records(res_key, ids)
            db.insert_record("log", {"summary": f"删除{schema['title']}记录 {len(ids)} 条", "logType": "4",
                                     "detail": ",".join(ids), "createTime": db.now_str()})
        if request.method == "POST":
            return PlainTextResponse("success")
        return RedirectResponse(list_path, status_code=302)

    async def view_handler(request: Request, id: str = ""):
        return _render_view(request, res_key, id)

    async def update_active(request: Request):
        form = await request.form()
        ids = [x for x in form.get("id", "").split(",") if x]
        active = form.get("active", "1")
        for rid in ids:
            db.update_record(res_key, rid, {"active": active})
        return PlainTextResponse("success")

    async def update_group(request: Request):
        form = await request.form()
        ids = [x for x in form.get("ids", "").split(",") if x]
        gid = form.get("groupId", "")
        gname = ""
        for g in _groups():
            if g["id"] == gid:
                gname = g["groupName"]
        for rid in ids:
            db.update_record(res_key, rid, {"groupId": gid, "groupName": gname})
        return PlainTextResponse("success")

    async def test_heath(request: Request, id: str = ""):
        rec = db.get_record(res_key, id)
        if rec is None:
            return PlainTextResponse("记录不存在")
        if schema.get("pro"):
            return PlainTextResponse("noPro")
        # 复刻版模拟探测：更新状态与耗时
        import random
        ms = random.randint(3, 120)
        db.update_record(res_key, id, {"state": "1", "resTimes": ms, "updateTime": db.now_str()})
        return PlainTextResponse("success")

    async def excel_export(request: Request):
        rows = db.list_records(res_key)
        if res_key == "agentRunState":
            from .agent_api import run_state_view
            now = time.time()
            rows = [run_state_view(r, now) for r in rows]
        cols = schema.get("columns", [])
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([c[0] for c in cols])
        for r in rows:
            w.writerow([r.get(c[1], "") for c in cols])
        return StreamingResponse(io.BytesIO(buf.getvalue().encode("utf-8-sig")),
                                 media_type="application/vnd.ms-excel",
                                 headers={"Content-Disposition": f"attachment; filename={res_key}.csv"})

    app.add_api_route(list_path, list_handler, methods=["GET"], response_class=HTMLResponse)
    if not schema.get("readonly"):
        app.add_api_route(f"{base}/edit", edit_handler, methods=["GET"], response_class=HTMLResponse)
        app.add_api_route(f"{base}/save", save_handler, methods=["POST"])
    app.add_api_route(f"{base}/del", del_handler, methods=["GET", "POST"])
    app.add_api_route(f"{base}/view", view_handler, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route(f"{base}/updateActive", update_active, methods=["POST"])
    app.add_api_route(f"{base}/updateGroupId", update_group, methods=["POST"])
    app.add_api_route(f"{base}/testHeath", test_heath, methods=["GET"])
    app.add_api_route(f"{base}/excelExport", excel_export, methods=["GET"])

    if schema.get("batch"):
        async def batch_handler(request: Request):
            fields = schema.get("edit_fields", [])
            row_names = {"appInfo": ["appPid", "appName"], "portInfo": ["telnetIp", "port", "portName"],
                         "dockerInfo": ["dockerId", "dockerName"], "fileSafe": ["fileName", "filePath", "fileSign"],
                         "dceInfo": ["hostname", "remark", "orderNum"]}.get(res_key, [])
            common = [f for f in fields if f["name"] not in row_names]
            rowf = [f for f in fields if f["name"] in row_names]
            return tpl(request, "edit_batch.html", schema["url"], schema=schema,
                       res_base=base, common_fields=common, row_fields=rowf, hosts=_hosts())

        async def save_batch(request: Request):
            form = await request.form()
            common = {k: form.get(k) for k in form.keys() if not (k.rsplit("_", 1)[-1].isdigit() and "_" in k)}
            # 收集行号
            nums = set()
            for k in form.keys():
                if "_" in k:
                    tail = k.rsplit("_", 1)[-1]
                    if tail.isdigit():
                        nums.add(int(tail))
            count = 0
            for n in sorted(nums):
                row = dict(common)
                for k in form.keys():
                    if k.endswith(f"_{n}"):
                        row[k.rsplit("_", 1)[0]] = form.get(k)
                if any(row.values()):
                    row.setdefault("state", "1")
                    db.insert_record(res_key, row)
                    count += 1
            db.insert_record("log", {"summary": f"批量添加{schema['title']} {count} 条", "logType": "4",
                                     "detail": "", "createTime": db.now_str()})
            return RedirectResponse(list_path, status_code=302)

        app.add_api_route(f"{base}/editBatch", batch_handler, methods=["GET"], response_class=HTMLResponse)
        app.add_api_route(f"{base}/saveBatch", save_batch, methods=["POST"])


for _key in RESOURCES:
    if _key.startswith("k8s_"):
        continue  # K8S 由下方专用 dataType 路由统一分发，避免同路径重复注册
    _register_resource_routes(_key)


# K8S dataType 路由（同一 list 路径带查询参数，已由 k8s_* schema 的 k8s_type 过滤处理）
@app.get("/k8sMonitor/list", response_class=HTMLResponse)
def k8s_list(request: Request, dataType: str = "service"):
    key = f"k8s_{dataType}"
    if key not in RESOURCES:
        key = "k8s_service"
    resp = _render_list(request, key)
    return resp


# PING 导入监控主机
@app.post("/dceInfo/importHost")
def dce_import_host():
    hosts = db.list_records("systemInfo")
    existing = {r.get("hostname") for r in db.list_records("dceInfo")}
    count = 0
    for h in hosts:
        if h.get("hostname") not in existing:
            db.insert_record("dceInfo", {
                "hostname": h["hostname"], "remark": h.get("hostName", ""), "resTimes": 1,
                "state": h.get("state", "1"), "active": "1", "warnLevel": "WARN",
                "groupId": h.get("groupId", ""), "groupName": h.get("groupName", ""),
            })
            count += 1
    return PlainTextResponse(str(count))


# 主机备注保存（systemInfo 特殊：modal 保存）
@app.post("/systemInfo/save")
async def systeminfo_save(request: Request):
    form = await request.form()
    rid = form.get("id", "")
    remark = form.get("remark", "")
    if rid:
        db.update_record("systemInfo", rid, {"remark": remark})
    return RedirectResponse("/systemInfo/systemInfoList", status_code=302)



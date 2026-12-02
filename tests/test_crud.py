# -*- coding: utf-8 -*-
"""通用资源 CRUD / 启停 / 设标签 / 批量 / 动态行 / 排序分页过滤 / 导出 / 专业版限制 / 运行时长排序。"""
import re
import time

import pytest

from app import db
from app.agent_api import parse_duration


def _first_id(res):
    rows = db.list_records(res)
    return rows[0]["id"] if rows else None


# ---------- 标签管理 CRUD（含中文） ----------

def test_hostgroup_crud_utf8(auth_client):
    r = auth_client.post("/hostGroup/save", data={"groupName": "pytest中文标签", "remark": "测试备注"},
                         follow_redirects=False)
    assert r.status_code == 302
    rows = [x for x in db.list_records("hostGroup") if x["groupName"] == "pytest中文标签"]
    assert rows, "中文标签保存失败或乱码"
    rid = rows[0]["id"]
    # 搜索
    r2 = auth_client.get("/hostGroup/list?groupName=pytest中文标签")
    assert "pytest中文标签" in r2.text
    # 修改
    auth_client.post("/hostGroup/save", data={"id": rid, "groupName": "pytest中文标签2", "remark": "改"})
    assert db.get_record("hostGroup", rid)["data"]["groupName"] == "pytest中文标签2"
    # 删除
    r3 = auth_client.get(f"/hostGroup/del?id={rid}", follow_redirects=False)
    assert r3.status_code == 302
    assert db.get_record("hostGroup", rid) is None


# ---------- 端口监测：添加/启停/设标签/删除 ----------

def test_portinfo_lifecycle(auth_client):
    r = auth_client.post("/portInfo/save", data={
        "hostname": "192.168.0.10", "portType": "TCP", "telnetIp": "192.168.0.10",
        "port": "65432", "portName": "pytest端口", "warnLevel": "WARN", "active": "1"},
        follow_redirects=False)
    assert r.status_code == 302
    rows = [x for x in db.list_records("portInfo") if x.get("portName") == "pytest端口"]
    assert rows
    rid = rows[0]["id"]
    # 停止监控
    r2 = auth_client.post("/portInfo/updateActive", data={"id": rid, "active": "2"})
    assert r2.text == "success"
    assert db.get_record("portInfo", rid)["data"]["active"] == "2"
    page = auth_client.get("/portInfo/list")
    assert "停止监控" in page.text
    # 设标签
    gid = _first_id("hostGroup")
    r3 = auth_client.post("/portInfo/updateGroupId", data={"ids": rid, "groupId": gid})
    assert r3.text == "success"
    assert db.get_record("portInfo", rid)["data"]["groupId"] == gid
    # 删除（POST 批量协议）
    r4 = auth_client.post("/portInfo/del", data={"id": rid})
    assert r4.text == "success"
    assert db.get_record("portInfo", rid) is None


# ---------- 动态行（编辑页"添加一行"） ----------

def test_edit_dynamic_rows(auth_client):
    page = auth_client.get("/portInfo/edit")
    assert 'name="dataFromIndex"' in page.text
    assert "dataHideContent" in page.text and "telnetIp_{num}" in page.text
    before = db.count_records("portInfo")
    r = auth_client.post("/portInfo/save", data={
        "hostname": "192.168.0.10", "portType": "TCP", "warnLevel": "WARN", "active": "1",
        "dataFromIndex": "1",
        "telnetIp_0": "192.168.0.10", "port_0": "65433", "portName_0": "pytest动态行1",
        "telnetIp_1": "192.168.0.10", "port_1": "65434", "portName_1": "pytest动态行2"},
        follow_redirects=False)
    assert r.status_code == 302
    assert db.count_records("portInfo") == before + 2
    ids = [x["id"] for x in db.list_records("portInfo") if str(x.get("portName", "")).startswith("pytest动态行")]
    auth_client.post("/portInfo/del", data={"id": ",".join(ids)})


# ---------- 批量添加 ----------

def test_batch_add(auth_client):
    page = auth_client.get("/portInfo/editBatch")
    assert page.status_code == 200
    before = db.count_records("portInfo")
    r = auth_client.post("/portInfo/saveBatch", data={
        "hostname": "192.168.0.10", "portType": "TCP", "warnLevel": "WARN", "active": "1",
        "telnetIp_1": "192.168.0.10", "port_1": "65435", "portName_1": "pytest批量1",
        "telnetIp_2": "192.168.0.10", "port_2": "65436", "portName_2": "pytest批量2"},
        follow_redirects=False)
    assert r.status_code == 302
    assert db.count_records("portInfo") == before + 2
    ids = [x["id"] for x in db.list_records("portInfo") if str(x.get("portName", "")).startswith("pytest批量")]
    auth_client.post("/portInfo/del", data={"id": ",".join(ids)})


# ---------- 排序 / 分页 / 过滤 ----------

def test_order_and_paging(auth_client):
    r = auth_client.get("/systemInfo/systemInfoList?orderBy=CPU_PER&orderType=desc")
    assert r.status_code == 200
    r2 = auth_client.get("/systemInfo/systemInfoList?page=1")
    assert "page-link" in r2.text


def test_state_filter(auth_client):
    r = auth_client.get("/systemInfo/systemInfoList?state=2")
    assert r.status_code == 200
    assert "已离线" in r.text


def test_log_type_filter(auth_client):
    r = auth_client.get("/log/list?logType=1")
    assert r.status_code == 200


# ---------- 连接测试 / 导出 ----------

def test_testheath(auth_client):
    rid = _first_id("dbInfo")
    r = auth_client.get(f"/dbInfo/testHeath?id={rid}")
    assert r.text == "success"


def test_excel_export(auth_client):
    r = auth_client.get("/portInfo/excelExport")
    assert r.status_code == 200
    assert "attachment" in r.headers.get("content-disposition", "")
    assert "Telnet" in r.content.decode("utf-8-sig")


@pytest.mark.parametrize("path", ["/systemInfo/hostListExcel", "/largeModel/hostMacListExcel",
                                  "/largeModel/hostNetworkNameListExcel", "/largeModel/hostCpuTemperListExcel",
                                  "/largeModel/hostDiskPerListExcel", "/largeModel/hostDiskIoStateListExcel"])
def test_llm_exports(auth_client, path):
    r = auth_client.get(path)
    assert r.status_code == 200
    assert "attachment" in r.headers.get("content-disposition", "")


# ---------- 专业版限制（与原平台一致） ----------

@pytest.mark.parametrize("res", ["customInfo", "snmpDeepInfo", "taskJobInfo"])
def test_pro_edit_redirect(auth_client, res):
    r = auth_client.get(f"/{res}/edit", follow_redirects=False)
    assert r.status_code == 302
    assert "liceFlage=1" in r.headers["location"]


def test_pro_testheath_noPro(auth_client):
    rid = _first_id("customInfo")
    r = auth_client.get(f"/customInfo/testHeath?id={rid}")
    assert r.text == "noPro"


def test_admin_menus_pro_error(auth_client):
    r = auth_client.post("/hostWarnDiy/saveAdminMenus", data={"menuIds": ",/dash/main,"})
    assert r.text == "error"


# ---------- 邮件设置 / 指令下发 / PING 导入 ----------

def test_mailset_save(auth_client):
    r = auth_client.post("/mailset/save", data={
        "fromMailName": "pytest@qq.com", "fromPwd": "x", "smtpHost": "smtp.qq.com",
        "smtpPort": "465", "smtpSSL": "1", "toMail": "b@qq.com", "javaxMail": "1"},
        follow_redirects=False)
    assert r.status_code in (200, 302)
    assert db.get_setting("mail_from") == "pytest@qq.com"
    db.set_setting("mail_from", "")


def test_shellinfo_save(auth_client):
    r = auth_client.post("/shellInfo/save", data={
        "hostnames": "192.168.0.10", "shellName": "pytest指令", "shell": "uptime",
        "shellType": "1"}, follow_redirects=False)
    assert r.status_code == 302
    rows = [x for x in db.list_records("shellInfo") if x.get("shellName") == "pytest指令"]
    assert rows
    auth_client.post("/shellInfo/del", data={"id": rows[0]["id"]})


def test_dce_import_host(auth_client):
    before = db.count_records("dceInfo")
    r = auth_client.post("/dceInfo/importHost")
    assert r.status_code == 200
    assert db.count_records("dceInfo") >= before


# ---------- hostWarnDiy yes/no 渲染 ----------

def test_hostwardiy_onoff(auth_client):
    page = auth_client.get("/hostWarnDiy/list")
    assert page.status_code == 200
    assert "设置管理员菜单" in page.text
    edit = auth_client.get("/hostWarnDiy/edit")
    for name in ["memWarnLevel", "speedWarnLevel", "customWarnMail", "customWarnAccountKey",
                 "upSpeedMail", "downSpeedMail", "hostLoginWarnLevel"]:
        assert f'name="{name}"' in edit.text, name
    assert 'value="yes"' in edit.text

# ---------- 终端运行统计：时长排序按秒数 ----------

def test_runstate_duration_order(auth_client):
    """中文时长排序须按秒数比较（'10小时' 不能排在 '2小时' 之前）。"""
    now = time.time()
    ids = []
    for ip, sec in (("10.88.88.1", 3600), ("10.88.88.2", 36000), ("10.88.88.3", 7200)):
        rid = db.insert_record("agentRunState", {
            "hostname": ip, "hostName": ip, "state": "1",
            "statStartTime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - sec)),
            "lastOnlineTime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            "onlineTime": "0小时", "downTime": "0小时",
            "_onlineSec": sec, "_downSec": 0, "_lastTick": now})
        ids.append(rid)
    try:
        r = auth_client.get("/agentRunState/list?orderBy=ONLINE_TIME&orderType=DESC&hostname=10.88.88")
        assert r.status_code == 200
        trs = re.findall(r"<tr>(.*?)</tr>", r.text, re.S)
        online = []
        for tr in trs:
            if "10.88.88." not in tr:
                continue
            tds = re.findall(r"<td>(.*?)</td>", tr, re.S)
            # 列序：checkbox/序号/系统/IP/主机名称/累计在线时长/...
            online.append(parse_duration(tds[5]))
        assert len(online) == 3, f"应命中 3 条测试记录: {online}"
        assert online == sorted(online, reverse=True), f"时长未按秒数降序: {online}"
        assert online[0] >= 36000
    finally:
        db.delete_records("agentRunState", ids)

# -*- coding: utf-8 -*-
"""全菜单页面可达性 + 仪表盘 / 拓扑 / 大屏 / 特殊页面。"""
import json
import os
import re

import pytest

from app.main import MENU, DAPING_PATHS
from app.resources import RESOURCES

MENU_URLS = [it["url"] for g in MENU for it in g["items"]]


@pytest.mark.parametrize("url", MENU_URLS)
def test_menu_page_reachable(auth_client, url):
    r = auth_client.get(url)
    assert r.status_code == 200, url
    assert len(r.text) > 5000, url
    assert "nav-sidebar" in r.text


def test_menu_count():
    assert len(MENU_URLS) == 52  # 52 个菜单入口（含软件资产），渲染后含 7 个分组标题共 59 项


def test_dashboard_cards_and_charts(auth_client):
    r = auth_client.get("/dash/main")
    for kw in ["监控主机", "内存总和", "CPU核数总和", "磁盘容量总和", "传输总速率"]:
        assert kw in r.text
    for cid in ["chartInfoByte", "chartInfoLoad", "chartCpuMemPer", "chartInfoList1",
                "chartInfoHuantu", "chartInfoList2", "chartInfoList3"]:
        assert cid in r.text
    assert "const data1" in r.text or "var data1" in r.text


def test_public_dashboard(auth_client):
    r = auth_client.get("/dash/main?dashView=1")
    assert r.status_code == 200
    assert "nav-sidebar" not in r.text


@pytest.mark.parametrize("page,nodes_min", [("tuopuListHost", 12), ("tuopuListSt", 6),
                                            ("tuopuListSnmp", 3), ("tuopuListSnmpDeep", 1)])
def test_tuopu(auth_client, page, nodes_min):
    r = auth_client.get(f"/tuopu/{page}")
    assert r.status_code == 200
    m = re.search(r"const data = (\{.*?\});", r.text, re.S)
    assert m, "拓扑 graph 数据未注入"
    nodes = json.loads(m.group(1))["nodes"]
    assert len(nodes) >= nodes_min + 1  # +1 中心 Server 节点
    assert nodes[0]["id"] == "server"


def test_daping_list(auth_client):
    r = auth_client.get("/daping/list")
    assert r.status_code == 200
    assert "daping" in r.text


@pytest.mark.parametrize("path", DAPING_PATHS)
def test_daping_render(client, path):
    """12 个大屏免登录可访问，真实数据渲染，无模板残留。"""
    r = client.get(path)  # 未登录 client：验证免登录
    assert r.status_code == 200, path
    assert len(r.text) > 3000, path
    assert "{{" not in r.text and "{%" not in r.text, path
    assert "dapingRefreshTimes" in r.text, path
    assert "专业版" not in r.text, path


def test_daping_v1_data(client):
    r = client.get("/daping/index")
    m = re.search(r"const middleDataList = (\[[^\]]*\])", r.text)
    assert m, "middleDataList 未渲染"
    vals = json.loads(m.group(1))
    assert len(vals) == 9  # CPU/内存/存储 × 最高/平均/最低
    m2 = re.search(r"const systemTop10NameList = (\[[^\]]*\])", r.text)
    assert m2 and len(json.loads(m2.group(1))) >= 1


def test_daping_v2_data(client):
    r = client.get("/dapingNew/index")
    m = re.search(r"const totalSystemInfoSize = (\d+)", r.text)
    assert m and int(m.group(1)) >= 12  # 种子主机数
    assert "const windowsSize = 2" in r.text  # 种子含 2 台 Windows
    m2 = re.search(r"const hostNameTop6List = (\[.*?\]);", r.text)
    assert m2 and len(json.loads(m2.group(1))) == 6


def test_daping_v4_eval_arrays(client):
    r = client.get("/dapingFour/index")
    # v4 用 eval() 消费，必须是 JS 数组字面量字符串（tojson 后为带引号字符串）
    m = re.search(r"var resultListCpuTime =  eval\((\".*?\")\);", r.text)
    assert m, "resultListCpuTime 非字符串字面量"
    arr = json.loads(json.loads(m.group(1)))
    assert len(arr) == 10


def test_daping_v5_g2(client):
    r = client.get("/dapingFive/index")
    m = re.search(r"const allDataChartJson = (\[.*?\]);", r.text)
    assert m
    data = json.loads(m.group(1))
    assert all(set(d) == {"name", "value", "state"} for d in data)
    assert {d["state"] for d in data} == {"总数量", "已离线"}


def test_daping_v12_state_filter(client):
    all_body = client.get("/dapingTwelve/index").text
    ok_body = client.get("/dapingTwelve/index?state=1").text
    bad_body = client.get("/dapingTwelve/index?state=2").text

    def grid_icons(body):
        grid = body[body.find('id="grid"'):body.find('id="tip"')]
        return grid.count('<div class="s ok"'), grid.count('<div class="s bad"')

    a_ok, a_bad = grid_icons(all_body)
    o_ok, o_bad = grid_icons(ok_body)
    b_ok, b_bad = grid_icons(bad_body)
    assert a_ok == o_ok and o_bad == 0      # 只看在线
    assert a_bad == b_bad and b_ok == 0     # 只看离线
    assert a_ok + a_bad >= 12


def test_daping_v3_state_filter(client):
    body = client.get("/dapingThree/index?state=1").text
    nav = body[body.find("listnav1"):body.find("boxfoot", body.find("listnav1"))]
    assert "text-red" not in nav  # 在线过滤后主机列表无离线红字


def test_daping_v6_switch(client):
    r = client.get("/dapingSix/index")
    assert r.status_code == 200
    assert "系统日志摘要" in r.text
    assert "__sw" not in r.text  # switch 已完全展开


@pytest.mark.parametrize("path", ["/mailset/list", "/warnScript/list", "/nginxMonitor/toAddView",
                                  "/AIPage/list", "/ssh2/view", "/largeModel/list",
                                  "/systemInfo/systemInfoList"])
def test_special_pages(auth_client, path):
    r = auth_client.get(path)
    assert r.status_code == 200


def test_k8s_default_service(auth_client):
    r = auth_client.get("/k8sMonitor/list")
    assert "ServiceName" in r.text
    r2 = auth_client.get("/k8sMonitor/list?dataType=node")
    assert "NodeName" in r2.text


def test_static_assets(auth_client):
    for p in ["/static/AdminLTE/dist/css/adminlte.min.css",
              "/static/AdminLTE/plugins/jquery/jquery.min.js",
              "/static/js/footer.js", "/static/js/llm.js", "/static/js/hostWarnDiy.js"]:
        r = auth_client.get(p)
        assert r.status_code == 200, p
        assert len(r.content) > 100, p


# ---------- 推广横幅 / 远程脚本注入已清除 ----------

def test_no_promo_banner(auth_client):
    """页面不再含推广横幅容器、价格文案与升级外链。"""
    for path in ["/dash/main", "/agentRunState/list", "/systemInfo/systemInfoList", "/login/toLogin"]:
        r = auth_client.get(path)
        assert r.status_code == 200, path
        for kw in ["headBanner1", "119/年", "试用20", "🎉", "wuzheng.com/help"]:
            assert kw not in r.text, f"{path} 残留推广内容 {kw}"


def test_adminlte_js_no_remote_injection(auth_client):
    """adminlte.js 不再从外网拉取 new-version.min.js 注入横幅。"""
    r = auth_client.get("/static/AdminLTE/dist/js/adminlte.js")
    assert r.status_code == 200
    for kw in ["getVersion", "getScript", "gstart", "wgcloud/js", "new-version"]:
        assert kw not in r.text, f"adminlte.js 残留注入代码 {kw}"
    assert "doHandleYear" in r.text  # 版权年份功能保留


def test_pro_notice_removed(client):
    r = client.get("/proNotice", follow_redirects=False)
    assert r.status_code in (302, 307, 401, 404)
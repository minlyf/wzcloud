# -*- coding: utf-8 -*-
"""登录协议 / 会话 / 主题切换（与原平台契约一致）。"""
from conftest import MD5_111111


def test_login_page(client):
    r = client.get("/login/toLogin")
    assert r.status_code == 200
    assert "md5pwd" in r.text and "WZCLOUD" in r.text


def test_unauthenticated_redirect(client):
    r = client.get("/systemInfo/systemInfoList", follow_redirects=False)
    assert r.status_code == 302
    assert "/login/toLogin" in r.headers["location"]


def test_login_wrong_password(client):
    r = client.post("/login/login", data={"userName": "admin", "passwd": "********", "md5pwd": "0" * 32})
    assert r.status_code == 200
    assert "账号或密码错误" in r.text


def test_login_success_sets_cookie(client):
    r = client.post("/login/login", data={"userName": "admin", "passwd": "********", "md5pwd": MD5_111111},
                    follow_redirects=False)
    assert r.status_code in (200, 302)
    assert client.cookies.get("wzcloud-server")


def test_theme_switch(auth_client):
    for theme, cls in [("2", "bg-dark"), ("3", "bg-success"), ("4", "bg-teal")]:
        r = auth_client.post(f"/warnInfo/switchTheme?themeName={theme}")
        assert r.text == "success"
        page = auth_client.get("/dash/main")
        assert cls in page.text
    auth_client.post("/warnInfo/switchTheme?themeName=1")


def test_theme_invalid(auth_client):
    r = auth_client.post("/warnInfo/switchTheme?themeName=99")
    assert r.text != "success"


def test_swap_menu(auth_client):
    r = auth_client.post("/login/ajaxSwapMenuState")
    assert r.text == "success"
    auth_client.post("/login/ajaxSwapMenuState")


def test_logout(client):
    client.post("/login/login", data={"userName": "admin", "passwd": "********", "md5pwd": MD5_111111})
    r = client.get("/login/logout", follow_redirects=False)
    assert r.status_code == 302
    r2 = client.get("/dash/main", follow_redirects=False)
    assert r2.status_code == 302
    # 恢复登录供后续用例
    client.post("/login/login", data={"userName": "admin", "passwd": "********", "md5pwd": MD5_111111})
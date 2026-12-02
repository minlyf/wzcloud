# -*- coding: utf-8 -*-
"""pytest 公共夹具：临时数据库 + 已登录 TestClient。"""
import hashlib
import os
import sys
import tempfile

import pytest

SERVER_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server")
sys.path.insert(0, SERVER_DIR)

# 必须在导入 app 之前指定临时库
_TMP_DB = tempfile.NamedTemporaryFile(prefix="wgclone_test_", suffix=".db", delete=False)
_TMP_DB.close()
os.environ["WGCLONE_DB"] = _TMP_DB.name
os.environ["WGCLONE_SEED"] = "1"  # 测试依赖演示种子数据（生产默认关闭）
os.environ["WG_TSDB"] = "0"  # 单测不依赖外部 VictoriaMetrics

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

MD5_111111 = hashlib.md5(b"111111").hexdigest()


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c
    try:
        os.unlink(_TMP_DB.name)
    except OSError:
        pass


@pytest.fixture(scope="session")
def auth_client(client):
    r = client.post("/login/login", data={"userName": "admin", "passwd": "********", "md5pwd": MD5_111111},
                    follow_redirects=False)
    assert r.status_code in (200, 302)
    assert "wzcloud-server" in client.cookies
    return client
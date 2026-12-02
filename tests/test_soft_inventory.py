# -*- coding: utf-8 -*-
"""软件资产探测模块单测：版本解析、jar manifest、目录扫描（编译安装场景）。"""
import os
import sys
import zipfile

import pytest

AGENT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agent")
sys.path.insert(0, AGENT_DIR)

import soft_inventory as si  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_dirs():
    """隔离用例：备份并还原 SOFTWARE dirs，避免注入的假目录跨用例泄漏。"""
    backup = {k: list(v.get("dirs", [])) for k, v in si.SOFTWARE.items()}
    yield
    for k, v in backup.items():
        si.SOFTWARE[k]["dirs"] = v


def test_parse_version():
    assert si.parse_version('java version "21.0.8" 2025-07-15', [r'version "([^"]+)"']) == "21.0.8"
    assert si.parse_version("nginx version: nginx/1.24.0", si.SOFTWARE["nginx"]["vregex"]) == "1.24.0"
    assert si.parse_version("redis-server 7.2.3", [r"(\d+\.\d+\.\d+)"]) == "7.2.3"
    assert si.parse_version("", ["x"]) == ""
    assert si.parse_version("no digits here", []) == ""


def test_jar_manifest_version(tmp_path):
    jar = tmp_path / "catalina.jar"
    with zipfile.ZipFile(jar, "w") as z:
        z.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\nImplementation-Version: 9.0.75\r\n")
    assert si._jar_manifest_version(str(jar)) == "9.0.75"
    # 无 manifest → 空
    jar2 = tmp_path / "empty.jar"
    with zipfile.ZipFile(jar2, "w") as z:
        z.writestr("x", "y")
    assert si._jar_manifest_version(str(jar2)) == ""
    assert si._jar_manifest_version(str(tmp_path / "none.jar")) == ""


def test_compile_install_scan(tmp_path):
    """编译安装场景：无包管理登记，靠特征文件 + jar manifest 扫到版本。"""
    # tomcat
    tom = tmp_path / "tomcat"
    (tom / "lib").mkdir(parents=True)
    (tom / "conf").mkdir()
    (tom / "conf" / "server.xml").write_text("<Server/>")
    with zipfile.ZipFile(tom / "lib" / "catalina.jar", "w") as z:
        z.writestr("META-INF/MANIFEST.MF", "Implementation-Version: 10.1.16\r\n")
    # kafka
    kaf = tmp_path / "kafka"
    (kaf / "libs").mkdir(parents=True)
    (kaf / "config").mkdir()
    (kaf / "config" / "server.properties").write_text("broker.id=0")
    (kaf / "libs" / "kafka_2.13-3.6.0.jar").write_text("")
    # rocketmq
    rmq = tmp_path / "rocketmq"
    (rmq / "lib").mkdir(parents=True)
    (rmq / "bin").mkdir(parents=True)
    (rmq / "bin" / "mqnamesrv").write_text("#!/bin/sh")
    with zipfile.ZipFile(rmq / "lib" / "rocketmq-namesrv-4.9.4.jar", "w") as z:
        z.writestr("META-INF/MANIFEST.MF", "Implementation-Version: 4.9.4\r\n")
    # jdk（release 文件）
    jdk = tmp_path / "jdk-17.0.2"
    (jdk / "bin").mkdir(parents=True)
    (jdk / "release").write_text('JAVA_VERSION="17.0.2"\n')
    (jdk / "bin" / "java").write_text("")

    for key, d in (("tomcat", tom), ("kafka", kaf), ("rocketmq", rmq), ("java", jdk)):
        si.SOFTWARE[key]["dirs"] = [str(d)] + si.SOFTWARE[key]["dirs"]
    out = {}
    si._dir_probe("tomcat", out)
    si._dir_probe("kafka", out)
    si._dir_probe("rocketmq", out)
    si._dir_probe("java", out)
    got = {k[:-5]: lst[0]["version"] for k, lst in out.items() if k.endswith("_list") and lst}
    assert got.get("tomcat") == "10.1.16", got
    assert got.get("kafka") == "3.6.0", got
    assert got.get("rocketmq") == "4.9.4", got
    assert got.get("java") == "17.0.2", got


def test_sqlserver_build_map():
    assert si._sqlserver_product("15.0.2000.5") == "SQL Server 2019"
    assert si._sqlserver_product("16.0.1000.6") == "SQL Server 2022"
    assert si._sqlserver_product("10.50.1600.1") == "SQL Server 2008 R2"
    assert si._sqlserver_product("") == ""


def test_scan_returns_list():
    """全量扫描在真实机器上不抛异常，返回 list[dict] 且字段齐全。"""
    items = si.scan_software()
    assert isinstance(items, list)
    for it in items:
        assert it["name"] in si.SOFTWARE
        assert {"version", "path", "source", "pid", "updateTime"} <= set(it)


def test_rabbitmq_version_not_erlang(monkeypatch):
    """RabbitMQ 版本须取真实版本号，而非 beam.smp(Erlang VM) 的 ERTS 版本。

    回归 bug：曾把 Erlang 运行时版本(如 8.3.5)误报成 RabbitMQ 版本。
    修复后优先级：rpm/dpkg → lib/rabbitmq_server-* 目录 → rabbitmqctl。
    """
    # rpm 命中真实版本
    monkeypatch.setattr(si, "_pkg_version", lambda k: ("3.6.16", "包管理(rpm)"))
    assert si._rabbitmq_version() == ("3.6.16", "包管理(rpm)")
    # 无 rpm → rabbitmqctl 兜底
    monkeypatch.setattr(si, "_pkg_version", lambda k: ("", ""))
    monkeypatch.setattr(si._glob, "glob", lambda p: [])
    monkeypatch.setattr(si, "_run", lambda cmd, timeout=6: "3.12.10" if "rabbitmqctl" in cmd else "")
    assert si._rabbitmq_version() == ("3.12.10", "rabbitmqctl")


def test_no_py37_only_subprocess_kwargs():
    """CentOS 7 自带 Python 3.6.8 不支持 subprocess 的 capture_output/text 参数。

    回归 bug：曾用 capture_output=True 导致 disk 任务在 3.6 上报错。
    确保两个 agent 源文件不再出现这些 3.7+ 专属参数。
    """
    import ast
    for fname in ("wzcloud_agent.py", "soft_inventory.py"):
        path = os.path.join(AGENT_DIR, fname)
        src = open(path, encoding="utf-8").read()
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "run":
                kws = {kw.arg for kw in node.keywords}
                assert not (kws & {"capture_output", "text", "encoding", "errors"}), \
                    "%s 使用了 Python 3.7+ 专属 subprocess.run 参数: %s" % (fname, kws)
        # 整体须能按 3.6 语法解析
        ast.parse(src, feature_version=(3, 6))

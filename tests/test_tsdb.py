# -*- coding: utf-8 -*-
"""历史时序模块测试：缓冲/批量写入/查询（mock VM，不依赖外部服务）。"""
import json
import time

import pytest

from app import tsdb


@pytest.fixture(autouse=True)
def _enable(monkeypatch):
    monkeypatch.setattr(tsdb, "ENABLED", True)
    monkeypatch.setattr(tsdb, "_last_flush_ok", 0.0)
    monkeypatch.setattr(tsdb, "_last_error", "")
    with tsdb._lock:
        tsdb._buffer.clear()
    yield
    with tsdb._lock:
        tsdb._buffer.clear()


def test_record_host_buffer():
    tsdb.record_host("10.1.1.1", {"cpuPer": 33.3, "memPer": 62.5, "procs": 250, "bad": "x"})
    assert len(tsdb._buffer) == 3
    names = {b["metric"]["__name__"] for b in tsdb._buffer}
    assert names == {"wzcloud_cpu_percent", "wzcloud_mem_percent", "wzcloud_procs"}
    assert all(b["metric"]["hostname"] == "10.1.1.1" for b in tsdb._buffer)


def test_record_disk_buffer():
    tsdb.record_disk("10.1.1.1", [{"diskname": "C:", "usedPercent": 56.0},
                                  {"diskname": "D:", "usedPercent": 80.0}])
    assert len(tsdb._buffer) == 2
    assert tsdb._buffer[0]["metric"]["disk"] == "C:"


def test_buffer_bounded(monkeypatch):
    monkeypatch.setattr(tsdb, "MAX_BUFFER", 10)
    for i in range(30):
        tsdb.record_host(f"10.0.0.{i}", {"cpuPer": 1.0})
    assert len(tsdb._buffer) <= 10


def test_flush_posts_jsonlines(monkeypatch):
    captured = {}

    class FakeResp:
        def read(self):
            return b""

    def fake_open(req, timeout=0):
        captured["url"] = req.full_url
        captured["body"] = req.data
        return FakeResp()

    monkeypatch.setattr(tsdb._opener, "open", fake_open)
    tsdb.record_host("10.1.1.1", {"cpuPer": 10.0})
    n = tsdb.flush()
    assert n == 1
    assert captured["url"].endswith("/api/v1/import")
    line = json.loads(captured["body"].decode())
    assert line["metric"]["__name__"] == "wzcloud_cpu_percent"
    assert len(tsdb._buffer) == 0


def test_flush_failure_keeps_buffer(monkeypatch):
    def boom(req, timeout=0):
        raise OSError("vm down")

    monkeypatch.setattr(tsdb._opener, "open", boom)
    tsdb.record_host("10.1.1.1", {"cpuPer": 10.0})
    assert tsdb.flush() == 0
    assert len(tsdb._buffer) == 1  # 保留待重试
    assert not tsdb.healthy()


def test_avg_series(monkeypatch):
    now = time.time()
    payload = {"status": "success", "data": {"result": [
        {"metric": {}, "values": [[now - 60, "30.5"], [now, "41.2"]]}]}}

    class FakeResp:
        def read(self):
            return json.dumps(payload).encode()

    monkeypatch.setattr(tsdb._opener, "open", lambda req, timeout=0: FakeResp())
    times, vals = tsdb.avg_series("wzcloud_cpu_percent", 10, 10)
    assert vals == [30.5, 41.2] and len(times) == 2


def test_history_api_metric_whitelist(auth_client):
    r = auth_client.get("/metrics/history?hostname=x&metric=evil_metric")
    assert r.status_code == 400
    r2 = auth_client.get("/metrics/history?hostname=x&metric=wzcloud_cpu_percent")
    assert r2.status_code == 200
    assert "timestamps" in r2.json()

# VictoriaMetrics 历史时序库

本目录存放监控平台的历史指标时序数据库。**二进制不入库**（体积大且为第三方发行版），
按下方命令下载对应平台版本即可。

## 作用

平台大屏的趋势曲线、`/metrics/history` API 的历史数据都来自这里。
未部署时平台仍可正常运行（healthz 的 `tsdb.healthy=false`），仅历史曲线不可用。

## 下载与启动

从 https://github.com/VictoriaMetrics/VictoriaMetrics/releases 下载对应平台版本解压到本目录。

Windows（本项目开发环境验证版本 v1.157.0）：

```bash
curl -L -o vm.zip https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/v1.157.0/victoria-metrics-windows-amd64-v1.157.0.zip
unzip vm.zip
./victoria-metrics-windows-amd64-prod.exe -storageDataPath=./vmdata -retentionPeriod=12 -httpListenAddr=127.0.0.1:8428
```

Linux：

```bash
curl -L -o vm.tar.gz https://github.com/VictoriaMetrics/VictoriaMetrics/releases/download/v1.157.0/victoria-metrics-linux-amd64-v1.157.0.tar.gz
tar xzf vm.tar.gz
./victoria-metrics-prod -storageDataPath=./vmdata -retentionPeriod=12 -httpListenAddr=127.0.0.1:8428
```

## 配置

- `retentionPeriod=12` 数据保留 12 个月
- 平台侧通过环境变量 `WG_TSDB_URL`（默认 `http://127.0.0.1:8428`）对接，`WG_TSDB=0` 可关闭时序写入
- 容量参考：1000 台 × ~13 指标 × 30s 采集 ≈ 3 GB/月、35 GB/年

## 本目录内容

| 文件 | 说明 |
|---|---|
| `vmdata/` | VM 数据目录（运行时生成，不入库） |
| `victoria-metrics-*-prod.exe` | VM 可执行文件（自行下载，不入库） |

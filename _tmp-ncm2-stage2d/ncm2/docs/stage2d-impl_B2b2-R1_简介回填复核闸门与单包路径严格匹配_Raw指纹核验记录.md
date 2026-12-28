# B2-b/2 R1 Raw 指纹核验记录

- 代码提交 SHA：`ba997e493d5652689f5a82693a9f279697340062`
- 基线：代码 `0e794460f31f708f7ddc867a1ba3031c35cd4aa5`；台账 `21f430c75d79d3b480abaff92d82f675b3aa3063`
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。中文路径段已 URL 编码；路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`。
- 结论：下列本批改动文件全部 HTTP 200，字节数与 SHA256 一致；文档自身 blob 指纹在台账提交后另行核验。

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 23922 | 23922 | 23922 | `35544e9081cb` | OK |
| `tests/test_b2b2_identify_service.py` | 200 | 18678 | 18678 | 18678 | `2245c849f965` | OK |

> 本批未改动 `models.py`、`completion_batch_service.py`，沿用 B2-b/2 首轮指纹，不重复核验。

台账文档（按台账提交 `11089a773f7a5d8076faf26c6e822d0b0a28fdfc` 核验；本记录自身 blob 不回填）：

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/..._交付说明.md` | 200 | 4442 | 4442 | 4442 | `827835a66aaf` | OK |
| `docs/..._测试记录.txt` | 200 | 2186 | 2186 | 2186 | `0b76da94a357` | OK |

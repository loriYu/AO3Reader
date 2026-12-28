# B2-b/2 服务层 Raw 指纹核验记录

- 代码提交 SHA：`0e794460f31f708f7ddc867a1ba3031c35cd4aa5`
- 基线：`f2f1ddddab24e4d4d510bdbee77c6365b59f2878`（台账 `a9674d726279784b48a30727a83af6f8faec0669`）
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。中文路径段已 URL 编码；路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`。
- 结论：下列源码与测试文件全部 HTTP 200，字节数与 SHA256 一致；文档自身 blob 指纹在台账提交后另行核验。

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/models.py` | 200 | 21276 | 21276 | 21276 | `9c3567383d1c` | OK |
| `src/ncm2/library/identify_service.py` | 200 | 16580 | 16580 | 16580 | `373fcbafa5bf` | OK |
| `src/ncm2/library/completion_batch_service.py` | 200 | 3726 | 3726 | 3726 | `47edc0074205` | OK |
| `tests/test_b2b2_identify_service.py` | 200 | 11342 | 11342 | 11342 | `7ada3fae5894` | OK |

台账文档（按台账提交 `b478de3e5ea87221adf2c01a0f1adf20b9f6b578` 核验；本记录自身 blob 不回填）：

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/..._交付说明.md` | 200 | 5694 | 5694 | 5694 | `c312ac628831` | OK |
| `docs/..._测试记录.txt` | 200 | 1530 | 1530 | 1530 | `9a659db78355` | OK |

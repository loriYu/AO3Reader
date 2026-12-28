# B2-b/2 R1.1 Raw 指纹核验记录

- 代码提交 SHA：`9c52eb1da4ec17d9787fd666dba60ede7431be0d`
- 基线：代码 `ba997e493d5652689f5a82693a9f279697340062`；台账 `17fd064aec0da7c76cb86023d55f40a23a595bdc`
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。中文路径段已 URL 编码；路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`。
- 结论：下列本批改动文件全部 HTTP 200，字节数与 SHA256 一致；文档自身 blob 指纹在台账提交后另行核验。

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 25517 | 25517 | 25517 | `b972a400a269` | OK |
| `src/ncm2/library/preview_service.py` | 200 | 8498 | 8498 | 8498 | `646b7d55fbc8` | OK |
| `tests/test_b2b2_identify_service.py` | 200 | 21351 | 21351 | 21351 | `93e6a4b0ecc4` | OK |

台账文档（按台账提交 `19e0c960da5077f5e29183e3c010bfe4b9a7b97c` 核验；本记录自身 blob 不回填）：

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/..._交付说明.md` | 200 | 3317 | 3317 | 3317 | `822b350e02d1` | OK |
| `docs/..._测试记录.txt` | 200 | 2066 | 2066 | 2066 | `f27ee0c61898` | OK |

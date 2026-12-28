# B2-b/2 UI R1 Raw 指纹核验记录

- 代码提交 SHA：`9596b6923d4c4c90b6272bb1d0d2ec43cad02c0a`
- 基线：代码 `d3bcc48048d2388228823e1eba708793de70df10`；台账 `ecafa771c0da4f5760c0688158eb2869f1760671`；NCM1 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`。
- 结论：下列本批代码文件全部 HTTP 200，字节数与 SHA256 一致；台账文档 blob 指纹在台账提交后另行核验回填。

## 代码文件（提交 `9596b69`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/identify_service.py` | 200 | 26269 | 26269 | 26269 | `bf5495b4733b` | OK |
| `src/ncm2/ui/pages/identify_page.py` | 200 | 31487 | 31487 | 31487 | `0d6c5b51a25c` | OK |
| `tests/test_b2b2_identify_service.py` | 200 | 23408 | 23408 | 23408 | `9bc17e3c38ba` | OK |
| `tests/test_b2b2_identify_ui.py` | 200 | 21367 | 21367 | 21367 | `dc6674683d15` | OK |

## 台账文档（提交 `2e37c620598d431dab90a5f19f9dbfe879ffaa8a` 核验；本记录自身 blob 不回填）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_B2b2-ui-R1_简介人工编辑与完结扫描范围_交付说明.md` | 200 | 6409 | 6409 | 6409 | `62e9f4ad557d` | OK |
| `docs/stage2d-impl_B2b2-ui-R1_简介人工编辑与完结扫描范围_测试记录.txt` | 200 | 3441 | 3441 | 3441 | `4f488728966e` | OK |

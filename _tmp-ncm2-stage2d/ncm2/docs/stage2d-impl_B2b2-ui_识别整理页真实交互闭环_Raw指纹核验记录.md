# B2-b/2 UI 切片 Raw 指纹核验记录

- 代码提交 SHA：`d3bcc48048d2388228823e1eba708793de70df10`
- 基线：代码 `b34e47854486799fd1845d8153fb33b9a9819ee8`；NCM1 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`。
- 结论：下列本批代码文件全部 HTTP 200，字节数与 SHA256 一致；台账文档 blob 指纹在台账提交后另行核验回填。

## 代码文件（提交 `d3bcc48`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/completion_batch_service.py` | 200 | 4230 | 4230 | 4230 | `ddb8c0ec59e1` | OK |
| `src/ncm2/library/pending_service.py` | 200 | 25644 | 25644 | 25644 | `14f93b3caae3` | OK |
| `src/ncm2/ui/app.py` | 200 | 12013 | 12013 | 12013 | `8aa570899929` | OK |
| `src/ncm2/ui/main_window.py` | 200 | 24860 | 24860 | 24860 | `d5f30b05bba6` | OK |
| `src/ncm2/ui/pages/__init__.py` | 200 | 809 | 809 | 809 | `8a050ad3649c` | OK |
| `src/ncm2/ui/pages/identify_page.py` | 200 | 30337 | 30337 | 30337 | `45af9908daba` | OK |
| `src/ncm2/ui/pages/pending_page.py` | 200 | 17447 | 17447 | 17447 | `b82312d79cad` | OK |
| `tests/test_b2b2_identify_ui.py` | 200 | 16069 | 16069 | 16069 | `07f6c441b2c4` | OK |

## 台账文档（提交 `a4ff4ab80cd7c64bdf8b84efc7f53b42cce72658` 核验；本记录自身 blob 不回填）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_B2b2-ui_识别整理页真实交互闭环_交付说明.md` | 200 | 6448 | 6448 | 6448 | `0184cfc3a61d` | OK |
| `docs/stage2d-impl_B2b2-ui_识别整理页真实交互闭环_测试记录.txt` | 200 | 3314 | 3314 | 3314 | `d36ea9e18feb` | OK |

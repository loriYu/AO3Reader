# B2-b/1 纯引擎 Raw 指纹核验记录

- 提交 SHA：`f2f1ddddab24e4d4d510bdbee77c6365b59f2878`
- 基线：`6504dc5b9fb77677bfd46a7369811da0afdb83cf`
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。中文路径段已 URL 编码。
- 结论：下列源码与测试文件全部 HTTP 200，字节数与 SHA256 一致；文档自身 blob 指纹不回填本记录。

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/ingest/identify.py` | 200 | 34443 | 34443 | 34443 | `0c455730de45` | OK |
| `src/ncm2/library/ingest/intro_clean.py` | 200 | 1836 | 1836 | 1836 | `6a00dd580da1` | OK |
| `src/ncm2/library/ingest/naming_rules.py` | 200 | 3628 | 3628 | 3628 | `6bd2c9e13778` | OK |
| `src/ncm2/library/ingest/recognition.py` | 200 | 6940 | 6940 | 6940 | `ee0605e23a8a` | OK |
| `src/ncm2/library/ingest/title_clean.py` | 200 | 5179 | 5179 | 5179 | `f61240fa4f8f` | OK |
| `src/ncm2/library/reasons.py` | 200 | 10301 | 10301 | 10301 | `b1c8f50854bd` | OK |
| `tests/test_b2b_identify_engine.py` | 200 | 4642 | 4642 | 4642 | `870c7644f71e` | OK |
| `tests/test_b2b_intro_clean.py` | 200 | 1109 | 1109 | 1109 | `99a7f64f4809` | OK |
| `tests/test_b2b_recognition_engine.py` | 200 | 4390 | 4390 | 4390 | `54eaa9424828` | OK |
| `tests/test_reasons_b1.py` | 200 | 6882 | 6882 | 6882 | `f3b2d8159ea3` | OK |
| `docs/..._交付说明.md` | 200 | 4492 | 4492 | 4492 | `f368a96ce60e` | OK |
| `docs/..._测试记录.txt` | 200 | 1095 | 1095 | 1095 | `c68fe1eff453` | OK |

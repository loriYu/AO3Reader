# NCM2-P2-R2-R1 规则字符边界复核 · Raw 指纹核验记录

- 基线：代码 `23edd9610af75617a1b7709aace5de2276959df0`；功能提交 `b76debd7e6714e0cb43ab720173fb1612122412a`；NCM1 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批测试加固提交：`ecfcb447d95d65b589d8bb6efc02c46f7c3f347b`
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`。
- 结论：源码零改动；测试文件与未改动的源码文件均 HTTP 200，字节数与 SHA256 一致；台账文档 blob 在台账提交后另行核验回填。

## 代码 / 测试文件（提交 `ecfcb44`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p2_r2_junk_line.py`（本批加固） | 200 | 12183 | 12183 | 12183 | `c2baec5d5a89` | OK |
| `src/ncm2/library/ingest/completion_signals.py`（本轮未改动，留存迹） | 200 | 10541 | 10541 | 10541 | `b81d3b053cd7` | OK |

## 台账文档（提交 `426110fae14c8e5041a40382e14b2bce5c2d8286` 核验；本记录自身 blob 不回填）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P2-R2-R1_规则字符边界复核_交付说明.md` | 200 | 3353 | 3353 | 3353 | `3dc507576d28` | OK |
| `docs/stage2d-impl_NCM2-P2-R2-R1_规则字符边界复核_测试记录.txt` | 200 | 4093 | 4093 | 4093 | `8e251748640c` | OK |

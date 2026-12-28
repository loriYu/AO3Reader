# NCM2-P2-R2 书尾垃圾行识别纯函数迁入 · Raw 指纹核验记录

- 基线：代码 `9d415e0d0815947904a2ab6e3d6c92abe8ad3517`；R1 台账 `366e78708428e435f20b45e69f400d4cbdd89679`；NCM1 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批代码 / 测试提交：`b76debd7e6714e0cb43ab720173fb1612122412a`
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`。
- 结论：代码 / 测试文件均 HTTP 200，字节数与 SHA256 一致；台账文档 blob 在台账提交后另行核验回填。

## 代码 / 测试文件（提交 `b76debd`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/library/ingest/completion_signals.py`（本批改动） | 200 | 10541 | 10541 | 10541 | `b81d3b053cd7` | OK |
| `tests/test_ncm2_p2_r2_junk_line.py`（本批新增） | 200 | 10657 | 10657 | 10657 | `0c5d9185e1f3` | OK |

## 台账文档（提交 `6777a54646cf0bfbcda61e7726f96b994277790b` 核验；本记录自身 blob 不回填）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P2-R2_书尾垃圾行识别_交付说明.md` | 200 | 5281 | 5281 | 5281 | `695fb11179e4` | OK |
| `docs/stage2d-impl_NCM2-P2-R2_书尾垃圾行识别_测试记录.txt` | 200 | 4430 | 4430 | 4430 | `782107c182c0` | OK |

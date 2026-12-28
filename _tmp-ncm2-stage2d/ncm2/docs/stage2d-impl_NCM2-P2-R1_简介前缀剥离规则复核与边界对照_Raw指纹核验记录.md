# NCM2-P2-R1 简介前缀剥离规则复核与边界对照 · Raw 指纹核验记录

- 基线：代码 `9596b6923d4c4c90b6272bb1d0d2ec43cad02c0a`；台账 `a291b8fe06f6ad1e4c1291f89273cace976584ed`；NCM1 `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批测试补强提交：`4c099590d297818bf015bf83107cd226faa92ce0`
- 核验口径：按提交 SHA 下载 Raw，与 `git show <sha>:<path>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）。路径前缀保留 `_tmp-ncm2-stage2d/ncm2/`。
- 结论：本批生产源码零改动；下列测试文件与未改动的规则源码文件均 HTTP 200，字节数与 SHA256 一致；台账文档 blob 在台账提交后另行核验回填。

## 代码 / 源码文件（提交 `4c09959`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_ncm2_p1b_ad_diagnosis.py`（本批补强） | 200 | 20305 | 20305 | 20305 | `073afc61551a` | OK |
| `src/ncm2/rules/ad_diagnosis.py`（本轮未改动，留存迹） | 200 | 30499 | 30499 | 30499 | `a34710de4fbe` | OK |

## 台账文档（提交 `366e78708428e435f20b45e69f400d4cbdd89679` 核验；本记录自身 blob 不回填）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-P2-R1_简介前缀剥离规则复核与边界对照_交付说明.md` | 200 | 5844 | 5844 | 5844 | `d22e11303f71` | OK |
| `docs/stage2d-impl_NCM2-P2-R1_简介前缀剥离规则复核与边界对照_测试记录.txt` | 200 | 3733 | 3733 | 3733 | `c01bfecf3be2` | OK |

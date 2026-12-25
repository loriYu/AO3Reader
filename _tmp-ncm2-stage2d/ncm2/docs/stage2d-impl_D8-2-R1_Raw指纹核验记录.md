# D8-2 R1 最终 Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书固定最终 HEAD：`1a10cb3af746f44c8843ddd3e3ce2add3dd91a78`。
- 核验时点 origin/main HEAD：`d2a799267276093b48aa6f6cb7fa4b0058e73a20`（为 `1a10cb3` 之后一笔只读 `research/bookorbit` 调研文档，未触碰本批 8 个交付文件；已在当前 HEAD 下复核 8 个 blob 指纹仍与台账 6.36.4 一致，见第四节）。
- 预期字节数与 SHA-256 以台账章节 6.36.4 为准。
- 核验环境：vm Ubuntu 22.04.5；Python 3.12.11；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按任务书指定的对应提交 SHA 下载 Raw 文件；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与台账预期字节数、SHA-256 比较；
  5. 用 `git show <对应SHA>:<文件路径>` 导出 Git blob，与下载文件逐字节比对；
  6. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改任何源码、测试或既有提交；未新增业务功能；未连接正式数据库、正式资料或真实云盘；未进入 D8-3。

## 二、提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `c378965b0e8ef092a5db2d47be91b6a647e8f060` | `src/ncm2/library/reader.py`、`src/ncm2/ui/pages/library_page.py` |
| `b4e737bcacc288b99ab9969426ef2b8d718f7dec` | `tests/test_library_reader_d82.py`、`tests/test_ui_library_d82.py` |
| `54ff4a2099913427f1d881d1da8490c80488b42a` | 交付说明、Linux 定向日志、全量回归日志、Windows 未运行记录 |

## 三、逐文件核验结果（8/8 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `src/ncm2/library/reader.py` | `c378965` | 200 | 22765 | 22765 | 22765 | `c388facd2c9505877bbfc7bbf4b12df5ff560116f25874cb32be815ac55f3679` | `c388facd2c9505877bbfc7bbf4b12df5ff560116f25874cb32be815ac55f3679` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `src/ncm2/ui/pages/library_page.py` | `c378965` | 200 | 22991 | 22991 | 22991 | `870ccde6d6255ab6bc92f19f5c015321bca08ca658221765584f16f1b62517c1` | `870ccde6d6255ab6bc92f19f5c015321bca08ca658221765584f16f1b62517c1` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 3 | `tests/test_library_reader_d82.py` | `b4e737b` | 200 | 20145 | 20145 | 20145 | `703cbac2ff5214dd2b8e72ddc10a8b74aa5f3184fb683efab4e20aba38c70a6d` | `703cbac2ff5214dd2b8e72ddc10a8b74aa5f3184fb683efab4e20aba38c70a6d` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 4 | `tests/test_ui_library_d82.py` | `b4e737b` | 200 | 10271 | 10271 | 10271 | `d658f960bf4a23ae5312f24adb984553cd1bffd1cde3ec702e0e536811da636b` | `d658f960bf4a23ae5312f24adb984553cd1bffd1cde3ec702e0e536811da636b` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 5 | `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_交付说明.md` | `54ff4a2` | 200 | 10335 | 10335 | 10335 | `6007ea2cc0d24b4937eebcb82ac4790c5c2b19773e6b93d53cab17ea9861de4b` | `6007ea2cc0d24b4937eebcb82ac4790c5c2b19773e6b93d53cab17ea9861de4b` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 6 | `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_Linux定向_result.txt` | `54ff4a2` | 200 | 3301 | 3301 | 3301 | `6c38f063bc0b59a58e2ca474149dd484c7a68f8e4927f82f710517bc70c9ddab` | `6c38f063bc0b59a58e2ca474149dd484c7a68f8e4927f82f710517bc70c9ddab` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 7 | `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_full_regression.txt` | `54ff4a2` | 200 | 2683 | 2683 | 2683 | `5266105c2454fcc034e7f6882b9820f92e7835bdce3288fce122aa2544d14ce0` | `5266105c2454fcc034e7f6882b9820f92e7835bdce3288fce122aa2544d14ce0` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 8 | `docs/stage2d-impl_D8-2-R1_聚合口径与统计穿透_windows_未运行记录.txt` | `54ff4a2` | 200 | 4225 | 4225 | 4225 | `abce74e27a6dee1cedbb73a1974640dbc577e147801eaba731c4722aa56944e9` | `abce74e27a6dee1cedbb73a1974640dbc577e147801eaba731c4722aa56944e9` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 四、当前 HEAD 下的追加复核

`1a10cb3` 之后的 `d2a7992` 仅改动 `research/bookorbit/` 下 4 份只读调研材料，未触碰本批 8 个交付文件。在当前 HEAD `d2a7992` 下重新 `git show` 这 8 个 blob，字节数与 SHA-256 与台账 6.36.4 预期值全部一致。

## 五、结论

- 8 个交付文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与台账预期 SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 最终复核，不宣布本批 / D8 整体通过，不自行销账 UV-5，不进入 D8-3。

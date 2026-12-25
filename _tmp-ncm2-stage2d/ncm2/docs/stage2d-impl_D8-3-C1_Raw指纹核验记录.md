# D8-3 / C1 本地导入页 Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`199332bb79d08146d2913588159dda91d12e3cf1`；本批交付链父提交 `9e46b820071a07ca274501acf657b8ffe8b75934`。
- 核验时点 origin/main HEAD：`b693cc353df3ba3cc72bfd1efd03cb69ea42318c`（= 本地 HEAD；本批 4 笔 `ffdbb94 → f688731 → 271c444 → b693cc3`，连续父子）。
- 预期字节数与 SHA-256 以台账章节 6.37.4 为准。
- 核验环境：vm Ubuntu 22.04.5；Python 3.12.11；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按任务书指定的对应提交 SHA 下载 Raw 文件；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与台账预期字节数、SHA-256 比较；
  5. 用 `git show <对应SHA>:<文件路径>` 导出 Git blob，与下载文件逐字节比对；
  6. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改任何源码、测试或既有提交；未新增业务功能；未连接正式数据库、正式资料或真实云盘；未进入 C2 / C3 / D11。

## 二、提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `ffdbb94c002b6b07b19c8a518ce6199d4d0a5d90` | `src/ncm2/ui/pages/import_page.py`、`src/ncm2/library/tasks_reader.py`、`src/ncm2/library/ingest/handler.py`、`src/ncm2/ui/main_window.py`、`src/ncm2/ui/pages/__init__.py`、`src/ncm2/ui/app.py` |
| `f6887317e504800d8b8d061b397924d781ee740f` | `tests/test_ui_import_d83.py`、`tests/test_ui_app.py`、`tests/test_ui_b5.py` |
| `271c444804d0a0cf4d0168166fcc380324964be9` | 交付说明、功能映射、Linux 定向日志、全量回归日志、Windows 未运行记录 |

## 三、逐文件核验结果（14/14 通过）

| # | 文件 | 提交 SHA | HTTP | Content-Length | 下载字节 | 预期字节 | 下载 SHA-256 | 预期 SHA-256 | 下载 == Git blob | 结果 |
|---:|---|---|---:|---:|---:|---:|---|---|---|---|
| 1 | `src/ncm2/ui/pages/import_page.py` | `ffdbb94` | 200 | 13587 | 13587 | 13587 | `9b6c72427f7a953e65fcef56eb9d868b7194426c1cb85a96a86e547ac9f3dbe2` | `9b6c72427f7a953e65fcef56eb9d868b7194426c1cb85a96a86e547ac9f3dbe2` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 2 | `src/ncm2/library/tasks_reader.py` | `ffdbb94` | 200 | 3061 | 3061 | 3061 | `c24b15648f4f9c03d7b9eb18e29256b68347277916eec5e445b007a1e008a12c` | `c24b15648f4f9c03d7b9eb18e29256b68347277916eec5e445b007a1e008a12c` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 3 | `src/ncm2/library/ingest/handler.py` | `ffdbb94` | 200 | 3772 | 3772 | 3772 | `520cf1c0c04cacb8741bc0a993fec496b3f48afca10ffee2838414fda2f4a437` | `520cf1c0c04cacb8741bc0a993fec496b3f48afca10ffee2838414fda2f4a437` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 4 | `src/ncm2/ui/main_window.py` | `ffdbb94` | 200 | 18391 | 18391 | 18391 | `9a4251bb9f0d44919b864bc1dccaaccd4b8b9810bb0d6851e834468a7ac6e482` | `9a4251bb9f0d44919b864bc1dccaaccd4b8b9810bb0d6851e834468a7ac6e482` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 5 | `src/ncm2/ui/pages/__init__.py` | `ffdbb94` | 200 | 363 | 363 | 363 | `2bbcb44ba0040fe119df7f8e2a47438ff51dad1a13e9bfc2e932c1e52498d83d` | `2bbcb44ba0040fe119df7f8e2a47438ff51dad1a13e9bfc2e932c1e52498d83d` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 6 | `src/ncm2/ui/app.py` | `ffdbb94` | 200 | 8147 | 8147 | 8147 | `e8ed8b6c755b6dae51582e7b128cab8439cab7b8b080bc7034f1b53eaa45c57e` | `e8ed8b6c755b6dae51582e7b128cab8439cab7b8b080bc7034f1b53eaa45c57e` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 7 | `tests/test_ui_import_d83.py` | `f688731` | 200 | 12132 | 12132 | 12132 | `202b0f2e8f7bf740d5ef6b6df10bb2e88c1376ca8d8a89dcebaca3f325dbcb1f` | `202b0f2e8f7bf740d5ef6b6df10bb2e88c1376ca8d8a89dcebaca3f325dbcb1f` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 8 | `tests/test_ui_app.py` | `f688731` | 200 | 4061 | 4061 | 4061 | `646c9d0a7e99b3aeafe1b014a6a4ca26d8e33bb59f2d4b55aeb8f5285dfec9d7` | `646c9d0a7e99b3aeafe1b014a6a4ca26d8e33bb59f2d4b55aeb8f5285dfec9d7` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 9 | `tests/test_ui_b5.py` | `f688731` | 200 | 5485 | 5485 | 5485 | `e890f7bdd59d22e03d85ecfe0c36b638897a9fee3584c49c4be4f4abe639ffce` | `e890f7bdd59d22e03d85ecfe0c36b638897a9fee3584c49c4be4f4abe639ffce` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 10 | `docs/stage2d-impl_D8-3-C1_本地导入_交付说明.md` | `271c444` | 200 | 8650 | 8650 | 8650 | `bb2bc0597fb9c7da9fa46cadad8b7ba10aab8ad37c9c914bced75dd409a951e5` | `bb2bc0597fb9c7da9fa46cadad8b7ba10aab8ad37c9c914bced75dd409a951e5` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 11 | `docs/stage2d-impl_D8-3-C1_本地导入_功能映射.md` | `271c444` | 200 | 7072 | 7072 | 7072 | `b190a78b48d6838dfdc22b7887e1df5efc3611ab21db3dc9db1df9161d8bf43b` | `b190a78b48d6838dfdc22b7887e1df5efc3611ab21db3dc9db1df9161d8bf43b` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 12 | `docs/stage2d-impl_D8-3-C1_本地导入_Linux定向_result.txt` | `271c444` | 200 | 14180 | 14180 | 14180 | `61cf3c6fd87642e6d7c7c02321e7eb0deb0a4d5a64b14c8c6593a2417eb62c8a` | `61cf3c6fd87642e6d7c7c02321e7eb0deb0a4d5a64b14c8c6593a2417eb62c8a` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 13 | `docs/stage2d-impl_D8-3-C1_本地导入_full_regression.txt` | `271c444` | 200 | 2683 | 2683 | 2683 | `2dd65524a3ffbb5b4b50eabb8533467c091a213cba582ed5bcd09b7e566fda62` | `2dd65524a3ffbb5b4b50eabb8533467c091a213cba582ed5bcd09b7e566fda62` | 逐字节一致；下载 SHA == Git blob SHA | PASS |
| 14 | `docs/stage2d-impl_D8-3-C1_本地导入_windows_未运行记录.txt` | `271c444` | 200 | 4439 | 4439 | 4439 | `d70ec6c36b9cc7062cf46e75a43eacc56d0f51287865a16a49ff32d0150c2c55` | `d70ec6c36b9cc7062cf46e75a43eacc56d0f51287865a16a49ff32d0150c2c55` | 逐字节一致；下载 SHA == Git blob SHA | PASS |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 四、当前 HEAD 下的追加复核

`b693cc3` 为台账回填笔，未改动上述 14 个交付文件；在当前 HEAD `b693cc3` 下重新 `git show` 这 14 个 blob，字节数与 SHA-256 与台账 6.37.4 预期值全部一致。

## 五、结论

- 14 个交付文件：HTTP 200，`Content-Length` 与实际下载字节、预期字节三者一致；下载 SHA-256 与台账预期 SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核，不宣布本批 / D8-3 整体通过，不自行销账挂账①，不进入 C2 / C3 / D11。

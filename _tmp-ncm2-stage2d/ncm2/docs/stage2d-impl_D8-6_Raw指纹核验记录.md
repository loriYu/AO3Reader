# D8-6 本地正文只读预览 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`8ddc968c235e9fe9c52fd7a6cab267e326df8bd8`（= origin/main，A26 R8-R2-R1-R1-R1 冻结 HEAD）。
- 本轮交付链：`8ddc968 → 67fa5cf`（业务提交），收口笔父 = 业务提交；最终 HEAD 以收口笔回填为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen）；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按业务提交 SHA 下载 Raw 文件；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与 `git show <sha>:<文件>` 导出的 Git blob 字节数、SHA-256 逐字节比对；
  5. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改 Writer / ORM / 正式 DB / Cloud；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动 A26 下一批、广告 C2、D11；未重开已通过批次。

## 二、提交与文件对应关系

| 提交 SHA | 文件 |
|---|---|
| `67fa5cf2a80119c5d7d24d5b40d768a5f78dc8a3` | 源码 5、测试 2、文档/结果 6（共 13 项，见下表） |

## 三、逐文件核验结果（13/13 通过）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 65516 | 65516 | 65516 | 逐字节一致 | PASS |
| 2 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 49654 | 49654 | 49654 | 逐字节一致 | PASS |
| 3 | `docs/stage2d-impl_D8-6_本地正文预览_Linux定向_result.txt` | 200 | 6303 | 6303 | 6303 | 逐字节一致 | PASS |
| 4 | `docs/stage2d-impl_D8-6_本地正文预览_full_regression.txt` | 200 | 11523 | 11523 | 11523 | 逐字节一致 | PASS |
| 5 | `docs/stage2d-impl_D8-6_本地正文预览_windows_未运行记录.txt` | 200 | 720 | 720 | 720 | 逐字节一致 | PASS |
| 6 | `docs/stage2d-impl_D8-6_本地正文预览_交付说明.md` | 200 | 14637 | 14637 | 14637 | 逐字节一致 | PASS |
| 7 | `src/ncm2/library/models.py` | 200 | 19628 | 19628 | 19628 | 逐字节一致 | PASS |
| 8 | `src/ncm2/library/preview_service.py` | 200 | 5997 | 5997 | 5997 | 逐字节一致 | PASS |
| 9 | `src/ncm2/ui/app.py` | 200 | 9299 | 9299 | 9299 | 逐字节一致 | PASS |
| 10 | `src/ncm2/ui/main_window.py` | 200 | 21236 | 21236 | 21236 | 逐字节一致 | PASS |
| 11 | `src/ncm2/ui/pages/detail_page.py` | 200 | 17443 | 17443 | 17443 | 逐字节一致 | PASS |
| 12 | `tests/test_detail_preview_ui.py` | 200 | 4221 | 4221 | 4221 | 逐字节一致 | PASS |
| 13 | `tests/test_preview_service.py` | 200 | 6720 | 6720 | 6720 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `docs/NCM2.0_新旧功能映射表.md` | 65516 | `6a919b462d0c2d723ffb1c09ebdcf8102add0df2e4a14d9b54ebe4c468390449` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 49654 | `c68c7329a0eeabd21ac48078802d50c1cf206a2a3db96f3825f59d1c977ea009` |
| `…Linux定向_result.txt` | 6303 | `71bdfb30e16f235d9908b382fd728b2a67f80a563edbf36962a677e17e6e433b` |
| `…full_regression.txt` | 11523 | `cb4ca262eb071e0a40348686fd9d2f732b410fa07d8cbc3e2c6b8a9836f848d4` |
| `…windows_未运行记录.txt` | 720 | `8f517da7a0fe290964d5e2df176e11c3a65413b9a0178355a623f271030465eb` |
| `…交付说明.md` | 14637 | `1e62f7e55e49efeb9371997e1560efe283b48d09b5ea2d9471bb24cd9c1092f5` |
| `src/ncm2/library/models.py` | 19628 | `8e0688ac9dbe61d7c5f30336c4d6d2a1cd1aa97cc0cb59f2103a318b7e478ffe` |
| `src/ncm2/library/preview_service.py` | 5997 | `f318a8f6e2db6361f6dfb8910d8f9108a1fe10b7a77f21753f53203e56bafec9` |
| `src/ncm2/ui/app.py` | 9299 | `b9a27ff72703e8ff8d0942833e158a046d26868da885b8cb863c83c37dc89534` |
| `src/ncm2/ui/main_window.py` | 21236 | `e559428c53c8a2ed6aac6a4364fa3217249fabd03edea16832d602bf0af48874` |
| `src/ncm2/ui/pages/detail_page.py` | 17443 | `4fdc117cd84280d672e23adfa5660f31fbbd5509de537b5455626c77d949edce` |
| `tests/test_detail_preview_ui.py` | 4221 | `023255028cd08d0f54332d5c3d086f758354d27abd7e31172532f6b86e22a6eb` |
| `tests/test_preview_service.py` | 6720 | `b4c334d107469b022a9c263530fc3705b281fb6449289a63b6de53f1ac22c2e4` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。

## 五、结论

- 13 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 独立复核；本批通过只代表 D8-6 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①。

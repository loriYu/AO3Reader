# D8-7-R1 贯通复核 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`49179d5184545ac6e4c537dffbf25e1ca50dd39f`（= origin/main，P02-J.1-R1 已合入）。
- 本轮交付链：`49179d5 → 31c0764（业务提交：贯通用例退出/重进断言补强）→ 7c499cb（文档 / 结果提交）→ 本记录首版 → 收口笔（交付说明回填）`；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按核验 HEAD（`7c499cb`，业务提交后测试与文档均未再改动）下载 Raw 文件；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与 `git cat-file blob HEAD:<文件>` 导出的 Git blob 字节数、SHA-256 逐字节比对；
  5. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改 Writer / ORM / Gateway / DB / Cloud / 导入流水线 / 对话框 / 主窗口装配；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动 A26 下一批、广告 C2、D11；未重开 D8-1～D8-7、P1-B、P02-J.1、A26 R1–R8。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `31c0764` | 业务提交 | 贯通用例退出/重进断言补强（1 文件，测试） |
| `7c499cbcfcaf51daa73798173db353b4694c831b` | 文档 / 结果提交 | 映射表、专题矩阵、3 份结果记录、交付说明（首版） |
| 本记录首版 | Raw 核验记录 | 核验 7 个交付文件 |
| 收口笔 | 说明回填 | 交付说明回填最终提交 SHA；无业务改动 |

## 三、逐文件核验结果（7/7 通过，核验 HEAD `7c499cb`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `tests/test_ui_import_meta_edit_loop.py` | 200 | 12450 | 12450 | 12450 | 逐字节一致 | PASS |
| 2 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 68046 | 68046 | 68046 | 逐字节一致 | PASS |
| 3 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 51869 | 51869 | 51869 | 逐字节一致 | PASS |
| 4 | `docs/stage2d-impl_D8-7-R1-贯通复核_Linux定向_result.txt` | 200 | 423 | 423 | 423 | 逐字节一致 | PASS |
| 5 | `docs/stage2d-impl_D8-7-R1-贯通复核_full_regression.txt` | 200 | 456 | 456 | 456 | 逐字节一致 | PASS |
| 6 | `docs/stage2d-impl_D8-7-R1-贯通复核_windows_未运行记录.txt` | 200 | 884 | 884 | 884 | 逐字节一致 | PASS |
| 7 | `docs/stage2d-impl_D8-7-R1-贯通复核_交付说明.md` | 200 | 6770 | 6770 | 6770 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_ui_import_meta_edit_loop.py` | 12450 | `d77d20efcd7acda3a4310a60826f10c5f40b6cdc08c56dbbff4601e41ff35841` |
| `docs/NCM2.0_新旧功能映射表.md` | 68046 | `87b677c3ec261c16831936c3fcab36709306fda26bceed6f8b4a743c3231979d` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 51869 | `956e848141648f7d187726bd4f72f890789d6ea5b5cc24a7c33f4f3bd664871e` |
| `…D8-7-R1-贯通复核…Linux定向_result.txt` | 423 | `1a670dc785555318b9736e80bdcaba695125196aa9528da3dab229554cf506e1` |
| `…D8-7-R1-贯通复核…full_regression.txt` | 456 | `b9fefa2a6d7ea0faf3a32d49f8d9838cf2cb53f1ba69138ad5b7ed7bc5553c39` |
| `…D8-7-R1-贯通复核…windows_未运行记录.txt` | 884 | `bfe587f159ee5fba61edd652d267b3cbe709ca369c6f4a32e954dce2f3799624` |
| `…D8-7-R1-贯通复核…交付说明.md` | 6770 | `947b4ab2818588948cf877a46cffbd2c72870b6d5f34aef54300bfe53fd7939d` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 五、结论

- 7 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 最终复核；本批通过只代表 D8-7-R1 贯通验收关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账 A26 挂账事项。

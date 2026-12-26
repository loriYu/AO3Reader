# D8-7-R1 导入→编辑贯通 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`4278efed5372ddb7df0a9b2a988af4a7d424ef20`（= origin/main，D8-7 最终 HEAD，已冻结）。
- 本轮交付链：`4278efe → f7aded0（业务提交：贯通 E2E 测试）→ 1543723（文档 / 结果提交）→ c2cfd8f（交付链回填收口笔）→ ad71fbc（Raw 核验记录）→ 6ef6ff2（记录收口）→ c74264d（交付说明回填）`；最终 HEAD 为本记录所在提交，以 `git rev-parse HEAD` 为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：
  1. 按最终 HEAD（本记录所在提交）下载 Raw 文件（测试在业务提交 `f7aded0` 后未再改动；文档 / 结果在 `1543723`；交付说明经 `c74264d` 回填交付链 SHA，其 blob 为收口版本）；
  2. 记录 HTTP 状态码、响应 `Content-Length`、实际下载字节数；
  3. 对下载文件计算 SHA-256；
  4. 与 `git show HEAD:<文件>` 导出的 Git blob 字节数、SHA-256 逐字节比对；
  5. 逐项记录结果；不一致项单独报告，不改写预期值。
- 约束遵守：未修改 Writer / ORM / Gateway / DB / Cloud / 导入流水线 / 对话框 / 主窗口装配；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动 A26 下一批、广告 C2、D11；未重开 D8-1～D8-7、P1-B、A26 R1–R8。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `f7aded060a212460b8aea699964277440bb327f8` | 业务提交 | 贯通 E2E 测试 1 例 |
| `1543723040308e2b26a18511f5a022e91c0638c1` | 文档 / 结果提交 | 映射表、专题矩阵、3 份结果记录、交付说明 |
| `c2cfd8f4ae69b296e2dc5a70dcf75d064636e100` | 收口笔 | 交付说明交付链 SHA 回填；无业务改动 |
| `ad71fbc303000109d53da350933cd4c106e30ae1` | Raw 核验记录 | 本记录首版；核验 7 个交付文件 |
| `6ef6ff2afc26ba1f37e8eff7919ac5026f8b8a96` | 记录收口 | 回填最终 HEAD 与提交链；无业务改动 |
| `c74264d76e007ab63f920d8245e109da115ceee9` | 说明回填 | 交付说明回填最终提交 SHA；无业务改动 |

## 三、逐文件核验结果（7/7 通过，HEAD 见 git rev-parse HEAD）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `tests/test_ui_import_meta_edit_loop.py` | 200 | 8906 | 8906 | 8906 | 逐字节一致 | PASS |
| 2 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 66470 | 66470 | 66470 | 逐字节一致 | PASS |
| 3 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 50815 | 50815 | 50815 | 逐字节一致 | PASS |
| 4 | `docs/stage2d-impl_D8-7-R1_导入编辑贯通_Linux定向_result.txt` | 200 | 100 | 100 | 100 | 逐字节一致 | PASS |
| 5 | `docs/stage2d-impl_D8-7-R1_导入编辑贯通_full_regression.txt` | 200 | 401 | 401 | 401 | 逐字节一致 | PASS |
| 6 | `docs/stage2d-impl_D8-7-R1_导入编辑贯通_windows_未运行记录.txt` | 200 | 821 | 821 | 821 | 逐字节一致 | PASS |
| 7 | `docs/stage2d-impl_D8-7-R1_导入编辑贯通_交付说明.md` | 200 | 5920 | 5920 | 5920 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `tests/test_ui_import_meta_edit_loop.py` | 8906 | `375c4364335b3f0c81be6df461606d59f2f61047d55375e6d78cbca4cd054277` |
| `docs/NCM2.0_新旧功能映射表.md` | 66470 | `67a52aa3f998ee60af382113b357919676a82bb320b130ef719f957e3ed0facf` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 50815 | `e13c5a55568c06f7eb3ec000f753e4fa2eea0ab1ca66977d564c15ade6947503` |
| `…D8-7-R1…Linux定向_result.txt` | 100 | `b5e5834e5204c2ce089d3ddcf91379c309248b1e19bf5b530ce5348956f20fb9` |
| `…D8-7-R1…full_regression.txt` | 401 | `d97a744210e16303ac131cd986f371d21f95e31628955c7640391c8af8cef6b9` |
| `…D8-7-R1…windows_未运行记录.txt` | 821 | `798c79f7bb15e32cba8e4f5bf20948b8e294c176e0f7b5cdaf8931595893451c` |
| `…D8-7-R1…交付说明.md` | 5920 | `bd644a16cc782cc2fab5ddc12350a8f66701c4f1ed5b8259a7d8686f9f6e32a2` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 五、结论

- 7 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；下载内容与对应 Git blob 逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 状态：停在待 ChatGPT 最终复核；本批通过只代表 D8-7-R1 关闭，不代表 NCM 2.0 整体可用、不代表历史标签已恢复、不代表正式回填已获授权；不销账挂账①。

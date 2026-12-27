# B1 待整理识别只读 · Raw 字节与 SHA-256 独立核验记录

## 一、核验范围与基线

- 任务书基线：`d80cd82db29c489c3c7585c8e7dafe4a2bb2109e`（= `origin/main`，开工前工作区干净）。
- NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
- 源码 / 测试 / 台账提交：`2d944e93519287449c479108bb86cf8d0717bbb2`（父 = 基线 `d80cd82`）。
- Raw 核验记录提交：`5819a03ba11d3adc2010f1e0938504227c71c516`（父 = 台账提交 `2d944e9`）。
- 收口笔：交付说明回填交付链 SHA 与终版指纹，无业务改动；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- 核验环境：vm Linux（Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9）；网络直连 `raw.githubusercontent.com`。
- 核验方法：按固定提交 `2d944e9` 下载 Raw；记录 HTTP 状态码、`Content-Length`、实际下载字节；下载内容与 `git show 2d944e9:<文件>` 的 Git blob 逐字节比对并计算 SHA-256；不一致项单独报告，不改写预期值。
- 约束遵守：未改 Writer / ORM / Gateway / DB Schema / Cloud；未连正式库、正式资料目录或真实云盘；缤纷 S3 暂停；未启动其他批次或下一批；未削弱授权、审计、锁、路径守卫、fail-closed；RAR/7z/EPUB/PDF 继续 unsupported。

## 二、提交与文件对应关系

| 提交 SHA | 角色 | 文件 |
|---|---|---|
| `2d944e93519287449c479108bb86cf8d0717bbb2` | 源码 / 测试 / 台账落地 | 4 新增源码、5 只读接线源码、3 新增测试、2 份映射矩阵、3 份结果记录、交付说明（TBD 占位版） |
| （本记录提交） | Raw 核验记录 | 本记录；核验 18 个交付文件（含交付说明收口笔终版） |

## 三、逐文件核验结果（17/17 通过，提交 `2d944e9`）

| # | 文件 | HTTP | Content-Length | 下载字节 | Git blob 字节 | 下载 == Git blob | 结果 |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | `src/ncm2/library/reasons.py` | 200 | 9029 | 9029 | 9029 | 逐字节一致 | PASS |
| 2 | `src/ncm2/library/ingest/completion_signals.py` | 200 | 9258 | 9258 | 9258 | 逐字节一致 | PASS |
| 3 | `src/ncm2/library/completion_scan_service.py` | 200 | 11137 | 11137 | 11137 | 逐字节一致 | PASS |
| 4 | `src/ncm2/library/completion_scan_handler.py` | 200 | 2136 | 2136 | 2136 | 逐字节一致 | PASS |
| 5 | `src/ncm2/library/models.py` | 200 | 20850 | 20850 | 20850 | 逐字节一致 | PASS |
| 6 | `src/ncm2/library/pending_service.py` | 200 | 16222 | 16222 | 16222 | 逐字节一致 | PASS |
| 7 | `src/ncm2/ui/app.py` | 200 | 9918 | 9918 | 9918 | 逐字节一致 | PASS |
| 8 | `src/ncm2/ui/main_window.py` | 200 | 21385 | 21385 | 21385 | 逐字节一致 | PASS |
| 9 | `src/ncm2/ui/pages/pending_page.py` | 200 | 11682 | 11682 | 11682 | 逐字节一致 | PASS |
| 10 | `tests/test_reasons_b1.py` | 200 | 5481 | 5481 | 5481 | 逐字节一致 | PASS |
| 11 | `tests/test_completion_scan_b1.py` | 200 | 10956 | 10956 | 10956 | 逐字节一致 | PASS |
| 12 | `tests/test_ui_pending_scan_b1.py` | 200 | 3560 | 3560 | 3560 | 逐字节一致 | PASS |
| 13 | `docs/NCM2.0_新旧功能映射表.md` | 200 | 68866 | 68866 | 68866 | 逐字节一致 | PASS |
| 14 | `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 200 | 52283 | 52283 | 52283 | 逐字节一致 | PASS |
| 15 | `docs/…B1…Linux定向_result.txt` | 200 | 1656 | 1656 | 1656 | 逐字节一致 | PASS |
| 16 | `docs/…B1…full_regression.txt` | 200 | 1006 | 1006 | 1006 | 逐字节一致 | PASS |
| 17 | `docs/…B1…windows_未运行记录.txt` | 200 | 915 | 915 | 915 | 逐字节一致 | PASS |
| 18 | `docs/…B1…交付说明.md`（收口笔终版） | 200 | 12328 | 12328 | 12328 | 逐字节一致 | PASS |

## 四、Git blob SHA-256（下载内容 == Git blob，逐字节一致）

| 文件 | 字节 | SHA-256 |
|---|---:|---|
| `src/ncm2/library/reasons.py` | 9029 | `9954464627b9782c3384f2a43846b66df67e4effe2bf36d8059be8f6a17ff0f3` |
| `src/ncm2/library/ingest/completion_signals.py` | 9258 | `fa8d919cf1d4765eb286225e478cbd7b860f96474210d7d31f63f7639484df61` |
| `src/ncm2/library/completion_scan_service.py` | 11137 | `87e74b44946a63a882f6348be4d5860867b877358f28dadce782f60a7201b1b2` |
| `src/ncm2/library/completion_scan_handler.py` | 2136 | `6c0730f16657c40f942bc74c7848df567e04b6b6aa335ce07e302fb5f1bc225f` |
| `src/ncm2/library/models.py` | 20850 | `f16718c5b53125d8014de3aaf4615935cd95f6cfaf48e4dab871b21eca35a5bb` |
| `src/ncm2/library/pending_service.py` | 16222 | `e730d0a9fba54d61244ee741fb8137262f4fc0d5a6f748973cb399df048d72ce` |
| `src/ncm2/ui/app.py` | 9918 | `04c2b2ec5bea72644c08f4fd01bd3ec1a97d6d776dbf8996d2d635d6b5db0732` |
| `src/ncm2/ui/main_window.py` | 21385 | `ca3edf0e2bf07d35460b17622a45063a296d989b34dd500b8bcedf58cf2985ab` |
| `src/ncm2/ui/pages/pending_page.py` | 11682 | `907d9890e2c0c2be8b2e286c6bcb87aa2966244d353b6ec08f0206c619f0fe9e` |
| `tests/test_reasons_b1.py` | 5481 | `e9b5133a83e9d8d7e967c1d1a57175491af0df552422d010a3c1d228860105c4` |
| `tests/test_completion_scan_b1.py` | 10956 | `31bcb8b349442c2a6a0a19a1cb0b1c0134c6f59aad01b2243229bd3b5763cc0c` |
| `tests/test_ui_pending_scan_b1.py` | 3560 | `cf95a6df6314739ca789346566b8129ed1d23c67135138bac9a1b9a2adc6405b` |
| `docs/NCM2.0_新旧功能映射表.md` | 68866 | `f0a1920cb82b8ad54634a37971a89dc11b762eab12e5bc6b636bee3e04f047f6` |
| `docs/NCM2.0_第二阶段专题覆盖矩阵.md` | 52283 | `59d725be79309805ea6c1255ad7c2efa4bfad614f29562a2dd3b3ff466731616` |
| `docs/…B1…Linux定向_result.txt` | 1656 | `a5260f021a7ebb7c9925017d821e0e5015f0d1d78f987f5059871d7463931c29` |
| `docs/…B1…full_regression.txt` | 1006 | `133db4af7f2b5cf1633784a4949a287a5fdf26296c052de6936b405dc4139928` |
| `docs/…B1…windows_未运行记录.txt` | 915 | `38752934ce6c600370f29c0d7cc258e4d2f009d395f8eb6414a2d34419609e50` |
| `docs/…B1…交付说明.md`（收口笔终版） | 12328 | `941fa2d91f293497f91eed1e7c5b14f75cb9866c03084d46c7277b3ef4043b6a` |

Raw 基址：`https://raw.githubusercontent.com/loriYu/AO3Reader/<sha>/_tmp-ncm2-stage2d/ncm2/<rel>`；ASCII 路径段不编码，中文路径段按百分号编码。本记录自身 blob 指纹按口径不回填本记录。

## 五、结论

- 18 个文件：HTTP 200，`Content-Length` 与实际下载字节、Git blob 字节三者一致；下载 SHA-256 与 Git blob SHA-256 一致；逐字节一致。
- 无不一致项，未发现截断、替换或篡改；预期值未被改写。
- 交付说明终版（收口笔回填 SHA 后）已按收口提交 Git blob 核验，指纹见上节第 18 行。
- 状态：停在待 ChatGPT 独立复核；本回执通过只代表 B1 档 1 只读识别建议能力迁入复核关闭，不代表分类回填 / 完结自动写回完成，不代表 NCM 2.0 整体可用；不自行启动下一批。

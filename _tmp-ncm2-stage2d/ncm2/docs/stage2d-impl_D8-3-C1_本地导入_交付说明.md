# D8-3 / C1 本地导入页迁入 —— 交付说明（待独立复核）

> 任务书基线：`199332bb79d08146d2913588159dda91d12e3cf1`；开工前本地 HEAD 与 `origin/main` 一致、工作区干净。
> NCM1 参考基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/`）。
> 性质：D8-3 首批 C1，把 NCM1 导入页的本地导入范围能力迁入 NCM2，复用既有 `IngestService` / `import-books` 调度链路，不另造后台。本批只做 C1，不启动 C2（规则词库）、C3（云端 / 批量动作分组）、D11（查重分组对照）。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布本批 / D8-3 整体通过，不销账既有挂账，不进入后续批次。

## 一、交付边界（本批做 / 不做）

**已做**：文件多选导入；文件夹递归导入；最近导入任务表（真实任务中心只读）；批次结果按真实条目状态分组只读回看；本地资料目录只读浏览；提交条目反馈；隐私脱敏与主题 / 导航 / 任务中心适配；生产绑定未接通 fail-closed 提示。

**未做（列入映射表，不用简化版替代）**：按包正则导入；百度分享 / 百度账号；监控目录 watcher（增删 / 扫描 / 强制重导 / 开关）；RAR / 7z / iso / tar / gz / bz2 / xz、EPUB / MOBI / PDF / AZW 解压与解析；自动清洗、自动查重、自动批量修改；任何云端写操作。详见 `stage2d-impl_D8-3-C1_本地导入_功能映射.md` 第二、五节。

## 二、变更文件清单与逐项 diff 说明

### 2.1 源码（新增）

| 文件 | 类型 | 说明 |
|---|---|---|
| `src/ncm2/ui/pages/import_page.py` | 导入页 | `ImportPage`：文件 / 文件夹选择接入既有 `import-books` 链路；最近导入任务表只读；`ImportResultDialog` 批次结果按真实条目状态分组只读回看；生产绑定未接通 fail-closed；隐私 / 错误兜底。 |

### 2.2 源码（修改）

| 文件 | 逐项 diff 说明 |
|---|---|
| `src/ncm2/library/tasks_reader.py` | 新增只读 `get_result(task_id)`：读 `task_results` 终态摘要 + 分组明细；不暴露状态转换 / 执行入口；明细以实际落库记录为准。 |
| `src/ncm2/library/ingest/handler.py` | 收尾进度以流水线实际受理条目数为准（`total=max(初始路径数, 受理条目数)`），修正文件夹递归枚举下 `done>total` 触发进度校验的既有缺陷；授权 fail-closed 分支未改。 |
| `src/ncm2/ui/main_window.py` | 装配 `ImportPage`；导航由硬编码栈索引改为按页面对象动态 `indexOf` 定位（消除条件隐藏页导致的索引漂移）；隐私刷新遍历纳入导入页；构造新增可选 `paths=None`。 |
| `src/ncm2/ui/pages/__init__.py` | 导出 `ImportPage`。 |
| `src/ncm2/ui/app.py` | 装配向 `MainWindow` 透传 `paths=self.context.paths`。 |

### 2.3 测试（新增）

| 文件 | 用例 |
|---|---|
| `tests/test_ui_import_d83.py` | 11 例：单文件入队落库；多文件 / 文件夹递归；不支持格式留痕不落库；重复提交幂等；ZIP 受理；ZIP 穿越成员拒绝；结果回看分组与真实报告一致；空记录兜底；生产绑定缺失 fail-closed；隐私脱敏；刷新不写库。 |

### 2.4 测试（既有适配，断言未删 / 未放宽）

| 文件 | 适配说明 |
|---|---|
| `tests/test_ui_app.py` | 导航项数量与顺序随新增“导入”页更新；任务中心切换行号按新顺序调整；断言取值不变。 |
| `tests/test_ui_b5.py` | 导航标签顺序随新增“导入”页更新；其余断言不变。 |

### 2.5 文档 / 日志（本批交付物，非源码、非 UI 原型）

| 文件 | 说明 |
|---|---|
| `docs/stage2d-impl_D8-3-C1_本地导入_功能映射.md` | NCM1→NCM2 功能对照：已迁入 / 暂缓 / 明确不支持及原因、后端分类、回看分组状态、安全边界。 |
| `docs/stage2d-impl_D8-3-C1_本地导入_Linux定向_result.txt` | C1 + 既有 ingest / UI 定向组 `-v` 结果。 |
| `docs/stage2d-impl_D8-3-C1_本地导入_full_regression.txt` | 全量回归结果。 |
| `docs/stage2d-impl_D8-3-C1_本地导入_windows_未运行记录.txt` | Windows 未运行如实记录（环境未接入，不以 Linux 替代）。 |
| 台账章节 | 本批交付链、指纹与边界回填（随台账提交）。 |

### 2.6 文件性质归类

- **源码**：`import_page.py`（新增）；`tasks_reader / handler / main_window / pages.__init__ / app.py` 中接线与只读适配。
- **测试**：一份新增 C1 测试；两份既有测试导航断言适配。
- **文档 / 日志**：对照表、本交付说明、两份结果日志、Windows 未运行记录；台账章节。
- **UI 原型判定**：页面由真实隔离库 + 既有调度链路驱动，不是静态原型。

## 三、页面操作与查询行为

- **进入**：主窗口一级导航「导入」。
- **导入文件**：「导入文件…」多选 `.txt / .zip`；提交后入队一个 `import-books` 任务，条目数见任务中心。
- **导入文件夹**：「导入文件夹…」选隔离 Library 内目录，递归枚举；逐项重新过守卫 / 来源根，软链拒绝。
- **打开资料目录**：「打开资料目录」在系统文件管理器打开隔离 Library（只读浏览）。
- **结果回看**：「看上一批结果」取最近一条 `import-books` 终态结果，按状态分组展示；无记录时提示“还没有导入记录”。
- **任务表**：创建时间 / 状态 / 说明 / 进度（`done/total`）；刷新与隐私模式切换由主窗口统一触发。
- **错误 / 空态**：读取失败在统计行兜底提示，表格清空不崩溃；未支持格式、读取失败等原因进入批次结果回看，不在 UI 补造清单。

## 四、测试与结果

### 4.1 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11（`/opt/python3.12/bin/python3`）；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；SQLite 3.49.1；`QT_QPA_PLATFORM=offscreen`。
- 全部使用隔离 SQLite、临时目录、虚构资料；未连真实云盘、未操作正式库 / 正式资料。

### 4.2 定向组结果

- C1 新测试 + 既有 ingest / UI 定向组：`pytest tests/test_ui_import_d83.py tests/test_ingest_pipeline.py tests/test_ingest_archive.py tests/test_ingest_innext_a.py tests/test_d7_f1_local_ingest_chain.py tests/test_ui_app.py tests/test_ui_b5.py tests/test_ui_pending.py -q` → **150 passed / 0 failed**（26.29s）。逐用例见定向日志。

### 4.3 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：**1269 passed / 2 skipped / 0 failed**（229.87s）。全量见 `_full_regression.txt`。
- 2 个 skipped 为既有 Windows 专用路径用例，Linux 按设计跳过，非本批引入。
- 既有偶发时序 flaky（`test_scheduler.py`、`test_d5_three_paths_chain.py`）与本批代码路径无交集；本批全量留证 0 failed。

### 4.4 本批无 schema 变更

- 未新增数据库列；`schema_version` 保持 14，不改动 D8-1 已通过的 Schema 13→14 迁移逻辑。

## 五、边界与未决项（如实记录，不伪成功）

- **生产绑定 fail-closed**：挂账①未接通（ModeRegistry / 上下文提供者 / PolicyGate 生产链未装配 + 新入库对象授权快照模型未定型）。生产形态下本页不在无授权绑定下创建入库任务；handler 既有 fail-closed 分支保留。隔离旧链仅用于隔离测试，不构成生产形态。
- **解压 / 解析后端未接通**：RAR / 7z / iso / tar / gz / bz2 / xz、EPUB / MOBI / PDF / AZW 维持 unsupported，待对应后端安全校验通过后再接。
- **监控目录 watcher 未迁**：后台自动扫描线程与“立即扫描 / 强制重导 / 开关”列入暂缓，待云端触发归属核实。
- **按包正则、百度通道未迁**：归规则 / 例外通道后续批次，本批不引入。
- **未改 D4–D7 安全机制、D8-1 迁移、D8-2 已验收成果**；未放宽授权 / 审计 / 一次性许可 / fail-closed；未解除生产门禁。
- **Windows 未运行**：全部证据来自 Linux offscreen；Windows 结果不以 Linux 替代，既有 Windows 未运行记录口径继续保留。
- 缤纷 S3 继续暂停（不上传 / 不分流 / 不迁移 / 不对账修复 / 不删已有对象）；本批不触发任何真实云端操作。
- 观察项（非本批引入，不销账）：SQLAlchemy 2.1 SADeprecationWarning；既有 zipfile 重复名 UserWarning；挂账① / UV-5 / UV-7 及历史挂账继续保留。
- 本批是否通过由 ChatGPT 独立复核决定；不自行销账，不进入 C2 / C3 / D11。

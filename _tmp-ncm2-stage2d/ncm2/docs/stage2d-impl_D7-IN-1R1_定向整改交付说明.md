# D7-IN-1R1 定向整改交付说明（路径安全 / 编码可信度 / 事务验证 / 来源登记 / 状态口径 / 生产接线）

> 状态：待独立复核，未验收。本轮为 D7-IN-1 第一批隔离实现的定向整改，不代表 D7 通过或正式交付。
> 安全边界：未连真实云盘、未写正式库、未恢复小蓝 S4、未触碰缤纷云、未执行正式迁移/上传/删除/覆盖；未改动 D5/D6 已批准的授权与安全机制；D5 十项挂账不自动销账。

## 一、提交链（固定 SHA）

| 笔别 | 完整 SHA | 父提交 SHA | 范围 |
| --- | --- | --- | --- |
| 源码 / 测试 | `c0980fdd26c209d2933634731d16b1115b1bf69c` | `9b3edb83948d0ad7b99d0df512f311f588ceb8d1` | 6 源码 + 1 测试 |
| 台账 / 日志 | 本笔（提交后回填） | `c0980fdd26c209d2933634731d16b1115b1bf69c` | 本说明 + 6 份回归日志 |

相对基线 `9b3edb8` 整体 diff（源码笔）：**7 文件，新增 451 行，删除 21 行**。

### 源码固定 SHA raw 链接（`c0980fdd`）

- `src/ncm2/library/ingest/service.py`：https://raw.githubusercontent.com/loriYu/AO3Reader/c0980fdd26c209d2933634731d16b1115b1bf69c/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/service.py
- `src/ncm2/library/ingest/encoding.py`：https://raw.githubusercontent.com/loriYu/AO3Reader/c0980fdd26c209d2933634731d16b1115b1bf69c/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/encoding.py
- `src/ncm2/library/ingest/handler.py`：https://raw.githubusercontent.com/loriYu/AO3Reader/c0980fdd26c209d2933634731d16b1115b1bf69c/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/handler.py
- `src/ncm2/library/ingest/models.py`：https://raw.githubusercontent.com/loriYu/AO3Reader/c0980fdd26c209d2933634731d16b1115b1bf69c/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/models.py
- `src/ncm2/library/ingest/dedupe.py`（本批未改，基线 `9b3edb8`）：https://raw.githubusercontent.com/loriYu/AO3Reader/9b3edb83948d0ad7b99d0df512f311f588ceb8d1/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/dedupe.py
- `src/ncm2/library/ingest/completion.py`（本批未改，基线 `9b3edb8`）：https://raw.githubusercontent.com/loriYu/AO3Reader/9b3edb83948d0ad7b99d0df512f311f588ceb8d1/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/completion.py
- `src/ncm2/library/ingest/metadata.py`（本批未改，基线 `9b3edb8`）：https://raw.githubusercontent.com/loriYu/AO3Reader/9b3edb83948d0ad7b99d0df512f311f588ceb8d1/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/metadata.py
- `src/ncm2/ui/app.py`：https://raw.githubusercontent.com/loriYu/AO3Reader/c0980fdd26c209d2933634731d16b1115b1bf69c/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/app.py
- `tests/test_ingest_pipeline.py`：https://raw.githubusercontent.com/loriYu/AO3Reader/c0980fdd26c209d2933634731d16b1115b1bf69c/_tmp-ncm2-stage2d/ncm2/tests/test_ingest_pipeline.py

## 二、缺陷 → 修复 → 文件位置对照

### R1 递归目录符号链接逃逸（阻断，已修复）

| 复核问题 | 修复方式与代码位置 |
| --- | --- |
| 仅顶层路径过守卫，递归子项未逐个复核 | `service.py:114-121` 递归枚举每个子项调 `_safe_resolve(child)` 逐个过守卫与来源根 |
| 软链文件凭 `is_file()` 跟随读取 | `service.py:81-83` 条目 `is_symlink()` 即拒绝、不跟随；不凭 `is_file()` 判定放行 |
| 软链目录未明确策略 | 软链目录同样在 `is_symlink()` 阶段拒绝、不跟随；`rglob` 本身不进入软链目录，外部文件不被枚举 |
| 守卫根含 archive/temp，被默认当作入库来源 | `service.py:66` 收窄 `_source_root = paths.library`；`service.py:70-71,88-89` 解析后必须落在 Library 来源根内，archive/temp 路径拒绝入库 |
| 检查—读取间路径替换（TOCTOU） | `service.py:167-172` 读取前重新 `_safe_resolve` 二次复核。**剩余边界**：未做 inode/mtime 快照比对；`PathGuard.snapshot` 能力已存在，本轮 ingest 未接入，记为已知局限 |

新增测试（`tests/test_ingest_pipeline.py`）：

- `test_normal_txt_inside_root_imported`：根内普通 TXT 正常导入。
- `test_symlink_file_to_outside_root_rejected`：根内软链文件指向根外 TXT，拒绝读取，books/book_files 均 0。
- `test_symlink_dir_to_outside_not_recursed`：根内软链目录指向根外，不递归读取外部文件，无记录。
- `test_nested_legal_files_still_imported`：多层目录合法文件正常导入。
- `test_archive_and_temp_dirs_not_accepted_as_source`：archive/temp 路径被来源根收窄拒绝。

### R2 Latin-1 兜底乱码误入库（阻断，已修复）

| 复核问题 | 修复方式与代码位置 |
| --- | --- |
| Latin-1 可解码任意字节，解码成功被当作正文可信 | `encoding.py:22-30` `DecodedText` 增 `reliable` 标记；`encoding.py:57-75` 可读字符占比 + 控制字符惩罚；`encoding.py:78-87` 分编码门槛（GB18030/UTF-16 ≥0.60，latin-1 ≥0.70） |
| 低可信结果照常入库 | `service.py:201-209` `not decoded.reliable` 时记 `STATE_UNRELIABLE`，不落 books/book_files |
| 低可信须保留身份与原因、不丢原始字节 | 条目保留 `sha256`/`size`/`source_path`/`encoding`/`reason`；原始字节不写入台账表（既有口径），不静默丢弃 |
| 编码探测成功 ≠ 内容正确 | `models.py` 增 `encoding_reliable`；`service.py:207` 低可信置 `encoding_reliable=False`、`needs_confirm=True` |

新增测试：

- `test_utf8_text_reliable`、`test_gb18030_text_reliable`、`test_utf16_bom_reliable`：正常 UTF-8 / GB18030 / UTF-16 BOM 可信入库。
- `test_low_readable_bytes_marked_unreliable`：低可读控制字符 + 高字节样本 → `STATE_UNRELIABLE`，`encoding_reliable=False`，保留 SHA/大小/原因，两表 0 记录。

### R3 `_persist` 中途异常事务回滚（完整性缺口，已补测试）

| 复核问题 | 证据与位置 |
| --- | --- |
| 缺 BookRow 写入后、BookFileRow 完成前的异常注入测试 | 会话回滚机制见 `db/database.py:67-81`（`except: rollback(); raise`，既有机制，非本轮新增）；`_persist` 见 `service.py:283-331` |
| 断言无半成品、失败条目正确、后续可继续 | `test_persist_midway_failure_rolls_back`：monkeypatch `BookFileRow` 构造抛错（BookRow 已 add、file 行完成前）；断言回滚后两表行数不变、存在 `STATE_FAILED` 条目；恢复注入后同批后续文件正常入库 |

### R4 跨路径重复文件来源登记（完整性缺口，已修复）

| 复核问题 | 修复方式与代码位置 |
| --- | --- |
| duplicate 直接返回既有 book_id，丢失新来源位置 | `service.py:225-235` duplicate 分支调 `_register_source`；`service.py:259-281` 按 `book_id + source_path` 查既有，未登记则补插一条 `BookFileRow`（同 book_id 多来源），不重复建 BookRow |
| 模型是否支持多来源 | `orm.py:96` 唯一约束 `(book_id, source_path)`，同一 `book_id` 可挂多条不同 `source_path`；模型支持多来源，来源追踪已落地，非待解决限制 |

新增测试：`test_duplicate_registers_new_source_path`：同哈希两路径 → 1 BookRow、2 BookFileRow，两条 source_path 均在库。

### R5 完结 / 清洗状态口径（防误导，已校准）

| 复核问题 | 修复方式与代码位置 |
| --- | --- |
| 结尾关键词命中可能把引用 / 番外标题误判为完结 | `service.py:216-220` 区分 sidecar 显式给定与关键词推断；推断命中置 `completion_inferred=True`；`service.py:237-241` 纳入 `needs_confirm`，交人工复核，不把关键词命中当最终结论 |
| `body_cleaned=True` 被误解为完整精洗完成 | `service.py:313-315` 本轮仅换行/空行规整，未做广告/引流/水印精洗，`body_cleaned` 保持 `False`，不标记精洗完成 |

新增测试：

- `test_keyword_completion_inferred_and_needs_confirm`：关键词推断完结 → `completion_inferred=True`、`needs_confirm=True`，落库 `body_cleaned=False`。
- `test_sidecar_completion_not_inferred`：sidecar 显式给定完结 → `completion_inferred=False`。

## 三、R6 生产可信链接线：装配证据与阻断留痕

### 已落地的最小接线（`ui/app.py`）

- 服务构造来源：`db` 来自 `context.attach_database()` 结果；`guard` 为与执行入口同根集合的 `PathGuard([library, archive, temp])`；`paths = context.paths`；`hash_service = HashService()`（`app.py:79-83`）。
- 调度注册：`app.py:85-87` `scheduler.register("import-books", build_import_handler(self.ingest_service, self.repo, grant_tasks=self.grant_tasks))`。
- 任务参数：`params_json = {"paths": [...]}`；任务恢复时读原始路径，不重新生成受理清单。
- 既有可复用件：`repo`、`scheduler`、`grant_service`、`grant_tasks` 均来自 `AppContext` 既有装配，未另造授权系统。

### fail-closed 边界（`handler.py`）

- `handler.py:38-40`：`grant_tasks` 注入（生产形态）时，缺可信绑定即抛 `GrantTaskError` 拒绝执行，**不回退到无授权直跑**；隔离测试夹具传 `None` 属显式豁免，非生产口径。
- 生产任务创建唯一入口为 `GrantedTaskService.register_request` → 人工 `confirm` → `confirm_and_enqueue`；装配层**未提供** `scheduler.submit` 直提交入口，不以调度直提交伪装可信入口。

### 未接通部分与原因（阻断如实保留，未临时放行）

1. **挂账①未解除**：真实 HOME/OFFICE 模式来源、`ContextProvider`、`PolicyGate`、`ModeRegistry` 未装配；`context.py:75` 仍固定 `SecurityContext(mode="local", authorization="rw")`。生产形态下 `GrantedTaskService` 未传 `mode_registry`，`confirm_and_enqueue` 会按既有 fail-closed 拒绝签发可执行授权。
2. **新入库对象授权快照模型未定型**：归档对象是既有 `book_id`，入库是新建对象，受理前无法生成授权对象快照（`GrantObject.book_id` 必填）。本批不伪造 `book_id`/对象集合、不重建绑定；该模型随挂账①与对象模型专项定型后再接 `resolve_binding`。
3. 未完成：真实生产上下文接线、PolicyGate 准入闸门、任务中心完整视图对接、旧版页面/对话框功能继承、备份恢复与发布回滚验证。

测试：`test_handler_failclosed_when_grant_tasks_present` —— `grant_tasks` 非空注入时 handler 抛 `GrantTaskError`，拒绝执行后两表 0 记录。

## 四、已知局限与本轮未开始项

- GB 乱码汉字若可读率达标，当前门槛仍可能判为可信；字符级 / 词典级乱码识别归后续专题。
- TOCTOU 未接 inode/mtime 快照比对（见 R1 剩余边界）。
- 完结判定为结尾片段关键词，未做章节结构解析；引用 / 番外误命中由 `needs_confirm` 兜底人工复核。
- 本轮**未开始**（按指令禁止项）：ZIP/RAR 解压、章节结构解析、版本自动归并、云端上传/下载/补缺/删除/恢复、旧库迁移与对账、双云分仓、备份恢复与发布回滚。

## 五、分组回归结果（隔离环境，本轮实测）

| 分组 | 结果 | 日志 |
| --- | --- | --- |
| ingest 定向（`test_ingest_pipeline.py`） | 25 passed（原 11 + 新增 14） | `stage2d-impl_D7-IN-1R1_ingest_result.txt` |
| base 非 UI（排除 Qt/UI/D6-D） | 577 passed | `stage2d-impl_D7-IN-1R1_base_result.txt` |
| Qt 三路径（独立进程） | 19 passed | `stage2d-impl_D7-IN-1R1_qt3paths_result.txt` |
| UI 三文件（独立进程） | 8 + 5 + 12 = 25 passed | `stage2d-impl_D7-IN-1R1_ui_result.txt` |
| D6-D 三份（定向，独立进程） | 15 + 7 + 13 = 35 passed | `stage2d-impl_D7-IN-1R1_d6d_result.txt` |
| 全模块导入编译 | IMPORT_OK，70 modules | `stage2d-impl_D7-IN-1R1_compile_import_result.txt` |

> 631/598/631 等历史通过数仅证明已实现范围在隔离环境通过回归，不代表原定产品功能完成；D7 最终验收以独立复核结论为准。

# D7-IN-2 压缩包安全受理与解压 交付说明（待独立复核，未验收）

> 批次性质：D7 本地入库流水线第二批隔离实现。承接已验收的 D7-IN-1 TXT 入库骨架，
> 把 ZIP 纳入安全受理与解压，产物逐个进入既有 TXT 流水线。
> 基线提交：`9865e986bc06bca85eb212fe5d9bde45f2270673`（IN-1 验收链之后、审计归档笔）。
> 安全边界：本轮仅读写隔离临时目录与隔离 SQLite；不连真实云盘、不写正式库、不恢复小蓝
> S4、不触碰缤纷云、不执行正式迁移 / 上传 / 删除 / 覆盖；未修改 D5/D6 已批准的授权与
> 安全机制；生产可信链仍按挂账① fail-closed，未临时放行。

## 一、本轮范围（对应指令八项）

1. ZIP 识别、受理与安全解压；
2. RAR 识别；缺可靠后端时显式标记不支持并注明依赖边界，不假装支持；
3. 路径穿越防护：`../`、绝对路径、盘符、UNC、反斜杠、符号链接、异常文件名；
4. 条目数量、单文件大小、总解压大小、压缩比、嵌套深度限制；
5. 临时目录隔离、任务级唯一目录、异常清理与失败恢复；
6. 解压产物逐个进入已验收的 IN-1 TXT 入库流水线；
7. 重复压缩包 / 重复文件 / 部分解压失败 / 重试幂等；
8. 恶意压缩包与边界输入安全测试。

本批只解一层；归档内再次出现的归档不二次递归解压。

## 二、威胁模型与安全边界（先于代码落地）

| # | 攻击面 / 威胁 | 缓解措施（代码位置） | 残留边界 |
|---|---|---|---|
| T1 | 条目名 `../` 穿越写出解压目录 | `safety.validate_member_name` 拒绝 `..` 分量；`resolve_member_target` 归一化后二次边界复核，目标必须落在解压目录内 | 未做 inode / mtime 快照比对（沿用 IN-1 TOCTOU 已知局限） |
| T2 | 绝对路径（`/etc/...`）、Windows 盘符、UNC 前缀 | `validate_member_name` 起始 `/`、`X:`、`//` 一律拒绝 | — |
| T3 | 非法字符：NUL、反斜杠、`< > : " \| ? *` | `validate_member_name` 逐条拒绝；反斜杠不视为分隔符 | — |
| T4 | 软链条目落地为链接并指向库外 | `safety.is_symlink_member` 按 Unix 模式位 `0o120000` 识别，拒绝不跟随 | Windows 重解析点属性位在本轮 Linux 隔离环境未覆盖 |
| T5 | 解压炸弹：条目数爆炸 | `ExtractLimits.max_entries`（默认 2000）；超限即 `truncated` 中止，产物不入库 | 限额为隔离内测保守默认值，长期规模待后续专题复核 |
| T6 | 解压炸弹：单文件超大 | `max_entry_bytes`（默认 20MB）；超限条目跳过，其余合规条目继续 | — |
| T7 | 解压炸弹：总量超限 | `max_total_bytes`（默认 100MB）；累计超限即中止，已落临时目录产物不入库，随临时目录清理 | — |
| T8 | 高压缩比炸弹（小压缩包爆大体积） | `max_ratio`（默认 50:1，解压后 / 压缩后）；超限条目跳过 | 压缩比为条目级估算，不替代总量上限 |
| T9 | 嵌套归档递归膨胀 | `NESTED_ARCHIVE_SUFFIXES` 命中的条目不二次解压，记 unsupported；`max_nesting_depth=1` | — |
| T10 | 加密条目 | `is_encrypted_member` 识别 flag bit 0，拒绝不解密 | 标准库无法在内存构造真实加密 ZIP，判定逻辑以桩对象单测覆盖（见测试说明） |
| T11 | 损坏 / 伪造归档 | `zipfile.BadZipFile` / `OSError` 包成 `ArchiveError`，记 failed，不落库 | — |
| T12 | 临时目录残留 / 跨任务污染 | 任务级唯一目录 `Temp/ingest-extract/<uuid4>`；`finally` 整体 `rmtree`，成功 / 失败 / 中止均清理 | 崩溃强杀进程后残留由既有任务恢复专题评估 |
| T13 | 解压产物落到库外 | 产物复核走 `_resolve_in_scope`：非软链、解析后必须落在任务临时目录 scope 内，不放宽 Library 根边界 | — |
| T14 | 重复归档 / 重复文件 | 产物复用 IN-1 内容哈希查重；同哈希判 duplicate 补登来源，不重复建书；路径级同哈希幂等跳过 | 归档包本身不建书，仅作容器记账条目 |
| T15 | 低可信编码产物混入 | 产物流水线沿用 IN-1 编码可信度门槛；低可信记 unreliable，保留 SHA256 / 路径 / 大小 / 待确认，不入库 | 门槛取值未在本轮下调 |

### 依赖边界（以当前隔离环境实测为准）

- ZIP：Python 标准库 `zipfile` 可用；**不使用** `extractall` / `extract`，逐条手工解析、逐条写目标目录，条目名 / 限额 / 软链 / 加密复核均在应用层完成。
- RAR：`rarfile` 未安装；系统无 `unrar` / `7z` / `7za` / `bsdtar`；`/usr/bin/unar` 存在但其外部进程后端尚未在条目限额、路径穿越、软链与隔离目录约束下完成校验，本批**不接入外部进程后端**。`.rar` 显式 unsupported 并注明边界，待后续批次补齐依赖与安全测试后接通。
- 7z / tar / gz：本轮同样不受理，记 unsupported，留后续批次。

### 限额默认值（`archive/limits.py`，集中一处可复核）

| 参数 | 默认值 | 口径 |
|---|---|---|
| `max_entries` | 2000 | 单包文件条目数上限 |
| `max_entry_bytes` | 20 MiB | 单条目解压后上限 |
| `max_total_bytes` | 100 MiB | 整包解压后累计上限 |
| `max_ratio` | 50.0 | 解压后 / 压缩后压缩比上限 |
| `max_nesting_depth` | 1 | 只解一层，不递归 |

## 三、源码清单（`src/ncm2/library/ingest/`）

| 文件 | 职责 | 关键对象 / 函数 |
|---|---|---|
| `archive/limits.py` | 解压限额常量与嵌套口径 | `ExtractLimits`、`DEFAULT_LIMITS`、`NESTED_ARCHIVE_SUFFIXES` |
| `archive/safety.py` | 条目名 / 穿越 / 绝对路径 / 软链 / 加密 / 非法字符校验 | `validate_member_name`、`resolve_member_target`、`is_symlink_member`、`is_encrypted_member`、`is_dir_member` |
| `archive/zip_extractor.py` | ZIP 逐条安全解压与限额复核 | `extract_zip`、`ExtractedArchive`、`ArchiveError` |
| `archive/rar.py` | RAR 后端探测与依赖边界 | `rar_backend_available`、`rar_unsupported_reason` |
| `archive/__init__.py` | 子包导出 | — |
| `service.py` | 受理编排接入：归档队列、临时目录生命周期、产物 scope 复核、容器记账 | `IngestService._ingest_archive`、`_archive_summary`、`_resolve_in_scope`、`_ingest_file`（scope / 溯源标识透传） |
| `models.py` | 新增归档容器记账状态 | `STATE_ARCHIVE`（不计入正文入库计数） |
| `__init__.py` | 状态常量导出 | — |

溯源口径：解压产物落库 `book_files.source_path` 记为 `归档包相对名::条目相对路径`，不依赖被清理的临时目录；`original_name` 保留条目原始文件名。归档包本身不建 `BookRow` / `BookFileRow`，`STATE_ARCHIVE` 仅记录本包解压汇总。

## 四、测试证据（`tests/test_ingest_archive.py`，22 例）

隔离临时目录 + 隔离 SQLite；测试数据为真实可被 `zipfile` 写出 / 读回的字节序列。

| 用例 | 覆盖点 |
|---|---|
| `test_zip_normal_txt_imported` | 合法 ZIP 解压入库，溯源路径 `包名::条目名` |
| `test_zip_nested_directory_imported` | 嵌套目录条目保留相对结构入库 |
| `test_zip_two_txt_both_imported` | 两条 TXT 均入库、两表计数正确 |
| `test_zip_sidecar_json_paired_inside` | 包内同名 JSON 与 TXT 配对 |
| `test_zip_reimport_is_idempotent` | 同包二次导入不重复建书，幂等跳过 / 重复 |
| `test_same_content_two_packages_duplicate` | 跨包同哈希判 duplicate，补登第二来源 |
| `test_zip_traversal_member_rejected` | `../` 穿越拒绝，不写出目录外、不落库 |
| `test_zip_absolute_member_rejected` | 绝对路径条目拒绝 |
| `test_zip_symlink_member_rejected` | 软链条目拒绝不跟随 |
| `test_encrypted_member_flag_detected` | 加密位 / 软链位桩对象判定（标准库构造限制见下） |
| `test_zip_nested_archive_not_recursed` | 包内 `.zip` 不二次解压，留痕 |
| `test_zip_entry_count_limit_aborts` | 条目数超限中止，产物不入库 |
| `test_zip_entry_size_limit_skipped` | 单文件超限跳过，合规条目照常入库 |
| `test_zip_total_size_limit_aborts` | 总大小超限中止，产物不入库 |
| `test_corrupt_zip_failed_no_rows` | 损坏归档记 failed，无 BookRow / BookFileRow |
| `test_regexp_and_other_formats_unsupported_boundary` | RAR / 7z / tar / gz 显式 unsupported；RAR 后端不可用、边界留痕 |
| `test_temp_dir_cleaned_after_success` | 成功后临时目录无残留 |
| `test_temp_dir_cleaned_after_failure` | 失败后临时目录无残留 |
| `test_rejected_members_produce_no_rows` | 穿越 / 绝对 / 反斜杠条目均不落库 |
| `test_zip_low_reliable_marked_unreliable` | 合法 UTF-8 含大量 NUL 记 unreliable，保留指纹 / 大小 / 待确认，不入库 |
| `test_safety_rejects_traversal_absolute_illegal` | safety 单元：穿越 / 绝对 / 非法字符 / 越界拒绝 |
| `test_extractor_high_ratio_skipped` | 真随机数据不触发压缩比门槛；高重复字符压缩比极高被跳过 |

既有 `tests/test_ingest_pipeline.py` 中 `test_unsupported_archive_and_other` 口径随本批更新：伪 ZIP 损坏记 failed，epub 仍 unsupported；其余 27 例未改动断言口径。

**测试构造限制（如实记录）**：Python 标准库 `zipfile.writestr` 会重置条目 `flag_bits`，内存中无法构造带真实加密位的 ZIP；加密判定以桩对象单测覆盖 `is_encrypted_member`，service 层对真实加密包按 skipped 处理的分支未用真实加密包端到端验证，留作后续补测。

## 五、分组回归读数（本轮真实运行，日志见同目录 `stage2d-impl_D7-IN-2_*_result.txt`）

| 分组 | 结果 |
|---|---|
| 编译 / 导入 | `IMPORT_OK`（Python 3.12.11） |
| ingest 定向（pipeline 28 + archive 22） | 50 passed |
| 非 UI base（排除 Qt / UI / D6-D 独立进程组） | 602 passed |
| Qt 三路径独立进程 | 19 passed |
| UI 三文件独立进程 | 8 + 5 + 12 = 25 passed |
| D6-D 三文件独立进程 | 15 + 7 + 13 = 35 passed |

base 602 = 基线 580 + 本批归档新增 22；既有 IN-1 28 例全绿，无回归。

## 六、明确局限与未接通项（不冒充已完成）

- **RAR / 7z / tar / gz 解压未接通**：仅识别留痕；RAR 需可靠后端 + 隔离 / 限额 / 穿越安全测试后再接入。
- **生产可信链未接通**：handler 仍受挂账①阻断，`grant_tasks` 注入即 fail-closed；本批未伪造 HOME/OFFICE 模式、授权来源或确认凭证。
- **TOCTOU 沿用已知局限**：解压产物复核未做 inode / mtime 快照比对；归档条目在读取前未做二次快照。
- **临时目录崩溃残留**：进程被强杀后的目录清理归既有任务恢复专题，本轮未覆盖。
- **未做章节结构解析、版本自动归并、完整广告规则精洗**；`body_cleaned` 口径沿用 IN-1（仅排版规整，不冒充精洗）。
- **挂账延续**：D5 十项挂账、D3 未验证项、D7 UV 清单继续保留，本批未销账；未连接真实云盘、未写正式库、未恢复小蓝 S4、未触碰缤纷云。

## 七、结论

本批仅完成 ZIP 安全受理 / 解压隔离实现与回归，RAR 等格式保留显式依赖边界；**不代表 D7 通过，不代表 NCM 2.0 正式可用或正式交付**。等待 ChatGPT 独立复核；复核通过前不开展云端业务、章节解析、版本归并或其他 D7 子任务。

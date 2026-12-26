# P02-J.1 · 导入忽略目录 / 文件名清单迁入交付说明

> 基线：NCM2 `8b8e0373fde6c1fcf05fcddd03d144d91f26b4da`（= `origin/main`，开工前工作区干净）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 依据：`docs/NCM2.0_第二阶段业务实施顺序.md`、`docs/NCM2.0_新旧功能映射表.md` P02 / J.1 条目。
> 状态：停在待 ChatGPT 独立复核。本批只迁入 NCM1 六项导入忽略规则，不扩范围、不启动后续批次；不接正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停。

## 一、本批目标与对齐结论

把 NCM1 v0.4.207 导入时过滤系统垃圾目录 / 文件名的能力真实迁入 NCM2，接入现有文件夹递归导入与 ZIP 导入两条链路。

### 1.1 NCM1 规则逐条对齐（固定六项，未增减）

| 类别 | NCM1 规则 | NCM2 落点 |
|---|---|---|
| 目录名 | `__macosx`、`.git`、`.svn` | `IGNORED_DIR_NAMES` |
| 文件名 | `thumbs.db`、`desktop.ini`、`.ds_store` | `IGNORED_FILE_NAMES` |

对齐来源（NCM1 固定基线快照）：

- `novelcloud/constants.py` L11–12：`IGNORED_DIR_NAMES` / `IGNORED_FILE_NAMES` 两份集合。
- `novelcloud/modules/importer.py` L153–156 `Importer._ignored()`：`path.name.lower()` 命中文件清单，或任一 `path.parts` 小写命中目录清单。
- `novelcloud/modules/archive.py` L323 附近：解压后目录树按文件名跳过清单内条目。

匹配口径：大小写不敏感；目录按路径组件判断，不用整条路径任意子串匹配；文件名匹配只针对文件名本身。NCM2 未加入 BookOrbit 扩展项、回收站规则、AppleDouble 规则或其他自行推测的忽略名。

## 二、本批实际改动

### 2.1 新增源码

- `src/ncm2/library/ingest/ignore.py`：统一忽略常量与谓词。
  - `IGNORED_DIR_NAMES` / `IGNORED_FILE_NAMES`（frozenset，小写比对）。
  - `is_ignored_file_name(name)`：仅文件名命中文件清单。
  - `is_ignored_dir_component(part)`：单个路径组件命中目录清单。
  - `is_ignored_member(name)`：ZIP 条目名（`/` 分隔）判定，末段按文件清单，全部组件按目录清单。
  - `is_ignored_path(path)`：文件系统路径判定，对齐 NCM1 `_ignored`。
  - 空值 / 空串 / 异常输入安全返回 `False`，不在忽略判定上丢弃真实文件；纯判定函数，不访问 DB / Qt / 文件系统副作用。

### 2.2 文件夹递归导入（`ingest/service.py`）

- 枚举由原 `rglob("*")` 全量遍历改为可剪枝栈式递归：每个子项先过既有 `_safe_resolve`（保留符号链接拒绝、来源根守卫语义），命中忽略则 `continue`，目录整棵子树不入栈，不继续向下扫描。
- 收集到的文件按路径字符串升序后再分类，复刻原 rglob 全路径排序口径，保持既有文件处理顺序。
- 忽略文件不进入分类、导入或 unsupported 结果；普通目录与 TXT 等正常文件行为不变；未改路径守卫、符号链接处理与文件身份检查。

### 2.3 ZIP 导入（`ingest/archive/zip_extractor.py`）

- 条目链路接入 `is_ignored_member`：目录组件按目录清单、文件名按文件清单判定。
- 命中忽略的条目写入新增的 `ExtractedArchive.ignored` 字段，不进 extracted / skipped / failed，不占条目数限额，不写临时解压树。
- **忽略判定置于 `resolve_member_target` + `validate_member_name` 安全校验之后**：路径穿越、符号链接、加密、嵌套归档等恶意名称仍由既有安全逻辑拒绝，不因命中忽略规则被放行；原有 ZIP 穿越检查、软链检查、解压尺寸上限、压缩比限制均未削弱。
- 服务层渲染报告不读取 `ignored`，故垃圾条目不进 unsupported / failed；正常 TXT 正文内容、字节与 SHA-256 不变。

### 2.4 明确未改

- 不改 DB Schema / ORM / Writer / Gateway / Cloud；不新增忽略规则配置 UI 或规则持久化；不新增 NCM1 六项之外的忽略名称。
- 不启动 C2/C3/C4/C5、A26 回填、D11、E1–E4、FTS、watcher、定时任务、产物发布、设备同步或导出；不连正式数据库 / 正式资料目录 / 真实云端。
- 未削弱授权、审计、锁、路径守卫、ZIP 安全校验与 fail-closed。

## 三、测试与证据

### 3.1 覆盖对照任务书第四节

| # | 要求覆盖项 | 对应用例 | 结果 |
|---|---|---|---|
| 1 | 六条规则（三目录 + 三文件）逐条正向命中 | `test_dir_names_positive` / `test_file_names_positive` | 通过 |
| 2 | 反向样例，避免误删普通简介内容 | `test_similar_names_not_ignored`（10 个相似普通名 + 子串路径） | 通过 |
| 3 | 多层目录路径组件命中、普通路径相似子串不误命中 | `test_multilevel_dir_component` / `test_similar_names_not_ignored` | 通过 |
| 4 | 大小写变化仍正确命中 | `test_case_insensitive` | 通过 |
| 5 | 空值 / None / 异常路径输入安全处理 | `test_abnormal_input_safe` | 通过 |
| 6 | ZIP 路径分隔符按 ZIP 规范解析 | `test_member_separator_parsing` | 通过 |
| 7 | 文件夹隔离：垃圾目录子树剪枝、相似普通文件不误删 | `test_folder_junk_pruned` / `test_folder_similar_normal_files_not_dropped` | 通过 |
| 8 | ZIP 隔离：提取前过滤、正常 TXT 与 SHA 不变、穿越仍被拒绝 | `test_zip_junk_entries_filtered_before_extract` / `test_zip_traversal_still_rejected_after_ignore` | 通过 |
| 9 | 与现有 P02 导入链路回归兼容 | 导入定向 5 文件 + 全量套件 | 通过 |

### 3.2 真实测试结果（Linux）

- **Linux 定向**：129 passed, 1 warning（本批新增 11 例 + 既有 archive/pipeline/innext/f1 chain 用例）。结果见 `stage2d-impl_P02-J.1_导入忽略清单_Linux定向_result.txt`。
- **Linux 全量**：1653 passed, 2 skipped, 0 failed（基线 1642 + 本批 11；2 skipped 为既有 Windows 专用用例，107 warnings 为既有告警）。结果见 `stage2d-impl_P02-J.1_导入忽略清单_full_regression.txt`。
- **Windows / NTFS**：**未运行**，如实记录于 `stage2d-impl_P02-J.1_导入忽略清单_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

## 四、交付链记录

- 基线 HEAD：`8b8e0373fde6c1fcf05fcddd03d144d91f26b4da`（= `origin/main`）。
- 源码 / 测试 / 台账提交：`8e23fed6fa7d97f0213132746dfa49320b5eeefd`（父 = 基线 `8b8e0373`）。
- Raw 指纹核验记录提交：`d5064790fd733d8224a51d37c7d3433c49fda429`（父 = 台账提交 `8e23fed`）。
- 收口笔：本说明回填交付链 SHA，无业务改动；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- Raw 核验见 `stage2d-impl_P02-J.1_导入忽略清单_Raw指纹核验记录.md`。
- 父子关系：`8b8e0373（基线）→ 8e23fed（源码/测试/台账）→ d506479（Raw 记录）→ 收口笔（本说明回填）`。

# NCM2-P3-B-3 · 识别 / 导入层标签与来源平台线索接线 · 交付说明

> 开工基线：NCM2 当前 HEAD `ae16a9e8cadfd797b3ccc2107c21c8cd9ddef2af`（= `origin/main`，开工前 `git fetch` 核对 local HEAD = origin/main，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）；上一功能提交 `c1c69aa5024b67ca9472058f33147361a8e01a37`。
> NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/`）。
> 批次归属：P3 批次 B 收尾。把 B1 已迁入并完成 N1 固定快照对照的 G1 标签体系、G3 平台三级识别，真正接入识别建议层与导入元数据链路；不重复迁移纯函数、不重建规则、不另建写入通道。

## 一、结论（证据优先）

### 1. 本批目标达成情况

- **识别建议层**：`IdentifyService` 新增只读标签候选 `suggest_tags()` 与只读平台候选 `suggest_platforms()`，逐本给出原值、新候选、四态（changed / same / empty / protected）、原因、更新时间与来源指纹；扫描全程只读，不落库。
- **受控回填**：标签 / 平台候选经既有预览白名单快照确认后，复用同一 `LibraryWriter` / `METADATA_WRITE` / `ProtectedOperationEntry` / `PolicyGate` / 审计 / 乐观并发链路回填；未另建平行写入通道。
- **导入元数据链路**：`extract_meta` 在 sidecar 标签 / 平台为空时，才由标签体系抽取与平台三级识别补入；抽取结果记入 `tags_extracted` / `platform_extracted` 留痕可追踪；sidecar 非空即透传、不覆盖。
- **人工规整**：自由文本标签经 `tag_taxonomy.normalize_manual` 规整，认识的归体系分组、不认识的归「其他」；结构化 JSON 仍先按结构解析，不退回逐字符拆分。
- **UI 闭环**：识别整理页新增「标签 / 平台」页签，读取候选、勾选、预览、回填走真实控件与服务链路；已有非空值默认保护，须勾选「允许覆盖已有非空标签 / 平台」才回填。

### 2. 关键设计：同书标签 + 平台单次合并写回

本批施工中发现并修复一个并发口径问题：若把标签、平台分成两次 `writer.apply_edit`，第一次写回会把行 `updated_at` 推后，第二次的乐观并发快照过期被误判为「记录已被其他操作修改」。

参照既有 `ReextractService`（简介 + 标签同书合并单次写回）做法，本批在 `IdentifyService` 内统一为 `_apply_meta()`：同一本书的标签与平台复核通过后，**合并进同一份 draft、单次 `apply_edit`** 写回；`apply_tags()` / `apply_platforms()` 作为单字段薄封装委托同一内部链路，`apply_meta()` 供 UI 同书合并调用。门禁、候选双绑定、来源指纹 / 旧值 / 并发复核口径与单字段链路完全一致。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/validation.py` | `EDITABLE_FIELDS` 纳入 `source_platform`；新增平台严格校验器：空串放行，仅接受 16 个标准平台名，其余报错拒绝；注释明确平台只是普通元数据，不作危险操作授权依据 |
| `src/ncm2/core/metadata_gateway.py` | `_SNAPSHOT_FIELDS` 纳入 `source_platform`，保证撤销快照 / 恢复一致 |
| `src/ncm2/library/tags.py` | `merge_groups` 自由文本分支由旧 `normalize_tags_text`（全归「其他」）切换为惰性导入 `normalize_manual`（认识的归体系分组、不认识归「其他」）；结构化 JSON 仍先走 `parse_tags`，不退回逐字符拆分；同名标签沿用旧分组 |
| `src/ncm2/library/ingest/models.py` | `ExtractedMeta` / `IngestItemResult` 新增 `tags_extracted`、`platform_extracted`（导入期纯抽取候选留痕，未受 sidecar 覆盖前） |
| `src/ncm2/library/ingest/metadata.py` | `extract_meta` 新增 `archive_name` / `parent_name` 参数；sidecar 标签 / 平台非空透传；空才抽取；平台未命中回退旧 9 站归一线索，仍认不出保守留空，不按题材 / 作者名 / 文风猜 |
| `src/ncm2/library/ingest/service.py` | 导入编排透传 `archive_name`、`parent_name`；归档成员按包名 / 上级目录名提供线索；结果项携带 `tags_extracted` / `platform_extracted` |
| `src/ncm2/library/identify_service.py` | 新增 `TagSuggestion` / `PlatformSuggestion`；只读 `suggest_tags` / `suggest_platforms`；白名单快照 `tag_scope` / `platform_scope`；受控回填 `apply_tags` / `apply_platforms` / `apply_meta`；内部 `_apply_meta` 同书合并单次写回；标签 / 平台四态与 R2 双绑定口径一致 |
| `src/ncm2/ui/pages/identify_page.py` | 新增「标签 / 平台」页签：只读候选表、勾选、预览、回填、覆盖勾选框；`refresh()` 接入；测试钩子 `tag_count()` / `platform_count()`；回填改走 `apply_meta` 合并链路 |

### 既有测试断言随规整口径调整（非业务逻辑改动）

`normalize_manual` 会把别名「古风」规整为体系标签「古代」（世界观背景）。既有套件中沿用旧口径（古风全归「其他」/ 标签名保持古风）的断言已同步更新：
`test_tags_group_preservation.py`、`test_writer_metadata.py`、`test_writer_metadata_edit_loop.py`、`test_ui_meta_edit_loop.py`、`test_ui_import_meta_edit_loop.py`。

## 三、N1 → N2 功能映射

| 项 | N1 口径（固定 SHA `eaa36658`） | N2 落点 | 状态 |
| --- | --- | --- | --- |
| 标签抽取（文件名括号 / 正文头部 / 简介） | `tagging.py` 从文件名括号段、正文头部标签行、简介抽标签，归并去重分组，剔除广告 / 噪音 / 否定语义 | `tag_taxonomy.extract_tags`（B1 已迁纯函数）→ `IdentifyService._suggest_tag` / `extract_meta` | 接线完成 |
| 标签人工规整 | 人工输入标签按体系归组，不认识归其他 | `tag_taxonomy.normalize_manual` → `tags.merge_groups` 自由文本分支 | 接线完成 |
| 结构化 JSON 分组保留 | 写回保留标签原分组与顺序，不被拆成字符碎片 | `parse_tags` 优先；`merge_groups` 同名沿用旧分组 | 保留，回归覆盖 |
| 平台三级识别 | 文件名括号段 / 整名 → 包名 / 目录名 → 正文首尾水印 / 专栏名；16 标准名 + 别名 | `source_platform.detect_source`（B1 已迁纯函数）→ `IdentifyService._suggest_platform` / `extract_meta` | 接线完成 |
| 平台旧归一兼容 | 旧 9 站归一结果作为兜底线索，不破坏既有调用方 | `normalize.normalize_platform`；detect_source 优先，旧归一回退；未知保守留空 | 兼容保留 |
| 已有非空值保护 | 已有标签 / 平台默认不被自动覆盖 | 识别层 protected 态；回填须 `override_tags` / `override_platform` 明确授权 | 对齐 |
| 受控回填 | 候选先只读建议，确认后经统一准入 / 审计 / 并发写回 | 白名单快照 + 双绑定 + Writer 链路 | 复用既有机制 |

### 本批明确不纳入（沿用收口盘点结论）

| N1 调用链 | 现状 |
| --- | --- |
| G4 / G5 查重与版本比较 | 等待 D11，本批不提前 |
| G6 自动分级打星 | 后续整理专题 |
| G8 byline 接线 | 等待产品决策 |
| G9 物理落盘名 / 云端稳定名 | 继续暂缓 |
| 原因细分档 2 | 本批不纳入，后续按独立证据评估 |
| C 阶段施工 | 未进入 |

## 四、安全边界与 fail-closed 门禁

保留且未削弱：

- `METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、Writer、审计前置、`PathGuard`、`read_policy`、来源指纹、乐观并发、明确预览范围白名单。
- 标签 / 平台写回双绑定：传入候选必须等于快照 `new_tags` / `new_platform`，且实时重扫候选必须与快照一致；任一不一致拒绝并要求重新预览；写回采用快照候选，不采信调用方自填值。
- 预览后旧标签 / 旧平台、`updated_at`、来源指纹 / 字节数任一变化即拒绝；来源不可读、指纹不可信、审计不可用、授权不成立一律 fail-closed。
- 仅在隔离 SQLite / 虚构资料上验证完整闭环；未连 N1 正式库、正式资料目录或真实云端；未上传 / 下载 / 删除 / 覆盖 / 迁移 / MOVE；未改生产授权挂账状态；未放宽来源读取安全边界；未自动清洗或批量覆盖人工数据。
- 平台线索只是普通元数据，不作为打星 / 清洗 / 删除 / 上传或其他危险操作的授权依据。
- 缤纷 S3 继续暂停，既有对象不动；RAR / 7z / EPUB / MOBI / PDF / AZW 等继续 unsupported。

## 五、测试要点（隔离夹具）

- 标签：文件名括号 / 头部 / 简介抽取、多组归并顺序、广告噪音否定歧义、空候选 / 重复 / 相同、已有非空保护、`normalize_manual`、JSON 分组保留、预览篡改与实时漂移拒绝、库内最终值与重读核验。
- 平台：16 标准名与别名、文件名 / 括号段 / 包名 / 目录名 / 正文水印、多线索冲突优先级、未知不猜、旧 9 站兼容、导入空字段补入、已有值不覆盖、库内最终值与重读核验。
- 安全：来源 SHA256 / size 变化、旧值变化、`updated_at` 并发变化、scope 外拒绝、未授权拒绝、审计 / 安全入口缺失 fail-closed、部分成功与单本失败。
- 真实服务调用链与必要 UI 操作链均有覆盖；断言核对数据库最终值，不只看返回状态。
- 既有 R1 / R2、结构化 JSON 分组保留、自由文本编辑兼容、导入流水线、识别 / 简介 / 完结扫描既有套件全部继续通过。

## 六、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，pytest 9.2.0，PySide6 6.12.1，SQLAlchemy 2.1.9，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。2 skipped 为既有 Windows 专用用例，Linux 按设计跳过。服务层无平台相关 API，Windows 行为差异留待后续实机回归覆盖；Linux offscreen 结果不冒充 Windows 通过。

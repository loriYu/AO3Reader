# NCM2-P3-B-2-R1 · 标签覆盖白名单缺口定点修复 · 交付说明

> 开工基线：NCM2 功能提交 `fde1015077cd4d341c06912ca36b7241974d86ef`；Raw 留证提交 `76fd695b57a89de4d0dd27ce718b792279961204`（= `origin/main`，开工前 `git fetch` 核对 local HEAD = origin/main，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/`）。
> 批次归属：P3-B-2（G2 简介/标签批量重抽 + G7 后台完结扫描任务化）复核后定点修复；只修已确认的标签覆盖白名单缺口，不扩大施工范围。

## 一、结论（证据优先）

### 1. 已确认缺陷

B-2 交付的 `ReextractService.scope()` 只在 `summary_status == changed` 或 `tag_status == changed` 时纳入白名单；已有非空标签、新抽取标签与旧标签不同的资料被标为 `TAG_PROTECTED`，简介为 `same` 时被整体排除出白名单，导致用户即使显式 `override_tags=True` 也无法完成独立标签覆盖。

### 2. 本批修复（两处，均为最小改动）

- **白名单条件独立判断（核心缺口）**：`library/reextract_service.py` 的 `scope()` 按简介 / 标签分别判断可写性——
  - 简介可写：`summary_status == changed`；
  - 标签可写：`tag_status == changed`（旧标签为空）或 `protected`（旧标签非空、新标签不同，属待显式覆盖候选）。
  - 进入白名单 **不等于自动覆盖**：`protected` 标签仍须 `apply(..., override_tags=True)` 明确授权后才写回；`same` / `empty` 标签不产生无意义写回；简介 `same` 不阻断用户明确确认的标签覆盖。
- **连带写回正确性缺陷（结构化标签解析）**：`library/tags.py` 的 `merge_groups(old_tags, new_text)` 原先只走 `normalize_tags_text` 自由文本拆分，不认标签 JSON 列表；本服务传入的是 `serialize_tags` 产出的 JSON 字符串，被当自由文本逐字符切分，落库出现 `{"g":`、`"t":` 一类碎片标签。最小兼容修复：`merge_groups` 先 `parse_tags(new_text)`，结构化解析成功（JSON 文本 / 列表）即用结构化结果，解析为空（自由文本 / 空）才回退 `normalize_tags_text`；新增标签保留其自带分组，同名标签沿用旧分组，自由文本编辑框口径不变。

### 3. 既有门禁与口径全部保留

- 来源 SHA256 / 字节数、旧简介 / 旧标签、`updated_at`、Writer、`METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、审计与乐观并发复核未放宽；来源变化、资料并发变化、候选无变化 / 无效一律拒绝或跳过，不伪装成功。
- 白名单边界未放宽：`scope` 外 `book_id` 即使传 `override_tags=True` 仍拒绝；`override_tags=False` 时已有非空标签继续严格保护。
- G7 未重写：`completion_scan_handler` / `CompletionBatchService` / `PendingService` 均为基线已有能力，本批仅核验既有只读扫描、确认委派、结果持久化与重启回看；取消 / 失败 / 重试依赖既有 `TaskScheduler` 通用调度。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/library/reextract_service.py` | `scope()` 白名单纳入 `TAG_PROTECTED`；文档字符串写明简介 / 标签独立判断、白名单 ≠ 自动覆盖；其余复核 / 门禁逻辑未改 |
| `src/ncm2/library/tags.py` | `merge_groups` 先结构化解析、失败回退自由文本；新增标签保留自带分组；自由文本编辑口径不变 |
| `tests/test_ncm2_p3_b2_reextract_completion.py` | R1 回归用例 A–F + handler 级取消检查用例；补 `EMPTY_TAG_BODY` 常量、`_set_row` / `_tag_tokens` 辅助 |
| `tests/test_tags_group_preservation.py` | 新增结构化 JSON 标签列表输入的 `merge_groups` 单元用例（不被逐字符拆分、分组保留） |

> 本批未改 B1 迁入的 `tag_taxonomy` / `source_platform` 规则词表、正则、分组顺序；未改 `IdentifyService`、`CompletionBatchService`、`CompletionScanService`、`PendingService`、`writer.py` 既有业务逻辑。

## 三、N1 → N2 功能映射（R1 定点修复）

| 项 | N1 口径（固定 SHA `eaa36658`） | N2 落点 | R1 状态 |
| --- | --- | --- | --- |
| 已有非空标签保护 | 人工 / 已有标签不得被自动覆盖，须明确授权 | `ReextractService.apply`：`protected = 旧标签非空 and not override_tags`；默认保护，`override_tags=True` 才写 | 既有保留；本批修的是保护候选能进白名单待授权 |
| 标签候选进预览 | 待覆盖候选应可见、可逐本确认 | `ReextractService.scope`：`protected` 纳入白名单快照 | R1 修复；此前被错误排除 |
| 标签无变化 / 为空 | `same` 不重复写、`empty` 不得覆盖 | `apply`：`TAG_SAME` 不写回、`TAG_EMPTY` 拒绝 | 既有保留；R1 用例 B / C 核验 |
| 标签结构存储 | 标签 JSON `[{"g": 分组, "t": 标签}]`（N1 `tagging.py`） | `parse_tags` / `serialize_tags` / `merge_groups` | R1 补结构化解析，碎片标签缺陷修复 |
| 简介四态判定 | `changed/same/empty/still_ad`，非 changed 不覆盖 | `intro_clean.judge` 既有纯函数 | 未改；简介 `same` 不阻断标签覆盖（R1 用例 A） |

### 未迁入（本批边界外，沿用 B-2 结论）

| N1 调用链 | 现状 |
| --- | --- |
| G2 结果接入新 UI 批量勾选页 | 服务层已就位；UI 接线属后续批次，本批未新增或改动 UI |
| 导入期入库时自动 `extract_tags` / `summary_of` | 纯函数就位；导入链路后续批次接 |
| 归档包内条目 / 云端副本重抽 | 本批仅本地当前版本；无可核验凭据记跳过 |

## 四、安全边界与 fail-closed 门禁

- 写回统一经 `METADATA_WRITE`、`ProtectedOperationEntry`、`PolicyGate`、审计、Writer 与乐观并发复核；审计不可用、授权不成立、来源指纹无法确认时 fail-closed。
- 预览与实际写回使用同一批用户明确确认的范围（白名单快照）；不以当前列表 / 查询结果冒充已确认集合。
- 不绕过 PathGuard / read_policy；未扩大正式环境权限；未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / PDF / MOBI / AZW 等格式保持 unsupported。
- 未自动覆盖已有标签 / 来源平台；未新增批量回填、清洗、重抽任务；未新增或改动 UI；未解除任何生产安全门禁，不改变生产授权挂账状态。
- 新依赖：无新增第三方库；`merge_groups` 复用既有 `parse_tags` / `normalize_tags_text`；无网络 / 子进程 / 写文件调用。

## 五、测试要点（隔离夹具）

- G2 R1 用例：A 简介 same + 旧标签非空 + 新标签不同（scope 纳入；`override_tags=False` 标签不动记 skipped、`protected_tags=True`；`override_tags=True` 标签才更新）；B 简介 same + 标签 SAME 不进白名单；C 简介 same + 标签 EMPTY 不进白名单；D 简介 changed + 旧标签非空默认保护、简介仍写回；E scope 外资料即使 `override_tags=True` 仍拒绝；F 预览后旧标签并发变化拒绝；G 缺授权 / 审计 / 入口未装配 fail-closed（复用既有 `test_reextract_entry_not_assembled_fail_closed`）。
- G7：handler 级取消请求后扫描中断、不产出候选结果；取消 / 失败 / 重试通用能力复用既有 TaskScheduler，不另造平行任务系统。
- 真实链路：调用真实 Writer / 准入 / 审计 / 任务中心，不只调私有函数；既有 N1 固定 SHA 对照套件（B1）与全量回归继续保留。

## 六、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。2 skipped 为既有 Windows 专用用例，Linux 按设计跳过。服务层无平台相关 API，Windows 行为差异留待后续实机回归覆盖。

# B2-b/2 UI R1：简介人工编辑候选受控复核回填 + 完结扫描选中范围 · 交付说明

> 开工基线：代码 `d3bcc48048d2388228823e1eba708793de70df10`；台账 `ecafa771c0da4f5760c0688158eb2869f1760671`。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 本切片代码提交：`9596b6923d4c4c90b6272bb1d0d2ec43cad02c0a`。
> 状态：**B2-b/2 UI 真实交互切片 R1**，只修独立复核指出的两个功能缺口；未重开已冻结的 B2-b/1 纯引擎、B2-b/2 服务层安全边界，未新增空页面 / 假按钮。
> 安全边界不变：不接触 NCM1 正式库 / 正式资料目录 / 真实云端；缤纷 S3 继续暂停；不解除生产授权、PolicyGate、ProtectedOperationEntry、审计、乐观并发、fail-closed 与试用根身份绑定；来源读取放宽批次继续暂停。

## 一、本切片定点修复内容

### 缺口一：简介人工编辑后无法回填

- **问题**：`IdentifyPage` 对 `changed` 候选开放了 `QLineEdit`，但 `IdentifyService.apply_summaries` 原先强制回填文本必须等于重新复核出的 `fresh.new_summary`，用户人工修改后必然被服务层拒绝，留下“看似可编辑、实际必然失败”的控件。
- **修复（服务层 `identify_service.py`）**：
  - 保留 `changed / same / empty / still_ad` 四态限制：非 `changed` 候选一律拒绝，不依赖 UI 隐藏按钮。
  - 自动提取候选（回填文本与复核候选一致）走原路径；人工修改值与复核候选不同时，标记 `edited=True`，并用 `intro_clean.judge(current_old_summary, 人工候选)` **重新复核**：非空、与旧简介不同、无广告残留三者同时满足才放行；`empty / same / still_ad` 一律拒绝并记原因。
  - 未删除候选一致性校验：自动候选由“回填文本 == 复核候选”隐式保证；人工候选以重跑 `judge` 替代原严格等值比较，不放宽广告安全判断。
  - 成功结果带 `edited` 标记区分自动提取 / 人工修改；拒绝结果不带成功标记。
  - 保留既有：fresh 状态闸门、旧简介快照比对、`updated_at` 乐观并发、磁盘当前内容 SHA256 / size 双重身份核验、`LibraryWriter.apply_edit`（`OP_SUMMARY_REEXTRACT`）、准入与审计。
- **留痕口径（如实交代）**：服务结果以 `edited` 标记区分自动 / 人工；审计记录仍由既有 writer 链路写入字段变更 before/after（旧简介 → 回填简介）。本切片未改动 writer 共享代码与 `MetadataOpRecord` schema，未新增通用 meta 列；人工 / 自动区分不落独立持久化字段。

### 缺口二：完结扫描缺少选中范围

- **问题**：完结扫描页原先固定 `scan(None)`，只能扫描全部资料。
- **修复（UI `identify_page.py`）**：
  - 完结扫描标签页新增范围下拉：「全部符合条件资料」/「当前勾选资料」。
  - 选中「当前勾选资料」时，从完结表勾选行收集 `book_id`，传入 `CompletionBatchService.scan(book_ids)`；不再退化为 `scan(None)`。
  - 勾选集合为空时清空当前结果、提示用户“当前勾选资料为空”，不扫描全部资料，也不保留上一批残留结果作为当前结果。
  - 保留扫描只读、用户显式选定目标状态、逐本受控回写、人工覆盖标记、送入待整理行为。

## 二、复用而非重复造轮子

- 简介判定 / 广告识别：复用 B2-b/1 迁入的 `intro_clean.judge / has_ad`，未重写广告规则。
- 受控写回：复用既有 `IdentifyService.preview_summaries / apply_summaries`、`LibraryWriter` 预览-应用链路、准入审计与乐观并发快照。
- 完结扫描：复用 `CompletionScanService` / `CompletionBatchService.scan`，服务层已支持传入 `book_ids`，本切片只在 UI 层把勾选范围传下去。
- 隐私脱敏：复用 `PresentationController` 既有口径；隐私模式下候选编辑框锁定。

## 三、明确未在本切片落地（不夸大）

- 页面内逐本撤销按钮：撤销仍走既有「操作记录」页（`IdentifyService.undo`），本切片未在识别整理页另挂。
- 试用（trial）隔离形态未注入这两个服务，识别整理页在 trial 下隐藏；生产 `app.py` 装配为准。
- 未改动已通过的任务中心、资料多选、完结回写既有审计门禁、B2-a / B2-b/1 / B2-b/2 服务层行为。
- 未接入归档包内条目 / 云端挂载资料的可读凭据，维持只读跳过并记差异。

## 四、与 NCM1 行为对齐说明

- 简介覆盖判定：空候选、与旧简介相同、仍含广告均不得覆盖；人工修改候选按同一 `judge` 口径复核，不放宽。
- 完结冲突：服务层只标记人工覆盖，不自动覆盖；目标必须由用户在界面显式选定。
- 扫描 / 预览全程只读，不落库、不改原始正文或简介；预览后正文或旧简介变化，服务层按快照 / 磁盘指纹复核拒绝旧候选。

## 五、测试

- 服务层定向：`tests/test_b2b2_identify_service.py`（24 例）。
  - 自动候选正常回填；人工修改后的安全候选正常回填并标 `edited=True`；人工候选含广告 / 为空 / 与旧简介相同均拒绝，不改简介、不产生成功记录；预览后旧简介被修改拒绝；预览后正文来源变化（只替换磁盘、不动库指纹）拒绝；来源不可读拒绝；正文未变化时安全候选完成受控回填。
- UI 定向：`tests/test_b2b2_identify_ui.py`（18 例，offscreen QApplication + 真实服务层 + 真实控件）。
  - 关键操作经真实 `QPushButton.click()` 触发信号链；验证页面展示结果与数据库最终状态；不使用 seed_sample，夹具建立隔离资料但业务链路经真实服务。
  - 简介人工编辑安全候选经勾选 → 预览 → 应用按钮链路落库；人工编辑含广告候选被拒绝且不改简介、无记录。
  - 完结：全量扫描、选中单本扫描、选中多本扫描、空勾选提示且不扫全量、扫描不改库。
- 定向与全量结果、既有 flaky 说明见 `_测试记录.txt`。

## 六、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；本切片界面交互与写回链路的 Windows 行为待实机端到端验收，Linux offscreen 结果不冒充 Windows 结论。

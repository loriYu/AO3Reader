# B1 档 2 · 待整理受控回写与归组留痕 交付说明

> 基线：NCM2 `0b74d73633d6ed6302a6829a4a0720fd51c8eb17`（= `origin/main`，开工前工作区干净，仅既有未跟踪 `dev/`、`logs/`）。
> NCM1 固定审计基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207）。
> 性质：在 B1 档 1 只读识别基础上，落地待整理业务的两项受控写回——① 完结状态人工确认回写；② 候选「不同书」决议落免查重对。原因细分的识别 / 展示沿用档 1 既有只读归类，本批不新增派生类别落库。
> 状态：停在待 ChatGPT 独立复核。未连正式库 / 正式资料目录 / 真实云端，缤纷 S3 继续暂停；生产授权挂账①未解除。

## 一、开工基线与依据

- 开工前 `HEAD = origin/main = 0b74d73`，工作区干净；未回退 S-1、S-2、S-2-R1、S-2-R2、D8、P2、P02-J.1 等已合入内容。
- 对照 NCM1 固定快照 `_tmp-ncm1-source-audit/source/novelcloud/modules/library.py`：
  - `confirm_book`（1386）：写入 title/author/completion/note 后按剩余原因重算 `needs_confirm`，版本 / 疑似重复 / 番外未选择则继续留在待确认；
  - `record_distinct_pair`（1485）/ `record_distinct_group`（1511）/ `confirm_distinct`（1522）：人工确认不同书后登记免查重对，查重不再凑组；
  - `set_completion`（1881）：完结状态写本地记录。
- 复用 NCM2 既有机制：审计前置意图闸门（`PendingService._open_intent/_close_intent`）、单事务会话、`library/validation.py` 完结取值校验、`book_distinct_pairs` 免查重对表、`ingest/dedupe.py` 排除尊重口径。

## 二、能力一：完结状态受控回写

### 2.1 规则对齐

- 新方法 `PendingService.confirm_completion(book_id, completion, *, actor, task_id=None, note="")`：
  1. 先校验操作者非空、`book_id` 非空；完结取值经既有 `validate_field("completion", ...)` 校验，非法取值在打开审计意图之前抛 `ValueError`，不产生写库副作用；
  2. 审计前置：审计服务缺失 / 意图未持久化 / STARTED 未持久化 → `PendingDeniedError` 写库前阻断；
  3. 单事务内取记录：记录缺失 → 返回 `ok=False / 资料不存在`（不抛、不造记录）；存在则写 `completion`、置 `confirmed=True`，再按剩余原因重算 `needs_confirm = pending 候选 or author_pending or completion==未知 or title_flagged`；
  4. 事务异常 → 闭环记 FAILED 并上抛，不留部分写入、不伪报成功；成功闭环 `recorded`，结果带 `audit_state`、`completion`、`needs_confirm`、`reasons_after`。
- 残留原因不清空：仅完结状态确认后，作者待补 / 书名待定 / 未决议候选仍在的条目保留待确认，与 NCM1 `confirm_book` 口径一致。
- 取值限定在既有三值 `已完结 / 未完结 / 未知`；不新增完结枚举，不绕过 `validation` 白名单。

### 2.2 界面接入

- `pending_page.py` 动作栏新增完结目标下拉（`已完结 / 未完结`）与「确认完结状态」按钮；`_on_confirm_completion` 取当前选中条目，经真实按钮 `clicked` 信号调用服务；门禁阻断 / 异常 / 失败均在状态栏明确展示，不把失败显示为成功；刷新后列表反映真实库状态。

## 三、能力二：归组决议留痕（免查重对）

### 3.1 规则对齐

- `PendingService.resolve_candidate` 在「不同书」决议时，于同一审计事务内激活 `book_distinct_pairs` 生效免查重对（无序、对称、幂等）；已存在记录恢复 active 并更新原因 / 任务号，撤销留痕不物理删除；两本任一缺失时不造悬空外键记录。
- 后续查重尊重该排除关系：`ingest/dedupe.py` `_is_distinct` 命中 active 排除对即跳过，不再把这两本凑成候选。
- 「同书」决议不配对、不合并：不建免查重对，两本 `BookRow` 保持独立；未决议候选保持 `pending`，不确定身份不武断切换当前版本、不自动定版。
- 已决议候选不得覆盖既有决定（沿用既有门禁）。

### 3.2 与入库侧口径一致

- 免查重对激活口径与 `IngestService._activate_distinct_in_session` / `register_distinct` 对齐：id 排序、幂等恢复 active、缺失不造记录；服务层不另造一套排除关系模型。

## 四、试用装配审计透传

- `ui/trial_app.py`：`build_trial_application` 经 `context.attach_audit_service(db)` 装配审计服务，并透传给 `PendingService(db, audit=audit)`；试用形态待整理受控写的审计前置闸门真实可用，不因试用形态省略审计留痕。`TrialApplication` 暴露 `pending` 句柄供端到端核验。
- 试用仍走既有隔离执行入口豁免链（`isolated_test=True`）；未装配生产可信绑定 / 注册表 / 生产审计链，不向本形态暴露云端写入口。

## 五、本批实际改动清单

### 5.1 修改源码

- `src/ncm2/library/pending_service.py`：新增 `confirm_completion`；`resolve_candidate` 不同书决议激活免查重对；新增 `_activate_distinct_pair`；引入 `uuid`、`validation.validate_field`、`DistinctPairRow`、`DISTINCT_STATUS_ACTIVE`。
- `src/ncm2/ui/pages/pending_page.py`：完结目标下拉 + 确认完结按钮 + `_on_confirm_completion`。
- `src/ncm2/ui/trial_app.py`：装配审计服务并透传 `PendingService`；暴露 `pending` 句柄。

### 5.2 新增测试

- `tests/test_pending_completion_grouping_b1.py`（14 例）：完结回写落库 / 残留原因保留 / 非法值拒绝 / 缺失书失败 / 审计缺失阻断 / 幂等 / 重建重读 / 事务异常不伪报；不同书激活免查重对 / 同书不配对不合并 / 查重尊重排除对 / 多对幂等 / 不确定保留 pending / 决议审计阻断。
- `tests/test_ui_pending_completion_e2e_b1.py`（1 例）：真实隔离 TXT 经既有导入链路落库 → 待整理页选中 → 按钮确认完结 → 落库 → 资料库列表 / 详情 / 重建服务重读一致；原文件字节不变，未触发归档 / 清洗 / 云端任务。

### 5.3 明确未改

- 不改 Writer、ORM、Schema、Gateway、Cloud、调度器、生产授权模型；不改既有导入流水线；不解除生产授权挂账①。
- 未启动广告 C2–C5、A26 后续回填、D11 分组对照、D14 拆书、D15 留版决策、E1–E4、FTS、watcher、定时任务。
- RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported；未削弱既有 SHA 身份校验、路径守卫、审计与 fail-closed。

## 六、测试与证据（Linux）

### 6.1 覆盖对照任务书要求

| 任务书要求 | 对应用例 | 结果 |
|---|---|---|
| 不同待整理原因识别 / 分支 | 档 1 `test_reasons_b1.py`；本批残留原因重算 `test_pending_completion_grouping_b1.py` | 通过 |
| 完结确认及数据库持久化 | `test_confirm_completion_persists_and_clears_pending` | 通过 |
| 列表刷新 / 详情 / 退出重启一致 | `test_confirm_completion_reload_after_rebuild`、`test_ui_pending_completion_e2e_b1.py` | 通过 |
| 归组正常场景 / 同作品版本关联 | `test_resolve_same_does_not_create_pair_or_merge`、既有版本留痕用例 | 通过 |
| 不同作品同名不误合并 | `test_resolve_different_activates_distinct_pair`、`test_dedupe_respects_active_distinct_pair` | 通过 |
| 识别不确定保留待确认 | `test_uncertain_candidate_stays_pending_until_resolved` | 通过 |
| 重复操作幂等 | `test_confirm_completion_idempotent`、`test_different_pair_activation_is_idempotent` | 通过 |
| 写入异常不误报 / 无部分写入 | `test_confirm_completion_transaction_failure_not_faked`、`test_confirm_completion_missing_book_reports_fail` | 通过 |
| 真实导入链路 + 实际 UI 操作 E2E | `test_ui_pending_completion_e2e_b1.py` | 通过 |

### 6.2 测试结果

- **Linux 定向**：83 passed（本批 15 例 + 既有 pending / ui_pending / reasons / 扫描 / trial 回归 68 例）。见 `stage2d-impl_B1档2_受控回写与归组留痕_Linux定向_result.txt`。
- **Linux 全量**：1765 passed, 2 skipped, 0 failed。见 `stage2d-impl_B1档2_受控回写与归组留痕_full_regression.txt`。
- **Windows / NTFS**：**未运行**，见 `stage2d-impl_B1档2_受控回写与归组留痕_windows_未运行记录.txt`；Linux 结果不替代 Windows 验证。

## 七、未迁入 / 留档（如实挂账）

- 扫描建议批量勾选写回（`apply_results`）、不确定 / 残缺截断送待处理（`send_to_pending`）。
- A08 分类回填、A17/D9 重识别对照；归档包内条目与云端位置的扫描取证。
- D11 同名跨书分组对照视图、D14 拆书、D15 留版决策、一键定版、偏好旧版记忆。
- 文件名 / 编码、疑似番外、残缺 / 截断三类在结构化标记来源齐备前，不由关键词反推归类。

## 八、交付链记录

- 基线 HEAD：`0b74d73633d6ed6302a6829a4a0720fd51c8eb17`（= `origin/main`）。
- 源码 / 测试 / 台账提交：`223bfae887b1b0b01abcea3ebe46a127b6a643b8`（父 = 基线 `0b74d73`）。
- Raw 指纹核验记录提交：`53e522868b136ee87202bb6961996e1bb1152dbf`（父 = 台账提交 `223bfae`）。
- 收口笔：本说明回填交付链 SHA，无业务改动；最终 HEAD 以 `git rev-parse HEAD` / `git rev-parse origin/main` 为准。
- Raw 指纹核验记录：`stage2d-impl_B1档2_受控回写与归组留痕_Raw指纹核验记录.md`。
- 父子关系：`0b74d73（基线）→ 223bfae（源码/测试/台账）→ 53e5228（Raw 记录）→ 收口笔（本说明回填）`。

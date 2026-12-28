# B2-b/2 UI 切片：识别命名 / 简介重提取 / 完结扫描受控整理页 · 交付说明

> 开工基线：NCM2 代码 `b34e47854486799fd1845d8153fb33b9a9819ee8`（= `origin/main`，B2-b/2 服务层已通过独立复核冻结）。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 本切片代码提交：`d3bcc48048d2388228823e1eba708793de70df10`。
> 状态：**真实 Qt UI 交互切片**；复用已冻结的 B2-b/1 纯引擎与 B2-b/2 服务层，未重开服务层行为，未新增空页面 / 假按钮。
> 安全边界不变：不接触 NCM1 正式库 / 正式资料目录 / 真实云端；缤纷 S3 继续暂停；不解除生产授权、PolicyGate、ProtectedOperationEntry、审计、乐观并发、fail-closed 与试用根身份绑定；不删改现有试用数据；来源读取放宽批次继续暂停。

## 一、本切片落地内容（行为对齐 NCM1 固定 SHA）

| 能力 | NCM2 落点 | 实现要点 |
|---|---|---|
| 识别命名三作用域建议页 | `ui/pages/identify_page.py` `IdentifyPage` 识别命名标签页 | 作用域下拉：全部符合条件 / 当前勾选 / 单个资料包；逐本展示原书名 / 建议书名 / 原作者 / 建议作者 / 识别来源 / 置信度 / 风险 / 原因；逐本勾选、取消、人工编辑建议值；先预览固化快照，确认后受控应用 |
| 识别受控预览 / 应用 | 复用 `IdentifyService.preview / apply / undo` | 草稿与预览快照不一致即要求重新预览；写回一律经既有 `LibraryWriter` 预览-应用链路、准入审计与乐观并发白名单；页面不另建写入通道 |
| 简介重提取候选页 | 同一页面简介重提取标签页 | 展示旧简介 / 新候选 / 四态（changed 可回填 / same 相同 / empty 空候选 / still_ad 仍含广告）/ 广告命中原因 / 来源指纹前 12 位；非 changed 候选勾选框与编辑框禁用；回填走 `IdentifyService.preview_summaries / apply_summaries`，服务层强制复核候选状态、候选一致性、旧简介快照与磁盘来源身份 |
| 完结扫描受控回写 | 同一页面完结扫描标签页；`CompletionBatchService.apply` | 只读扫描建议（原状态 / 建议状态 / 原因）；用户显式选定目标状态后受控回写；与当前一致跳过；扫描建议与人工目标不一致记 `override`（人工覆盖，不自动覆盖）；逐本成功 / 失败 / 跳过及原因留痕 |
| 送入待整理 | `CompletionBatchService.send_to_pending` → `PendingService.mark_pending` | 仅翻转 `needs_confirm` 标记，不改书名 / 作者 / 简介 / 完结状态，不删正文与候选留痕；审计前置 / 事务闭环 / 逐本兜底复用既有链路 |
| 九类归类筛选接线 | `ui/pages/pending_page.py` 归类下拉 | 选项来自 `reasons.ORDER`，按服务端派生的 `reason_categories` 客户端过滤；归类不落库、不改原始标记；与服务层同源，不做仅 UI 隐藏 |
| 主窗口装配 | `ui/app.py`、`ui/main_window.py` | 生产装配构造 `IdentifyService` / `CompletionBatchService` 并透传主窗口；导航项「识别整理」入栈；纳入隐私脱敏遍历与切换刷新；两服务均未注入时页面隐藏（试用 trial 形态保持隐藏） |

## 二、复用而非重复造轮子

- 识别 / 标题清理 / 简介判定 / 完结信号纯函数：复用 B2-b/1 已迁入的引擎，未重复实现。
- 受控写回：复用 `LibraryWriter.preview_edit / apply_edit / undo`、操作记录、字段白名单与元数据网关乐观并发快照。
- 完结回写：复用 `PendingService.confirm_completion` 审计意图与事务闭环；送入待整理复用既有待整理标记语义。
- 隐私脱敏：复用 `PresentationController` 的 title / author / summary / fingerprint / error_text 口径；隐私模式下候选编辑框锁定，不允许把脱敏占位改写回填。
- 原因归类：复用 `reasons.categories_for_markers` 派生口径，未新造自由文本原因写回路径。

## 三、明确未在本切片落地（不夸大）

- 页面内逐本撤销按钮：`IdentifyService.undo` 已存在并由既有「操作记录」页提供撤销入口；本切片未在识别整理页另挂逐本撤销按钮。
- 试用（trial）隔离形态未注入这两个服务，识别整理页在 trial 下隐藏；生产 `app.py` 装配为准。
- 简介候选人工调整：服务层冻结契约要求回填值与重新复核出的候选一致，偏离即拒绝；页面可编辑，但服务层 fail-closed，不接受绕过复核的篡改值。
- 归档包内条目、云端挂载资料无可核验凭据，维持只读跳过并记差异，不扩大范围。
- `reasons.drop_category`：NCM2 原因由结构化标记派生，删除类别对应既有「确认 / 候选决议 / 清除标记」流程；无自由文本原因列，本切片未新造自由文本写回，纯函数 `reasons.drop_category` 由既有原因单测覆盖。

## 四、与 NCM1 行为对齐说明

- 识别顺序：文件名解析 → 内部元数据 / 正文样例补全；抓不到作者留空，不猜测。
- 简介覆盖判定：空候选、与旧简介相同、仍含广告均不得覆盖；四态与 NCM1 `intro_clean.judge` 一致。
- 完结冲突：服务层只标记人工覆盖，不自动覆盖；目标必须由用户在界面显式选定。
- 扫描 / 预览全程只读，不落库、不改原始正文或简介；预览后正文或旧简介变化，服务层按快照 / 指纹复核拒绝旧候选。

## 五、测试

- 新增隔离交互测试：`tests/test_b2b2_identify_ui.py`（13 例，offscreen QApplication + 真实服务层 + 真实控件）。
- 覆盖：三作用域只读建议且原始数据不变；勾选 → 预览 → 应用落库并页面重读保持；未预览直接应用被拒且无记录；简介 changed 回填 / 非 changed 不可勾选；完结扫描回写 + 送入待整理；单选 / 多选 / 人工改写建议值；单包真实子目录匹配；隐私脱敏与编辑锁定；完结冲突人工覆盖标记；待整理九类归类筛选；主窗口装配导航项。
- 定向与全量结果、既有 flaky 说明见 `_测试记录.txt`。

## 六、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；本切片界面交互与写回链路的 Windows 行为待实机端到端验收，Linux offscreen 结果不冒充 Windows 结论。

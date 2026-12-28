# B2-b/2 识别命名 / 简介重提取 / 完结批量回写服务层 · 交付说明

> 施工基线：NCM2 代码 `f2f1ddddab24e4d4d510bdbee77c6365b59f2878`；台账 `a9674d726279784b48a30727a83af6f8faec0669`（= `origin/main`，B2-b/1 已关闭）。
> NCM1 对照固定基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 本切片代码提交：`0e794460f31f708f7ddc867a1ba3031c35cd4aa5`。
> 状态：**服务层切片**（含隔离测试）；三作用域交互页与待整理页批量按钮的 UI 接线见后续切片，本切片未新增空页面 / 假按钮。
> 安全边界不变：不接触 NCM1 正式库 / 正式资料目录 / 真实云端；缤纷 S3 继续暂停；不解除生产授权、PolicyGate、审计、fail-closed、试用根身份绑定；不删改现有试用数据；来源读取放宽批次继续暂停（四项安全问题保留未解决）。

## 一、本切片迁入内容（行为对齐 NCM1 固定 SHA）

| 能力 | NCM2 落点 | 实现要点 |
|---|---|---|
| 三作用域识别命名建议 | `library/identify_service.py` `IdentifyService.suggest` | 选中 book_ids / 全部符合条件 / 单包（当前来源路径前缀匹配）；逐本给出原值、拟议书名 / 作者、识别来源、置信度、风险、原因、变更字段；只读，不写库 |
| 受控批量预览 / 应用 / 撤销 | `IdentifyService.preview` / `apply` / `undo` | 复用既有 `LibraryWriter.preview_edit / apply_edit / undo`；逐本独立草稿；范围白名单（book_id→更新时间快照）缺失或对象不在白名单即拒绝；乐观并发快照由网关核验；撤销复用既有受控撤销 |
| 简介重提取候选 | `IdentifyService.suggest_summaries` | 从既有只读预览服务取正文开头样例 → `ad_diagnosis.diagnose_summary` 给清洗建议 → `intro_clean.judge` 判定 changed / same / empty / still_ad；空 / 相同 / 仍含广告不得覆盖；读取失败记原因、不抛断整批 |
| 简介候选受控回填 | `IdentifyService.preview_summaries` / `apply_summaries` | 经 writer 预览 / 应用，op_type=`summary_reextract`；与书名 / 作者写回共用同一准入审计与快照闸门 |
| 完结扫描批量回写 | `library/completion_batch_service.py` `CompletionBatchService.apply` | 扫描只读委派既有 `CompletionScanService`；逐本把用户显式选定的完结状态委派 `PendingService.confirm_completion`（审计前置 / 事务闭环不变）；与当前一致跳过；扫描建议与人工目标不一致记 `override`（人工覆盖，非自动覆盖）；逐本成功 / 失败 / 跳过及原因 |
| 操作类型登记 | `library/models.py` | 新增 `OP_IDENTIFY_BATCH` / `OP_SUMMARY_REEXTRACT`，仅作 op_type 留痕，不另造写入通道 |

## 二、复用而非重复造轮子

- 识别 / 标题清理 / 简介判定纯函数：复用 B2-b/1 已迁入的 `ingest/identify` / `title_clean` / `intro_clean` / `recognition`，未重复实现。
- 广告诊断 / 前缀剥离：复用 `rules/ad_diagnosis.py` 的 `diagnose_summary` / `strip_meta_prefix`。
- 元数据受控写回：复用 `LibraryWriter`（预览 / 应用 / 撤销 / 记录）、准入入口、元数据网关乐观并发快照、字段白名单。
- 完结受控回写：复用 `PendingService.confirm_completion` 的审计意图与事务闭环，未另写完结状态落库路径。
- 资料 / 文件 / 版本留痕解析口径：对齐 `CompletionScanService` 的当前版本优先、文件记录回退只读口径。

## 三、明确未在本切片落地（后续切片，不夸大）

- 三作用域交互页面：建议清单展示（原值 / 新值 / 来源 / 置信度 / 风险 / 原因）、逐本勾选 / 取消 / 人工修改、预览对照、最终结果列表的 Qt 页面接线。
- 待整理页批量完结应用按钮：勾选多本 + 目标完结状态 → 调用 `CompletionBatchService.apply`；扫描建议在待整理页的勾选确认与「送入待整理」交互。
- 单包作用域在 UI 上的包成员选择入口；归档包内条目无可核验凭据时维持跳过并记差异（不扩范围）。
- 简介重提取在页面上的旧 / 新简介对照与广告残留标记展示。
- `reasons.drop_category` 业务接线：NCM2 原因由结构化标记派生，删除类别对应既有「确认 / 候选决议 / 清除标记」流程；无自由文本原因列，未新造自由文本写回路径。

## 四、与 NCM1 行为对齐说明

- 书名 / 作者识别顺序：文件名解析 → 内部元数据 / 正文样例补全；抓不到作者留空，不猜测（对齐 NCM1 `identify`）。
- 标题清理在识别出的书名上再走一遍 `title_clean`，返回建议书名 + 改动说明 + 风险级。
- 简介覆盖判定：空候选、与旧简介相同、仍含广告均不得覆盖；与 NCM1 `intro_clean.judge` 四态一致。
- 完结状态冲突：服务层只做人工覆盖标记，不自动覆盖；目标必须由调用方（用户）显式选定。

## 五、测试

- 新增隔离测试：`tests/test_b2b2_identify_service.py`（12 例）。
- 覆盖：三作用域只读建议且原始数据不变；预览不落库；受控应用持久化 + 重启重读 + 撤销；无白名单 / 越界 / 不存在拒绝；简介 changed 回填 / same 不覆盖 / still_ad 拒绝；完结一致跳过与受控回写；人工覆盖标记。
- 定向：12 passed。
- 全量与既有 flaky 说明见 `_测试记录.txt`。

## 六、Windows 未测项

当前仅 vm Linux 在线，无 Windows 实机挂载；本切片服务层逻辑的 Windows 行为待实机端到端验收，offscreen 结果不冒充 Windows 结论。

# NCM2.0 E2 上传补缺 · 只读定位盘点（对照 NCM1.0 实际上传功能）

> 本批为 **E2 开工前只读取证**：未改业务源码、未改测试、未新增 DB 字段；未连真实云端、未使用真实凭据、未执行任何上传/覆盖/删除/迁移/清理。结论只取当前主线源码、既有隔离测试与 N1 审计源码（`_tmp-ncm1-source-audit/`）对照；设计文档、mock 传输、页面骨架不作为"已迁移完成"证据。R2–R4 与 E1 隔离层已关闭，本轮不重复施工。

## 1. 基线与范围

| 项 | 值 |
|---|---|
| 基线 HEAD | `c6d0d93c658387a508d7fa60433a625ca6f14f0c`（E1 完成度核对 Raw 留证提交） |
| 远端 `origin/main` | `c6d0d93c658387a508d7fa60433a625ca6f14f0c`（逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| N1 对照源码 | `_tmp-ncm1-source-audit/source/novelcloud/`（`modules/upload.py`、`accounts.py`、`webdav.py`、`cloudreve_api.py`、`cloudreve_mount.py`、`s3.py`、`reconcile.py`） |
| 环境 | vm Linux；Python 3.12.11；pytest 9.2.0；SQLite 3.49.1；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen` |

> 工程内相对路径下文省略前缀 `_tmp-ncm2-stage2d/ncm2/`；Git 跟踪路径与 Raw URL 必须带此前缀。

### 1.1 蓝图定位（《NCM2.0_第二阶段业务实施顺序.md》§2 批次 E2）

- **E2 上传补缺**：05 上传适配；本地身份快照；上传幂等键；冲突 / 覆盖保护；上传后远端核验；失败 / 不确定留痕。
- 前置：批次 D、E1 只读对账。**风险**：重要（写入）。**正式数据**：否（隔离）。
- 顺序口径：D → E1（已收口）→ **E2** → E3 → E4 → F。缤纷 S3 为备份盘，本阶段暂停，不纳入 E2 施工。

## 2. N1 实际上传功能 vs N2 实现对照表

口径：N1 为已在个人使用的 Python 桌面版（`novelcloud`）；N2 为重建中的隔离实现。"N2 状态"列只反映源码与隔离测试证据，不代表可对真实后端运行。

| # | N1 上传功能（证据） | N2 现状（源码路径） | N2 状态 |
|---|---|---|---|
| 1 | 账户三类型 `webdav / cloudreve / s3`，按账户分流（`accounts.py` `ACCOUNT_KINDS`） | `base.CloudBackend` 仅 `CLOUDREVE` / `S3_COMPAT`，**无 `WEBDAV` 枚举**；配置源只持有非密字段与 `credential_ref` | **部分 / 缺口**：缺 WebDAV 后端类型 |
| 2 | 上传路由：`auto / webdav / cloudreve_api` 模式；按大小、批量阈值选择 Cloudreve 客户端挂载盘或 WebDAV 网关（`upload.py` `UploadRouter.should_use_api/should_use_mount`） | 无通道选择；传输按 `backend` 字典注入，生产装配 `transports=None`（`context.py:386`） | **未实现** |
| 3 | 上传队列与查询：`pending_files` / `enqueue` / `list_unfinished_uploads` / `reconcile_unfinished_uploads` / `reverify_unfinished` / `review_unfinished_uploads`（`upload.py`） | `UploadService.enqueue` 入队 + 幂等查重；无待办列表 / 未完成扫描 / 复核查询接口；`recover_pending` 为手动触发的重启恢复，非队列调度 | **部分**：入队在，队列查询与调度未实现 |
| 4 | 本地核验：文件存在可读、大小、SHA256（`upload.py` Pipeline 开头） | `prepare` 本地前置核验：可读、大小、哈希与库快照比对，固化快照；`execute` 前 `_recheck_source` 二次复读防预览后变化（`upload_service.py:166,467`） | **已完成**（隔离 reader；生产 `reader=None`） |
| 5 | 冲突处理：同名 `stat` 预检；大小不一致时分连载 / 延后同步直接覆盖，否则 `WAITING_CONFIRM` 人工确认；哈希冲突单列（`upload.py:1379-1432`） | `classify_for_upload` 把 `IDENTITY_MISMATCH` 标 `needs_overwrite`，不自动覆盖；编排层无同名预检分支、无等待确认交互态 | **部分**：判定在，冲突交互分支未贯通 |
| 6 | 幂等复用：大小一致 → 远端哈希核验，`matched` 直接登记已校验；`pending_hash`；`unsupported` 仅大小核验（`upload.py:1406-1462`） | E1 对账 `MATCHED` 不入队；`prepare` 后无远端 reuse 登记分支；远端核验在上传后 `_verify_remote` | **部分**：复用判定前置到对账，上传侧无 reuse 分支 |
| 7 | 上传执行：Cloudreve v4 三段式直传 OneDrive 会话、本地小片逐片续传、单片同区间重试、预留并发（`cloudreve_api.py:485-551`）；WebDAV 整文件 `PUT`、不支持续传、超限拒绝（`webdav.py:251`）；挂载盘客户端上传 | `UploadTransport` Protocol（`put_object` / `head_object`）+ `UploadResult` 回执；`iter_chunks` 分块纯函数；**无任何真实 HTTP 上传实现**，全部由注入内存 mock 传输 | **mock / 未实现**：传输抽象在，真实协议未接 |
| 8 | 进度与取消：`task.progress(5/35/75/100)` 百分比；`cancelled()` 轮询取消标志（`upload.py:157,188,192`） | 无进度回调字段、无取消标志、无 handler 轮询；`UploadTaskView` 无进度项 | **未实现** |
| 9 | 上传后核验：cloudreve 远端哈希回算、s3 大小回读；`pending_hash`；ETag 不当 SHA256（`upload.py:161,1306`） | `_verify_remote`：有 SHA-256 按哈希+大小，无哈希按大小矛盾判不一致，否则 `HASH_UNAVAILABLE`；ETag 不计 SHA-256（`upload_service.py:446`） | **已完成**（编排纯逻辑，mock 回执） |
| 10 | 失败处置：未知态 `unknown`；导出失败副本到手动上传目录；超限导出副本；423 同步锁稍后重试；分片同区间重试（`upload.py:1487-1502`、`cloudreve_api.py:470`） | 失败 / 不确定落 `FAILED` / `UNKNOWN`，`recover_pending` 先远端核验现状再定；`attempts` 计数；无自动重试次数 / 退避、无失败副本导出、无锁重试 | **部分**：留痕与恢复在，重试与副本导出未实现 |
| 11 | 周边业务：云端重命名 `rename_cloud_book`、陈旧误标回收 `reclaim_mislabeled_stale`、陈旧清理 `clear_stale_cloud`、改稿同步 `sync_edited_book`、上传后归档旧云端副本 `_archive_old_cloud`、按完结度选账户 | N2 侧均无对应编排；这些多属 E3 删除 / E4 台账治理或后续批次，**不纳入 E2 最小闭环** | **未实现（后续批次）** |
| 12 | 留痕：文件上传状态（verified/conflict/unknown/pending_hash）、远端路径、时间戳、审计日志 | `upload_tasks` 表：任务阶段 / 检查点 / 核验结论 / 授权与意图引用 / 远端指纹 / 失败原因 / 时间戳；审计 intent 持久化（`orm.py:530`、`upload_service.py:511`） | **已完成**（隔离库留痕） |

## 3. E2 四类状态清单

### 3.1 已完成（源码 + 隔离测试证据齐备）

- **候选分流** `classify_for_upload`：`REMOTE_MISSING` / `IDENTITY_MISMATCH` 入队；`MATCHED` / `LOCAL_MISSING` / `INCOMPLETE_METADATA` / `IDENTITY_CONFLICT` / `REMOTE_READ_FAILED` 排除并记依据（`upload_model.py:150`）。
- **本地身份快照** `LocalSnapshot` + **幂等键**：后端 + 规范化目标路径 + 本地 SHA-256 + 大小；路径相同身份不同不算同一任务（`upload_model.py:90,112`）。
- **入队幂等查重**：同身份返回既有任务；同路径不同身份新建任务（`upload_service.py:133`；测试 `test_enqueue_idempotent_same_identity` / `test_enqueue_same_path_different_identity_is_new_task`）。
- **本地前置核验**：可读、大小、哈希、快照固化；源文件变化 / 身份不足 / 路径缺失即中止（`prepare` / `_recheck_source`）。
- **授权链路**：闸门 `CLOUD_UPLOAD`、`lifecycle=once` / `max_uses=1`、版本身份在 `book_versions` 唯一匹配、提交预览 → 执行前核验 → 原子占用 → 异常回收（`request_authorization` / `confirm_task` / `execute`）。
- **执行前快照复核**：版本身份执行前二次比对，与授权快照不一致即阻断要求重新授权（`upload_service.py:307`）。
- **远端核验口径**：SHA-256 / 大小 / ETag 分离，`HASH_UNAVAILABLE` 明确标注无法内容级验证（`_verify_remote`）。
- **失败 / 不确定留痕 + 重启恢复**：`recover_pending` 先远端核验现状，不盲目重放或覆盖；读取异常落可恢复失败态（`upload_service.py:399`）。
- **审计闭环**：意图持久化 → 开始资格登记 → 成功 / 失败闭环；审计不可用即 fail-closed（`upload_service.py:511,528,334`）。
- **ORM 留痕表** `upload_tasks`：幂等键唯一约束、阶段、检查点、远端指纹、授权 / 意图引用、失败原因、时间戳。

### 3.2 mock（隔离内存替身，非真实后端）

- `UploadTransport` 注入字典；生产装配 `transports=None`，命中未注册后端即阻断（`upload_service.py:533`）。
- `LocalSourceReader` 注入；生产 `reader=None`，未装配时中止（`upload_service.py:173`）。
- 远端回执 `UploadResult` 由内存构造；E2 测试以 Scripted / mock 传输断言编排、授权收口与留痕。
- 既有 E2 测试（`test_d7_e2_upload_service.py`，30 例）验证的是**编排状态机与安全收口**，不代表真实 Cloudreve / WebDAV / S3 后端连通或字段匹配。

### 3.3 占位（模型 / 接缝在，真实取值未接）

- `checkpoint_bytes` 字段：ORM 列存在，服务层未读写（断点检查点留位）。
- `iter_chunks`：固定大小切分纯函数，未接入任何真实传输。
- 后端适配接缝：`UploadTransport` Protocol 留位；无 Cloudreve v4 / WebDAV / S3 Multipart 具体实现。
- 后端枚举：缺 `WEBDAV`；`S3_COMPAT` 对应缤纷备份盘，本阶段暂停。

### 3.4 未实现（缺口明细）

- **真实 HTTP 上传传输**：Cloudreve v4 三段式直传 / WebDAV `PUT` / S3 Multipart 均未实现。
- **分片上传、会话续传、断点续传、单片重试**：仅 `iter_chunks` 纯函数留位；无会话恢复、无字节区间续传。
- **进度回调与取消**：无进度上报、无取消标志、无任务中心 handler 轮询取消。
- **任务中心对接**：`UploadService` 未向 M6 `scheduler` 注册 handler；无异步队列消费循环。现有 scheduler 已注册 handler 仅 `archive-books` / `import-books` / `completion-scan`（`app.py:196,214,232`），无 `cloud-upload`。
- **上传任务列表 / 未完成扫描 / 重试编排**：除手动 `recover_pending` 外无队列触发；无有限重试次数 / 退避策略。
- **冲突等待确认交互**：编排层标 `needs_overwrite`，无同名预检与等待确认态贯通。
- **失败 / 超限副本导出**：无手动上传目录导出。
- **通道路由选择**：无 auto / 网关 / 挂载盘分流。
- **周边业务**：云端重命名、陈旧回收、归档旧副本、改稿同步（归后续批次，见 §2 #11）。

## 4. 任务中心 / 队列 / 续传 / 重试 / 冲突 / 进度 / 取消 / 留痕逐项核对

| 能力项 | N1 已有 | N2 现状 | 缺口判定 |
|---|---|---|---|
| 任务中心调度 | Pipeline 作为任务中心 handler 执行 | 未注册 handler，服务方法手动调用 | **缺口**：需决定 E2 是接 scheduler 还是保持单人手动触发口径 |
| 上传队列 | 入队 + 待办列表 + 批量 | 入队 + 幂等查重；无待办列表与批量编排 | **缺口** |
| 断点续传 | Cloudreve 会话小片续传；WebDAV 明确不续传 | 无；`checkpoint_bytes` 未读写 | **缺口（后置到真实后端能力核对）** |
| 失败重试 | 分片同区间重试；423 锁重试；失败可复核 | `recover_pending` 先远端核验；无自动重试 / 退避 | **部分缺口**：恢复判定在，重试编排未实现 |
| 冲突处理 | 预检 + 大小比对 + 人工确认 / 覆盖分支 | 对账分流标 `needs_overwrite`；不自动覆盖；无交互态 | **部分缺口** |
| 进度上报 | `task.progress` 百分比 | 无 | **缺口** |
| 取消 | `cancelled()` 轮询 | 无 | **缺口** |
| 结果留痕 | 状态 + 远端路径 + 时间 + 日志 | `upload_tasks` 全字段 + 审计 intent | **已具备** |
| 幂等 | 哈希 + 大小 + 路径 | 幂等键 + 查重 | **已具备** |
| 上传后核验 | 哈希 / 大小 / pending_hash | `_verify_remote` 三态 | **已具备（编排口径）** |

## 5. D 权限机制复用情况

| D 机制 | E2 链路复用方式 | 判定 |
|---|---|---|
| 准入闸门 `PolicyGate` | `_gate_check` 固定 `Action.CLOUD_UPLOAD` / `Category.CLOUD`，拒绝不触达传输（`upload_service.py:489`） | **可复用，已接** |
| 模式注册表 `ModeRegistry` | 取 `snapshot()` 做授权快照与执行前模式 / 版本比对 | **可复用，已接** |
| 一次性授权 `GrantService` | `lifecycle=once`、`max_uses=1`；`verify` 只读绑定核验 + `consume` 原子占用；异常 `revoke` 回收草稿（`upload_service.py:234,319,370,610`） | **可复用，已接** |
| 执行前审计 `AuditService` | `begin_intent` 持久化 → `mark_started` 资格登记 → `complete_intent` 成功 / 失败闭环；不可用即阻断（`upload_service.py:511,334,528`） | **可复用，已接** |
| 版本身份复核 | `book_id + sha256 + size` 唯一匹配 `book_versions`；零条 / 多条 / 字段缺失 / 查询异常 fail-closed；执行前二次比对 | **可复用，已接** |
| 高风险确认 `ConfirmService` | **差异点**：E3 删除链路注入 `confirm_service` 走高风险确认 + 凭据签发；E2 `UploadService` 构造未接 `confirm_service`，`confirm_task` 直接调 `grant.confirm`（`delete_service.py:103,258,300` 对照） | **待核对**：覆盖式补传是否应复用 D6-c 高风险确认，须在 E2 施工时对照 D 链口径判定，本轮不擅改 |
| 锁定 / 互斥 | `GrantService` 进程内 `RLock` 串行；跨进程互斥属 D-δ 挂账 | **可复用既有口径**；E2 不新增跨进程锁 |
| PathGuard / 本地根守卫 | 本地源读取器为 Protocol；生产 reader 未注入；复用既有 PathGuard 边界 | **接缝在**；真实本地读取接守卫时复用 |

## 6. 小蓝 Cloudreve / WebDAV 未来上传目标适配缺口

- **后端类型缺口**：N2 `CloudBackend` 无 `WEBDAV`；小蓝 Cloudreve 前端套 WebDAV 网关，未来上传存在两条路径——v4 API 直传、WebDAV 网关 `PUT`。当前传输层只留 Protocol，两条路径均未实现。
- **Cloudreve v4 直传缺口**：三段式会话建立、令牌刷新、Content-Range 分片递增、本地小片续传、单片重试均未实现；N1 已有的 `cloudreve_api` 经验可作对照，但协议细节须对真实后端重新核对，不得照搬假设。
- **WebDAV 缺口**：`PROPFIND` 预检、`Overwrite` 头、网关超时与单文件上限、423 锁重试均未实现；N1 明确 WebDAV 服务端忽略 `Content-Range`，不做假断点续传，超限文件直接拒绝——N2 口径须保持一致。
- **凭据接缝**：复用 E1 `credential_ref` + Vault 解析接缝；Vault 本体与挂载归 E4，当前 `resolver=None`，带引用的写调用 fail-closed。凭据不得落配置 / 日志 / 异常 / 数据库。
- **缤纷 S3（备份盘）**：本阶段继续暂停，`S3_COMPAT` 适配不纳入 E2 施工；既有对象原样保留。

## 7. 最小必要施工工作包（合并，不拆细碎批次）

按单人本地使用原则，E2 最小闭环应合并为**一个上传补缺工作包**，内部步骤如下，不提前建设多用户 / 多租户 / 跨机器协作 / 分布式一致性：

1. **本地装配补齐**：生产 reader 接到 PathGuard 守卫下的真实本地文件只读读取；保留隔离 reader 测试接缝。
2. **调度口径定案**：明确 E2 是接入 M6 scheduler handler 还是保持单人手动触发；若接入，补齐任务注册、队列消费与状态回流；若不接入，在文档中固定手动触发口径，不遗留悬挂任务。
3. **单一真实上传传输先行**：先落地小蓝目标选定的一条通道（v4 API 直传或 WebDAV `PUT`，按真实后端能力二选一），不预先建设多通道路由抽象；分片 / 续传能力以后端实际支持为准，不做假断点续传。
4. **冲突与确认落地**：`needs_overwrite` 二次确认分支贯通；核对是否复用 `ConfirmService` 高风险确认；冲突态留痕，不自动覆盖。
5. **重试与失败处置**：有限重试次数 / 退避口径、`recover_pending` 触发条件、失败 / 超限副本导出；保持"读取失败 ≠ 远端缺失"。
6. **进度与取消（按需）**：单人本地闭环下若异步后台执行，补齐进度字段与取消标志；同步手动执行则不强制。

> 不纳入 E2：云端重命名、陈旧回收、归档旧副本、改稿同步、缤纷 S3 上传、多通道并发路由、跨机器一致性。

## 8. 真实云端联调后置准入条件

以下事项须在单独准入、提供真实账号 / 凭据与真实网络后进行，隔离施工批次内不得以代码落地视为关闭：

1. **凭据来源**：由 E4 Vault 解锁后经受控解析器提供；不落配置、日志、异常、数据库；`credential_ref` 失败 / 空值一律 fail-closed。
2. **真实后端协议核对**：Cloudreve v4 端点 / 会话 / 分片 / 令牌刷新；或 WebDAV 网关方法声明 / 超时上限 / 锁行为；字段名与回执结构对真实响应重新确认。
3. **真实网络分类验收**：连通、超时、限流、401 / 403 / 404 / 423 等错误分类在隔离后端之外的实测；连接失败 / 超时不得误判为远端缺失或远端存在。
4. **后端能力核对**：分片 / 会话续传 / 远端哈希能力与单文件上限；不具备续传能力的后端按 N1 口径拒绝假断点续传。
5. **前置可信条件**：E1 只读对账结论可信、本地版本身份可唯一匹配 `book_versions`；未满足不进入真实上传。
6. **缤纷 S3**：继续暂停，不连接、不迁移、不对账、不删除既有对象。

## 9. 风险与保留安全限制

### 9.1 风险

- **mock 冒充风险**：现有 E2 测试为内存 mock 编排断言，不得在验收 / 报告中写成"真实云端已上传验收"。
- **分片续传假设风险**：会话、区间续传、并发能力须以真实后端为准；隔离层预先假设分片协议会制造返工。
- **冲突误覆盖风险**：覆盖式补传涉及远端既有对象，二次确认与授权绑定必须贯通，禁止自动覆盖同名 / 同身份不确定对象。
- **凭据泄露风险**：上传链路异常、日志、回执、配置不得携带明文凭据。
- **悬挂任务风险**：无进度 / 取消 / 调度对接时，中断任务可能停留在 `UPLOADING` 非终态；恢复流程须先远端核验再定。
- **确认口径差异**：E2 未接 `ConfirmService`，覆盖补传是否需要高风险确认须在施工前与 D 链口径对齐，避免遗漏复核闸门。

### 9.2 继续维持的安全边界

- 不连接 N1 正式库、正式资料目录或真实云端；不使用真实账号和凭据。
- 不执行上传、下载落盘、删除、覆盖、移动、复制、迁移、清理；缤纷 S3 既有对象原样保留。
- 不解除生产写门禁；不启动 E3 / E4；不降低 D 链授权、审计、锁定、PathGuard、fail-closed 要求。
- 小蓝 S4 暂停守卫保持生效，不得发起任何请求；隔离 SQLite + 隔离资料目录为唯一测试形态。
- 本轮未改源码 / 测试 / DB 结构；E2 真实上传传输、调度对接、冲突确认均未开工。

## 10. 测试基线（本轮只读取证，未改源码）

| 范围 | 结果 | 说明 |
|---|---|---|
| E2 定向（`test_d7_e2_upload_service.py` + `test_d7_f3_cloud_isolation_chain.py`） | 30 passed / 0 failed（9.94s） | 编排状态机 + 授权收口 + 隔离 mock 链路 |
| 相关回归（D 链 + 授权 / 审计 / 确认 / 上下文 + cloud + E2） | 567 passed / 2 skipped / 1 failed（140.60s） | 唯一失败 `test_d5_three_paths_chain.py::test_meta_edit_object_set_drift_denied` 为既有并发时序用例；清缓存单独复跑通过，全量未复现，非本轮改动引入 |
| 全量回归 | 2383 passed / 4 skipped / 0 failed（528.60s） | 与 E1 基线一致；4 skipped 为既有 Windows 专用用例 |

> 口径区分：隔离单元反例 ≠ 内存 mock 回归 ≠ 隔离 HTTP 协议层 ≠ 真实后端验收；本轮未做真实后端验收。

## 11. 下一步定位（不开工）

- E2 隔离编排骨架已就位，**真实上传传输、调度对接、冲突确认、重试与进度取消为主要缺口**；最小闭环见 §7 合并工作包。
- 开工前需先定两件口径：调度形态（接 scheduler 或手动触发）、覆盖补传是否复用 `ConfirmService` 高风险确认。
- 真实后端协议与联调归 §8 后置准入；缤纷 S3 不纳入。
- 本轮到此停止，等待 ChatGPT 独立复核；复核通过后再按 §7 工作包排定 E2 施工批次。

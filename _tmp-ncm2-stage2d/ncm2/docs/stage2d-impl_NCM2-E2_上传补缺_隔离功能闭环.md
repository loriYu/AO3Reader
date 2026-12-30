# NCM2.0 E2 上传补缺 · 隔离功能闭环施工

> 本批为 **E2 隔离施工闭环**：把既有 UploadService 编排状态机与隔离 mock 传输贯通为可验证的隔离上传闭环——接入 M6 scheduler、PathGuard 受控本地读取器、远端同名预检与冲突 / 覆盖确认、上传后远端核验、有限重试与失败恢复、失败 / 超限副本导出、后台进度与取消，保留 `upload_tasks` 与 AuditService 留痕。
>
> 本批传输层为**隔离内存替身**，不代表真实 Cloudreve v4 / WebDAV / S3 后端已连通或字段匹配。未连真实云端、未使用真实凭据、未执行任何真实上传 / 覆盖 / 删除 / 迁移 / 清理。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 开工基线 HEAD | `e335f12c9275885a433f4b7305549b22b8edca3b`（E2 只读定位盘点 Raw 留证提交） |
| 远端 `origin/main` | `e335f12c9275885a433f4b7305549b22b8edca3b`（逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；SQLite 3.49.1；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen` |

> 工程内相对路径下文省略前缀 `_tmp-ncm2-stage2d/ncm2/`；Git 跟踪路径与 Raw URL 必须带此前缀。

## 2. 开工前口径（已拍板）

1. **调度方式**：接入现有 M6 scheduler，注册 `cloud-upload` handler，接入现有任务中心；保持单机后台任务模式，不建设多用户、分布式调度或跨机器队列。
2. **覆盖确认**：复用现有 ConfirmService，不另造确认系统。
   - 普通新增文件：使用现有 `CLOUD_UPLOAD` 一次性授权，不强制确认。
   - 覆盖 / 替换远端已有对象：必须经 ConfirmService 高风险确认通道；确认绑定任务、一次性授权、远端对象身份、目标路径、本地文件身份与版本身份；任一绑定漂移 / 过期 / 状态变化即作废重确认；执行前复核授权 + 确认绑定，任一不符拒绝。
   - 不复用 `LOCAL_DESTRUCTIVE` 类别；不把 `CLOUD_UPLOAD` 整体纳入 `HIGH_RISK_ACTIONS`；不动既有删除链路；不削弱 D6-c 保护。

## 3. 本批落地内容

### 3.1 受控本地源文件读取器

- 新增 `GuardedLocalSourceReader`（`cloud/local_reader.py`）：所有受管源路径先经 `PathGuard` 规范化 + 根边界 + 符号链接 / 重解析点逃逸校验，再读取字节；越界 / 非法字符 / NUL / 逃逸一律拒绝。
- 读取器只做只读读取，不写 / 删 / 替换本地文件；失败 / 超限副本导出由编排服务写入受控隔离目录，不经读取器落源文件。
- 隔离测试仍可注入内存读取器；生产装配接 PathGuard 守卫后的真实本地根。

### 3.2 任务中心接入

- 新增 `build_upload_handler`（`cloud/upload_handler.py`），任务类型 `TASK_TYPE_CLOUD_UPLOAD = "cloud-upload"`。
- 参数持久化在任务 `params_json`：`{"upload_task_ids": [...]}`；逐条经 UploadService 执行阶段完成上传与远端核验；进度 / 结果 / 失败原因回流到 M6；收到取消请求即中断后续条目，已落库任务保留，不自动重放或覆盖远端。
- `app.py` 启动时 `scheduler.register("cloud-upload", build_upload_handler(...))`。
- handler 只做执行消费通道；授权 / 确认 / 版本身份复核在 UploadService 编排层完成，不在 handler 内拼装授权对象或凭证。

### 3.3 远端同名预检与覆盖确认

- `upload_model.py` 新增 `overwrite_preview_digest(...)` 纯函数：覆盖预览摘要绑定本地身份（哈希 / 大小 / 版本快照）+ 远端预检身份（指纹 / 大小 / ETag）+ 目标路径；任一要素漂移，摘要即变，既有凭证不得复用。
- `request_authorization`：仅覆盖候选（`is_overwrite=True`）执行远端 `head` 预检；普通新增不产生授权前远端调用，保持既有隔离口径。预检读取异常落 `ABORTED / remote_read_failed`，身份不确定落 `identity_uncertain`；**读取失败绝不误判远端缺失**。
- `confirm_task`：覆盖路径在 `grant.confirm` 后调 ConfirmService 签发一次性凭证（语境 `cloud_overwrite`），存 `credential_id`；`confirm_service` 未装配则 abort `confirm_unavailable` 并回收授权草稿。普通新增不发凭证。
- `execute`：覆盖路径先 `_authorize_overwrite`——重读远端现状与预检快照（指纹 / 大小 / ETag）比对，漂移 abort `identity_changed`；再 `verify_and_consume` 一次性消费凭证；凭证缺失 / 伪造 / 篡改 / 过期抛 ConfirmError → abort `confirm_mismatch` 并回收授权。普通新增不校验凭证。

### 3.4 ConfirmService 语境扩展（既有机制复用，不新增确认系统）

- `issue` 新增 `context` 参数：默认 `high_risk`（既有 `is_high_risk_action` 闸门，行为完全不变）；`cloud_overwrite` 仅放行 `Action.CLOUD_UPLOAD`，其余动作拒绝签发。
- 凭证表未加新列；语境由 `action=CLOUD_UPLOAD` + 审计 `detail.context` 表达。`verify_and_consume` 既有绑定核验逻辑未改。
- 确认留痕 `_record_confirm` 的审计 `detail` 追加 `context`；审计写入失败不阻断凭证签发（审计两维分离口径不变）。

### 3.5 有限重试、失败分类与异常恢复

- 构造新增 `max_attempts=3`；`attempts >= max_attempts` 不再自动重放，落 `retry_exhausted`；`recover_pending` 排除已达上限任务。
- 失败分类沿用既有口径：`remote_read_failed` / `identity_uncertain` / `identity_changed` / `confirm_mismatch` / `confirm_unavailable` / `retry_exhausted` / `unverified` 等；读取异常与远端缺失严格区分。
- `recover_pending` 先远端核验现状再定，不盲目重放或覆盖。

### 3.6 失败 / 超限副本导出

- 失败 / 超限副本导出到受控隔离目录（生产 `export_dir = temp/UploadFailures`），字节与源一致；导出失败不掩盖原始上传失败。
- `upload_tasks` 新增 `exported_path` 留痕；未导出为空。

### 3.7 后台进度与取消

- handler 逐条执行，`repo.update_progress` 回流 `done/total`；轮询任务状态，命中 `CANCEL_REQUESTED` 中断后续条目。
- 单条失败不阻断其余条目；结果按 `ok/stage/verify_state/error_kind` 汇总留痕。

### 3.8 ORM 留痕字段

`upload_tasks` 新增三列：`is_overwrite(Boolean)`、`credential_id(String64)`、`exported_path(Text)`；`UploadTaskView` 视图同步透出三字段。

## 4. 新旧调用链

### 4.1 旧链（盘点时状态）

```
手动调用 → UploadService.prepare / request_authorization / confirm_task / execute
  · reader=None（未接 PathGuard）
  · transports=None（隔离注入）
  · 未注册 scheduler handler，无异步队列消费 / 进度 / 取消
  · 无同名预检与覆盖确认分支；无有限重试次数 / 退避；无副本导出
```

### 4.2 新链（本批）

```
装配 context.attach_cloud_upload_service
  ├─ confirm_service（ConfirmService，复用既有 D6-c）
  ├─ reader = GuardedLocalSourceReader(PathGuard([library, archive, temp]))
  ├─ export_dir = temp/UploadFailures
  └─ max_attempts = 3

启动 app.py
  └─ scheduler.register("cloud-upload", build_upload_handler(cloud_upload_service, repo))

编排 UploadService
  enqueue（幂等查重）
  → prepare（本地前置核验：可读 / 大小 / 哈希 / 快照固化）
  → request_authorization
      ├─ 普通新增：PolicyGate CLOUD_UPLOAD + GrantService once / max_uses=1
      └─ 覆盖候选：_precheck_remote（head 预检身份；异常 → remote_read_failed；身份不确定 → identity_uncertain）
  → confirm_task
      ├─ 普通新增：不发凭证
      └─ 覆盖候选：ConfirmService.issue(context=cloud_overwrite) 签一次性凭证 → credential_id
  → execute
      ├─ 覆盖：_authorize_overwrite（远端现状复核比对 → identity_changed；verify_and_consume 凭证 → confirm_mismatch）
      ├─ 普通新增：不校验凭证
      ├─ _recheck_source 二次复读防预览后变化
      ├─ GuardedLocalSourceReader.read_bytes（PathGuard 边界校验）
      ├─ transport.put_object（隔离 mock 传输）
      ├─ _verify_remote 远端核验（SHA-256 / 大小 / ETag 分离，HASH_UNAVAILABLE）
      └─ 失败：_export_copy 副本导出到隔离目录 → exported_path

M6 调度消费
  build_upload_handler 闭包
  → 逐条 svc.execute(upload_id)
  → repo.update_progress(done/total)
  → 命中 CANCEL_REQUESTED 中断后续条目
  → 结果汇总 {ok, stage, verify_state, error_kind}
```

## 5. 源码变更清单

### 5.1 修改

| 文件 | 改动 |
|---|---|
| `src/ncm2/library/orm.py` | `UploadTaskRow` 新增 `is_overwrite` / `credential_id` / `exported_path` 三列 |
| `src/ncm2/security/confirm_service.py` | `issue` 新增 `context` 参数与 `cloud_overwrite` 放行分支；`_record_confirm` 审计 `detail` 带 `context`；既有 `high_risk` 闸门与 `verify_and_consume` 未改 |
| `src/ncm2/cloud/upload_model.py` | 新增 `overwrite_preview_digest(...)` 纯函数 |
| `src/ncm2/cloud/upload_service.py` | 预检 / 覆盖确认 / 凭证消费 / 有限重试 / 副本导出 / 视图新字段；构造新增 `confirm_service` / `export_dir` / `max_attempts` |
| `src/ncm2/cloud/__init__.py` | 导出 `GuardedLocalSourceReader` / `build_upload_handler` / `TASK_TYPE_CLOUD_UPLOAD` |
| `src/ncm2/context.py` | `attach_cloud_upload_service` 注入 confirm_service、GuardedLocalSourceReader、export_dir |
| `src/ncm2/ui/app.py` | import 并注册 `cloud-upload` handler |
| `tests/test_d7_e2_upload_service.py` | 装配断言 reader 现为 GuardedLocalSourceReader；导入新读取器（既有 26 例编排 / 安全收口测试保留） |

### 5.2 新增

| 文件 | 说明 |
|---|---|
| `src/ncm2/cloud/local_reader.py` | `GuardedLocalSourceReader`（PathGuard 受控本地只读读取器，50 行） |
| `src/ncm2/cloud/upload_handler.py` | `build_upload_handler` + `TASK_TYPE_CLOUD_UPLOAD`（M6 执行消费通道，81 行） |
| `tests/test_d7_e2_r2_overwrite_scheduler.py` | 12 例隔离闭环反例与链路测试（461 行） |

### 5.3 未触碰

- `grant_service.py`、`issuer.py`、`confirm_service.py` 既有 D-α 至 D-δ 生产实现（除上述 `issue` 语境扩展与留痕字段追加外）。
- D 链既有授权 / 审计 / 锁定 / PathGuard / fail-closed 机制；E3 删除链路既有保护；E4 台账治理与 Vault 实现。
- HMAC、DPAPI、Secret Service、Keychain、轮换模型；E1 只读隔离层；既有 mock 回归测试。

## 6. 测试覆盖与结果

### 6.1 本批新增 12 例（`test_d7_e2_r2_overwrite_scheduler.py`）

| # | 用例 | 覆盖点 |
|---|---|---|
| 1 | `test_add_upload_success_no_overwrite_credential` | 普通新增不发覆盖凭证 |
| 2 | `test_overwrite_success_consumes_credential` | 覆盖成功一次性消费凭证 |
| 3 | `test_overwrite_remote_drift_before_execute_blocks_zero_put` | 执行前远端漂移阻断，零 put |
| 4 | `test_overwrite_confirm_service_missing_aborts` | 确认服务未装配 abort `confirm_unavailable` |
| 5 | `test_overwrite_forged_credential_rejected` | 伪造凭证拒绝 |
| 6 | `test_precheck_read_failure_not_treated_as_missing` | 预检读取失败不误判远端缺失 |
| 7 | `test_retry_exhausted_no_replay` | 达上限不再自动重放 `retry_exhausted` |
| 8 | `test_failure_copy_exported_to_isolated_dir` | 失败副本导出到隔离目录 |
| 9 | `test_pathguard_reader_allows_in_root_blocks_escape` | PathGuard 根内放行、越界拒绝 |
| 10 | `test_upload_handler_runs_to_success_with_progress` | handler 成功执行与进度回流 |
| 11 | `test_upload_handler_cancel_interrupts_remaining` | handler 取消中断后续条目 |
| 12 | `test_cloud_overwrite_context_rejects_non_upload_action` | 覆盖语境拒绝非上传动作 |

### 6.2 测试口径

**隔离单元 / 内存替身测试**（本批）≠ **既有 mock 回归**（内存替身）≠ **真实后端验收**（未做）。

| 范围 | 结果 |
|---|---|
| E2 定向（既有 E2 编排 26 + 本批 12 + f3 隔离链 4） | 42 passed / 0 failed（13.63s） |
| 相关回归（D 链 + 授权 / 审计 / 确认 / 上下文 + cloud + 任务调度） | 560 passed / 2 skipped / 0 failed（142.31s） |
| 全量回归 | 2395 passed / 4 skipped / 0 failed（546.62s） |

> 全量较 E1 R4 基线 2383 +12，与本批新增 12 例一致；4 skipped 为既有 Windows 专用用例，未变。相关回归 2 skipped 为既有条件跳过。

### 6.3 只读 / 写约束证据

- 本批上传传输抽象 `put_object` 仅由注入的隔离内存替身实现；生产装配 `transports=None`，命中未注册后端即阻断（`upload_service._transport_for`）。
- E1 GET/HEAD 只读客户端不被本批当作上传传输实现；上传传输为独立 `UploadTransport` Protocol。
- 既有 E1 只读约束（GET/HEAD 白名单、非空体拒绝、HTTPS 重定向协议主机守卫、凭据强制来源、回环严格解析、S4 守卫、CLOUD_READ 授权）保持不变。

## 7. 保持不变的既有行为

- `CLOUD_UPLOAD` 授权闸门、`lifecycle=once` / `max_uses=1`、版本身份执行前复核、审计两维分离；
- 既有删除链路保护、E3/E4 后置状态；
- 装配阶段不发请求；未配置后端 fail-closed；未装配读取器 / 传输即中止；
- 小蓝 S4 暂停守卫保持生效；缤纷 S3 继续暂停，不纳入 E2。

## 8. 挂账真实联调（不在本批关闭）

- **真实 HTTP 上传传输**：Cloudreve v4 三段式直传 / 小片续传 / 单片重试；WebDAV 整文件 `PUT`、`PROPFIND` 预检、`Overwrite` 头、423 锁重试；S3 Multipart；SigV4 签名——均未实现，协议细节须对真实后端重新核对，不得凭空假设或照搬 N1。
- **分片 / 会话续传 / 断点续传**：仅 `iter_chunks` 纯函数与 `checkpoint_bytes` 留位；未获得真实后端能力确认前不做假断点续传。
- **真实凭据与 Vault**：真实 Vault 解锁 happy path、真实凭据解析；凭据不得落配置 / 日志 / 异常 / 数据库。
- **真实网络错误分类**：连通性 / 超时 / 权限 / 限流 / 同步锁的真实分类待单独准入验收。
- **远端哈希能力**：真实后端远端哈希回算口径待核对。
- **缤纷 S3**：备份盘继续暂停，既有对象原样保留，不连接 / 不迁移 / 不对账 / 不删除。
- **平台实机**：Windows DPAPI / Linux Secret Service / macOS Keychain / D-WIN 实机验收；UV-10 及跨机器一致性继续挂账。
- **任务创建可信入口**：现有 handler 为执行消费通道；生产任务创建应经 `GrantedTaskService`（既有 D5 唯一可信入口），本批未在 handler 内重建授权绑定，属后续对接事项。

## 9. 安全边界声明

- 未连 N1 正式库 / 正式资料目录；未连小蓝真实账号；未使用真实云端凭据；未连接缤纷 S3。
- 未执行真实上传、下载落盘、覆盖、删除、移动、复制、迁移或清理；生产写门禁未解除；未启动 E3/E4。
- 隔离 SQLite + 隔离临时目录为本批唯一测试形态。

## 10. 下一步

本批 E2 隔离功能闭环完成，隔离测试与既有回归复验通过。真实后端联调与真实凭据使用须单独准入。本轮停止施工，等待 ChatGPT 独立复核。

# NCM2 批次 D-β · 上下文撤销 / 变更事件订阅通道 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `d06a71608336a433c2116977516c7bbd8f277449`（= `origin/main`，D-α-R1 Raw 留证提交）；D-α-R1 功能提交 `b5e4c4275c2fc7c8d630dbeeffb3fd1313e2e788`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`b26d48dcdd8d23f4c4f62e9db9358d6628a6cfea`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：下列 7 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`b26d48d`），无未推送差异。

## 生产源码（提交 `b26d48d`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/context_events.py` | 200 | 7791 | 7791 | 7791 | `1f875192e4a6` | OK |
| `src/ncm2/security/__init__.py` | 200 | 4512 | 4512 | 4512 | `316a4ab06d05` | OK |
| `src/ncm2/security/mode_registry.py` | 200 | 8769 | 8769 | 8769 | `de5f0048b1d7` | OK |
| `src/ncm2/security/grant_service.py` | 200 | 44428 | 44428 | 44428 | `b3e0c3e28aaa` | OK |

## 测试文件（提交 `b26d48d`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_d_beta_context_events.py` | 200 | 11412 | 11412 | 11412 | `78b5b53fa81b` | OK |

## 台账文档（提交 `b26d48d`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-D-β_上下文撤销变更事件订阅通道_交付说明.md` | 200 | 6586 | 6586 | 6586 | `fe492f92bf22` | OK |
| `docs/stage2d-impl_NCM2-D-β_上下文撤销变更事件订阅通道_测试记录.txt` | 200 | 5748 | 5748 | 5748 | `2d7a186ae341` | OK |

## 改动范围留痕

- 新增进程内事件总线：`MODE_CHANGED` / `AUTHORIZATION_CHANGED` / `GRANT_REVOKED` 三类事件；订阅 / 取消 / 类型过滤；版本代际防旧覆新；单订阅者异常隔离不阻断他人；事件载荷严格限定隐私白名单字段。
- `ModeRegistry` / `GrantService` 新增可选 `bus` 注入点；切换成功 / 撤销终态后发布通知；未注入总线时保持既有行为。
- 事件仅为通知，不代替执行前权威快照读取与许可复核；总线为单实例进程内内存通道，不是跨进程 / 跨机器事件系统，也不是生产权威事件系统（UV-7 继续挂账）。
- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前锁 / ONCE 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed；既有攻击链 / 绕过 / 适配器拒绝用例无退化。
- 未改授权模型、许可、执行入口、适配器实现、UI、Schema、配置；TASK/TTL、多次 / 多对象授权、跨进程能力未扩展；D-γ UI 切换与例外入口、D-δ 生产权威上下文与执行层重验均未启动。
- 未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；未授予 E1–E4 开发或执行许可。

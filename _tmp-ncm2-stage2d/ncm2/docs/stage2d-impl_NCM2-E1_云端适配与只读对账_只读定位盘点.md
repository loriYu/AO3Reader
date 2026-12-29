# NCM2.0 E1 云端适配与只读对账 · 只读定位盘点

> 本批为 **E1 开工前的只读取证与施工定位**：未改业务源码、未改测试、未新增 DB 字段、未连真实云端、未执行任何网络读写或数据操作。结论只取当前主线源码与既有隔离测试读数；设计文档、阶段报告不作为"已实现"证据。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 开工基线 HEAD | `38b0a750312b3ad95f4af63147ca7322fea467d7`（UV-7B-IMPL 收口留证记录提交） |
| 远端 `origin/main` | `38b0a750312b3ad95f4af63147ca7322fea467d7`（逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；SQLite 3.49.1；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen` |
| 网关 / 凭据现状 | secretstorage/keyring/jeepney 已装，dbus 模块缺失、`DBUS_SESSION_BUS_ADDRESS` 未设置；无 Windows/macOS 实机 |

> 工程内相对路径在下文省略前缀 `_tmp-ncm2-stage2d/ncm2/`；Git 跟踪路径与 Raw URL 必须带此前缀。

## 2. 蓝图定位（《NCM2.0_第二阶段业务实施顺序.md》§2 批次 E1）

- **E1 云端适配与只读对账**：05 云端适配器与统一远端对象抽象；后端能力显式声明；只读连接检查；只读对账（P10）。
- **前置依赖**：批次 D。**风险**：重要（只读）。**正式数据**：否（只读）。
- 顺序口径：A → B → C → **D → E1** → E2 → E3 → E4 → F；D 已闭环，UV-7B-IMPL R1–R6 已通过 ChatGPT 独立复核并关闭，不再重开。
- 边界：E1 只做只读连接、远端对象读取与对账；上传 / 下载落盘 / 删除 / 覆盖 / 迁移 / 清理归 E2/E3/E4，本批不提前开工。

## 3. 当前实现清单（源码路径）

目录 `src/ncm2/cloud/`：

| 文件 | 职责 | 本盘点读取状态 |
|---|---|---|
| `base.py` | 统一配置 `CloudConfig`、远端对象模型 `RemoteObject`、分页 `Page`、响应快照 `TransportResponse`、传输 Protocol `CloudTransport`、后端枚举 `CloudBackend`、能力声明 `Capabilities`，路径 / 身份规范化与时间戳解析纯函数 | 纯数据模型 + 纯函数 |
| `errors.py` | 云端错误分类体系（不存在 / 无权 / 请求失败 / 超时 / 限流 / 分页 / 元数据不全 / 哈希不可用 / 身份不确定），传输异常与 HTTP 状态码收口纯函数 | 纯分类纯函数 |
| `cloudreve.py` | Cloudreve v4 只读适配器：`list_dir`（`/api/v3/directory` 分页）、`head_object`（`/api/v3/file/{key}`）；`_parse_directory` / `_parse_object` 为独立于传输层的纯解析函数 | 适配器逻辑完整，传输为注入接缝 |
| `s3.py` | S3 兼容只读适配器：`list_objects`（ListObjectsV2，`IsTruncated` / `NextContinuationToken` 透传）、`head_object`（HEAD，读 content-length / last-modified / etag）；XML 解析纯函数 | 适配器逻辑完整，传输为注入接缝 |
| `reconcile.py` | 只读对账引擎 `ReconcileEngine` + `collect_local_inventory(db)`；七档 `MatchStatus`；按规范化路径对齐，同名多对象判冲突；远端读取失败整批标 `REMOTE_READ_FAILED`，不记成远端缺失 | 对账编排纯逻辑 |
| `read_service.py` | 受控门面 `CloudReadService`：构造注入 gate / registry；`transports` 按后端注入；`list_remote` / `head_object` / `reconcile` 三个只读入口；内置隔离示例域默认配置 | 门面装配 + 注入接缝 |
| `authorizer.py` | 只读授权端口：`CloudReadAuthorizer` Protocol；`PolicyCloudReadAuthorizer` 经既有 `PolicyGate` + 注册表快照核验 `Action.CLOUD_READ`；`IsolatedTestAuthorizer` 仅隔离测试显式使用 | 授权收口 |
| `upload_model.py` / `upload_transport.py` / `upload_service.py` | **E2** 上传任务模型 / 传输抽象 / 编排（隔离 mock） | 边界文件，不计入 E1 只读完成度 |
| `delete_model.py` / `delete_transport.py` / `delete_service.py` | **E3** 删除任务模型 / 传输抽象 / 编排（隔离 mock） | 边界文件，不计入 E1 只读完成度 |
| `__init__.py` | 导出 E1 只读类与 E2/E3 编排类 | 导出面 |

装配接线：

- `src/ncm2/context.py:330` `attach_cloud_read_service()`：先取 `mode_registry` 与 `policy_gate`，任一缺失 fail-closed；构造 `CloudReadService(gate, registry)`，**不注入任何 transport**。
- `src/ncm2/ui/app.py:140`：真实应用装配链挂载 `cloud_read_service`；注释明确只装配服务，不向 MainWindow / 任务中心暴露云端入口，本轮不接真实传输 / 凭据。
- 安全闸门：`src/ncm2/security/policy.py` 矩阵中 `CLOUD_READ`：HOME `ALLOWED`，OFFICE `RESTRICTED`；动作固定 `CLOUD_READ`，不接受写动作冒充只读。

## 4. 四类状态判定

口径：**已完成**（源码 + 隔离测试证据齐备）／**mock**（隔离内存替身，断言的是装配、授权与编排，不是真实后端）／**占位**（模型 / 接缝已留，真实取值未接）／**未实现**（无对应实现）。

| # | 蓝图子项 | 现状证据 | 状态 |
|---|---|---|---|
| 1 | 统一远端对象抽象 | `base.py` `RemoteObject`（size / last_modified / fingerprint / fingerprint_algorithm / etag / identity_confidence / version_snapshot），`has_sha256()` 严格判定 64 位 SHA-256 十六进制，ETag 不计 SHA-256 | **已完成**（模型层） |
| 2 | 跨后端配置与规范化 | `CloudConfig`、`normalize_object_key` / `object_name` / `join_prefix` / `parse_timestamp` 纯函数 | **已完成**（纯函数） |
| 3 | 后端能力显式声明 | `Capabilities`（list_objects / head_object / metadata_hash / prefix）；但默认配置内 `metadata_hash=False`，能力位**尚未在运行时对照真实后端核验** | **部分完成**：模型已落地，真实能力探测未实现 |
| 4 | Cloudreve 只读适配器 | 列表 / 元数据查询方法与解析纯函数齐备；请求经授权端口；无写方法 | **适配器逻辑已完成**；真实 HTTP 传输 **未实现**（见 #7） |
| 5 | S3 兼容只读适配器 | ListObjectsV2 / HEAD 解析齐备；ETag 仅记 `etag`，`has_sha256()` 恒 False；无写方法 | **适配器逻辑已完成**；真实 HTTP 传输 **未实现**（见 #7） |
| 6 | 只读对账引擎 | 七档状态、路径对齐、多对象冲突、哈希 / 大小比对、失败与缺失分离、零字节大小保留；不写本地库 | **已完成**（隔离库 + mock 传输证据） |
| 7 | 真实 HTTP 只读传输 | `cloud/` 全仓无 `requests` / `urllib` / `http.client` / `httpx` / `aiohttp` / `socket` 引用；`CloudTransport` Protocol 只声明 `request(method, path, query, headers, body)`；生产装配未注册任何传输 | **未实现**（传输接缝为占位，真实 GET/HEAD 客户端待接入） |
| 8 | 只读连接检查 / 连通性探针 | 适配器与门面均无 `ping` / `connect` / `health` / `probe` / `check_connection` 方法；蓝图"只读连接检查"当前无落点 | **未实现** |
| 9 | 云端配置来源 | 配置只在 `read_service._default_config` 内置隔离示例域（`https://cloudreve.example.test`、`https://s3.example.test`，bucket `isolated-backup`，`credential_ref=""`）；全仓无云端 endpoint / bucket / 凭据引用的环境变量或设置项读取 | **占位** |
| 10 | 凭据接口与注入 | `CloudConfig.credential_ref` 只持引用名，不存明文；云端层未接 Vault / `credential_entries` / `credential_migration_runs`，无真实凭据解析与注入路径 | **占位**（凭据落库与迁移归 08 / E4，不在 E1 阻塞只读模型） |
| 11 | 授权收口（CLOUD_READ） | `authorizer.py` 授权前置，拒绝时不触达 transport；gate / registry 为 None 即 fail-closed；`IsolatedTestAuthorizer` 不随 `isolated_test` 标记在生产路径自动启用 | **已完成**（隔离机制内） |
| 12 | 本地清单只读采集 | `collect_local_inventory` 只读 `book_files` 关联 `books`，取 title / author / sha256 / size / source_path；不回扫文件系统重算哈希 | **已完成**（隔离库证据） |
| 13 | 版本身份进入对账 | ORM `book_versions` / `version_snapshot` 列存在；`RemoteObject.version_snapshot` 字段存在，但 `LocalItem` 未携带版本快照，比对只按路径 + SHA-256 + size | **部分完成**：版本身份字段在，未纳入 E1 比对（完整五级身份归 07 / E2 前置） |
| 14 | 三态到位状态（云 / 档 / 备） | 当前 ORM 无 `file_locations` 一类到位状态表；对账本地清单不含云 / 档 / 备到位标记 | **未实现**（与 E1 只读对账非同一链路；后续台账治理另行定位） |

## 5. 真实调用链与测试覆盖边界

### 5.1 装配链（生产形态）

```
Ncm2Application（ui/app.py）
  └─ context.attach_cloud_read_service()（context.py:330）
       ├─ mode_registry / policy_gate 缺失 → fail-closed
       └─ CloudReadService(gate, registry)
            ├─ PolicyCloudReadAuthorizer(gate, registry)
            ├─ transports = {}  （生产未注册任何传输）
            └─ 只读入口：list_remote / head_object / reconcile
```

### 5.2 单次只读调用链

```
CloudReadService.<入口>
  └─ _adapter(backend)
       ├─ require_not_paused(config)        # S4 暂停守卫
       ├─ 取 transports[backend]；缺失 → transport_unavailable
       └─ 构造 CloudreveAdapter / S3CompatAdapter(config, transport, authorizer)
             └─ 远端读取方法
                  ├─ authorizer.check_read()        # 授权前置；拒绝不触达 transport
                  ├─ transport.request(GET/HEAD)    # 注入传输（生产为空）
                  ├─ classify_http_status / classify_transport_error
                  └─ 解析纯函数 → RemoteObject / Page
```

对账链：

```
CloudReadService.reconcile(db=…)
  └─ collect_local_inventory(db)  # 只读 book_files ⨝ books
       └─ ReconcileEngine(adapter).reconcile(local_items, prefix)
            ├─ _fetch_remote：分页全量拉取
            ├─ _compare：路径对齐 → 多对象冲突 / _match_one
            └─ 远端读取失败 → REMOTE_READ_FAILED，整批 incomplete；AccessDenied 向上抛出
```

### 5.3 既有测试实际验证了什么（边界）

测试文件：

| 文件 | 断言对象 | 边界说明 |
|---|---|---|
| `tests/test_d7_e1_cloud_reconcile.py`（643 行） | `ScriptedTransport` 内存脚本传输 + `IsolatedTestAuthorizer`；分页解析、元数据、哈希真伪、404/403/429/超时/畸形 XML 分类、七档对账、授权拒绝零调用、本地库不被写、S4 构造拒绝、适配器无写方法、错误消息不带凭据 | **mock 测试**：验证解析纯函数、分类口径、编排与授权收口；不代表真实 Cloudreve / S3 后端连通或字段匹配 |
| `tests/test_d7_e1_r1_cloud_read_assembly.py`（318 行） | 经真实 `main.create_application` 装配；HOME 放行 / OFFICE 拒绝 / 上下文不可用零调用、缺可信来源构造期 fail-closed、绕过引擎直调适配器仍受保护、引擎调用同样受保护、零字节 size 保留、生产服务不带真实传输、隔离授权器仅显式使用 | **装配 + 授权收口测试**；真实应用内未注册传输，断言"未注册传输即报错" |
| `tests/test_d7_f3_cloud_isolation_chain.py`（368 行） | E1 对账 + E2 上传 + E3 删除在同一隔离库 mock 串联；OFFICE 拒绝、远端读取失败 fail-closed；文件头明确"本文件为隔离 Mock 演练，不代表真实云端链路已验证" | **E2/E3 边界演练**，不计入 E1 只读完成度 |

**覆盖边界纪律**：

- 现有测试全部经注入内存传输；**没有任何用例发起真实网络请求**，也没有真实后端联调证据。
- 适配器端点路径、字段名、鉴权头按 Cloudreve v4 通用目录列表协议建模，源码注释已声明"真实端点 / 字段 / 鉴权头联调归后续批次"，不得把模型假设写成已对通。
- S3 ETag 非 SHA-256，缺可用指纹时对账落 `INCOMPLETE_METADATA`，不得在后续把 ETag 冒充内容级强校验。

## 6. E1 依赖满足情况

| 依赖 | 蓝图口径 | 现状 | 满足判定 |
|---|---|---|---|
| D 权限闸门（PolicyGate / ModeRegistry） | 云端只读准入走既有闸门 | `attach_policy_gate` / `attach_mode_registry` 已在 app 装配链；`CLOUD_READ` 矩阵 HOME 放行、OFFICE 受控；授权动作不可伪造为写 | **可复用** |
| D 生产写门禁 / 授权 / 审计 / 确认 | 只读不占写授权；写链路门禁保持关闭 | `GrantService` / `AuditService` / `ConfirmService` / `ProtectedOperationEntry` 已闭环；E2/E3 编排服务虽装配，但未向 UI 暴露写入口，生产写门禁未解除 | **可复用**；E1 不得解除写门禁 |
| 02 台账（本地只读模型） | 对账本地清单取自台账 | `books` / `book_files` ORM 就绪；采集只读、不回扫文件系统 | **可复用**；缺口：无云/档/备到位状态字段（见 §4 #14） |
| 07 版本身份 | 远端对象身份留痕 | `book_versions` / `version_snapshot` / `RemoteObject.version_snapshot` 字段在；E1 比对未纳入版本快照 | **部分满足**；完整五级身份是 E2 前置，不阻塞 E1 只读模型 |
| M5b 入口 | 受保护操作经统一入口 | E1 只读不经过 `ProtectedOperationEntry`，而是经授权端口直接过 `PolicyGate`；这与"只读不占写授权"口径一致 | **口径已对齐**；云端读不另造第二条写通道 |
| 云端配置 / 凭据 / 传输注入 | 远端连接参数与凭据引用受控装配 | 配置内置隔离示例域；`credential_ref` 占位；无 Vault 接线；传输为空 | **未满足 E1 真实连接**；凭据落库迁移归 08/E4，不回阻塞 E1 只读抽象 |

> 不阻塞判定：08 Vault 凭据体系、07 完整五级身份、E2/E3 写链路均不是 E1 只读模型的前置；E1 落地只需要把既有只读抽象、授权收口与后续接入的真实只读传输 / 受控配置贯通。

## 7. 最小必要施工范围（E1 落地，不提前扩张）

单人本地使用原则下，E1 只做当前实际需要的只读链路：

1. **真实只读传输客户端**：实现 `CloudTransport` 协议的 GET / HEAD 客户端，带超时、错误分类收口；不暴露任何写方法；不发起 Put / Delete / Copy / Multipart。
2. **受控配置装配**：endpoint / bucket / prefix / page_size / credential_ref 从受控本地配置来源读取，不写死真实域名、不持凭据明文；隔离示例域保留为缺省。
3. **只读连接检查**：补一个轻量只读探针（首对象 / 首清单或 HEAD 探测），失败 fail-closed，不落地、不写远端；与写入探针分离。
4. **对账贯通**：保持现有七档结论与"读不到 ≠ 远端缺失"口径；对账报告只在内存 / 只读层产出，不回写台账。
5. **隔离 / 沙箱后端贯通测试**：在隔离或沙箱后端跑通列表 → 元数据 → 对账全链路；真实云端连通与真实凭据使用单独准入，不在 E1 通用批次内默认开放。

**明确不做（E1 边界）**：多用户 / 跨机器协作 / 分布式一致性体系；多租户抽象；上传、下载落盘、删除、覆盖、移动、复制、迁移、清理；真实凭据 Vault 迁移；07 完整五级身份；任何 UI 云端写入口。

## 8. 风险与仍需保留的安全限制

### 8.1 风险

- **协议未联调**：Cloudreve v4 端点 / 字段 / 鉴权头、S3 兼容端点签名与头字段均未对真实后端验证；解析纯函数可单测，不代表线上字段匹配。
- **哈希强度受限**：多数远端记录可能只给 ETag / 大小，缺 SHA-256；内容级比对可能落元数据不全，弱校验不得冒充强校验。
- **凭据缺口**：云端层无 Vault 接线，`credential_ref` 为空占位；后续接入时须保证敏感参数不落 payload / 日志 / 异常。
- **失败误判风险**：网络失败、超时、限流、权限、畸形响应若被误归为"远端缺失"会污染对账结论；现有引擎已分离，后续改动必须保持。
- **mock 误读风险**：既有测试均为内存替身，验收 / 报告中不得写成"真实后端已验收"。

### 8.2 继续维持的安全边界（本盘点批及后续 E1 落地）

- 不连接 N1 正式库、正式资料目录或真实云端；不使用真实账号和凭据。
- 不执行上传、下载落盘、删除、覆盖、迁移、对账写回、清理；缤纷 S3 继续暂停，既有对象原样保留。
- 不解除生产写门禁；不启动 E2 / E3 / E4；不降低 D 链授权、审计、锁定、PathGuard、fail-closed 要求。
- S4（小蓝 S4）保持暂停守卫，不得发起任何请求。
- 不连接正式库 / 正式资料目录；隔离 SQLite + 隔离资料目录为唯一测试形态。

### 8.3 继续挂账（不属 E1 关闭项）

Windows DPAPI 实机验收；Linux Secret Service happy path；macOS Keychain 未实现；Windows D-WIN C1–C4；UV-10 生产权威授权来源；跨机器 / 多端同步、网络分区一致性、悬挂 issued 回收、跨进程模式状态实时刷新。这些不得以 E1 代码落地视为关闭。

## 9. 测试基线（本轮只读取证，未改源码）

| 范围 | 结果 | 说明 |
|---|---|---|
| E1 定向（cloud 三文件） | 42 passed / 0 failed（9.59s） | `test_d7_e1_cloud_reconcile.py` + `test_d7_e1_r1_cloud_read_assembly.py` + `test_d7_f3_cloud_isolation_chain.py` |
| 相关回归（D 链 + 授权 / 审计 / 确认 / 模式切换 + cloud） | 287 passed / 2 skipped / 0 failed（69.83s） | skipped 为既有 Windows 专用用例 |
| 全量回归 | 2338 passed / 4 skipped / 0 failed（435.76s） | 与 R6 收口记录一致；4 skipped 为既有 Windows 专用用例 |

> 以上为本轮开工基线读数，作为 E1 后续落地的对照基准；本盘点批未产生任何源码 / 测试改动。

## 10. 下一步 E1 实施任务（定位，不开工）

**下一项既定任务：E1 只读适配落地——受控只读传输客户端 + 只读连接检查 + 对账贯通。**

- 先在隔离 / 沙箱后端打通 `CloudTransport` GET/HEAD → 适配器解析 → `CloudReadService` → `ReconcileEngine` 全链路；保留现有授权收口、错误分类与失败 / 缺失分离口径。
- 配置与凭据引用走受控本地装配，不持明文；真实后端连通联调、真实凭据使用按单独准入执行。
- 开工前按本报告 §7 最小范围再确认一次，不拆成大量细碎批次；E2/E3/E4 不在本任务内。

> 本轮到此停止施工，等待 ChatGPT 独立复核；不擅自开始 E1 源码实施。

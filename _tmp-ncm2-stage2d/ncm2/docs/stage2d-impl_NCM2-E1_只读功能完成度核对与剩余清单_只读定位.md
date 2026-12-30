# NCM2.0 E1 云端只读适配 · 只读功能完成度核对与剩余清单

> 本批为 **R2–R4 关闭后的 E1 完成度只读取证**：未改业务源码、未改测试、未新增 DB 字段、未连真实云端、未使用真实凭据、未执行任何网络读写或数据操作。结论只取当前主线源码与既有隔离测试读数；设计文档、阶段报告不作为"已实现"证据。R2–R4 已通过 ChatGPT 独立复核并关闭，本轮不重复施工。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 基线 HEAD | `32aa7f04726793fed1ef293efb4e4097884e1060`（E1 R4 Raw 指纹核验记录提交） |
| 远端 `origin/main` | `32aa7f04726793fed1ef293efb4e4097884e1060`（逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；SQLite 3.49.1；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen` |
| 网关 / 凭据现状 | secretstorage/keyring/jeepney 已装，dbus 模块缺失；无 Windows/macOS 实机 |

> 工程内相对路径下文省略前缀 `_tmp-ncm2-stage2d/ncm2/`；Git 跟踪路径与 Raw URL 必须带此前缀。

## 2. 蓝图定位（《NCM2.0_第二阶段业务实施顺序.md》§2 批次 E1）

- **E1 云端适配与只读对账**：05 云端适配器与统一远端对象抽象；后端能力显式声明；只读连接检查；只读对账（P10）。
- **前置依赖**：批次 D。**风险**：重要（只读）。**正式数据**：否（只读）。
- 顺序口径：A → B → C → D → **E1** → E2 → E3 → E4 → F。D 已闭环，UV-7B-IMPL R1–R6 已关闭；E1 的 R1 装配收口、R2 隔离链路贯通、R3 凭据/协议边界、R4 回环严格解析均已关闭。
- 边界：E1 只做只读连接、远端对象读取与对账；上传 / 下载落盘 / 删除 / 覆盖 / 迁移 / 清理归 E2/E3/E4，本批不提前开工。

## 3. 当前实现清单（源码路径）

目录 `src/ncm2/cloud/`：

| 文件 | 职责 | 本轮读取状态 |
|---|---|---|
| `base.py` | 统一配置 `CloudConfig`、远端对象 `RemoteObject`、分页 `Page`、响应快照 `TransportResponse`、传输 Protocol `CloudTransport`、后端枚举 `CloudBackend`、能力声明 `Capabilities`；路径 / 身份规范化与时间戳解析纯函数；`is_loopback_host` 标准库 `ipaddress` 严格解析（R4） | 数据模型 + 纯函数 |
| `errors.py` | 云端错误分类体系（不存在 / 无权 / 请求失败 / 超时 / 限流 / 分页 / 元数据不全 / 哈希不可用 / 身份不确定）；`classify_transport_error` / `classify_http_status` 收口纯函数 | 纯分类纯函数 |
| `cloudreve.py` | Cloudreve v4 只读适配器：`list_dir`（`/api/v3/directory` 分页）、`head_object`（`/api/v3/file/{key}`）；`_parse_directory` / `_parse_object` 独立纯解析；授权端口前置；无写方法 | 适配器逻辑 + 隔离 HTTP 贯通 |
| `s3.py` | S3 兼容只读适配器：`list_objects`（ListObjectsV2，`IsTruncated` / `NextContinuationToken`）、`head_object`（HEAD，读 content-length / last-modified / etag）；XML 解析纯函数；ETag 仅记 `etag`，`has_sha256()` 恒 False；无写方法 | 适配器逻辑 + 隔离 HTTP 贯通 |
| `http_transport.py` | 受控 HTTP 只读传输 `HttpReadOnlyTransport`：GET/HEAD 白名单、非空体拒绝、超时、重定向协议 + 主机守卫、非回环明文 HTTP 拦截、凭据受控解析取用；装配不发请求 | 隔离 HTTP 层已贯通 |
| `config_source.py` | 本地受控 JSON 配置源 `LocalJsonCloudConfigSource`：只含非密字段与 `credential_ref`；文件缺失回退隔离缺省（`configured=False`）；JSON 损坏 / 类型不符 / endpoint 非法 fail-closed；不读环境变量 / 历史配置 | 装配链已接 |
| `credentials.py` | 凭据解析端口 `CredentialResolver`；`VaultCredentialResolver`（包装既有 Vault）；`ScriptedCredentialResolver`（隔离测试）；引用空 / 缺失 / 异常 / 空白一律 fail-closed | 接缝就位；Vault 本体未挂载（见 §5） |
| `reconcile.py` | 只读对账引擎 `ReconcileEngine` + `collect_local_inventory(db)`；七档 `MatchStatus`；按规范化路径对齐，同名多对象判冲突；远端读取失败整批标 `REMOTE_READ_FAILED`，不记成远端缺失；`AccessDenied` 向上抛出不并入失败档 | 对账编排纯逻辑 |
| `read_service.py` | 受控门面 `CloudReadService`：`list_remote` / `head_object` / `check_connection` / `reconcile`；未配置后端 fail-closed；隔离传输注入优先于懒构造 HTTP 传输 | 门面装配 + 注入接缝 |
| `authorizer.py` | 只读授权端口：`PolicyCloudReadAuthorizer` 经 `PolicyGate` + 注册表快照核验 `Action.CLOUD_READ`；`IsolatedTestAuthorizer` 仅隔离显式使用；缺闸门 / 注册表构造期 fail-closed | 授权收口 |
| `upload_model.py` / `upload_transport.py` / `upload_service.py` | **E2** 上传模型 / 传输 / 编排（隔离 mock） | 边界文件，不计入 E1 只读完成度 |
| `delete_model.py` / `delete_transport.py` / `delete_service.py` | **E3** 删除模型 / 传输 / 编排（隔离 mock） | 边界文件，不计入 E1 只读完成度 |
| `__init__.py` | 导出 E1 只读类与 E2/E3 编排类 | 导出面 |

装配接线：

- `src/ncm2/context.py:330` `attach_cloud_read_service()`：先取 `mode_registry` / `policy_gate`，任一缺失 fail-closed；接 `LocalJsonCloudConfigSource(<root>/cloud_settings.json)`；`vault = self.get("vault_service")`，`resolver = VaultCredentialResolver(vault) if vault is not None else None`；构造 `CloudReadService(gate, registry, config_source=…, credential_resolver=…)`。
- `src/ncm2/ui/app.py:140`：真实应用装配链挂载 `cloud_read_service`；不向 MainWindow / 任务中心暴露云端入口。
- 安全闸门：`CLOUD_READ` 在策略矩阵 HOME 放行、OFFICE 受控；动作固定 `CLOUD_READ`，不接受写动作冒充只读。

## 4. 四类状态判定（R2–R4 关闭后更新）

口径：**已完成**（源码 + 隔离测试证据齐备）／**mock**（隔离内存替身，断言装配、授权与编排，不是真实后端）／**占位**（模型 / 接缝已留，真实取值未接）／**未实现**（无对应实现）。

| # | 蓝图子项 | 现状证据 | 状态 |
|---|---|---|---|
| 1 | 统一远端对象抽象 | `RemoteObject`（size / last_modified / fingerprint / fingerprint_algorithm / etag / identity_confidence / version_snapshot）；`has_sha256()` 严格判定 64 位 SHA-256 十六进制，ETag 不计 SHA-256 | **已完成**（模型层） |
| 2 | 跨后端配置与规范化 | `CloudConfig`、`normalize_object_key` / `object_name` / `join_prefix` / `parse_timestamp` 纯函数 | **已完成**（纯函数） |
| 3 | 后端能力显式声明 | `Capabilities`（list_objects / head_object / metadata_hash / prefix）；能力位当前由配置静态给出，**未在运行时对照真实后端探测** | **部分完成**：模型落地，真实能力探测未做 |
| 4 | Cloudreve 只读适配器 | 列表 / 元数据方法与解析纯函数齐备；授权前置；隔离 HTTP 链路贯通；无写方法；端点路径 / 字段名 / 鉴权头为通用建模，未对真实后端 | **适配器逻辑已完成**；真实后端联调挂账（§7） |
| 5 | S3 兼容只读适配器 | ListObjectsV2 / HEAD 解析齐备；ETag 仅 `etag`；隔离 HTTP 贯通；无写方法；**SigV4 签名未实现** | **适配器逻辑已完成**；真实后端联调挂账（§7） |
| 6 | 只读对账引擎 | 七档状态、路径对齐、多对象冲突、哈希 / 大小比对、失败与缺失分离、零字节大小保留；不写本地库；隔离库 + mock + 隔离 HTTP 三层证据 | **已完成** |
| 7 | 真实 HTTP 只读传输 | `HttpReadOnlyTransport`：GET/HEAD 白名单、非空体拒绝、超时、URLError/TimeoutError 分类、重定向同主机同协议守卫、HTTPS 禁降级、非回环禁明文 HTTP、回环 `ipaddress` 严格解析；装配不发请求 | **已完成**（隔离 HTTP 层） |
| 8 | 只读连接检查 / 探针 | `CloudReadService.check_connection(backend)`：显式触发，取首页清单作为探测，返回后端标识与可达标记；不落地、不写远端 | **已完成** |
| 9 | 云端配置来源 | `LocalJsonCloudConfigSource` 从隔离数据目录本地 JSON 读取 endpoint / bucket / prefix / page_size / timeout / credential_ref；缺失回退隔离缺省；损坏 / 非法 fail-closed；不读环境变量 / 历史配置 | **已完成**（隔离本地装配） |
| 10 | 凭据接口与注入 | `CredentialResolver` 端口就位；`VaultCredentialResolver` 包装既有 Vault；`ScriptedCredentialResolver` 供隔离；`credential_ref` 非空必须受控解析器返回非空凭据，空串 / None / 空白 / 解析器失败 / 伪造 Authorization 一律 fail-closed；**生产装配链当前未挂载 `vault_service`，`resolver=None`** | **接缝完成 / 占位**：Vault 本体与挂载归 E4；当前带 `credential_ref` 的只读调用会在传输层 fail-closed，不降级匿名 |
| 11 | 授权收口（CLOUD_READ） | 授权前置，拒绝时不触达 transport；gate / registry 为 None 即 fail-closed；隔离授权器不随测试标记在生产路径自动启用 | **已完成**（隔离机制内） |
| 12 | 本地清单只读采集 | `collect_local_inventory` 只读 `book_files ⨝ books`，取 title / author / sha256 / size / source_path；不回扫文件系统重算哈希 | **已完成**（隔离库证据） |
| 13 | 版本身份进入对账 | ORM `book_versions` / `version_snapshot` 列存在；`RemoteObject.version_snapshot` 字段在；`LocalItem` 未携带版本快照，比对只按路径 + SHA-256 + size | **部分完成**：版本身份字段在，未纳入 E1 比对（完整五级身份归 07 / E2 前置） |
| 14 | 云 / 档 / 备到位状态 | 当前 ORM 无到位状态表；对账本地清单不含云 / 档 / 备标记 | **未实现**（与 E1 只读对账非同一链路；后续台账治理另行定位） |

## 5. 真实调用链与测试覆盖边界

### 5.1 装配链（生产形态）

```
Ncm2Application（ui/app.py:140）
  └─ context.attach_cloud_read_service()（context.py:330）
       ├─ mode_registry / policy_gate 缺失 → fail-closed
       ├─ LocalJsonCloudConfigSource(<root>/cloud_settings.json)
       ├─ vault = context.get("vault_service")  # 当前 app 链未挂载，resolver=None
       └─ CloudReadService(gate, registry, config_source=…, credential_resolver=…)
            ├─ PolicyCloudReadAuthorizer(gate, registry)
            ├─ transports = {}（隔离注入优先；未注入时懒构造 HttpReadOnlyTransport）
            └─ 只读入口：list_remote / head_object / check_connection / reconcile
```

### 5.2 单次只读调用链

```
CloudReadService.<入口>
  └─ _adapter(backend)
       ├─ require_not_paused(config)        # S4 暂停守卫
       ├─ 未配置后端 → backend_not_configured（fail-closed，不触达网络）
       ├─ 隔离传输注入优先；否则懒构造 HttpReadOnlyTransport(config, resolver)
       └─ 构造 CloudreveAdapter / S3CompatAdapter(config, transport, authorizer)
            └─ 远端读取方法
                 ├─ authorizer.check_read()        # 授权前置；拒绝不触达 transport
                 ├─ transport.request(GET/HEAD)    # 受控只读传输
                 ├─ classify_http_status / classify_transport_error
                 └─ 解析纯函数 → RemoteObject / Page
```

对账链：

```
CloudReadService.reconcile(db=…)
  └─ collect_local_inventory(db)  # 只读 book_files ⨝ books
       └─ ReconcileEngine(adapter).reconcile(local_items, prefix)
            ├─ _fetch_remote：分页全量循环续接
            ├─ _compare：路径对齐 → 多对象冲突 / _match_one（SHA-256 + size）
            └─ 远端读取失败 → REMOTE_READ_FAILED 整批 incomplete；AccessDenied 向上抛出
```

### 5.3 既有测试实际验证了什么（边界纪律）

| 测试文件 | 断言对象 | 边界说明 |
|---|---|---|
| `test_d7_e1_cloud_reconcile.py` | `ScriptedTransport` 内存脚本传输 + `IsolatedTestAuthorizer`；分页解析、元数据、哈希真伪、404/403/429/超时/畸形 XML 分类、七档对账、授权拒绝零调用、本地库不被写、S4 构造拒绝、适配器无写方法、错误消息不带凭据 | **mock 测试**：验证解析纯函数、分类口径、编排与授权收口；不代表真实 Cloudreve / S3 后端连通或字段匹配 |
| `test_d7_e1_r1_cloud_read_assembly.py` | 经真实 `main.create_application` 装配；HOME 放行 / OFFICE 拒绝 / 上下文不可用零调用、缺可信来源构造期 fail-closed、绕过引擎直调适配器仍受保护、引擎调用同样受保护、零字节 size 保留、生产服务不带真实传输 | **装配 + 授权收口测试**；真实应用内未注入传输，断言"未配置即报错" |
| `test_d7_e1_r2_http_readonly.py` | 本地隔离 HTTP 服务器（127.0.0.1 临时端口）；GET/HEAD、Cloudreve/S3 列表解析、全链路对账、404/403/429、连接拒绝 ≠ 不存在、超时 ≠ 不存在、Bearer 来自解析器且不落配置、重定向跳主机拒绝、未配置 fail-closed、连接探针、远端失败记 REMOTE_READ_FAILED | **隔离 HTTP 测试**：验证真实 urllib 协议层与贯通链路；仍非真实后端验收 |
| `test_d7_e1_r3_credential_scheme.py` | 14 例凭据 / 协议反例：HTTPS→HTTP 同主机降级拒绝、跨主机重定向拒绝、同协议同主机放行、非回环 HTTP 构造 / 配置拒绝、回环 HTTP 放行、空 / None / 空白凭据拒绝、解析器失败 fail-closed、解析器缺失 fail-closed、伪造 Authorization 在 ref 空时剥离、ref 非空时被解析器覆盖、异常与配置不漏明文凭据 | **隔离反例**：凭据与协议边界；非真实后端 |
| `test_d7_e1_r4_loopback_host.py` | 20 例回环判定纯函数 + 传输构造边界：127.0.0.1 / 127.255.255.254 / ::1 / localhost 放行；`127.attacker.example` / `localhost.attacker.example` / 外部域名 / 非法 IP 拒绝 | **隔离反例**：回环严格解析；非真实后端 |
| `test_d7_f3_cloud_isolation_chain.py` | E1 对账 + E2 上传 + E3 删除在同一隔离库 mock 串联；OFFICE 拒绝、远端读取失败 fail-closed；文件头声明为隔离 mock 演练 | **E2/E3 边界演练**，不计入 E1 只读完成度 |

**覆盖边界纪律**：

- 现有测试分三层——内存 mock、真实应用装配、隔离 HTTP 服务器；**没有任何用例发起真实网络请求**，也没有真实后端联调证据。
- 适配器端点路径、字段名、鉴权头按 Cloudreve v4 通用目录列表协议建模，源码注释已声明"真实端点 / 字段 / 鉴权头联调归后续批次"，不得把模型假设写成已对通。
- S3 ETag 非 SHA-256，缺可用指纹时对账落 `INCOMPLETE_METADATA`，后续不得把 ETag 冒充内容级强校验。

## 6. E1 依赖满足情况

| 依赖 | 蓝图口径 | 现状 | 满足判定 |
|---|---|---|---|
| D 权限闸门（PolicyGate / ModeRegistry） | 云端只读准入走既有闸门 | `attach_policy_gate` / `attach_mode_registry` 已在 app 装配链；`CLOUD_READ` 矩阵 HOME 放行、OFFICE 受控；授权动作不可伪造为写 | **可复用** |
| D 生产写门禁 / 授权 / 审计 / 确认 | 只读不占写授权；写链路门禁保持关闭 | `GrantService` / `AuditService` / `ConfirmService` / `ProtectedOperationEntry` 已闭环；E2/E3 编排服务虽装配为隔离 mock，但未向 UI 暴露写入口，生产写门禁未解除 | **可复用**；E1 不得解除写门禁 |
| 02 台账（本地只读模型） | 对账本地清单取自台账 | `books` / `book_files` ORM 就绪；采集只读、不回扫文件系统；无云 / 档 / 备到位状态字段（见 §4 #14） | **可复用**；到位状态字段非 E1 阻塞 |
| 07 版本身份 | 远端对象身份留痕 | `book_versions` / `version_snapshot` / `RemoteObject.version_snapshot` 在；E1 比对未纳入版本快照 | **部分满足**；完整五级身份是 E2 前置，不阻塞 E1 只读模型 |
| M5b 入口 | 受保护操作经统一入口 | E1 只读不经 `ProtectedOperationEntry`，而是经授权端口直接过 `PolicyGate`；与"只读不占写授权"口径一致 | **口径已对齐**；云端读不另造第二条写通道 |
| 云端配置 / 凭据 / 传输注入 | 远端连接参数与凭据引用受控装配 | 配置源已接装配链；HTTP 传输已贯通；凭据解析器接缝就位，但生产链未挂载 Vault（`resolver=None`） | **隔离只读已满足**；真实 Vault 接线归 E4，不阻塞 E1 隔离只读 |

> 不阻塞判定：08 Vault 凭据体系、07 完整五级身份、E2/E3 写链路均不是 E1 只读模型的前置；E1 隔离实现已把既有只读抽象、授权收口、受控配置与只读传输贯通。

## 7. E1 尚未完成的真实后端联调项目（挂账，不属本批关闭）

以下项均依赖真实账号 / 凭据 / 网络，须单独准入，**不能**在隔离施工批次内以代码落地视为关闭：

1. **Cloudreve v4 真实接口核对**：真实端点路径、响应 JSON 结构、对象字段名、鉴权头形态；目录列表与文件元数据接口的语义；分页游标（page / cursor）在真实后端的形态与续接规则。
2. **S3 兼容端点核对**：SigV4 请求签名当前未实现（传输层现只挂 Bearer）；真实 ListObjectsV2 的 XML 字段、`prefix` / `Delimiter` 目录层级、HEAD 元数据头字段；兼容端点的限流 / 权限 / 不存在响应形态。
3. **Vault 凭据读取 happy path**：真实 Vault 解锁会话下按 `credential_ref` 取用凭据的端到端验收；Vault 本体与挂载归 E4，当前仅隔离脚本化解析器与接缝。
4. **真实网络连通验收**：在隔离后端之外的真实网络下，连通性、超时、限流、401/403/404 的真实响应分类；当前仅有隔离 HTTP 服务器与连接拒绝 / 超时用例。
5. **远端哈希能力确认**：真实后端是否提供可与本地 SHA-256 比对的内容指纹；若多数记录只给 ETag / 大小，内容级比对将落元数据不全，属预期弱校验，不得冒充强校验。
6. **能力位运行时探测**：`Capabilities` 当前由配置静态给定；真实后端支持的 list / head / metadata_hash / prefix 能力未做运行时探测。

### 继续挂账（不属 E1 关闭项，沿用 UV-7B 收口记录）

Windows DPAPI 实机验收；Linux Secret Service happy path；macOS Keychain 未实现；Windows D-WIN C1–C4；UV-10 生产权威授权来源；跨机器 / 多端同步、网络分区一致性、悬挂 issued 回收、跨进程模式状态实时刷新。这些不得以 E1 代码落地视为关闭。

## 8. 最小必要施工范围与合并后的任务

### 8.1 隔离层核对结论

在当前"不连真实云端、不用真实凭据"的约束下，E1 蓝图范围内的只读功能（适配器与统一抽象、能力声明模型、只读连接检查、只读对账 P10、受控配置、只读传输、授权收口）已在隔离层贯通，**不存在可在不接真实后端的前提下额外关闭的只读代码缺口**。

### 8.2 合并后的最少必要任务（不拆细碎批次）

- **隔离层：不新增独立施工批次。** 配置源读取能力位、Cloudreve 文件接口语义、目录层级 `Delimiter` 等可调项，其定稿都依赖真实后端响应形态；隔离层预先假设字段反而制造返工，留待联调批次按真实响应收口。
- **真实后端联调（单一工作包，单独准入）**：待获准接入真实账号 / 凭据 / 网络后，把 §7 第 1–6 项作为一个联调工作包统一核对——Cloudreve 接口、S3 签名与 XML、Vault 凭据 happy path、真实网络分类、远端哈希能力、能力探测；过程中只做隔离后端已定型的只读链路对接，不新增写能力。
- **E4 前置**：Vault 服务挂载与凭据条目模型归 E4；E1 只保留 `credential_ref` 受控解析接缝与 fail-closed 口径。

### 8.3 明确不做（E1 边界）

多用户 / 跨机器协作 / 分布式一致性体系；多租户抽象；上传、下载落盘、删除、覆盖、移动、复制、迁移、清理；真实凭据 Vault 迁移；07 完整五级身份；任何 UI 云端写入口。

## 9. 风险与仍需保留的安全限制

### 9.1 风险

- **协议未联调**：Cloudreve v4 端点 / 字段 / 鉴权头、S3 兼容端点签名与头字段均未对真实后端验证；解析纯函数可单测，不代表线上字段匹配。
- **哈希强度受限**：多数远端记录可能只给 ETag / 大小，缺 SHA-256；内容级比对可能落元数据不全，弱校验不得冒充强校验。
- **凭据缺口**：生产链未挂载 Vault，`resolver=None`；带 `credential_ref` 的只读调用当前 fail-closed。后续接入时须保证敏感参数不落 payload / 日志 / 异常 / 数据库。
- **失败误判风险**：网络失败、超时、限流、权限、畸形响应若被误归"远端缺失"会污染对账结论；现有引擎已分离，后续改动必须保持。
- **mock 误读风险**：既有测试含内存替身与隔离 HTTP，验收 / 报告中不得写成"真实后端已验收"。

### 9.2 继续维持的安全边界

- 不连接 N1 正式库、正式资料目录或真实云端；不使用真实账号和凭据。
- 不执行上传、下载落盘、删除、覆盖、迁移、对账写回、清理；缤纷 S3 继续暂停，既有对象原样保留。
- 不解除生产写门禁；不启动 E2 / E3 / E4；不降低 D 链授权、审计、锁定、PathGuard、fail-closed 要求。
- 小蓝 S4 暂停守卫保持生效，不得发起任何请求。
- 隔离 SQLite + 隔离资料目录为唯一测试形态；本轮未改源码 / 测试 / DB 结构。

## 10. 测试基线（本轮只读取证，未改源码）

| 范围 | 结果 | 说明 |
|---|---|---|
| E1 定向（cloud 六文件） | 87 passed / 0 failed（16.96s） | reconcile + R1 装配 + f3 隔离链 + R2 HTTP + R3 凭据协议 + R4 回环 |
| 相关回归（D 链 + 授权 / 审计 / 确认 / 上下文 + cloud） | 542 passed / 2 skipped / 0 failed（124.05s） | 本轮相关回归覆盖范围较宽，含 D6 隐私 / 呈现等用例；2 skipped 为既有 Windows 专用用例 |
| 全量回归 | 2383 passed / 4 skipped / 0 failed（539.16s） | 与 R4 基线一致；4 skipped 为既有 Windows 专用用例 |

> 口径区分：隔离单元反例 ≠ 内存 mock 回归 ≠ 隔离 HTTP 协议层 ≠ 真实后端验收；本轮未做真实后端验收。

## 11. 下一步定位（不开工）

**E1 隔离实现收口完毕；当前隔离约束下无可开工的只读代码缺口。**

- 下一项既定工作是 §7 所列真实后端联调工作包，须在真实账号 / 凭据 / 网络单独准入后启动；本批不擅自开始源码实施。
- E2 / E3 / E4 不启动，生产写门禁不解除；Vault 挂载归 E4。
- 本轮到此停止，等待 ChatGPT 独立复核。

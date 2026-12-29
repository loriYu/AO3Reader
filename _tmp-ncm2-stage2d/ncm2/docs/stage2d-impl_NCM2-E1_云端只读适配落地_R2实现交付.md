# NCM2.0 E1 云端只读适配落地 · R2 实现交付

> 本批为 **E1 只读链路落地**：在既有只读抽象、授权收口与对账引擎之上，接入受控 HTTP 只读传输、本地受控配置源与凭据引用解析，把 `CloudTransport → 适配器 → CloudReadService → ReconcileEngine` 真正贯通到本地隔离 HTTP 测试服务器。本轮不接真实云端、不使用真实凭据、不解除生产写门禁；隔离 HTTP 测试通过不代表真实后端验收完成。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 开工基线 HEAD | `6060e34f34dfef857e38771c29416f7ebe6cbe6e`（E1 只读定位盘点 Raw 留证提交） |
| 远端 `origin/main` | `6060e34f34dfef857e38771c29416f7ebe6cbe6e`（逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；SQLite 3.49.1；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen` |

> 工程内相对路径在下文省略前缀 `_tmp-ncm2-stage2d/ncm2/`；Git 跟踪路径与 Raw URL 必须带此前缀。

## 2. 本批目标（对照任务书 §一）

1. 受控 HTTP 只读传输客户端，只允许 GET / HEAD；
2. 接入 Cloudreve / S3 适配器现有解析逻辑；
3. 轻量只读连接检查；
4. 接入受控本地配置来源；
5. 经 `credential_ref` 引用凭据，不在普通配置 / 日志 / 异常 / 数据库保存明文；
6. 贯通远端列表、元数据读取与七档对账；
7. 保持授权检查、超时、错误分类、分页、失败 / 缺失区分；
8. 对账只生成只读结果，不回写本地数据库。

## 3. 实现清单（源码路径）

### 3.1 新增模块（`src/ncm2/cloud/`）

| 文件 | 职责 |
|---|---|
| `http_transport.py` | `HttpReadOnlyTransport`：标准库 `urllib` 只读传输；方法白名单仅 GET / HEAD；非空请求体拒绝；凭据经解析器即时取用并置 `Authorization: Bearer`；重定向锁定配置 endpoint 同一 netloc，跳未授权主机拒绝；HTTPError 带响应体交适配器分类，其余 URLError / TimeoutError / OSError 走 `classify_transport_error`。 |
| `config_source.py` | `LocalJsonCloudConfigSource`：只读本地 JSON（仅非密字段 endpoint / bucket / object_prefix / page_size / timeout_seconds / credential_ref）；文件缺失回退内置隔离保留域缺省 `configured=False`；JSON 损坏 / 类型不符 / endpoint 非法 fail-closed；不读环境变量、历史配置、遗留凭据。`default_config()` 工厂与保留域常量 `example.test` 收敛本模块。 |
| `credentials.py` | `CredentialResolver` Protocol；`VaultCredentialResolver`（包装既有 `VaultService.read_secret`，fail-closed，异常不带回明文）；`ScriptedCredentialResolver`（隔离测试用脚本化解析器）。 |

### 3.2 修改模块（`src/ncm2/cloud/` 与 `src/ncm2/`）

| 文件 | 改动 |
|---|---|
| `base.py` | `CloudConfig` 增加 `configured: bool = False` 标记；内置隔离缺省为 `False`，不视为真实可用后端。 |
| `read_service.py` | 构造函数新增 `config_source`、`credential_resolver`；配置取值链为 注入 `configs` > `config_source.load` > `default_config`；`_adapter` 未注入传输时，未 `configured` 抛 `backend_not_configured`，已配置才懒构造 `HttpReadOnlyTransport`；新增 `check_connection(backend)` 轻量只读探针（首页清单，成功返回 `{backend, reachable, objects}`，不落地、不写远端）。 |
| `context.py` | `attach_cloud_read_service` 受控装配 `LocalJsonCloudConfigSource(self.paths.root/"cloud_settings.json")` 与 `VaultCredentialResolver(vault)`（vault 未挂载时 resolver=None，引用用时 fail-closed）；装配阶段只构造客户端，不发起网络请求。 |
| `cloud/__init__.py` | 导出 `HttpReadOnlyTransport`、`LocalJsonCloudConfigSource`、`default_config`、`CredentialResolver`、`ScriptedCredentialResolver`、`VaultCredentialResolver`。 |

### 3.3 测试

| 文件 | 说明 |
|---|---|
| `tests/test_d7_e1_r2_http_readonly.py` | 本地 `ThreadingHTTPServer`（127.0.0.1 临时端口）隔离 HTTP 全链路测试，11 个用例（见 §6）。 |

## 4. 新旧调用链

### 4.1 装配链（生产形态，未发请求）

```
Ncm2Application（ui/app.py）
  └─ context.attach_cloud_read_service()
       ├─ mode_registry / policy_gate 缺失 → fail-closed（装配期）
       ├─ LocalJsonCloudConfigSource(数据目录/cloud_settings.json)
       ├─ vault_service 未挂载 → resolver=None；挂载则 VaultCredentialResolver(vault)
       └─ CloudReadService(gate, registry, config_source=…, credential_resolver=…)
            └─ PolicyCloudReadAuthorizer(gate, registry)   # 授权前置，缺闸门/注册表 fail-closed
```

### 4.2 单次只读调用链（显式触发才发请求）

```
CloudReadService.list_remote / head_object / check_connection
  └─ _adapter(backend)
       ├─ require_not_paused(config)                       # S4 暂停守卫
       ├─ 配置：注入 configs > config_source > 内置隔离缺省
       ├─ 注入传输优先；未注入且 config.configured=False → backend_not_configured（不触网）
       └─ 已配置 → HttpReadOnlyTransport(config, credential_resolver)
            └─ CloudreveAdapter / S3CompatAdapter(config, transport, authorizer)
                 └─ 远端读取方法
                      ├─ authorizer.check_read()            # 授权前置；拒绝不触达传输
                      ├─ transport.request(GET/HEAD)       # 白名单；拒绝非 GET/HEAD 与请求体
                      ├─ 凭据：resolver.read(credential_ref) → Authorization: Bearer <secret>
                      ├─ classify_http_status / classify_transport_error
                      └─ 解析纯函数 → RemoteObject / Page
```

### 4.3 对账链（只读，不回写）

```
CloudReadService.reconcile(backend=…, db=…)
  └─ collect_local_inventory(db)                       # 只读 book_files ⨝ books
       └─ ReconcileEngine(adapter).reconcile(local_items, prefix)
            ├─ _fetch_remote：分页全量拉取（GET/HEAD）
            ├─ _compare：路径对齐 → 多对象冲突 / _match_one
            └─ 远端读取失败 → REMOTE_READ_FAILED，整批 incomplete；AccessDenied 向上抛出
```

## 5. GET / HEAD 只读约束（代码与证据）

代码落点：`src/ncm2/cloud/http_transport.py`。

- 方法白名单：`ALLOWED_METHODS = frozenset({"GET", "HEAD"})`；`request()` 首步归一化方法，不在白名单即抛 `CloudRequestFailedError(kind="unsupported_method")`。
- 非空请求体：`body is not None` 即抛 `CloudRequestFailedError(kind="body_not_allowed")`；`Request(..., data=None)`，GET/HEAD 不带体。
- 传输层不暴露任何上传 / 删除 / 覆盖 / 移动 / 复制方法；适配器侧亦无写方法。
- 重定向守卫：`_HostLockedRedirectHandler` 比对 `urlparse(newurl).netloc` 与配置 endpoint netloc，不一致抛 `CloudRequestFailedError(kind="redirect_blocked")`。
- 凭据不落盘：配置仅持 `credential_ref`；明文由解析器即时取用，不进入传输实例字段、配置字段、endpoint、异常消息或响应快照。

测试证据（隔离 HTTP）：`test_http_transport_rejects_write_method_and_body` 断言 POST 被拒（`unsupported_method`）、带体 GET 被拒（`body_not_allowed`）；`test_http_redirect_to_other_host_blocked` 断言跳未授权主机抛 `redirect_blocked`；`test_http_bearer_from_resolver_not_in_config` 断言 Bearer 取自解析器且明文不在配置字段。

## 6. 隔离 HTTP 测试结果

测试文件：`tests/test_d7_e1_r2_http_readonly.py`，本地隔离服务器 `127.0.0.1:<临时端口>`，不连真实云端。

| # | 用例 | 验证点 |
|---|---|---|
| 1 | `test_http_cloudreve_list_head_and_reconcile` | Cloudreve 列表 / 元数据 / 对账全链路；对账 MATCHED；记录全为 GET |
| 2 | `test_http_s3_list_parse` | S3 ListObjectsV2 XML 解析走真实 HTTP；两条目；记录全为 GET |
| 3 | `test_http_transport_rejects_write_method_and_body` | POST 与非空体拒绝；白名单仅 GET/HEAD |
| 4 | `test_http_status_classification_distinct` | 404→NotFound，403→AccessDenied，429→RateLimited，严格区分 |
| 5 | `test_http_connection_refused_is_not_notfound` | 连接被拒归请求失败，不误判远端不存在 |
| 6 | `test_http_timeout_is_not_notfound` | 超时归 TimeoutError，不误判远端不存在 |
| 7 | `test_http_bearer_from_resolver_not_in_config` | 凭据经解析器置 Bearer；明文不进配置 |
| 8 | `test_http_redirect_to_other_host_blocked` | 跨主机重定向拒绝 |
| 9 | `test_unconfigured_backend_fails_closed` | 未配置后端装配后调用 `backend_not_configured`，不触网 |
| 10 | `test_check_connection_probe_readonly` | 连接检查探针只读，返回可达标记，记录全为 GET |
| 11 | `test_http_remote_failure_not_remote_missing` | 500 记 REMOTE_READ_FAILED / incomplete，不记 REMOTE_MISSING |

结果：**11 passed / 0 failed**（隔离 HTTP，6.56s）。

## 7. 测试口径与三档结果

口径区分：**隔离 HTTP 测试**（本批新增，本地临时端口）／**mock 回归**（既有内存替身测试，保留通过）／**真实后端验收**（本轮未做，挂账事项见 §9）。

| 范围 | 结果 | 说明 |
|---|---|---|
| E1 定向（cloud 既有三文件 + 本批 R2 HTTP 文件） | 53 passed / 0 failed（13.33s） | 既有 reconcile / assembly / f3 隔离链 + R2 隔离 HTTP |
| 相关回归（D 链 + 授权 / 审计 / 确认 / 模式切换 / 上下文 + cloud） | 365 passed / 0 skipped / 0 failed（81.77s） | 选定子集；skipped 用例不在该选择内 |
| 全量回归 | 2349 passed / 4 skipped / 0 failed（710.58s） | 较基线 2338 +11（本批新增）；4 skipped 为既有 Windows 专用用例 |

> 全量 +11 与本批新增 11 个隔离 HTTP 用例一致；既有 mock 回归全部保留通过，无回归。

## 8. E1 依赖满足情况（落地后复核）

| 依赖 | 现状 | 判定 |
|---|---|---|
| D 权限闸门 PolicyGate / ModeRegistry | 授权前置 `CLOUD_READ`，HOME 放行、OFFICE 受控；动作不可伪造为写 | 可复用，未改 D 链 |
| 生产写门禁 / 审计 / 确认 | E1 只读不占写授权；E2/E3/E4 写链路门禁保持关闭，未向 UI 暴露写入口 | 可复用，门禁未解除 |
| 02 台账本地只读模型 | `collect_local_inventory` 只读 `book_files ⨝ books`，不回扫文件系统 | 可复用 |
| 07 版本身份 | E1 比对仍按路径 + SHA-256 + size；版本快照未纳入本批比对 | 部分满足，不阻塞 E1 只读 |
| 云端配置 / 凭据 / 传输注入 | 本地受控 JSON 配置源 + 凭据引用解析 + 懒构造只读 HTTP 传输已贯通到隔离服务器 | 隔离链路已满足；真实后端取值见 §9 |

## 9. 尚未完成的真实后端联调事项（挂账，不在本批关闭）

1. **S3 SigV4 签名**：当前 S3 适配器走匿名 GET/HEAD，未实现 AWS SigV4 鉴权头；真实 S3 兼容端点联调前不能宣称可用。
2. **真实 Cloudreve 端点 / 字段 / 鉴权头联调**：目录列表、文件元数据字段、鉴权头格式需对真实后端核对。
3. **真实 Vault 解锁凭据**：生产 `VaultCredentialResolver` 依赖 Vault 解锁会话；未在真实解锁态下联调。
4. **真实网络连通验收**：隔离 HTTP 仅证明本地链路成立；真实云端连通、超时、分页、权限与限流行为待单独准入验收。
5. 缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持生效，不发起任何请求。

## 10. 风险与保留的安全限制

- **协议未联调**：两端点解析纯函数与本地隔离服务器已贯通，不代表线上字段 / 鉴权头匹配。
- **哈希强度受限**：远端多为 ETag / 大小，缺 SHA-256；弱校验不得冒充内容级强校验。
- **失败误判纪律**：网络失败 / 超时 / 限流 / 权限 / 畸形响应必须保持不归为远端缺失；本批测试已覆盖该口径。
- **单人本地使用边界**：未新增多用户、多租户、跨机器协作、分布式一致性体系；未为理论边缘风险追加额外批次。

继续维持的安全边界：

- 不连接 N1 正式库、正式资料目录或真实云端；不使用真实账号凭据。
- 不执行上传、下载落盘、删除、覆盖、移动、复制、迁移、清理或对账写回；缤纷 S3 既有对象原样保留。
- 不解除生产写门禁；不启动 E2 / E3 / E4；不降低 D 链授权、审计、锁定、PathGuard、fail-closed 要求。
- 未改 `grant_service.py`、`issuer.py`、`confirm_service.py`、D-α 至 D-δ 生产实现；未改 HMAC、SigningMaterial、SigningKeySet、轮换模型、DPAPI、Secret Service、Keychain。

## 11. 未触碰文件（范围纪律）

- 未改 `grant_service.py`、`issuer.py`、`confirm_service.py`。
- 未改 D-α 至 D-δ 生产实现；未改授权 / 审计 / 确认 / 锁定 / PathGuard / fail-closed 机制。
- 未重做 HMAC、DPAPI、Secret Service、Keychain 或轮换模型。
- 未改 E2/E3/E4 上传 / 删除 / 清理编排与其隔离 mock 传输。

## 12. 下一步

本批隔离 HTTP 链路已贯通；真实后端联调与真实凭据使用须单独准入。本轮停止施工，等待 ChatGPT 独立复核。

# NCM2.0 E1 云端只读适配落地 · R3 凭据与协议边界定向修正

> 本批为 **R3 定向修正**：针对 E1 R2 独立复核指出的两个凭据安全边界问题收口，不重构 E1、不改变 D 链、不增加复杂安全架构。隔离 HTTP / 单元反例测试通过不代表真实后端验收完成。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 开工基线 HEAD | `a9e884a57a13a7242861b15ce6045397ece1f2b5`（E1 R2 Raw 指纹核验记录提交） |
| 远端 `origin/main` | `a9e884a57a13a7242861b15ce6045397ece1f2b5`（逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；SQLite 3.49.1；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen` |

## 2. 复核发现与修正目标

R2 独立复核指出两个边界缺口：

1. **协议降级风险**：重定向守卫只比对 netloc，未比对 scheme；HTTPS 可能被引导降级到 HTTP；非回环明文 HTTP 未被拦截，存在 Bearer 凭据链路泄露风险。
2. **凭据来源控制不足**：`credential_ref` 非空时，解析器返回空串 / None / 空白被静默放过；调用者传入的 `Authorization` 可能被继承保留；解析器异常未在传输层 fail-closed。

## 3. 修复内容

### 3.1 协议与主机重定向守卫（`http_transport.py`）

- `_HostLockedRedirectHandler` 由只校验 netloc 改为同时校验 **netloc + scheme**；目标协议与配置 endpoint 不一致即拒绝（`redirect_blocked`）。
- **HTTPS→HTTP 同主机降级**被明确拒绝；跨主机、改协议一并拒绝。
- 放行仅保留给：同协议、同 netloc 的重定向。

### 3.2 非回环明文 HTTP 拦截（`http_transport.py` + `config_source.py` + `base.py`）

- 传输构造时：endpoint 为 `http` 且主机非回环 → `non_loopback_http_blocked`，拒绝装配只读传输。
- 配置源解析时：非回环 `http` endpoint → `invalid_endpoint`，fail-closed 不放宽为可用后端。
- 新增 `base.endpoint_is_loopback` / `is_loopback_host` 纯函数：回环判定覆盖 `localhost`、`::1`、`127.0.0.0/8`；解析失败按非回环处理（fail-closed）。
- **本地隔离 HTTP 测试端点（127.0.0.1 / localhost）仍放行 HTTP**，不影响隔离链路。

### 3.3 凭据来源强制（`http_transport.py`）

- 构造请求头时先剥除调用者传入的 `Authorization`，**凭据只能由受控解析器产生**。
- `credential_ref` 为空：不设置 Authorization，也不继承外部伪造头。
- `credential_ref` 非空：
  - 解析器未装配 → `credential_resolver_missing`；
  - 解析器抛异常 → 传输层兜底 fail-closed 为 `credential_unavailable`，原始异常消息不回传；
  - 返回 `None` / 空串 / 空白 → `credential_invalid`，不降级为匿名请求；
  - 有效凭据才置 `Authorization: Bearer <secret>`，明文不进异常消息、配置字段或日志。

## 4. 源码变更清单

修改：

| 文件 | 改动 |
|---|---|
| `src/ncm2/cloud/base.py` | 新增回环判定纯函数 `is_loopback_host` / `endpoint_is_loopback`；`urlparse` 引入 |
| `src/ncm2/cloud/config_source.py` | 配置源校验拒绝非回环明文 HTTP（`invalid_endpoint`） |
| `src/ncm2/cloud/http_transport.py` | 协议 + 主机重定向守卫；非回环 HTTP 构造拦截；凭据来源强制与解析器异常兜底 |

新增：

| 文件 | 说明 |
|---|---|
| `tests/test_d7_e1_r3_credential_scheme.py` | 14 例协议降级 / 非回环 HTTP / 凭据来源反例测试 |

未触碰：`grant_service.py`、`issuer.py`、`confirm_service.py`、D-α 至 D-δ 生产实现；HMAC、DPAPI、Secret Service、Keychain、轮换模型；E2/E3/E4 编排与其隔离 mock 传输。

## 5. 反例测试与三档结果

### 5.1 R3 反例覆盖（隔离 HTTP / 单元级，14 例）

- HTTPS→HTTP 同主机降级拒绝；跨主机重定向拒绝；同协议同主机放行；
- 非回环 HTTP 传输构造拒绝；配置源非回环 HTTP 拒绝；回环 HTTP 构造放行；
- 空串 / None / 空白凭据拒绝（`credential_invalid`）；解析器异常拒绝（`credential_unavailable`）；解析器缺失拒绝（`credential_resolver_missing`）；
- ref 为空时伪造 Authorization 被剥除；ref 非空时伪造头被解析器真凭据覆盖；
- 凭据明文不出现在异常消息与配置字段。

### 5.2 测试口径

**隔离 HTTP / 单元反例**（本批）≠ **既有 mock 回归**（内存替身）≠ **真实后端验收**（未做）。

| 范围 | 结果 |
|---|---|
| E1 定向（cloud 五文件：reconcile / R1 装配 / f3 隔离链 / R2 HTTP / R3 凭据协议） | 67 passed / 0 failed（15.69s） |
| 相关回归（D 链 + 授权 / 审计 / 确认 / 上下文 + cloud） | 379 passed / 0 skipped / 0 failed（54.77s） |
| 全量回归 | 2363 passed / 4 skipped / 0 failed（330.01s） |

> 全量较 R2 基线 2349 +14，与本批新增 14 例一致；4 skipped 为既有 Windows 专用用例，未变。

## 6. 保留的既有行为（未改动）

- GET/HEAD 白名单不变；非空请求体继续拒绝；
- Cloudreve / S3 现有解析逻辑不重做；
- `CloudTransport → 适配器 → CloudReadService → ReconcileEngine` 链路保持；
- 装配阶段不发请求；未配置后端继续 fail-closed；
- `CLOUD_READ` 授权与 S4 暂停守卫不变。

## 7. 挂账真实联调（不在本批关闭）

- S3 SigV4 签名未实现；真实 Cloudreve 端点 / 字段 / 鉴权头未联调；真实 Vault 解锁凭据未联调；真实网络连通 / 超时 / 分页 / 权限 / 限流待单独准入验收。
- Windows DPAPI 实机验收；Linux Secret Service happy path；macOS Keychain 未实现；Windows D-WIN C1–C4；UV-10 生产权威授权来源；跨机器 / 多端同步、网络分区一致性、悬挂 issued 回收、跨进程模式状态实时刷新——继续挂账。

## 8. 安全边界维持

- 不连接小蓝真实账号、不使用真实凭据、不连接缤纷 S3；既有对象原样保留。
- 不执行上传、下载落盘、删除、覆盖、迁移或清理；不启动 E2/E3/E4；不解除生产写门禁。
- 不降低 D 链授权、审计、锁定、PathGuard、fail-closed 要求。

## 9. 下一步

本批定向修正完成，隔离 HTTP 链路复验通过。真实后端联调与真实凭据使用须单独准入。本轮停止施工，等待 ChatGPT 独立复核。

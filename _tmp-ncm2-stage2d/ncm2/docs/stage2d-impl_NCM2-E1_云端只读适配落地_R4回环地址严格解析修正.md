# NCM2.0 E1 云端只读适配落地 · R4 回环地址严格解析修正

> 本批为 **R4 单点修正**：收口 R3 独立复核指出的回环地址字符串前缀匹配缺陷。不重构 HTTP 传输，不修改其他安全架构。隔离单元反例通过不代表真实后端验收完成。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 开工基线 HEAD | `58c09cb088e66cf8aa6a9fdcc6d6b402c5ee53fb`（E1 R3 Raw 指纹核验记录提交） |
| 远端 `origin/main` | `58c09cb088e66cf8aa6a9fdcc6d6b402c5ee53fb`（逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；SQLite 3.49.1；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen` |

## 2. 复核发现的缺陷

R3 的 `is_loopback_host` 用字符串前缀判断：`host in 名字集 or host.startswith("127.")`。该前缀匹配会把形如 `127.attacker.example` 的非回环域名误判为本机回环，从而绕过非回环明文 HTTP 拦截。

## 3. 修复内容（`base.py`）

- 引入标准库 `ipaddress`：IP 字面量经 `ipaddress.ip_address(host).is_loopback` 严格解析判定，IPv4 / IPv6 同口径。
- `127.0.0.0/8` 合法地址（含 `127.255.255.254`）与 `::1` 正确识别为回环。
- `localhost` / `ip6-localhost` 仅按名字**精确匹配**豁免；不以开头、前缀或别名变体放行。
- 无法解析为 IP 的名称、非法 IP 字面量、外部域名一律不视为回环；不做 DNS 解析。
- 旧前缀匹配 `startswith("127.")` 已移除。

## 4. 源码变更清单

修改：

| 文件 | 改动 |
|---|---|
| `src/ncm2/cloud/base.py` | `is_loopback_host` 改用 `ipaddress` 严格解析；名字豁免改为精确匹配；移除 `127.` 前缀匹配 |

新增：

| 文件 | 说明 |
|---|---|
| `tests/test_d7_e1_r4_loopback_host.py` | 20 例回环判定纯函数 + 传输构造边界反例 |

未触碰：`grant_service.py`、`issuer.py`、`confirm_service.py`、D-α 至 D-δ 生产实现；HMAC、DPAPI、Secret Service、Keychain、轮换模型；E2/E3/E4 编排与其隔离 mock 传输；R3 的 14 个反例测试全部保留。

## 5. 反例覆盖与测试结果

### 5.1 R4 反例（20 例）

放行（本地回环 HTTP）：`127.0.0.1`、`127.255.255.254`、`::1`、`localhost`。

拒绝（非回环，构造即 `non_loopback_http_blocked`）：`127.attacker.example`、`localhost.attacker.example`、`cloud.example.com`、`999.1.1.1`（非法 IP）；纯函数层另覆盖 `127.0.0.1.x`、`10.0.0.1`、`0.0.0.0`、空串。

### 5.2 测试口径

**隔离单元反例**（本批）≠ **既有 mock 回归**（内存替身）≠ **真实后端验收**（未做）。

| 范围 | 结果 |
|---|---|
| E1 定向（cloud 六文件） | 87 passed / 0 failed（17.92s） |
| 相关回归（D 链 + 授权 / 审计 / 确认 / 上下文 + cloud） | 399 passed / 0 skipped / 0 failed（80.70s） |
| 全量回归 | 2383 passed / 4 skipped / 0 failed（533.47s） |

> 全量较 R3 基线增量为 R4 新增用例；4 skipped 为既有 Windows 专用用例，未变。

## 6. 保持不变的既有行为

- GET/HEAD 白名单；非空请求体拒绝；
- HTTPS 重定向协议与主机守卫；凭据解析器强制来源；
- `credential_ref` 空值与异常 fail-closed；小蓝 S4 暂停守卫；`CLOUD_READ` 授权；
- E2/E3/E4 后置状态；装配阶段不发请求；未配置后端 fail-closed。

## 7. 挂账真实联调与安全边界

- 挂账：S3 SigV4 签名；真实 Cloudreve 端点 / 字段 / 鉴权头；真实 Vault 解锁凭据；真实网络连通验收；Windows DPAPI / Linux Secret Service / macOS Keychain / D-WIN 实机验收；UV-10 及跨机器一致性等事项继续挂账。
- 未连真实云端、未使用真实凭据、未执行任何写操作；缤纷 S3 暂停、小蓝 S4 守卫生效；生产写门禁未解除。

## 8. 下一步

本批单点修正完成，隔离反例复验通过。真实后端联调与真实凭据使用须单独准入。本轮停止施工，等待 ChatGPT 独立复核。

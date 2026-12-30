# NCM2.0 E2 上传补缺 · R1 覆盖前远端身份降级绕过修复

> 本批为 **R1 单点定向修正**：收口独立复核指出的覆盖前远端身份信息降级导致校验绕过缺陷。不重新设计 E2，不扩大施工范围，不追加无关安全改造。隔离单元反例通过不代表真实后端验收完成。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 开工基线 HEAD | `390db232dbb1824708eedeb9a11b00e0c7db3280`（E2 隔离闭环 Raw 留证提交） |
| 基线功能提交 | `a89ea628e64f914c9da074ead401a044e77a33bb`（E2 隔离闭环功能提交） |
| 远端 `origin/main` | `390db232dbb1824708eedeb9a11b00e0c7db3280`（逐位一致） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| N2 源码根 | `_tmp-ncm2-stage2d/ncm2/src/ncm2/`；测试根 `_tmp-ncm2-stage2d/ncm2/tests/` |
| 运行环境 | vm Linux；Python 3.12.11；pytest 9.2.0；SQLite 3.49.1；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen` |

## 2. 复核发现的缺陷

`cloud/upload_service.py` 的 `_same_precheck_identity()` 仅在新旧字段**同时非空**时比较指纹、大小、ETag：

- 指纹：`if remote.has_sha256(): if row.remote_fingerprint and remote.fingerprint and ...` —— 预检已取得 SHA256/ETag，执行前 HEAD 返回缺失的指纹或 ETag 时，整段比较被跳过；
- 大小：`row.remote_size is not None and remote.size is not None and ...` —— 预检有大小、执行前大小缺失即不比较；
- ETag：`row.remote_etag and remote.etag and ...` —— 预检有 ETag、执行前消失即不比较；
- 指纹算法未参与比较；
- `identity_confidence` 变为 `uncertain` 未在执行前复核拦截。

结果：字段降级被解释成"无法比较，因此一致"，可能在远端身份已降级 / 漂移时仍判定一致并继续覆盖。

## 3. 修复内容

### 3.1 身份复核改为 fail-closed 字段降级口径（`_same_precheck_identity`）

对**预检时已经取得**的身份字段，执行前复核对应字段缺失 / 变化 / 算法变化，一律判定身份变化：

- **指纹**：预检非空 → 执行前必须非空；取值（小写归一）不一致即变化。
- **指纹算法**：预检非空 → 执行前必须非空且与预检一致；算法发生变化即变化。
- **大小**：预检非 `None` → 执行前不得缺失（`None`）；取值不一致即变化。
- **ETag**：预检非空 → 执行前必须非空；取值（小写归一）不一致即变化。
- 预检未取得的字段不要求执行前一定具备；不把字段缺失解释成"无法比较，因此一致"。

### 3.2 置信度 uncertain 阻断（`_authorize_overwrite`）

执行前复核时远端对象 `identity_confidence == "uncertain"`，直接 `identity_changed` 阻断；该检查与身份字段复核均位于**覆盖确认凭证取得与消费之前**。

### 3.3 阻断后果（既有口径，保持不变）

任一身份降级或漂移：

- `error_kind = identity_changed`；
- 不消费覆盖确认凭证；
- 不调用 `put_object`；
- 不自动重新确认或自动覆盖；
- 保留任务与必要审计留痕，等待人工重新预检和确认。

## 4. 源码变更清单

### 4.1 修改

| 文件 | 改动 |
|---|---|
| `src/ncm2/cloud/upload_service.py` | `_same_precheck_identity` 改为 fail-closed 字段降级口径（指纹 / 算法 / 大小 / ETag 缺失或变化即不一致）；`_authorize_overwrite` 新增 `uncertain` 置信度阻断，位于凭证消费之前 |

### 4.2 新增测试

| 文件 | 说明 |
|---|---|
| `tests/test_d7_e2_r2_overwrite_scheduler.py` | 追加 5 例 R1 身份降级反例（指纹消失 / ETag 消失 / 算法变化 / 大小消失 / 置信度 uncertain），每例断言零 put、确认凭证未消费 |

### 4.3 未触碰

- `grant_service.py`、`issuer.py`、`confirm_service.py` 既有生产实现；D-α 至 D-δ 授权 / 审计 / 锁定 / PathGuard / fail-closed 机制；
- E3 删除链路既有保护、E4 台账治理与 Vault；E1 只读隔离层；既有 mock 回归测试；
- 未新增断点续传、分片、通道路由或其他 E2 后续能力。

## 5. 反例覆盖与测试结果

### 5.1 R1 新增 5 例（`test_d7_e2_r2_overwrite_scheduler.py`）

| # | 用例 | 降级场景 | 断言 |
|---|---|---|---|
| 1 | `test_r1_fingerprint_disappears_blocks_overwrite` | 预检有 SHA256，执行前指纹消失 | `identity_changed`，零 put，凭证未消费 |
| 2 | `test_r1_etag_disappears_blocks_overwrite` | 预检有 ETag，执行前 ETag 消失 | `identity_changed`，零 put，凭证未消费 |
| 3 | `test_r1_fingerprint_algorithm_change_blocks_overwrite` | 算法 `sha256` → `etag` | `identity_changed`，零 put，凭证未消费 |
| 4 | `test_r1_size_disappears_blocks_overwrite` | 预检有大小，执行前大小缺失 | `identity_changed`，零 put，凭证未消费 |
| 5 | `test_r1_confidence_uncertain_blocks_overwrite` | 置信度 `high` → `uncertain` | `identity_changed`，零 put，凭证未消费 |

凭证未消费判定：直查 `confirm_credentials` 行，`status == "issued"` 且 `uses_remaining == 1`。

既有正常一致（`test_overwrite_success_consumes_credential`）与真实身份变化（`test_overwrite_remote_drift_before_execute_blocks_zero_put`）用例继续通过。

### 5.2 测试口径

**隔离单元 / 内存替身测试**（本批）≠ **既有 mock 回归**（内存替身）≠ **真实后端验收**（未做）。Linux 隔离环境测试不代替 Windows / NTFS 实机验收。

| 范围 | 结果 |
|---|---|
| E2 定向（既有 26 + 闭环 12 + f3 隔离链 4 + R1 新增 5） | 47 passed / 0 failed（13.00s） |
| 相关回归（D 链 + 授权 / 审计 / 确认 / 上下文 + cloud + 任务调度） | 565 passed / 2 skipped / 0 failed（94.16s） |
| 全量回归 | 2400 passed / 4 skipped / 0 failed（346.91s） |

> 全量较 E2 闭环基线 2395 +5，与本批新增 5 例一致；4 skipped 为既有 Windows 专用用例，未变。

### 5.3 全量回归结果

全量 2400 passed / 4 skipped / 0 failed（346.91s）；4 skipped 为既有 Windows 专用用例。Linux 隔离环境测试不代替 Windows / NTFS 实机验收。

## 6. 保持不变的既有行为

- GET/HEAD 只读约束（E1）；非空请求体拒绝；HTTPS 重定向协议 / 主机守卫；凭据强制来源；回环严格解析；
- `CLOUD_UPLOAD` 授权闸门、`once` / `max_uses=1`、版本身份执行前复核、审计两维分离；
- 普通新增不发覆盖凭证；覆盖语境仅放行 `CLOUD_UPLOAD`；既有删除链路保护；E3/E4 后置状态；
- 装配阶段不发请求；未配置后端 fail-closed；小蓝 S4 暂停守卫；缤纷 S3 继续暂停。

## 7. 挂账真实联调与安全边界

- 挂账：真实 Cloudreve v4 / WebDAV / S3 上传协议、SigV4、分片 / 断点续传、真实 Vault 与凭据解析、真实网络错误分类、真实远端哈希能力、平台实机（Windows DPAPI / Linux Secret Service / macOS Keychain / D-WIN）验收继续挂账。
- 未连 N1 正式库 / 正式资料目录；未连小蓝真实账号；未使用真实云端凭据；未连接缤纷 S3。
- 未执行真实上传 / 下载落盘 / 覆盖 / 删除 / 移动 / 复制 / 迁移 / 清理；生产写门禁未解除；未启动 E3/E4。

## 8. 下一步

本批单点修正完成，隔离反例复验通过。真实后端联调与真实凭据使用须单独准入。本轮停止施工，等待 ChatGPT 独立复核。

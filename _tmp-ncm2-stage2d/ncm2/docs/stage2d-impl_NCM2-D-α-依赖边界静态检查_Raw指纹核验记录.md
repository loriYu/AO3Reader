# NCM2 批次 D-α · 模块依赖边界静态检查 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `974e7417234b3b1f898bde0f85350c427bf19763`（= `origin/main`，D 批次只读盘点 Raw 留证提交）
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`ec7e884707c41bec1bf8e54a5b4eeafd1f20c5a9`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：下列 4 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`ec7e884`），无未推送差异。

## 生产源码（提交 `ec7e884`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/dependency_boundary.py` | 200 | 8625 | 8625 | 8625 | `d5ef131a74b2` | OK |

## 测试文件（提交 `ec7e884`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_d_alpha_dependency_boundary.py` | 200 | 6868 | 6868 | 6868 | `7ab2d031a7a9` | OK |

## 台账文档（提交 `ec7e884`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-D-α-依赖边界静态检查_交付说明.md` | 200 | 7524 | 7524 | 7524 | `372cdf8a37ca` | OK |
| `docs/stage2d-impl_NCM2-D-α-依赖边界静态检查_测试记录.txt` | 200 | 4259 | 4259 | 4259 | `6c433329cfc3` | OK |

## 改动范围留痕

- 新增 AST 静态扫描器：业务消费层禁止直禁四个受保护目标（`LocalFileGateway` / `ArchiveStorage` / `MetadataGateway` / `ProtectedAdapter`）；覆盖 `import` / `from` / 别名 / 相对导入；违规报告含文件路径、行号、导入模块与目标类名。
- 复用 `entry.py` 既有契约方向，不另造平行规则；豁免 `security`（装配层）/ `core`（适配器与只读支撑实现）/ `db`（数据访问层），理由见交付说明 §四；`HashService` / `PathGuard` / `BackupStorage` 等只读支撑件不在禁止集内。
- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed；既有攻击链 / 绕过 / 适配器拒绝用例无退化。
- 未改授权模型、许可、执行入口、适配器实现、UI、Schema 与配置；TASK/TTL、多次 / 多对象授权、跨进程能力未扩展；D-β 撤销 / 变更事件订阅、D-γ UI 切换与例外入口、D-δ 生产权威上下文与执行层重验均未启动。
- 未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / MOBI / PDF / AZW 等格式保持 unsupported。

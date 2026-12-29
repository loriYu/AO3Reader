# NCM2 批次 D-δ · 生产权威上下文来源与执行前重验闭环 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `d807961d631a922a571e891aa985a4a7749e3965`（= `origin/main`，D-γ R1 Raw 留证提交）；D-γ R1 功能提交 `627559fc27db050660517666d8ec3836f4b50244`
- N1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`e38edd8984b7cb06ab3b50bb53405dd888a0d3ca`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show HEAD:<tracked>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 远端跟踪路径前缀：`_tmp-ncm2-stage2d/ncm2/`（下表“文件”列为项目内相对路径，Raw URL 实际带此前缀）。
- 结论：下列 9 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`e38edd8`），无未推送差异。

## 生产源码（提交 `e38edd8`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/entry_point.py` | 200 | 63099 | 63099 | 63099 | `117f08fe149c` | OK |
| `src/ncm2/security/mode_state_store.py` | 200 | 3570 | 3570 | 3570 | `66b1e7fd127c` | OK |
| `src/ncm2/security/authoritative_source.py` | 200 | 3554 | 3554 | 3554 | `588f843f3138` | OK |

## 测试文件（提交 `e38edd8`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_d_delta_authoritative_context.py` | 200 | 12480 | 12480 | 12480 | `398c6165cb7b` | OK |

## 台账文档（提交 `e38edd8`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-D-δ_生产权威上下文与执行前重验闭环_交付说明.md` | 200 | 6514 | 6514 | 6514 | `86801c7b2da8` | OK |
| `docs/stage2d-impl_NCM2-D-δ_生产权威上下文与执行前重验闭环_测试记录.txt` | 200 | 6422 | 6422 | 6422 | `772a6fc367bd` | OK |
| `docs/stage2d-impl_NCM2-D-δ_生产权威上下文与执行前重验闭环_Linux定向_result.txt` | 200 | 99 | 99 | 99 | `411fca56bee8` | OK |
| `docs/stage2d-impl_NCM2-D-δ_生产权威上下文与执行前重验闭环_相关回归_result.txt` | 200 | 421 | 421 | 421 | `4f661bd986cc` | OK |
| `docs/stage2d-impl_NCM2-D-δ_生产权威上下文与执行前重验闭环_全量回归.txt` | 200 | 4387 | 4387 | 4387 | `db899b1c64f8` | OK |

## 改动范围留痕

- 新增 `authoritative_source.py`：`PersistedModeState`、共享 `validate_authoritative_state` 严格校验、`ModeSource` Protocol；非法模式 / 等级 / 代际 fail-closed 抛不可用错误，不静默降级。
- `mode_state_store.py` 校验委托到共享模块，对外名与单行主键口径不变；`entry_point.py` 在三处资格登记临界区重读 fresh 权威快照，代际 / 模式 / 等级任一漂移即判旧快照失效拒绝，临界区按 fresh 快照重做 covers 覆盖复核、确认闸门与授权二次核验占用。
- 未改 D-α AST 依赖边界扫描器、D-β `ContextEventBus` 既有事件语义；未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前锁 / ONCE / HMAC / 授权状态机 / 许可签发消费撤销。
- 未放宽 fail-closed；未扩展 TASK/TTL、多次 / 多对象授权、跨进程能力；未连 N1 正式库、正式资料目录或真实云端；未执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理；缤纷 S3 继续暂停；未启动 E1–E4。
- 残余边界据实记录：真实设备 / 系统 / 受控标识外部来源端到端可信链未接通（挂账① / UV-10 本地段之外）；UV-7 跨进程 / 跨机器并发线性化未解决；Windows C1–C4 未在实机实测。

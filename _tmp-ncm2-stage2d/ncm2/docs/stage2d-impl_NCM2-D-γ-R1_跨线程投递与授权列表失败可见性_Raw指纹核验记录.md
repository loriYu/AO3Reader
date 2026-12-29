# NCM2 批次 D-γ R1 · 跨线程投递与授权列表失败可见性修复 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `da2cd46accc7ff435ae4a2433505391b7bf7e767`（= `origin/main`，D-γ Raw 留证提交）；D-γ 功能提交 `837ffa2c0031569ac5ed885d3d7842de1359114a`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`627559fc27db050660517666d8ec3836f4b50244`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 结论：下列 7 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`627559f`），无未推送差异。

## 生产源码（提交 `627559f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/ui/pages/security_status_page.py` | 200 | 13199 | 13199 | 13199 | `0ca423bcb678` | OK |

## 测试文件（提交 `627559f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_d_gamma_security_status_ui.py` | 200 | 16506 | 16506 | 16506 | `eb45a5be92e8` | OK |

## 台账文档（提交 `627559f`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-D-γ-R1_跨线程投递与授权列表失败可见性_交付说明.md` | 200 | 4127 | 4127 | 4127 | `20fe0b1e4f02` | OK |
| `docs/stage2d-impl_NCM2-D-γ-R1_跨线程投递与授权列表失败可见性_测试记录.txt` | 200 | 5038 | 5038 | 5038 | `de30df958a28` | OK |
| `docs/stage2d-impl_NCM2-D-γ-R1_跨线程投递与授权列表失败可见性_全量回归.txt` | 200 | 4387 | 4387 | 4387 | `8cae7c1d5661` | OK |
| `docs/stage2d-impl_NCM2-D-γ-R1_跨线程投递与授权列表失败可见性_Linux定向_result.txt` | 200 | 99 | 99 | 99 | `7e6702cbb5c1` | OK |
| `docs/stage2d-impl_NCM2-D-γ-R1_跨线程投递与授权列表失败可见性_相关回归_result.txt` | 200 | 261 | 261 | 261 | `edd3120c8f30` | OK |

## 改动范围留痕

- 事件回调不再直接操作 Qt 控件，经 Qt 队列信号把刷新请求投递到 GUI 线程；GUI 槽位重读 `ModeRegistry.snapshot()` 与 `GrantService.list_grants()`；保留 `mode_version` 旧代际过滤，撤销事件 `version=0` 不参与模式代际比较；关闭标记阻止排队刷新访问已销毁控件。
- 授权列表新增独立状态提示：空列表 / 读取失败 / 恢复成功三态明确区分；拒绝原因自由文本经既有 `PresentationController.error_text` 脱敏，未新增平行脱敏机制；敏感字段白名单保持不变。
- 未改 D-α AST 依赖边界扫描器、D-β `ContextEventBus` 既有事件语义；未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前锁 / ONCE / HMAC / 授权状态机 / 生产权威来源与执行层重验。
- 未放宽 fail-closed；未扩展 TASK/TTL、多次 / 多对象授权、跨进程能力；未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；未授予 E1–E4 许可；D-δ 未启动。

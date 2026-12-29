# NCM2 批次 D-γ · 模式切换与授权交互界面 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `cbf1b22fe71bc832383eb8d6970309c631529566`（= `origin/main`，D-β Raw 留证提交）；D-β 功能提交 `b26d48dcdd8d23f4c4f62e9db9358d6628a6cfea`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`837ffa2c0031569ac5ed885d3d7842de1359114a`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求，请求头 `Cache-Control: no-cache`。
- 结论：下列 12 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`837ffa2`），无未推送差异。

## 生产源码（提交 `837ffa2`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/context.py` | 200 | 18441 | 18441 | 18441 | `ed86a7bf0384` | OK |
| `src/ncm2/security/mode_registry.py` | 200 | 8814 | 8814 | 8814 | `54f10e3476c4` | OK |
| `src/ncm2/ui/app.py` | 200 | 12366 | 12366 | 12366 | `5fc959db33b5` | OK |
| `src/ncm2/ui/main_window.py` | 200 | 25853 | 25853 | 25853 | `6519d5cf7b05` | OK |
| `src/ncm2/ui/pages/__init__.py` | 200 | 888 | 888 | 888 | `aacdfbc76aee` | OK |
| `src/ncm2/ui/pages/security_status_page.py` | 200 | 10756 | 10756 | 10756 | `e2c8716e459b` | OK |

## 测试文件（提交 `837ffa2`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_d_gamma_security_status_ui.py` | 200 | 10391 | 10391 | 10391 | `d38bcef9902b` | OK |

## 台账文档（提交 `837ffa2`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-D-γ_模式切换与授权交互界面_交付说明.md` | 200 | 7400 | 7400 | 7400 | `2bcc91cf37d3` | OK |
| `docs/stage2d-impl_NCM2-D-γ_模式切换与授权交互界面_测试记录.txt` | 200 | 5089 | 5089 | 5089 | `2647e639ac5a` | OK |
| `docs/stage2d-impl_NCM2-D-γ_模式切换与授权交互界面_全量回归.txt` | 200 | 4387 | 4387 | 4387 | `60ab7ada1676` | OK |
| `docs/stage2d-impl_NCM2-D-γ_模式切换与授权交互界面_Linux定向_result.txt` | 200 | 99 | 99 | 99 | `9e0dc030abb7` | OK |
| `docs/stage2d-impl_NCM2-D-γ_模式切换与授权交互界面_相关回归_result.txt` | 200 | 341 | 341 | 341 | `df070aa4d24d` | OK |

## 改动范围留痕

- 新增权限与模式状态页：权威状态展示、三类 D-β 事件订阅 / 取消、代际防旧覆新、保守拒绝呈现、隐私白名单、既有 `ModeSwitchService` 入口接线；页面不直连签发 / 占用 / 撤销。
- 主窗口可选接入 bus / registry / grant_service，未装配形态优雅降级、不挂导航；生产装配共享同一进程内总线实例；`context.py` / `ModeRegistry.from_store` 增加可选 bus 透传。
- 事件仅为通知，不代替执行前权威快照读取与许可复核；页面为单实例进程内 UI 视图，事件总线仍是进程内内存通道，不是跨进程 / 跨机器事件系统，也不是生产权威事件系统（UV-7 继续挂账）。
- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前锁 / ONCE 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed；既有攻击链 / 四路径绕过 / 适配器拒绝用例无退化。
- 未改授权模型、许可、执行入口、适配器实现、Schema、配置；TASK/TTL、多次 / 多对象授权、跨进程能力未扩展；D-δ 生产权威上下文与执行层重验未启动。
- 未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；未授予 E1–E4 开发或执行许可。

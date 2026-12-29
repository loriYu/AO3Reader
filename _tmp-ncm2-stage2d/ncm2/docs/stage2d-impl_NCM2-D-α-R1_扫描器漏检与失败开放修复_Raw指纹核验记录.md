# NCM2 批次 D-α-R1 · 扫描器漏检与失败开放修复 · Raw 指纹核验记录

- 开工基线：NCM2 HEAD `15d5dc485139826863837ba9a4be045080a4da4d`（= `origin/main`，D-α Raw 留证提交）；D-α 功能提交 `ec7e884707c41bec1bf8e54a5b4eeafd1f20c5a9`
- NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`
- 本批功能提交：`b5e4c4275c2fc7c8d630dbeeffb3fd1313e2e788`（main，已 push；`git fetch origin main` 后 local HEAD = origin/main）
- 核验口径：按提交后 main 分支下载 Raw，与 `git show <blob>` 导出的 Git blob 逐字节比对（HTTP 状态 / Content-Length / 实际字节 / SHA256 前 12 位）；中文路径按 RFC 3986 百分号编码请求。
- 结论：下列 4 个文件 Raw 均 HTTP 200，字节数与 SHA256 一致；本记录自身 blob 不回填核验。
- 旁证：`git fetch origin main` 后本地 HEAD blob 与 `origin/main` blob 一致（`b5e4c42`），无未推送差异。

## 生产源码（提交 `b5e4c42`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `src/ncm2/security/dependency_boundary.py` | 200 | 12533 | 12533 | 12533 | `501985358e88` | OK |

## 测试文件（提交 `b5e4c42`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `tests/test_d_alpha_dependency_boundary.py` | 200 | 12337 | 12337 | 12337 | `434db79ab089` | OK |

## 台账文档（提交 `b5e4c42`）

| 文件 | HTTP | Content-Length | blob 字节 | Raw 字节 | SHA256(前12) | 比对 |
|---|---|---|---|---|---|---|
| `docs/stage2d-impl_NCM2-D-α-R1_扫描器漏检与失败开放修复_交付说明.md` | 200 | 6497 | 6497 | 6497 | `330802ea5ecf` | OK |
| `docs/stage2d-impl_NCM2-D-α-R1_扫描器漏检与失败开放修复_测试记录.txt` | 200 | 4745 | 4745 | 4745 | `8ffd1e29e865` | OK |

## 改动范围留痕

- 类名-模块严格绑定：受保护类须与登记所属模块 FQN 同时匹配才判违规，无关模块同名符号不误报。
- 读取 / 解码 / 解析失败结构化计入 `ScanError`，fail-closed，不再返回空列表放行；`scan_tree` 汇总全部扫描错误，`assert_no_violations` 同时拦截违规与扫描错误。
- 新增父包子模块导入检测（`from ncm2.core import archive_storage / local_gateway / metadata_gateway`），覆盖别名与相对父包形式；星号导入、裸 `import 模块`、类导入、别名、相对导入识别保持不变。
- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前锁 / 单次消费 / HMAC / 装配锚点；未放宽 fail-closed；既有攻击链 / 绕过 / 适配器拒绝用例无退化。
- 未改授权模型、许可、执行入口、适配器实现、UI、Schema、配置；TASK/TTL、多次 / 多对象授权、跨进程能力未扩展；D-β 撤销 / 变更事件订阅、D-γ UI 切换与例外入口、D-δ 生产权威上下文与执行层重验均未启动。
- 未连 N1 正式库、正式资料目录或真实云端；缤纷 S3 继续暂停；RAR / 7z / EPUB / MOBI / PDF / AZW 等格式保持 unsupported。

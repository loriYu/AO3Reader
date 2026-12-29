# NCM2 批次 D-α · 模块依赖边界静态检查 · 交付说明

> 开工基线：NCM2 HEAD `974e7417234b3b1f898bde0f85350c427bf19763`（= `origin/main`，D 批次只读盘点 Raw 留证提交；`git fetch` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/` 外干净）。
> NCM1 固定对照：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（v0.4.207，快照 `_tmp-ncm1-source-audit/source/novelcloud/`）。
> 批次归属：《NCM2.0_第二阶段业务实施顺序.md》§2 批次 D 切片 D-α；只补依赖边界强制静态检查，不启动 D-β/γ/δ，不顺手扩展 TASK/TTL、多次授权或跨进程能力。

## 一、结论（证据优先）

### 1. 已确认缺口

`entry.py` 已登记契约常量 `ALLOWED_BUSINESS_DEPENDS_ON=("ProtectedEntry",)`、`FORBIDDEN_BUSINESS_DIRECT_DEPENDS_ON=("ProtectedAdapter",)`，但既有 `test_entry_contract.py` 只断言常量字符串存在，**没有扫描实际 import 关系**；全仓无 AST/import 扫描器对业务层直禁受保护适配器判失败。业务侧一旦绕过入口直接 import 适配器，既有自动化测试不会拦截。

### 2. 本批补齐（一处扫描器 + 一组测试）

- **AST 静态扫描器**：`src/ncm2/security/dependency_boundary.py`。纯 `ast` 解析，**不执行被扫描模块**；覆盖 `import a.b` 与 `from a.b import c [as d]` 两种形式，处理绝对导入、相对导入（按源文件包层级 + `level` 解析 FQN）与 `as` 别名。
- **禁止集（复用既有契约，不另造平行规则）**：

  | 类名 | 模块 FQN | 角色 |
  | --- | --- | --- |
  | `LocalFileGateway` | `ncm2.core.local_gateway` | 本地文件读写 / 删除 / 替换适配器 |
  | `ArchiveStorage` | `ncm2.core.archive_storage` | 归档暂存 / 回读 / 校验 / 安全替换适配器 |
  | `MetadataGateway` | `ncm2.core.metadata_gateway` | 隔离库元数据写适配器 |
  | `ProtectedAdapter` | `ncm2.security.entry` | 适配器契约 Protocol |

- **分层与豁免（显式范围 + 理由，不用大范围忽略掩盖违规）**：
  - 受约束业务消费层：`library / tasks / cloud / rules / ui` 及顶层 `context.py`、`config.py`；
  - 豁免 `security`（装配 / 契约层，执行入口内部装配持有适配器，方向 入口→适配器合法）；
  - 豁免 `core`（适配器与只读计算 / 路径守卫支撑实现自身）；豁免 `db`（数据访问层，不产生副作用）；
  - 测试目录在生产源码根之外，`scan_tree(src 根)` 天然不下降。
  - `HashService` / `PathGuard` / `BackupStorage` 等为只读计算或路径守卫支撑件，**不属**受保护副作用适配器，不在禁止集内。
- **违规报告**：`BoundaryViolation` 记录文件路径、行号、解析后模块、导入目标类名、`as` 别名、语句类型与理由；测试辅助 `assert_no_violations()` 存在违规即抛 `AssertionError`，逐条输出文件 / 行号 / 目标。
- **真实生产源码全量扫描零违规**：扫描器直接遍历 `src/ncm2` 真实 `.py` 文件，非人工构造字符串；当前业务层对 security 的既有导入（`ProtectedOperationEntry`、`Permit`、`GrantService`、`OperationKind`、策略 / 脱敏 / 错误等）均为允许方向，不误报。

### 3. 既有安全机制全部保留，未改动

- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed。
- 未改授权、许可、执行入口、适配器实现与既有攻击链 / 绕过 / 适配器拒绝用例；扫描器仅在 CI / 测试期做静态结构核验，不进入运行时执行路径。

## 二、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/dependency_boundary.py` | 新增：受保护适配器清单（类名→模块 FQN）、豁免层判定、绝对 / 相对 / 别名导入解析、`scan_file` / `scan_tree` / `assert_no_violations` 与 `BoundaryViolation` 报告结构 |
| `tests/test_d_alpha_dependency_boundary.py` | 新增 12 例：直 import / from 导入 / Protocol 直依赖 / 别名 / 相对导入 / 入口接口合法 / 安全侧支撑依赖合法 / 装配内部合法 / 实现层互引合法 / 测试目录外不扫描 / 报告字段 / 真实生产树零违规 |

> 本批未改业务服务、任务处理器、授权模型、UI、Schema 与配置；未进入 C 阶段，未动回刷预览与暂存清单定位。

## 三、N1 → N2 功能映射（D-α 边界强制检查）

| 项 | 蓝图要求 | N2 落点 | 状态 |
| --- | --- | --- | --- |
| 业务层只依赖入口 | 服务 / 任务处理器经 `ProtectedEntry` 触达副作用 | 消费层扫描禁止直禁适配器；仅入口接口 / 许可 / 授权 / 闸门 / 结果 / 脱敏等安全侧依赖放行 | 已闭环（隔离静态核验） |
| 绕过路径不可达 | 不存在不经入口触达适配器写 / 删 / 替换的模块依赖 | 静态扫描拦截业务层对四个受保护目标的直 import；既有运行时攻击链 / 绕过用例继续通过 | 已闭环 |
| 适配器拒绝 | 无许可 / 要素不符 / 失效 / 复用 / 伪造即拒绝 | 沿用既有 `test_entry_point.py` / `test_d4_grant_entry.py` / 四路径绕过用例，本批未改 | 复用既有 |
| 违规可定位 | 失败须指出文件、行号、导入目标 | 报告含文件 / 行号 / 模块 / 目标类名 / 别名 | 已闭环 |

## 四、扫描覆盖范围与合法例外

- **扫描根**：`src/ncm2/` 下全部 `.py`（排除 `__pycache__`）；`tests/` 在根外，不扫描。
- **豁免层及理由**：
  - `security`：装配层，入口在此持有适配器并注入处理器，方向合法；
  - `core`：适配器与只读支撑实现自身，互相调用不构成业务侧绕过；
  - `db`：数据访问层，仅依赖 sqlalchemy 与惰性 `library.orm`，无副作用。
- **不判违规的安全侧导入**：`ProtectedOperationEntry` / `ProtectedEntry`、`Permit` / `GrantService` / `GrantObject` / `GrantRecord` / `OperationKind`、策略、脱敏、错误、结果等非适配器符号。
- **未纳入禁止集的支撑件**：`HashService`（只读哈希计算）、`PathGuard`（路径守卫）、`BackupStorage` 等；如后续新增副作用适配器，须先登记进 `PROTECTED_ADAPTER_CLASSES` 并在契约层对照。

## 五、安全边界（沿用既有，不可削弱）

- 不连 N1 正式库、正式资料目录或真实云端；不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复 / 清理；缤纷 S3 继续暂停，既有对象不动。
- 不解除挂账①（UV-10）、UV-7 与 Windows 环境门禁；不为批次 D 开工授予 E1–E4 开发或执行许可；不解除生产授权、审计、PathGuard 既有门禁。
- RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported；未新增第三方库；扫描器无网络 / 子进程 / 写文件调用。
- 未改 TASK/TTL 生命周期、多次 / 多对象授权、跨进程线性化；D-β 撤销 / 变更事件订阅、D-γ UI 切换与例外入口、D-δ 生产权威上下文与执行层重验均未启动。

## 六、Windows 未测项

- 本批在 vm Linux（Python 3.12.11，`QT_QPA_PLATFORM=offscreen`）执行；无 Windows 实机，未在 Windows 跑 pytest。2 skipped 为既有 Windows 专用用例，Linux 按设计跳过。扫描器为纯 AST 文本解析，无平台相关 API；Windows 行为差异留待后续实机回归覆盖，Linux offscreen 结果不冒充 Windows 验收。

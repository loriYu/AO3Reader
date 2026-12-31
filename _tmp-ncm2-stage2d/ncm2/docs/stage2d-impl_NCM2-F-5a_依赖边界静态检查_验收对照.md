# NCM2.0 F 阶段 5a · 依赖检查（模块依赖边界静态测试）验收对照

> 开工基线：NCM2 HEAD `1bbc0d1237195a6e08f76d929e00d692c7330510`（= `origin/main`，F-4a R7 留证提交；`git fetch origin main` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待复核 md 外干净）。
> 环境：vm Linux；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；无 Windows 实机，未连接真实后端。
> 批次归属：蓝图《NCM2.0_第二阶段业务实施顺序.md》批次 F「集成测试与发布回滚验收」，对应矩阵 10 待开发 5「安全三类测试补齐」中的 **5a 依赖检查静态测试**；其机制源头为矩阵 04 待开发 4「模块依赖边界检查」。本轮只处理 5a，不提前施工 5b（绕过路径）、5c（适配器拒绝）、4b（F 收尾验收报告）、4c（程序版本标记/回滚）。

## 一、蓝图原始任务定位（不重新规划）

| 出处 | 原始表述 |
| --- | --- |
| 实施顺序 批次 D §范围（顺序文档 L79） | 04：模块依赖边界检查 + 依赖检查 / 绕过路径 / 适配器拒绝三类自动化测试补齐 |
| 实施顺序 批次 D §验收（顺序文档 L83） | 上下文提供者异常/不可用保守拒绝；授权失效/对象变化即拒绝；**依赖检查与绕过路径测试通过**；模式三态与脱敏在隔离环境生效 |
| 覆盖矩阵 04 待开发 4（矩阵 L99） | 模块依赖边界检查：业务 / 任务处理器不得 import 或实例化受保护适配器；静态检查 + 自动化测试 |
| 覆盖矩阵 10 待开发 5（矩阵 L254） | 安全三类测试补齐（与 04 交叉）：依赖检查、绕过路径、适配器拒绝；基础层测试持续全绿 |
| 覆盖矩阵 04 验收（矩阵 L102） | 三类测试通过；不存在不经入口触达适配器写 / 删 / 替换的路径；授权失效或对象变化即拒绝 |

**前置依赖**：M5b 统一执行入口 / 许可已落地（已满足）；02 授权模型（已落地）。**风险**：重要（机制层）。**正式数据**：否（静态结构核验，不读写正式库 / 资料目录 / 云端）。

**5a 边界（三类分工）**：
- **5a 依赖检查**（本轮）：AST 静态扫描业务消费层对受保护副作用适配器的直依赖，违规可定位。
- **5b 绕过路径**：不经入口触达适配器写 / 删 / 替换的运行时路径测试（既有 `test_g0_d5_10_write_bypass_four_check.py`，不属本轮）。
- **5c 适配器拒绝**：无许可 / 要素不符 / 失效 / 复用 / 伪造即拒绝（沿用 D 批次 `test_entry_point.py` / `test_gateway.py` / `test_permit.py` 等，不重复造轮子）。

## 二、本轮结论（证据优先）

### 1. 现状核对结果

5a 隔离实现已就位（D-α 初版 + D-α-R1 定点整改，均已入主线）。本轮回到蓝图 5a 原定义逐项复核：**未发现需要改源码或测试的实质缺陷**，`src/ncm2/`、`tests/` 零改动；仅新增本验收对照台账与测试记录。

### 2. 既有实现落点（沿用，未重做）

| 文件 | 角色 | 实测行数 |
| --- | --- | --- |
| `src/ncm2/security/dependency_boundary.py` | AST 静态扫描器：受保护适配器登记、豁免层判定、绝对 / 相对 / 别名导入解析、违规与扫描错误报告、fail-closed 强制检查入口 | 310 行 |
| `tests/test_d_alpha_dependency_boundary.py` | 5a 定向测试：20 个 `def test_`，1 处 parametrize 展开 3 例，合计 **22 例** | 363 行 |

扫描器登记的受保护副作用适配器（与 `security/entry.py` 契约常量对照登记，不另造平行规则）：

| 类名 | 模块 FQN | 角色 |
| --- | --- | --- |
| `LocalFileGateway` | `ncm2.core.local_gateway` | 本地文件读写 / 删除 / 替换适配器 |
| `ArchiveStorage` | `ncm2.core.archive_storage` | 归档暂存 / 回读 / 校验 / 安全替换适配器 |
| `MetadataGateway` | `ncm2.core.metadata_gateway` | 隔离库元数据写适配器 |
| `ProtectedAdapter` | `ncm2.security.entry` | 适配器契约 Protocol |

豁免层：`security`（装配层，入口在此持有适配器并注入处理器，方向合法）、`core`（适配器与只读 / 路径守卫支撑实现自身）、`db`（数据访问层，无副作用）。`HashService` / `PathGuard` / `UiStateStore` / `BackupStorage` 等只读计算或支撑件不在禁止集。

### 3. 本轮源码 / 测试改动

- **源码改动：无。**
- **测试改动：无。**
- 新增：本验收对照说明、测试记录 txt、Raw 指纹核验记录（docs）。

## 三、5a 原验收标准逐条对照

| # | 蓝图原验收要点 | 状态 | 证据 / 落点 |
| --- | --- | --- | --- |
| 1 | 业务 / 任务处理器不得 import 受保护适配器 | **通过（Linux 隔离静态核验）** | `scan_file` 对 `ast.Import` 整模块绑定、`ast.ImportFrom` 类导入 / 父包子模块导入 / 别名 / 相对导入逐一判定；消费层（library / tasks / cloud / rules / ui / 顶层 context/config）命中登记清单即记违规 |
| 2 | 不得实例化受保护适配器 | **通过（静态层）**；运行时实例化绕过归 5b / 5c | 实例化须先经 import 绑定名字；本轮核查消费层无 `LocalFileGateway(` / `ArchiveStorage(` / `MetadataGateway(` 直接实例化，也无 `importlib` / `__import__` 指向受保护适配器；动态 / 反射接缝属静态检查固有边界，不由 5a 静态扫描承担 |
| 3 | 静态检查 + 自动化测试；违规可定位（文件 / 行号 / 导入目标） | **通过** | `BoundaryViolation.report()` 输出相对路径、行号、模块、类名 / 子模块名、`as` 别名；用例 `test_report_contains_file_line_target` 断言文件 / 行号 / 目标 |
| 4 | 扫描不完整（读取 / 解码 / 解析失败）fail-closed，不得静默通过 | **通过（R1 口径）** | `ScanError` 分类 `read_error` / `decode_error` / `parse_error` / `scan_error`；`assert_no_violations` 在存在违规 **或** 扫描错误时一律抛 `AssertionError`；合成夹具覆盖缺失文件 / 非法 UTF-8 / 语法错误 |
| 5 | 允许方向（入口接口 / 许可 / 授权 / 闸门 / 审计 / 结果 / 脱敏等）不误报 | **通过** | `test_entry_interface_dependency_allowed`、`test_security_support_dependencies_allowed`、`test_assembly_internal_dependency_not_flagged`、`test_tests_dir_and_exempt_impl_not_scanned` 覆盖合法依赖与豁免层 |
| 6 | 真实生产源码全量扫描零违规 | **通过** | `test_real_production_tree_scan_passes` 直接遍历 `src/ncm2` 真实 `.py`（不含 `__pycache__`），非人工构造字符串；本轮独立 grep 复核：除 `security/entry_point.py`（装配豁免）与 `security/__init__.py`（豁免）外，消费层无对四个适配器的导入 |
| 7 | 模块 + 类名严格绑定，无关模块同名类不误报；父包子模块 / 相对父包导入不漏检 | **通过（R1 口径）** | `_class_match` 类名与所属 FQN 同时匹配；`_submodule_match` 拦截 `from ncm2.core import <leaf>`；`test_same_name_class_in_unrelated_module_not_flagged`、`test_parent_package_submodule_flagged`（参数化 3 例）、别名 / 相对父包用例覆盖 |
| 8 | 禁止集与 entry.py 契约保持一致 | **通过** | `test_protected_classes_registered` 断言四个受保护类登记齐全；`entry.py` `ALLOWED_BUSINESS_DEPENDS_ON=("ProtectedEntry",)`、`FORBIDDEN_BUSINESS_DIRECT_DEPENDS_ON=("ProtectedAdapter",)` 与扫描器登记对齐 |

## 四、测试结果（Linux 隔离实测）

复现命令（工作目录 `_tmp-ncm2-stage2d/ncm2`）：

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests python3 -m pytest <targets> -q
```

| 套件 | 范围 | 结果 |
| --- | --- | --- |
| 5a 定向 | `tests/test_d_alpha_dependency_boundary.py` | **22 passed**, 0 failed（1.21s） |
| 相关回归 | 5a + 入口 / 网关 / 许可 / 闸门 / 授权 / 审计门禁 / 上下文事件 / 权威上下文 / 三路径 / 任务并发 / 签名 共 16 文件 | **382 passed, 4 skipped**, 0 failed（34.01s） |
| 全量 | `tests/` 全部 | **2530 passed, 17 skipped, 0 failed**（458.48s，195 warnings 为既有 SQLAlchemy 弃用与 zip 重名提示，非失败） |

- 4 skipped（相关回归）/ 17 skipped（全量）均为既有 Windows-only / Linux-only 平台分支，数量恒定，Linux 按设计跳过，不计失败。
- 真实生产源码扫描由独立用例在全量内执行，不依赖合成夹具结论。

## 五、环境区分（不混报）

| 环境 | 本轮结果 | 说明 |
| --- | --- | --- |
| Linux 隔离 | 定向 22 / 相关 382·4 / 全量 2530·17·0 全绿 | 隔离 SQLite + tmp_path + 内存 Mock；扫描器纯 AST 文本解析，无网络 / 子进程 / 写文件调用 |
| Windows 实机 | **未运行，继续挂账** | 无 Windows 机器；扫描器虽为纯 AST 无平台相关 API，但 Linux offscreen 结果不替代 Windows 实机回归；junction / reparse point 实机覆盖沿用 D-WIN 挂账 |
| 真实后端 | **未连接，无真实远端验收** | 未连 Cloudreve / WebDAV / S3；未使用真实凭据；无真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理 |

## 六、边界与安全约束（沿用既有，不放宽）

- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 副作用前目标串行锁 + 模式锁 / 单次消费 / 完整性 HMAC / 装配锚点；未放宽 fail-closed；未改 ONCE / max_uses=1、执行前复核与锁定语义。
- 未改授权、许可、执行入口、适配器实现与既有攻击链 / 绕过 / 适配器拒绝用例；扫描器仅在测试 / CI 期做静态结构核验，不进入运行时执行路径。
- 缤纷 S3 继续暂停：不上传、不迁移、不拆分、不删除既有对象；小蓝 Cloudreve / WebDAV 维持冻结边界，不擅自启用真实操作。
- 不连正式库、不做正式数据写删迁移；未新增第三方库；RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported。
- 不提前启动 5b / 5c / 4b / 4c；不把本批隔离静态核验表述为生产验收或真实事故恢复结论。

## 七、挂账与未完成事项

- **UV-9 待独立复核**：5a（依赖检查）、5b（绕过路径）的最终销账以 ChatGPT 独立源码复核结论为准；本轮不自行宣布 5a 通过。
- **D-WIN 1C-R1**：Windows junction / reparse point 实机验证继续挂账，Linux symlink / AST 结果不替代。
- **UV-10 / 挂账①**：生产可信链端到端未解除；生产写操作继续 fail-closed。
- 其余挂账（UV-1/2/3/4/5/6/7/8、OI-4/5/6b、跨进程线性化、真实损坏恢复、程序版本标记与回滚）沿用 F-4a R7 矩阵，不在 5a 内解除或扩大。

## 八、证据索引

- 扫描器：`src/ncm2/security/dependency_boundary.py`（`PROTECTED_ADAPTER_CLASSES` L46；`EXEMPT_PACKAGES` L64；`_class_match` L189；`_submodule_match` L195；`scan_file` L214；`scan_tree` L289；`assert_no_violations` L306）。
- 定向测试：`tests/test_d_alpha_dependency_boundary.py`（真实生产树扫描 L221；契约登记 L228；R1 严格绑定 L234；父包子模块参数化 L249；扫描错误 L308–363）。
- 机制源头台账：`stage2d-impl_NCM2-D-α-依赖边界静态检查_交付说明.md`、`stage2d-impl_NCM2-D-α-R1_扫描器漏检与失败开放修复_交付说明.md`。
- 上游定位：`stage2d-impl_NCM2-F_剩余工作项四态核对与下一项定位_只读盘点.md`（待开发 5 / 5a 条目）。

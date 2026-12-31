# NCM2.0 F-5a R1 · scan_tree 根目录 fail-open 定点修复 · 交付说明

> 开工基线：NCM2 HEAD `dcaede81397b905ef0f4469f9ca3b4307809b43d`（= `origin/main`，F-5a 验收对照留证提交；`git fetch origin main` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待复核 md 外干净）。
> 环境：vm Linux；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；无 Windows 实机，未连接真实后端。
> 批次归属：F-5a（依赖边界静态检查）独立复核后的定点修复；只修 `scan_tree` 根目录 / 枚举 fail-open，不扩展到 5b（绕过路径）、5c（适配器拒绝），不改动其他安全机制，不改已通过的 F-4a。

## 一、复核发现的问题（ChatGPT 独立复核）

`scan_tree()` 在开始遍历前未验证 `root` 是否存在且为目录。当 root 不存在时，`root.rglob("*.py")` 得到空遍历，最终 `ScanResult(violations=(), errors=())`，`ok()` 返回 `True`，形成"扫描未执行却报告通过"的 fail-open。枚举过程中的目录读取 / 枚举异常也未被捕获，部分扫描可能被当作完整通过。

## 二、本批修复（最小改动，仅扫描器 + 其测试）

### 1. 根目录前置校验（新增 `_check_scan_root`，源码 L289）

遍历开始前对扫描根做三项校验，任一不通过即返回 `ScanError`，不再进入空遍历：

- 根目录不存在 → `read_error`；
- 根路径不是目录 → `read_error`；
- 根目录不可访问（`PermissionError` / 其他 `OSError`）→ `read_error` / 对应分类，不得静默返回零违规。

### 2. 枚举与单文件扫描异常 fail-closed（`scan_tree`，源码 L327）

- `rglob` 目录枚举抛错：计入 `ScanError`，直接返回不完整结果，`ok()` 为 False；
- 循环内单文件扫描抛未预期异常：计入 `ScanError` 并继续其余文件，但最终 `errors` 非空，`ok()` 必须为 False；
- 违规与扫描错误在 `assert_no_violations`（源码 L369）中一并拦截，沿用既有 fail-closed 入口。

### 3. 既有语义保持不变

- 受保护适配器登记、豁免层判定、类名-模块严格绑定、父包子模块匹配、单文件读取 / 解码 / 解析错误分类（`read_error` / `decode_error` / `parse_error` / `scan_error`）全部沿用，未改。
- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 串行锁 / 单次消费 / HMAC / 装配锚点；未放宽 fail-closed。

## 三、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/dependency_boundary.py` | 新增 `_check_scan_root`；`scan_tree` 增加根校验、枚举 try/except、单文件扫描异常 try/except；扫描失败时 `ok()` 为 False |
| `tests/test_d_alpha_dependency_boundary.py` | 保留原 22 例；新增 5 例根目录 / 枚举 fail-closed 用例（见下） |

实测行数：扫描器 373 行；定向测试 440 行（25 个 `def test_`，1 处 parametrize 展开 3 例，合计 **27 例**）。

## 四、新增测试（R1-tree）

| 用例 | 场景 | 断言 |
| --- | --- | --- |
| `test_missing_root_is_scan_error`（L367） | 扫描根不存在 | `read_error`，违规为空，`ok()` False，`assert_no_violations` 抛 AssertionError |
| `test_file_root_is_scan_error`（L380） | 根为普通文件（非目录） | `read_error`，报"不是目录"，`ok()` False |
| `test_enumeration_error_is_scan_error`（L394） | 枚举阶段 `rglob` 抛 `PermissionError`（monkeypatch 可模拟） | 记录枚举错误，`ok()` False，部分扫描不得当作完整通过 |
| `test_unreadable_root_is_scan_error`（L411） | 根目录权限位 0o000 不可访问 | 记录 `read_error`，`ok()` False；root 身份绕过 DAC 时 `pytest.skip`（本机 user 身份已实际触发 PermissionError） |
| `test_valid_tree_scan_passes`（L432） | 合法完整树对照 | 正常扫描仍 `ok()`，根校验收紧不误伤合法树 |

> 既有 5a 与 R1 全部用例保留：直 import / from 导入 / Protocol / 别名 / 相对导入、合法依赖不误报、装配内部合法、测试目录外不下降、报告字段、真实生产树零违规、契约登记、同名类不误报、父包子模块参数化 / 别名 / 相对父包、读 / 解码 / 解析失败。

## 五、测试结果（Linux 隔离实测）

复现命令（工作目录 `_tmp-ncm2-stage2d/ncm2`）：

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests python3 -m pytest <targets> -q
```

| 套件 | 范围 | 结果 |
| --- | --- | --- |
| 5a 定向 | `tests/test_d_alpha_dependency_boundary.py` | **27 passed**, 0 failed（1.03s） |
| 相关回归 | 5a + 入口 / 网关 / 许可 / 闸门 / 授权 / 审计门禁 / 上下文事件 / 权威上下文 / 三路径 / 任务并发 / 签名 共 16 文件 | **387 passed, 4 skipped**, 0 failed（25.07s） |
| 全量 | `tests/` 全部 | **2535 passed, 17 skipped, 0 failed**（314.02s，195 warnings 为既有 SQLAlchemy 弃用与 zip 重名提示，非失败） |

- 4 skipped（相关回归）/ 17 skipped（全量）均为既有 Windows-only / Linux-only 平台分支，Linux 按设计跳过，不计失败。
- 真实生产源码扫描由既有 `test_real_production_tree_scan_passes` 覆盖，本轮保持通过。

## 六、环境区分（不混报）

| 环境 | 本轮结果 | 说明 |
| --- | --- | --- |
| Linux 隔离 | 定向 27 / 相关 387·4 / 全量 2535·17·0 全绿 | 隔离 SQLite + tmp_path + 内存 Mock；扫描器纯 AST 文本解析，无网络 / 子进程 / 写文件调用 |
| Windows 实机 | **未运行，继续挂账** | 扫描器纯 AST 无平台相关 API，但 Linux offscreen 结果不替代 Windows 实机回归；junction / reparse point 实机覆盖沿用 D-WIN 挂账 |
| 真实后端 | **未连接，无真实远端验收** | 未连 Cloudreve / WebDAV / S3；未使用真实凭据；无真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理 |

## 七、边界与安全约束

- 未改备份 / 恢复 / 回滚主体机制与审计语义、STARTED 时序；未改既有 PathGuard、fail-closed、ONCE / max_uses=1、执行前复核与锁定语义。
- 未改 F-4a（snapshot_backup）；未触碰 5b、5c、4b、4c；未新增第三方库；RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported。
- 缤纷 S3 继续暂停，既有对象不动；小蓝 Cloudreve / WebDAV 维持冻结边界；不连正式库、不做正式数据写删迁移。
- 本批隔离静态核验不表述为生产验收；复核通过前不宣布 5a 通过，不进入 5b。

## 八、证据索引

- 扫描器：`src/ncm2/security/dependency_boundary.py`（`_classify_error` L204；`scan_file` L214；`_check_scan_root` L289；`scan_tree` L327；`assert_no_violations` L369）。
- 定向测试：`tests/test_d_alpha_dependency_boundary.py`（R1-tree 新增 L367–435；真实生产树扫描 L221 区间保持）。
- 上游台账：`stage2d-impl_NCM2-F-5a_依赖边界静态检查_验收对照.md`；机制源头 D-α / D-α-R1 交付说明。

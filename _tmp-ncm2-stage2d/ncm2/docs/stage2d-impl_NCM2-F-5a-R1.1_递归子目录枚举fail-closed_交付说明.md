# NCM2.0 F-5a R1.1 · 递归子目录枚举异常 fail-closed · 定点补修交付说明

> 开工基线：NCM2 HEAD `5e546bfedf271a59a46e150026803af41c1e3823`（= `origin/main`，F-5a R1 留证提交；`git fetch origin main` 核对一致，工作区除 `__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待复核 md 外干净）。
> 环境：vm Linux；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；无 Windows 实机，未连接真实后端。
> 批次归属：F-5a（依赖边界静态检查）R1 第二处定点补修；只修递归子目录枚举异常被静默吞掉的问题，不扩展到 5b（绕过路径）、5c（适配器拒绝），不改其他安全机制，不改已通过的 F-4a。

## 一、复核发现的问题（ChatGPT 独立复核）

R1 收紧了根目录校验，但 `scan_tree` 仍使用 `Path.rglob("*.py")` 递归。Python `pathlib.Path.rglob()` 在递归扫描过程中会抑制子目录 `PermissionError` 等 `OSError`：外层即便有 try/except，子目录枚举失败仍被静默跳过，可能错误返回 `ok() = True`，形成不完整扫描被当作通过。

## 二、本批修复（最小改动，仅扫描器 + 其测试）

### 1. 弃用 rglob，改为 scandir 逐目录递归（`_iter_py_files`，源码 L328）

- 不再依赖无法可靠上报递归错误的 `Path.rglob`；
- 新增基于 `os.scandir` 的显式递归：栈驱动逐目录枚举，**每个子目录单独 try/except `OSError`**；
- 任意子目录枚举失败 → 记录 `ScanError`（`子目录枚举失败`），继续扫描其余可读目录，但最终 `errors` 非空，`ok()` 为 False；
- 条目标题 `is_dir` / `is_file` 用 `follow_symlinks=False`，不跟随目录符号链接，与既有 symlink 逃逸口径一致；`__pycache__` 仍排除。

### 2. scan_tree 衔接（源码 L366）

- 根目录校验（`_check_scan_root`，L290）保持不变；
- 递归收集得到 `paths` 与 `enum_errors`，错误并入汇总；单文件扫描未预期异常的 try/except 保持不变；
- 只要存在任一枚举错误或单文件错误，`assert_no_violations`（L399）一律拒绝。

### 3. 既有规则保持不变

- 受保护适配器登记、豁免层判定、类名-模块严格绑定、父包子模块匹配、读 / 解码 / 解析错误分类（`read_error` / `decode_error` / `parse_error` / `scan_error`）全部沿用。
- 未改 `ProtectedOperationEntry` / `ProtectedAdapter` / `PolicyGate` / PathGuard / 审计前置 / 串行锁 / 单次消费 / HMAC / 装配锚点；未放宽 fail-closed。

## 三、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `src/ncm2/security/dependency_boundary.py` | 新增 `import os`；新增 `_iter_py_files`（scandir 递归 + 逐目录 OSError 捕获）；`scan_tree` 弃用 rglob，并入枚举错误；保留根校验与单文件异常处理 |
| `tests/test_d_alpha_dependency_boundary.py` | 保留原全部用例；枚举异常用例改为针对 scandir；新增 1 例真实目录树（正常子目录 + 不可访问子目录） |

实测行数：扫描器 403 行；定向测试 470 行（26 个 `def test_`，1 处 parametrize 展开 3 例，合计 **28 例**，pytest `--collect-only` 复核一致）。

## 四、测试覆盖（R1-tree）

| 用例 | 场景 | 断言 |
| --- | --- | --- |
| `test_missing_root_is_scan_error`（L367） | 扫描根不存在 | `read_error`，`ok()` False，拒绝通过 |
| `test_file_root_is_scan_error`（L380） | 根为普通文件 | `read_error`，报"不是目录"，`ok()` False |
| `test_enumeration_error_is_scan_error`（L394） | scandir 枚举抛 PermissionError（monkeypatch） | 记录枚举错误，`ok()` False，部分扫描不得当作完整通过 |
| `test_unreadable_root_is_scan_error`（L413） | 根目录权限 0o000 不可访问 | `read_error`，`ok()` False；root 身份绕过 DAC 时 skip |
| `test_valid_tree_scan_passes`（L434） | 合法完整树对照 | 正常扫描仍 `ok()`，收紧不误伤合法树 |
| `test_unreadable_subdir_is_scan_error`（L446） | 真实目录树：正常子目录 + Python 文件 + 一个不可访问子目录（chmod 0o000） | 存在 `ScanError`、`read_error`、`ok()` False；root 绕过 DAC 时 skip |

> 既有保留：直 import / from 导入 / Protocol / 别名 / 相对导入、合法依赖不误报、装配内部合法、测试目录外不下降、报告字段、真实生产树零违规、契约登记、同名类不误报、父包子参数化 / 别名 / 相对父包、读 / 解码 / 解析失败。

## 五、测试结果（Linux 隔离实测）

复现命令（工作目录 `_tmp-ncm2-stage2d/ncm2`）：

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests python3 -m pytest <targets> -q
```

| 套件 | 范围 | 结果 |
| --- | --- | --- |
| 5a 定向 | `tests/test_d_alpha_dependency_boundary.py` | **28 passed**, 0 failed（1.16s） |
| 相关回归 | 5a + 入口 / 网关 / 许可 / 闸门 / 授权 / 审计门禁 / 上下文事件 / 权威上下文 / 三路径 / 任务并发 / 签名 共 16 文件 | **388 passed, 4 skipped**, 0 failed（23.36s） |
| 全量 | `tests/` 全部 | **2536 passed, 17 skipped, 0 failed**（314.71s，195 warnings 为既有 SQLAlchemy 弃用与 zip 重名提示，非失败） |

- 4 skipped（相关回归）/ 17 skipped（全量）均为既有 Windows-only / Linux-only 平台分支，Linux 按设计跳过，不计失败。
- 真实生产源码扫描由既有 `test_real_production_tree_scan_passes` 覆盖，scandir 递归在真实 `src/ncm2` 上完整枚举、零误报。

## 六、环境区分（不混报）

| 环境 | 本轮结果 | 说明 |
| --- | --- | --- |
| Linux 隔离 | 定向 28 / 相关 388·4 / 全量 2536·17·0 全绿 | 隔离 SQLite + tmp_path + 内存 Mock；扫描器纯 AST 文本解析，无网络 / 子进程 / 写文件调用 |
| Windows 实机 | **未运行，继续挂账** | 扫描器纯 AST 无平台相关 API，但 Linux offscreen 结果不替代 Windows 实机回归；junction / reparse point 实机覆盖沿用 D-WIN 挂账 |
| 真实后端 | **未连接，无真实远端验收** | 未连 Cloudreve / WebDAV / S3；未使用真实凭据；无真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理 |

## 七、边界与安全约束

- 未改备份 / 恢复 / 回滚主体机制与审计语义、STARTED 时序；未改既有 PathGuard、fail-closed、ONCE / max_uses=1、执行前复核与锁定语义。
- 未改 F-4a（snapshot_backup）；未触碰 5b、5c、4b、4c；未新增第三方库；RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported。
- 缤纷 S3 继续暂停，既有对象不动；小蓝 Cloudreve / WebDAV 维持冻结边界；不连正式库、不做正式数据写删迁移。
- 本批隔离静态核验不表述为生产验收；复核通过前不宣布 5a 通过，不进入 5b。

## 八、证据索引

- 扫描器：`src/ncm2/security/dependency_boundary.py`（`import os` L39；`_classify_error` L205；`scan_file` L215；`_check_scan_root` L290；`_iter_py_files` L328；`scan_tree` L366；`assert_no_violations` L399）。
- 定向测试：`tests/test_d_alpha_dependency_boundary.py`（R1-tree L367–468；真实生产树扫描在既有区间保持）。
- 上游台账：`stage2d-impl_NCM2-F-5a_依赖边界静态检查_验收对照.md`、`stage2d-impl_NCM2-F-5a-R1_scan_tree根目录fail-closed_交付说明.md`。

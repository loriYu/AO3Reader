# NCM2.0 F-5a R1.2 · 权限位测试跨平台 skip · 定点补修交付说明

> 开工基线：NCM2 HEAD `974af3be8835c4cec5f60476d407ea82cd5f32c1`（= `origin/main`，F-5a R1.1 留证提交；`git fetch origin main` 核对一致）。
> 环境：vm Linux；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；QT_QPA_PLATFORM=offscreen；无 Windows 实机，未连接真实后端。
> 批次归属：F-5a（依赖边界静态检查）R1 第三处定点补修；只修两个 POSIX 权限位测试在非 POSIX 平台的判断，不扩展到 5b、5c，不改已通过静态复核的扫描器实现，不改 F-4a。

## 一、复核发现的问题（ChatGPT 独立复核）

`tests/test_d_alpha_dependency_boundary.py` 中两个测试直接调用 `os.geteuid()`：

- `test_unreadable_root_is_scan_error`（根目录不可访问，权限位）；
- `test_unreadable_subdir_is_scan_error`（真实目录树含不可访问子目录，权限位）。

Windows Python 不提供 `os.geteuid()`。在 Windows 执行时这两处会先抛 `AttributeError`，而不是把仅适用 POSIX 的权限位测试明确跳过，导致非 POSIX 平台失败而非 skip。

## 二、本批修复（仅测试跨平台判断，扫描器未改）

两处 root / DAC 判断前增加平台能力判定：

1. 若 `os` 模块无 `geteuid` 属性（非 POSIX，如 Windows）→ `pytest.skip("当前平台无 os.geteuid（非 POSIX），权限位测试不适用")`，不触碰权限位；
2. POSIX 环境保留原有身份判断：`os.geteuid() == 0`（root 绕过 DAC）→ skip；非 root 用户继续实际验证不可访问目录。

### 保持不变

- 真实目录树测试、scandir 枚举异常测试及全部原有断言保留；
- 扫描器 `dependency_boundary.py` 实现本批零改动；
- 既有受保护适配器登记、豁免层、类名-模块绑定、读/解码/解析错误分类保持不变。

## 三、本批实际改动

| 文件 | 改动 |
| --- | --- |
| `tests/test_d_alpha_dependency_boundary.py` | 两处权限位测试增加 `hasattr(os, "geteuid")` 前置判定，非 POSIX 明确 skip；保留 root 身份判断与全部断言 |

实测行数（固定 SHA `149069f` Raw blob 物理行，口径 = `wc -l` = `splitlines()` = 换行符计数，经 curl 独立下载复核一致）：扫描器 403 行（未改）；定向测试 474 行（26 个 `def test_`，1 处 parametrize 展开 3 例，合计 28 例，pytest `--collect-only` 复核一致）。

> 行数口径说明：本批台账行数以固定 SHA Raw 下载字节的物理行为准；git blob、urllib、curl 三种途径取到的字节数 / SHA256 / 行数一致。独立复核在界面引用的 375 / 410 行未能在该 SHA 的 Raw 下载内容上复现，不作为台账数值依据。

## 四、测试覆盖（保留既有场景）

| 用例 | 场景 | 断言 |
| --- | --- | --- |
| `test_unreadable_root_is_scan_error`（L413） | 根目录权限 0o000 不可访问 | `read_error`，`ok()` False；非 POSIX skip；root 绕过 DAC 时 skip |
| `test_unreadable_subdir_is_scan_error`（L446） | 真实目录树：正常子目录 + 不可访问子目录 | `ScanError` / `read_error`，`ok()` False；非 POSIX skip；root 绕过 DAC 时 skip |
| `test_enumeration_error_is_scan_error`（L394） | scandir 枚举抛 PermissionError（monkeypatch） | 记录枚举错误，`ok()` False（与权限位无关，跨平台可跑） |
| `test_valid_tree_scan_passes`（L434） | 合法完整树对照 | 正常扫描仍 `ok()`，收紧不误伤 |

> 既有保留：直 import / from 导入 / Protocol / 别名 / 相对导入、合法依赖不误报、装配内部合法、测试目录外不下降、报告字段、真实生产树零违规、契约登记、同名类不误报、父包子模块参数化 / 别名 / 相对父包、读 / 解码 / 解析失败。

## 五、测试结果（Linux 隔离实测）

复现命令（工作目录 `_tmp-ncm2-stage2d/ncm2`）：

```
QT_QPA_PLATFORM=offscreen PYTHONPATH=src:tests python3 -m pytest <targets> -q
```

| 套件 | 范围 | 结果 |
| --- | --- | --- |
| 5a 定向 | `tests/test_d_alpha_dependency_boundary.py` | **28 passed**, 0 failed（1.38s） |
| 相关回归 | 5a + 入口 / 网关 / 许可 / 闸门 / 授权 / 审计门禁 / 上下文事件 / 权威上下文 / 三路径 / 任务并发 / 签名 共 16 文件 | **388 passed, 4 skipped**, 0 failed（43.75s） |
| 全量 | `tests/` 全部 | **2536 passed, 17 skipped, 0 failed**（674.64s，195 warnings 为既有 SQLAlchemy 弃用与 zip 重名提示，非失败） |

- 4 skipped（相关回归）/ 17 skipped（全量）为既有 Windows-only / Linux-only 平台分支；本轮两处权限位测试在 Linux 非 root 环境实际执行通过，未 skip。

## 六、环境区分（不混报）

| 环境 | 本轮结果 | 说明 |
| --- | --- | --- |
| Linux 隔离 | 定向 28 / 相关 388·4 / 全量 2536·17·0 全绿 | 隔离 SQLite + tmp_path + 内存 Mock；扫描器纯 AST 文本解析，无网络 / 子进程 / 写文件调用 |
| Windows 实机 | **未运行，继续挂账** | 本轮仅在测试源码层把非 POSIX 权限位路径改为明确 skip；Windows 实机回归与 junction / reparse point 覆盖仍沿用 D-WIN 挂账，Linux offscreen 结果不替代 |
| 真实后端 | **未连接，无真实远端验收** | 未连 Cloudreve / WebDAV / S3；未使用真实凭据；无真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 清理 |

## 七、边界与安全约束

- 未改备份 / 恢复 / 回滚主体机制与审计语义、STARTED 时序；未改 PathGuard、fail-closed、ONCE / max_uses=1、执行前复核与锁定语义。
- 未改 F-4a（snapshot_backup）；未触碰 5b、5c、4b、4c；未新增第三方库；RAR / 7z / EPUB / MOBI / PDF / AZW 继续 unsupported。
- 缤纷 S3 继续暂停，既有对象不动；小蓝 Cloudreve / WebDAV 维持冻结边界；不连正式库、不做正式数据写删迁移。
- 本批隔离静态核验不表述为生产验收；复核通过前不宣布 5a 通过，不进入 5b。

## 八、证据索引

- 扫描器（本批未改）：`src/ncm2/security/dependency_boundary.py`。
- 定向测试：`tests/test_d_alpha_dependency_boundary.py`（跨平台判定 L415–417、L451–453；R1-tree 用例 L367–474）。
- 上游台账：`stage2d-impl_NCM2-F-5a-R1.1_递归子目录枚举fail-closed_交付说明.md`、`stage2d-impl_NCM2-F-5a-R1_scan_tree根目录fail-closed_交付说明.md`。

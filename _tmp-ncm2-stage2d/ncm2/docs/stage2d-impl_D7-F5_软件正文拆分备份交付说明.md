# D7 批次 F · F5 备份 / 恢复 / 发布回滚 —— 软件数据与资料正文拆分备份（方案 2）交付说明

> 基线 HEAD：`bd4dea28d8a716d616c1a16e61523510eabfa055`（推送前本地与 origin/main 一致）。
> 性质：F5 在基线六笔提交已落地主体（本地快照备份 / 受控恢复 / 发布回滚 / 负向场景 / 审计 fail-closed）的基础上，按用户裁定方案 2 调整备份边界；既有实现与既有通过测试不删减、不推倒重做。
> 状态：停在待 ChatGPT 独立复核。本轮不宣布 D7-F 整体通过，不进入下一批，不开始功能整合开发。

## 一、裁定背景与口径

用户裁定（方案 2）：NCM 2.0 的软件升级回滚不应顺带把用户资料正文回滚到旧状态。资料正文属于用户数据，应与程序版本、规则、配置分开管理。拆分时必须保留统一快照编号与关联清单，记录数据库元数据与正文文件之间的对应关系；既能单独回滚软件，也能在完整恢复时找回相互匹配的数据，不得出现 DB 指向的正文缺失、或正文版本与 DB 记录不一致。

- 软件备份单元：数据库元数据、规则、配置、必要任务状态。
- 资料数据备份单元：Library 正文及其文件清单、哈希、版本关联。
- 软件发布回滚：只恢复软件单元，不覆盖用户新增或更新的正文。
- 完整灾难恢复：按同一快照编号恢复软件 + 正文，并验证关联完整性。
- 既有 27 项基线测试全部保留并继续通过；本轮在其基础上补跨单元一致性与软件独立回滚测试。

## 二、实现变更（`src/ncm2/core/snapshot_backup.py`）

### 2.1 清单模型扩展

- 新增单元类型常量：`UNIT_FULL`（full，软件 + 正文）、`UNIT_SOFTWARE`（software，仅软件）、`UNIT_BODY`（body，仅正文，类型预留）。
- `BackupManifest` 扩展字段：
  - `snapshot_id`：批次统一快照编号，同一批次软件单元与正文单元据此关联；
  - `unit`：本清单所属单元类型；
  - `pairing`：正文 ↔ DB 元数据关联清单（每条含 `book_id / file_id / original_name / library_rel / sha256 / size`）。
- `from_legacy()` 统一解析旧清单，缺新字段时按默认值补齐；既有清单历史可读，不破坏基线备份记录。
- 清单自哈希仍对除 `manifest_sha256` 外字段做规范化 JSON 后计算 SHA-256；新字段纳入哈希与回读校验。

### 2.2 备份拆分

- `backup(label)`：完整灾难恢复批次（`unit=full`，采集 DB 一致性快照 + Library 正文条目 + pairing 关联清单）。
- `backup_software(label)`：软件单元独立备份（`unit=software`，`include_body=False`）：只采集 DB 软件运行数据，不采集 Library 正文文件，不生成 pairing；软件配置备份不混入资料正文。
- `_collect_pairing()`：从 `book_files` 采集书标识、正文文件名、Library 相对路径、正文哈希与大小。
- 备份一致性快照仍走 SQLite backup API 合并 WAL、`wal_checkpoint(TRUNCATE)`；不直接复制运行时主库文件。

### 2.3 隔离恢复与软件独立回滚

- `restore(backup_id)`：完整批次受控恢复（DB + Library + 配对校验）。
- `restore_software(backup_id)`：软件单元独立恢复，只替换受控 DB，Library 正文保持当前用户数据不变；目标清单非软件 / 完整单元时拒绝。
- 受控恢复链路 `_restore_snapshot(..., restore_body=True)`：
  - `restore_body=False` 时，保护副本、分阶段切换、回退均跳过 Library：不复制正文进保护副本、不替换目标 Library、不从保护副本回退正文、不核对正文清单。
  - `restore_body=True` 时保持基线完整恢复语义：保护副本含 DB + Library，分阶段替换，失败从保护副本完整回退 DB + Library。

### 2.4 跨单元一致性校验

- `_verify_pairing(db_entry, pairing)`：完整批次恢复后逐项核对——
  - DB 内每条 `book_files` 与配对清单双向一致（清单有 DB 缺、DB 有清单缺均 fail-closed）；
  - 关联正文文件存在、非符号链接；大小、SHA-256 与清单记录匹配；正文文件名与 DB 记录一致。
- 任一不符抛 `RestoreVerificationError`，fail-closed，不允许 DB 指向的正文缺失或正文版本与 DB 记录不一致。

### 2.5 发布回滚按单元选择

- `register_release(version_id, source_backup_id)`：登记发布单元时保留源单元的 `unit / snapshot_id / pairing`，不丢失单元类型与关联清单。
- `rollback_release(previous_version_id)`：目标为软件单元（`unit=software`）时 `restore_body=False`，只回滚 DB、不覆盖用户正文；完整批次（`full`）连同正文一并恢复。返回记录标注 `restore_body`。

### 2.6 保留不动的既有机制

- `core/backup_storage.py` 的 `BackupStorage` Protocol 与 `BackupStoragePlaceholder` 保留不动；既有占位断言不破坏。
- 既有保护副本复制化、Library 逐文件 rel/size/SHA-256 核对、STARTED 执行前审计阻断、重开异常收口、失败兜底审计闭环、读写自检探针等既有机制保持不动，未放宽授权、审计、一次性许可或 fail-closed 规则。

## 三、测试与结果

### 3.1 测试文件

- `tests/test_d7_f5_backup_restore_rollback.py`：F5 隔离集成测试。既有 31 例保留未删未放宽；本轮新增 5 例方案 2 用例。

### 3.2 环境（Linux offscreen）

- vm Ubuntu 22.04.5；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；cryptography 51.0.1；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`。
- 运行方式：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/test_d7_f5_backup_restore_rollback.py -v`。

### 3.3 F5 定向组结果

- 36 passed / 0 failed（13.85s）。逐用例结果见 `stage2d-impl_D7-批次F5_备份恢复回滚_方案2_Linux_result.txt`。
- 新增 5 例：
  1. `test_software_backup_excludes_body_and_pairing`：软件备份不含 Library 正文条目、pairing 为空；对照 full 批次含正文条目与配对清单。
  2. `test_software_restore_keeps_user_body`：软件独立回滚后 DB 回到软件快照时点，用户新增 / 更新正文仍在 Library。
  3. `test_release_rollback_software_unit_keeps_body`：软件单元发布回滚只回滚 DB，v2 新增正文保留。
  4. `test_full_restore_pairing_consistency`：完整批次恢复后配对清单与 DB 记录、正文存在性 / 哈希逐项一致。
  5. `test_pairing_mismatch_fails_closed`：配对哈希不符、出现孤儿记录均 fail-closed；未篡改的原配对清单通过校验。

### 3.4 全量回归

- 命令：`PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/ -q`。
- 结果：1172 passed / 2 skipped / 0 failed（219.66s）。全量结果见 `stage2d-impl_D7-批次F5_备份恢复回滚_方案2_full_regression.txt`。

## 四、边界与未决项（如实记录，不伪成功）

- 仅隔离 SQLite、隔离临时目录、虚构资料、模拟发布环境；不连小蓝云盘 / 缤纷云，不使用真实凭据；不碰正式数据库、正式资料目录，不执行真实上传 / 下载 / 删除 / 覆盖 / 迁移 / 恢复。
- 未改 F1–F4、D4–D7 既有安全机制；未动 UI、导航布局、主题方案；未解除生产门禁。
- `UNIT_BODY` 正文独立单元类型为预留；正文独立备份 / 恢复方法本轮未单独暴露，完整灾难恢复由 full 批次承载。软件回滚保正文、full 恢复验关联两条路径已覆盖。
- Windows 未运行：本轮全部证据来自 Linux offscreen；Windows 结果不以 Linux 结果替代。既有 Windows 未运行记录继续保留。
- 观察项（非本轮引入，不销账）：SQLAlchemy 2.1 `_ConnectionFairy.connection` SADeprecationWarning；既有 zipfile 重复名 UserWarning；UV-7 跨进程 / 跨机器线性化仍未验证。
- 挂账① / UV-10、UV-5、UV-7、C1–C4、D5 历史挂账继续保留；F5 是否销账由 ChatGPT 独立复核决定，本轮不自行销账。

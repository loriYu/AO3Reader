# stage2d · D3.1d 最小测试补证说明（OI-1 / OI-2 / OI-3 / OI-6）

## 1. 基线与范围

- 生产代码基线：D3.1c 归档 `54a903daf375713754032cce59dd6c33daa78e61`；D3-Final-Audit 文档归档 `906059e3eba2eaf577aee77bd85dd47694c78a04`。
- 本轮性质：**最小测试补强 + 日志归档**，不修改生产源码。
- 改动文件（仅测试与材料）：
  - `ncm2/tests/test_grant_service.py`（追加 OI-1 / OI-2 / OI-3 用例）
  - `ncm2/tests/test_grant_startup_resilience.py`（新增，OI-6 韧性用例）
  - 本说明、定向 / 全量日志、补证 diff。
- 生产源码 `ncm2/src/` 本轮**零改动**（`git status` 核对 `ncm2/src/` 无条目）。

禁止事项遵守：未启动 D4–D7；未接入 M5b/M6 执行链；未连真实云盘；无上传 / 下载 / MOVE / DELETE / 覆盖；未改正式库、正式资料目录、旧版 `app/`、`dev/`；未删除既有测试、未降低断言；未把 OI-4 / OI-5 重新定义为已通过；未宣布 D3 或批次 D 通过。

## 2. 运行环境

| 项 | 值 |
| --- | --- |
| 工作目录 | `F:\NCM\ncm2` |
| Python | 3.13.18（`F:\NCM\rt\venv\Scripts\python.exe`） |
| pytest | 9.2.0（pluggy 1.7.0） |
| 平台 | Windows-11（win32），`QT_QPA_PLATFORM=offscreen` |
| 隔离方式 | 全部用 `tmp_path` 隔离 SQLite；测试临时库在 `%LOCALAPPDATA%\Temp\pytest-of-Lori\` |
| 定向命令 | `pytest tests/test_grant_service.py tests/test_schema_migration.py tests/test_zzz_grant_startup_wiring.py tests/test_grant_startup_resilience.py -v -rs` |
| 全量命令 | `pytest tests/ -v -rs` |

## 3. 补证结果表

### OI-1 未知枚举负向（mode / action / scope / source）

| 用例 | 断言要点 | 结果 |
| --- | --- | --- |
| `test_unknown_enum_rejected_before_write[mode-not_a_mode]` | 未知 mode 抛 `GrantInvalidStateError`；库内无授权记录 | passed |
| `test_unknown_enum_rejected_before_write[action-not_an_action]` | 未知 action 抛 `GrantInvalidStateError`；不落库 | passed |
| `test_unknown_enum_rejected_before_write[scope-not_a_scope]` | 未知 scope 抛 `GrantInvalidStateError`；不落库 | passed |
| `test_unknown_enum_rejected_before_write[source-not_a_source]` | 未知 source 抛 `GrantInvalidStateError`；不落库 | passed |

- 基线其余参数取 HOME / CLOUD_UPLOAD / SELECTED / DEFAULT，避开 OFFICE 例外白名单干扰。
- 校验发生在数据库 Session 打开之前（`submit_request` 枚举解析在 `with self._db.session()` 之前）；断言 `service.list_grants() == []` 佐证未写入。

### OI-2 confirm 完整性负向（不用 verify 代替）

| 用例 | 断言要点 | 结果 |
| --- | --- | --- |
| `test_confirm_rejects_tampered_pending_before_issue` | 造 PENDING_CONFIRM 授权 → 隔离库直接篡改 `target_path` → 直接调 `confirm()`；抛 `GrantIntegrityError`；状态保持 `PENDING_CONFIRM`，未置 `ISSUED` | passed |

- 路径为 `confirm()` 入口（`_check_integrity` 先于 `_assert_transition`），未以 `verify()` 用例替代。

### OI-3 A 类载荷字段参数化篡改（mode / source / target_path / task_id / max_uses）

| 用例（参数化） | 篡改列 | 载荷复核 | 结果 |
| --- | --- | --- | --- |
| `test_a_class_field_tampered_rejected[mode_snapshot-home]` | `mode_snapshot` | 已纳入 `_integrity_payload`（`row.mode_snapshot`） | passed |
| `test_a_class_field_tampered_rejected[source-confirmed]` | `source` | 已纳入（`row.source`） | passed |
| `test_a_class_field_tampered_rejected[target_path-/other/path]` | `target_path` | 已纳入（`row.target_path`） | passed |
| `test_a_class_field_tampered_rejected[task_id-other-task]` | `task_id` | 已纳入（`row.task_id or ""`） | passed |
| `test_a_class_field_tampered_rejected[max_uses-5]` | `max_uses` | 已纳入（`str(row.max_uses)`） | passed |

- 五字段逐项篡改后经 `verify()` 触发 `_check_integrity`，均抛 `GrantIntegrityError`。
- **载荷复核结论**：上述五字段全部在 HMAC 载荷内，未发现字段漏保护或普通调用方可绕过的路径。

### OI-6 异常处理与资源清理

| 用例 | 断言要点 | 结果 |
| --- | --- | --- |
| `test_migration_create_all_failure_aborts_assembly` | 建表迁移阶段抛 `OperationalError`（模拟数据库异常）；异常穿透，`db_session` / `grant_service` 槽位均未挂 | passed |
| `test_recovery_failure_preserves_original_error_and_blocks_grant_slot` | 完整 `create_application([])` 装配链恢复失败；原始 `RuntimeError` 类型 / 消息保留；干净上下文复刻后授权槽位仍为 `None` | passed |
| `test_close_swallows_closer_failure_and_completes` | 清理阶段单个服务 `close` 抛错：异常被记录不外抛，上下文收尾完成、`is_closed=True`；清理路径不覆盖装配阶段原始异常 | passed |

## 4. 生产代码缺陷结论

- **未发现需要本轮定向整改的生产代码缺陷。**
- OI-3 复核：mode / source / target_path / task_id / max_uses 均进入 HMAC 载荷；篡改后完整性拒绝，无绕过路径。
- 本轮未以修改生产代码方式使测试通过；未发现字段漏保护、标签可重算绕过、状态可被普通路径改写等问题。

## 5. 未验证 / 观察项（不伪造通过）

| 编号 | 事项 | 状态 | 归属 |
| --- | --- | --- | --- |
| OI-4 | 跨独立 Database Engine、跨进程竞争 | 保持【未验证】边界，本轮未扩大范围 | 并发 / 部署专题 |
| OI-5 | 真实历史 Schema 5 列 / 约束 / 索引 / 关联一致性 | 保持【未验证】边界，本轮未取得真实旧库快照 | 数据迁移核对专题 |
| OI-6a | 装配中途异常时 QApplication 单例与 DB engine 的确定性自动回收 | **观察缺口**：`Ncm2Application.__init__` 在授权恢复阶段异常穿透，未触发 `context.close()` / `engine.dispose()`；本轮不改生产代码，未断言"已回收" | D4 启动健壮性专题 |
| OI-6b | 真实磁盘损坏 / 库锁定导致迁移中断的端到端场景 | 未在隔离环境安全模拟 | 后续专题 |
| OI-6c | 会话级事务异常回滚 | 既有 `tests/test_database.py::test_session_rollback_on_error` 覆盖（`session()` 上下文 `except → rollback`） | 既有覆盖 |

## 6. 正式库与隔离库未变证据

- 正式库 `F:\NCM\data\Database\library.db`：`919,183,360` 字节，最后写入 `2026-12-18 15:54:33`，本轮未连接、未修改。
- `F:\NCM\ncm2` 工作区内无任何 `.db` 遗留文件；测试数据库全部在 pytest 临时目录 `pytest-of-Lori\`，用例结束即弃。
- 未连接真实云盘；无云端写操作记录。

## 7. 测试结果与日志索引

| 范围 | 收集 | 结果 | 耗时 | 日志 |
| --- | --- | --- | --- | --- |
| 定向（授权 / 迁移 / 装配 / 韧性） | 97 | **97 passed**，0 skipped | 7.26s | `stage2d-impl_D3.1d_grant_service_pytest.txt` |
| 全量 `tests/` | 407 | **406 passed, 1 skipped** | 22.67s | `stage2d-impl_D3.1d_full_pytest.txt` |

- 唯一 skipped：`tests/test_path_guard.py::test_symlink_outside_rejected`（L81 `pytest.skip`），原因：当前环境无创建符号链接特权，WinError 1314（`pytest-of-Lori\...\escape.lnk`）；与 D3 授权无关，原状保留，未删除、未弱化。
- 全量无 failed、无 error；定向 / 全量日志均含 Python / pytest 版本头、工作目录、逐用例结果与 skipped 原因。

## 8. 提交追溯（本地回填后补）

- 本地主体提交 SHA：`<待回填>`
- 本地回填提交 SHA：`<待回填>`
- GitHub 归档提交 SHA：`<待回填>`
- 父提交 SHA：`<待回填>`
- 补证 diff：`stage2d-impl_D3.1d_rectify.diff`（仅两个测试文件，不含 `ncm2/src/`）。

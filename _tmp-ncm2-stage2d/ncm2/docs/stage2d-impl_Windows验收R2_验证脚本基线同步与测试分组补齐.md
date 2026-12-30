# NCM2.0 Windows 实机验收准备 R2 · 验证脚本基线同步与测试分组补齐

> 本批**只修验收工具链脚本，不改 NCM2 业务源码**。固定基线同步至 `187313be…`，158 个 `test_*.py` 补齐 G0–G4 定向分组，G5 全量兜底保留。静态 / AST / 隔离行为回归在 Windows 普通用户会话跑过；业务 pytest 与完整验证流程本轮未执行。隔离静态与回归结果不冒充 Windows / NTFS 实机业务验收。

## 1. 基线与环境

| 项 | 值 |
|---|---|
| 开工基线 HEAD | `187313be4e2c7be64955b1cfcf20fa1ad0ad11e9`（E2 R1 Raw 留证提交，本地与 origin/main 平齐） |
| 本批功能提交 | `3d375283f45aa22ed81a75372cfa23ee382a3b05`（main，已 push） |
| push 后 `origin/main` | `3d375283f45aa22ed81a75372cfa23ee382a3b05`（本地 HEAD 与远端平齐，无未推送差异） |
| 远端仓库 | `https://github.com/loriYu/AO3Reader.git`，分支 `main` |
| 工程内前缀 | `_tmp-ncm2-stage2d/ncm2/` |
| Windows 主机 | Windows 11 专业版 Build 22000，x64；用户 `KEFIRA\Lori`（非管理员） |
| PowerShell | 7.6.4（pwsh）；git 2.56.1.windows.1 |
| Python（sandbox base） | 3.13.16（标准库；base 环境未装业务依赖）；py launcher 默认 3.14 |
| 业务依赖状态 | 本机既有隔离根 `.venv` 为空，PySide6 / SQLAlchemy / cryptography / pytest 尚未在本机安装；版本下限见 `requirements.txt`（SA>=2.0、PySide6>=6.7、cryptography>=42），待隔离根 venv 建装后实测 |

> 提交通道说明：本机 git 凭据为 `kefira0605`，对 `loriYu/AO3Reader` push 返回 403（无写权限）；本机无 gh CLI。最终经云主机 VM（gh 登录 `loriYu`，仓库 push=true）完成提交与推送。VM 克隆基线 blob 与本机基线逐字节一致，应用补丁后两脚本 blob 与本机改后版逐字节一致（见 Raw 核验记录）。

## 2. 本批改动（仅 2 个验收脚本，无业务源码改动）

| 文件 | 改动 |
|---|---|
| `scripts/Run-WindowsVerify.ps1` | 固定基线 `1be266b6…` → `187313be…`（注释行 + `$BaselineSha` 默认值）；G0 / G1 / G2 / G4 定向分组补齐；G5 全量兜底保留。校验逻辑、隔离根规则、拒绝行为代码未改。 |
| `scripts/check_windows_script_static.py` | `EXPECTED_BASELINE` `1be266b6…` → `187313be…`；静态规则、AST 检查、危险动作清单未改。 |

改动规模：2 files changed，104 insertions(+)，7 deletions(-)。

## 3. 固定基线核对

- 两脚本默认基线均为 `187313be4e2c7be64955b1cfcf20fa1ad0ad11e9`；静态检查 A1 比对 PASS。
- 精确 SHA 校验未取消、未弱化、未跳过；基线不符仍按既有退出码拒绝。
- 排查范围：`scripts/` 下已无旧基线 `1be266b65994f04c499dcf83f216d40d58144ac5`。`docs/` 下历史 `result.txt`、历史交付报告、`windows-verify-delivery/` 冻结附件包文档仍标注旧基线与旧字节/SHA，属历史台账与冻结版本，本轮不批量回填（见第 8 节挂账）。

## 4. 测试分组补齐（158 个）

### 4.1 覆盖核对

- 实际 `tests/test_*.py`：158；分组清单 listed：158；缺失 `[]`；多余 `[]`（VM 侧独立 glob 复核一致）。
- G5 `full_suite` 兜底：执行 `tests/` 全量，不设跳过清单；定向分组遗漏由 G5 全量覆盖。
- A2 静态检查强制 158/158 覆盖，不放宽、不删除清单校验、不为通过而跳过新测试。

### 4.2 分组计数与用途

| 分组 | 数量 | 用途 |
|---|---|---|
| G0_d5_d6_security | 32 | 授权 / 审计 / 确认 / 策略 / 路径守卫 / 上下文 / 锁竞态 / 隔离边界 / 依赖边界 / 权威上下文 / 跨进程授权与签名分发 |
| G1_d7_a_to_f | 88 | 归档 / 来源探测 / 识别清洗 / 标签平台 / 广告规则 / 待整理 / 预览 / 原因归类 / 云 E1–E2 / 导入装配 / 元数据服务等业务链路 |
| G2_production_gate | 6 | 生产门禁 / 可信模式 / 应用启动装配集成 |
| G3_g0_new | 4 | 既有 G0 新批次定向用例 |
| G4_qt_ui | 30 | Qt / offscreen UI 界面与闭环 E2E（起 QApplication / MainWindow） |
| G5_full_suite | — | 全量兜底（`tests/`），不计入定向条目 |

跨组重叠（2 处，属合理准入审计门 / offscreen 闭环重叠）：
- `test_d6_entry_audit_gate.py`：G0 + G2；
- `test_d5_three_paths_chain.py`：G0 + G4（授权写路径收口，MainWindow offscreen 闭环）。

### 4.3 G0_d5_d6_security（32）

```
test_d4_grant_entry.py
test_d5_grant_task_chain.py
test_d5_r2_batch_grant.py
test_d5_r2_empty_change.py
test_d5_task_chain_concurrency.py
test_d6_audit_chain.py
test_d6_audit_service.py
test_d6_c_confirm.py
test_d6_c_workflow_version.py
test_d6_entry_audit_gate.py
test_d6_mode_switch.py
test_d6_mode_version.py
test_d6_permission_denied_audit.py
test_grant_service.py
test_entry_point.py
test_entry_contract.py
test_permit.py
test_policy_gate.py
test_path_guard.py
test_hash_service.py
test_context.py
test_grant_startup_resilience.py
test_zzz_grant_startup_wiring.py
test_d5_three_paths_chain.py
test_config_trial_isolation.py
test_d_alpha_dependency_boundary.py
test_d_beta_context_events.py
test_d_delta_authoritative_context.py
test_d_delta_r1_batch_lock_race.py
test_source_policy_wide.py
test_uv7a_cross_process.py
test_uv7b_signing.py
```

### 4.4 G1_d7_a_to_f（88）

```
test_archive.py
test_archive_service.py
test_archive_task.py
test_archive_probe_c2r1.py
test_ingest_archive.py
test_ingest_innext_a.py
test_ingest_pipeline.py
test_d7_e1_cloud_reconcile.py
test_d7_e1_r1_cloud_read_assembly.py
test_d7_e2_upload_service.py
test_d7_e3_delete_service.py
test_d7_e4_clean_service.py
test_d7_e4_crypto_vault.py
test_d7_e4_identity.py
test_d7_e4r1_1_review_persist_redact.py
test_d7_e4r1_2_remote_link_reverify.py
test_d7_e4r1_3_remote_version_authority.py
test_d7_e4r1_clean_identity.py
test_d7_e4r1_redact_wiring.py
test_d7_e4r1_review_gate.py
test_d7_e4r1_vault_unlock.py
test_d7_e4_redact_ext.py
test_d7_e4_review_service.py
test_d7_e4_vault_migration.py
test_d7_f1_local_ingest_chain.py
test_d7_f2_permission_task_chain.py
test_d7_f3_cloud_isolation_chain.py
test_d7_f4_concurrency_idempotency.py
test_d7_f5_backup_restore_rollback.py
test_d7_f_batch_integration.py
test_database.py
test_schema_migration.py
test_recovery.py
test_scheduler.py
test_task_recovery_runtime.py
test_progress.py
test_tasks.py
test_library_reader.py
test_tags_group_preservation.py
test_gateway.py
test_history_reader_c2.py
test_task_entry_integration.py
test_versions_c1.py
test_writer_batch_scope.py
test_writer_batch_task.py
test_writer_metadata.py
test_a26_r7_archive_source_probe.py
test_a26_r8_legacy_sources.py
test_b2_task_action.py
test_b2b_identify_engine.py
test_b2b_intro_clean.py
test_b2b_recognition_engine.py
test_b2b2_identify_service.py
test_c2c5_ad_clean_service.py
test_completion_scan_b1.py
test_d7_e1_r2_http_readonly.py
test_d7_e1_r3_credential_scheme.py
test_d7_e1_r4_loopback_host.py
test_d7_e2_r2_overwrite_scheduler.py
test_ingest_ignore_j1.py
test_library_reader_d82.py
test_ncm2_c1_rule_store.py
test_ncm2_c1_target_scope.py
test_ncm2_d85_r2_rules_catalog.py
test_ncm2_p1b_ad_diagnosis.py
test_ncm2_p1b_engine.py
test_ncm2_p1b_rules_data.py
test_ncm2_p1b_service.py
test_ncm2_p1b_suggestion.py
test_ncm2_p2_r2_junk_line.py
test_ncm2_p3_2_author_body_fallback.py
test_ncm2_p3_2_snapshot_parity.py
test_ncm2_p3_3_import_wiring.py
test_ncm2_p3_3_r2_single_scan.py
test_ncm2_p3_3_r3_resource.py
test_ncm2_p3_3_r4_discard_state.py
test_ncm2_p3_3_txt_meta.py
test_ncm2_p3_b1_tag_platform.py
test_ncm2_p3_b2_reextract_completion.py
test_ncm2_p3_b3_tag_platform_wiring.py
test_ncm2_tag_recovery_investigation.py
test_tag_recovery_service.py
test_tag_recovery_writer.py
test_pending_completion_grouping_b1.py
test_pending_service.py
test_preview_service.py
test_reasons_b1.py
test_writer_metadata_edit_loop.py
```

### 4.5 G2_production_gate（6）

```
test_d7_batch_d_production_gate.py
test_d5_r3_empty_change_production.py
test_d6_entry_audit_gate.py
test_d7_batch_d_r2_application_boot.py
test_d7_batch_d_r2_trusted_mode.py
test_ncm2_c1_app_integration.py
```

### 4.6 G3_g0_new（4）

```
test_g0_d5_6_delete_identity_recheck.py
test_g0_d5_9_empty_change_audit_events.py
test_g0_d5_9_grant_only_deny_audit.py
test_g0_d5_10_write_bypass_four_check.py
```

### 4.7 G4_qt_ui（30）

```
test_ui_app.py
test_ui_b5.py
test_ui_c2_history.py
test_ui_c2_r2_privacy.py
test_ui_preview_consistency.py
test_writer_preview_consistency.py
test_d6_d_ui_presentation.py
test_d6_d_privacy_leak_closure.py
test_d6_d_privacy_platform_search.py
test_d5_three_paths_chain.py
test_b2_library_multiselect.py
test_b2_r1_detail_privacy.py
test_b2b2_identify_ui.py
test_c2c5_r3_ui_loop.py
test_d_gamma_security_status_ui.py
test_detail_preview_ui.py
test_ncm2_c1_rule_ui.py
test_ncm2_p1b_ui.py
test_ncm2_p3_b3_tag_platform_ui.py
test_ncm2_d88_range_filter.py
test_tag_recovery_ui.py
test_ui_archive_d85.py
test_ui_import_d83.py
test_ui_import_meta_edit_loop.py
test_ui_library_d82.py
test_ui_meta_edit_loop.py
test_ui_pending_completion_e2e_b1.py
test_ui_pending_scan_b1.py
test_ui_pending.py
test_ui_trial_import_loop.py
```

## 5. 静态检查与隔离行为回归结果（Windows 普通用户会话）

### 5.1 静态检查（`check_windows_script_static.py`）

- 全部 `[PASS]`，退出码 0。
- A1 基线：期望 `187313be…`，实测 `187313be…`，通过。
- A2 分组覆盖：缺失 `[]`，多余 `[]`。
- 三脚本（主脚本 / 公共模块 / 回归脚本）AST 解析：0 parse errors。
- 隔离变量（`NCM2_DATA_DIR`、`QT_QPA_PLATFORM`、`PYTHONPATH`）、云端凭据变量清除、RunId/RootId、结果隔离、拒绝行为、危险动作清单等静态项均 PASS。

### 5.2 隔离行为回归（`test_windows_verify_isolation.ps1`）

- 汇总：`PASS=253 FAIL=0 SKIP=9`，回归退出码 0。
- 拒绝行为覆盖：基线不匹配 / 脏仓库（含未跟踪 `??`）拒绝；非法 WorkRoot（磁盘根、用户主目录、工程目录、LOCALAPPDATA 本身、TEMP 下普通目录及深层子级）拒绝；repo 为 Junction 拒绝；data 子目录符号链接拒绝；内部嵌套链接拒绝；祖先路径链链接拒绝；根身份不符（缺标记 / RootId 不匹配 / 路径不匹配）拒绝；期望子目录缺失或被替换为文件拒绝。
- W1 段两个 `[FAIL]` 为故障注入替身预期用例（T3 恢复失败、T4 清理失败），属三态分流设计内的预期失败，不是真实回归失败；回归全局退出码 0。
- SKIP 项：Linux 不可可靠模拟的 Windows 权限位 / 不可枚举目录分支，以及本机无 symlink 特权的链接用例（见第 6 节）。

### 5.3 本轮明确未执行

- 未运行 `Run-WindowsVerify.ps1` 完整业务流程；未执行业务 pytest；未安装依赖；未创建或修改既有数据库。
- 未跑既有隔离根 `.venv` 内任何业务用例（该 venv 当前为空）。

## 6. symlink / Junction 实机实况

### 6.1 Junction（真实创建并拒绝通过）

- C3：repo 为 Junction → 拒绝清理；外部目标 keeper 可读，keeper 内容 / SHA-256 未变。
- C10-P：TEMP 上级为 Junction → 拒绝隔离根；外部目标 keeper 可读，SHA-256 未变。
- Junction 普通用户可创建，本批为真实 Junction 实测，非替身。

### 6.2 Symlink（如实 SKIP，未 mock）

- C2 根自身链接、C4 data 子目录符号链接、C5 内部嵌套链接、C10 祖先链 symlink：均 `[SKIP]`，原因为 `Administrator privilege required for this operation`。
- 普通用户无 `SeCreateSymbolicLinkPrivilege`，开发者模式未开启（注册表 `AllowDevelopmentWithoutDevLicense` 为空）。
- SKIP 如实记录，不用替身 / mock 冒充通过；未为本轮测试提权，未开启开发者模式。

## 7. DPAPI 现状（未验收，挂账）

- `src/ncm2/security/signing.py` 含 win32 DPAPI 后端：ctypes 直调 `crypt32` 的 `CryptProtectData` / `CryptUnprotectData`（`_DATA_BLOB` 结构，kernel32），`IMPLEMENTATION_STATUS = IMPLEMENTED_LIVE_UNVERIFIED`，代码注明需在真实 Windows 环境复测。
- `src/ncm2/security/vault.py` 走 PBKDF2-HMAC-SHA256 + Fernet，不经 DPAPI。
- 本机无 pywin32（`win32api` 不可导入）；DPAPI 密封 / 解封未在本机实机验证，**不得标记为通过**。
- 挂账：Windows DPAPI 后端实机密封 / 解封 / 身份与上下文一致性复测。

## 8. 边界与挂账

### 8.1 本批边界（已遵守）

- 未触碰 NCM1 正式库 / 正式资料目录；未触碰 `F:\NCM\data_ncm2` 与 trial 库。
- 未连接真实云端，未使用真实凭据；未执行上传 / 覆盖 / 删除 / 迁移 / 清理。
- 生产写门禁未解除；缤纷 S3 继续暂停；小蓝 S4 暂停守卫保持；未启动 E3 / E4。
- 未改动 D 链既有授权、审计、锁定、fail-closed 机制；未改业务源码。

### 8.2 挂账事项

1. 本机业务依赖 venv 建装，以及完整 `Run-WindowsVerify` 业务 pytest（G0–G4 + G5 全量）在本机 Windows / NTFS 上的实跑结果。
2. DPAPI 后端实机密封 / 解封复测；pywin32 或 ctypes 路径在本机的可用性。
3. Symlink 防护分支在具备特权（管理员或开发者模式）环境下的真实实测；当前以 Junction + 代码审查覆盖。
4. 真实 Cloudreve v4 / WebDAV / S3 上传协议、SigV4、分片 / 断点续传、真实 Vault 与凭据解析、真实网络错误分类等后端联调，继续挂账（与本批工具链脚本无关）。
5. `docs/` 历史台账与 `windows-verify-delivery/` 冻结附件包仍标旧基线 `1be266b…` 及旧字节 / SHA；待下一轮附件包重打包时随新基线一并回填，本轮不手工伪造版本台账。

## 9. 下一步

本批仅收口验收工具链脚本（基线 + 分组）。业务 pytest 与 Windows 实机验收待隔离根 venv 建装后准入。本轮停止施工，等待 ChatGPT 独立复核。

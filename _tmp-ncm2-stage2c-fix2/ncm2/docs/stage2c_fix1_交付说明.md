# NCM 2.0 批次 C fix1 定向整改交付说明

## 一、提交信息

| 项 | 值 |
| --- | --- |
| 分支 | `feat/ncm2-base` |
| fix1 新提交 SHA | `6030f4f201a4346c56c63db0a744b4f348bec0d7` |
| 父提交 | `0bd0323acc458cce55a162c90ff248a6e9ee1a8d`（批次 C 交付说明最后文档增量提交） |
| 上游业务基线 | 批次 C 业务提交 `061e17c5f010e4acb638c5e5fbf908613d781a6e`（父 `08f61af57f3c9f625cee598c3f86df913fbe80c1` = 批次 B fix3） |
| 提交性质 | 定向整改增量提交；不覆盖批次 C 历史提交，不进入批次 D |
| 提交说明 | `stage2c fix1: 归档目录受控化、duplicate 副本核验、留痕补偿与读取边界核对` |

## 二、本轮整改对照（独立复核四项）

### P1-1 归档目录创建必须经 M5b

- 删除服务层 `_target_path()` 内的 `mkdir(parents=True, exist_ok=True)` 直接目录创建副作用；该方法现在只派生目标 `Path`。
- 副本写入所需父目录由经 M5b `WRITE` 下发的受控本地适配器在 `PathGuard` 守卫目录内部创建；目录创建未挪到其他服务类规避。
- 静态测试断言服务层源码无 `mkdir / makedirs / unlink / os.replace / shutil.copy` 等直接文件副作用调用（注释除外）。
- 行为测试：无合法许可时入口 `denied`，目标父目录不落地。

### P1-2 duplicate 复用前必须核验共享副本

- 新增 `_probe_copy()`：`PathGuard` 解析 → 存在性 → 重算副本 SHA256，比对记录 `archive_sha256` / `source_sha256`，返回 `verified / missing / mismatch`。
- duplicate 复用前先 `_probe_copy`：缺失标 `missing`、哈希不符标 `mismatch`、记录自身副本 / 源哈希不一致标 `mismatch`；核验通过才落 `duplicate + verified`。
- 不健康时落一条状态异常的 duplicate 条目供审计，返回 `failed`；不新建副本、不静默覆盖旧副本。
- `verify_book()` 移除对 duplicate 的无条件跳过，全部条目统一走 `_probe_copy`。

### P2-1 留痕异常补偿

- 回读通过后同一事务 `_stage_pending()` 落 `book_files` 指纹 + `pending` 条目；独立短事务 `_mark_verified()` 转 `verified`。
- `_stage_pending` 失败 → `uncertain`，副本保留、不记成功；`_mark_verified` 失败 → `uncertain`，条目停留 `pending`。
- 新增 `reconcile_pending(book_id=None)` 补偿复核：健康转 `verified`、缺失 `missing`、不一致 `mismatch`；不删除任何副本文件。
- 未覆盖：副本已落盘但连 `pending` 条目都未落库的纯孤儿目录，靠目录扫描识别归后续专题；本轮不自动删除无法确认身份的文件。

### P2-2 读取安全边界核对

- `HashService.hash_file` 为无状态纯只读计算（`rb` 流式分块、无写删），归允许的只读例外；调用路径先经 `PathGuard.resolve`，对象身份由入口 `object_hash` 预检查承担。
- 源字节读取经 M5b `READ_ONLY_QUERY`，副本写入经 M5b `WRITE`；未改 HashService，未改 M5b 已验收核心契约。

## 三、源码变更清单

| 文件 | 变更 |
| --- | --- |
| `src/ncm2/library/archive_service.py` | 本轮唯一改动源码：去服务层 mkdir；新增 `_probe_copy`；duplicate 复用前核验；`verify_book` 不再跳过 duplicate；分阶段 `_stage_pending` / `_mark_verified`；新增 `reconcile_pending`；`_upsert_file_in_session` 供同事务复用；读取 / 哈希边界口径写入模块 docstring |

未改动：M5b 入口 / 适配器 / 许可、M6 任务中心 / 调度器 / 恢复、HashService、PathGuard、ORM 表结构与既有批次 C 其他源码。

## 四、新增 / 修改测试清单

修改 `tests/test_archive_service.py`（原 15 例 + 新增 8 例，合计 23 例）：

| 新增用例 | 覆盖复核要求 |
| --- | --- |
| `test_service_source_has_no_direct_mkdir` | 静态断言服务层无直接目录 / 文件写副作用调用 |
| `test_write_without_permit_does_not_create_archive_dir` | 无合法许可不得创建归档目录、不落地文件 |
| `test_duplicate_after_copy_deleted_rejects_false_success` | 删副本后再归档，拒绝虚假成功，不重建 / 覆盖 |
| `test_duplicate_after_copy_tampered_rejects_false_success` | 篡改副本后再归档，拒绝虚假成功，旧副本不被覆盖 |
| `test_verify_detects_damaged_shared_duplicate_copy` | duplicate 共享副本损坏，`verify_book` 识别（不跳过 duplicate） |
| `test_pending_entry_reconciled_after_restart` | 中断后条目停留 pending，重启补偿核验健康转 verified |
| `test_reconcile_pending_damaged_copy_marked_mismatch` | pending 对应副本损坏，补偿核验标 mismatch，文件保留 |
| `test_db_commit_failure_returns_uncertain_and_keeps_copy` | 留痕提交失败不返回成功，副本 / 源保留，无 verified 记录 |

健康复用既有 `test_duplicate_archive_reuses_existing_copy` 覆盖（未重复新增）。`tests/test_archive_task.py`（5 例）本轮未改。

## 五、全量回归

- 原始日志：`docs/stage2c_pytest_result_fix1.txt`
- 结果：**254 passed, 1 skipped in 14.01s**（批次 C 基线 246 passed / 1 skipped + 本轮新增 8 例；原始逐行日志见日志文件）。

## 六、隔离边界证据

| 项 | 状态 |
| --- | --- |
| 正式库 `F:\NCM\data\Database\library.db` | 919,183,360 字节，mtime 2026-12-18 15:54:33（早于本轮 12-19）；books=40789、book_files=42285；本轮未连接、未写入、未迁移 |
| 隔离库 `F:\NCM\data_ncm2\Database\ncm2.db` | 184,320 字节，`schema_version=5`；`books / book_files / book_archive_entries` 均 0 行；测试副本落在用例临时目录 |
| 旧版 `app/novelcloud/`、`dev/` | 本轮 `git add` 严格限定 `ncm2/` 路径；未纳入、未修改任何旧版文件；工作区残留改动时间戳早于本轮 |
| 云端动作 | 未接入云盘账户；无上传 / 下载 / 同步 / 云端删除；无回收站 / 批量清理 / 正式迁移 |
| 文件副作用 | 源读取经 M5b `READ_ONLY_QUERY`，副本写入经 M5b `WRITE`；归档服务未直连适配器 |

## 七、归档目录与文件清单（fix1 提交内）

```
ncm2/
├── src/ncm2/library/archive_service.py        (修改)
├── tests/test_archive_service.py               (修改, 15 → 23 例)
└── docs/
    ├── stage2c_批次C设计说明.md               (追加 §十 fix1 口径)
    ├── stage2c_fix1_交付说明.md                (新增, 本文件)
    └── stage2c_pytest_result_fix1.txt          (新增, 全量原始日志)
```

## 八、已知问题、未实现内容与后续依赖

1. 纯孤儿副本（副本已落盘、`pending` 条目也未落库）的目录扫描识别归后续专题；本轮不自动删除无法确认身份的文件。
2. 失败副本（回读 mismatch / 写入失败）是否自动清除暂存副本，沿用批次 C 口径留后续明确；本轮不新增删除路径。
3. 归档浏览 UI、版本差异可视化、跨进程 / 多写者并发版本锁、归档打包 / 分片 / ZIP 全局索引，均沿用批次 C 未决项，本轮不补。
4. 正式库迁移须等 02 专题批准方案；隔离库 schema 升级与正式库结构对齐不在本轮范围。

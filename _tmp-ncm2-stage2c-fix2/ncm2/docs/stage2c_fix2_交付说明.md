# NCM 2.0 批次 C fix2 定向整改交付说明

## 一、提交信息

| 项 | 值 |
| --- | --- |
| 分支 | `feat/ncm2-base` |
| fix2 业务提交 SHA | `f8207577e4ed71e67aee738951eacfdf0ecad004` |
| 父提交 | `815c5d64a21a95189c94c1b2bd76a0726f2ab4d1`（fix1 docs 回填提交） |
| fix2 docs 回填提交 SHA | 随本提交一并归档（见归档仓库 HEAD） |
| 上游基线 | fix1 业务提交 `6030f4f201a4346c56c63db0a744b4f348bec0d7`；fix1 远端归档 `d512d4b9864eaec006d5801b357107c3b9b6ba0d` |
| 提交性质 | 定向整改增量提交；不覆盖批次 C / fix1 历史提交，不进入批次 D |
| 提交说明 | `stage2c fix2: 创建式受控写入、严格哈希核验、_mark_verified 状态守卫` |

## 二、本轮整改对照（独立复核两个 P1 + 一个 P2）

### P1-1 禁止并发归档覆盖目标副本

- 问题：旧 `LocalFileGateway.write_bytes()` 用临时文件 + `os.replace(tmp, p)` 无条件覆盖；归档服务在 M5b 执行前做 `archive_path.exists()` 预检，检查与写入之间存在 TOCTOU 窗口，可能覆盖检查之后出现的目标文件。
- 整改：
  - 适配器新增 `write_bytes_new(path, data)`：`PathGuard` 解析 → 守卫目录内创建父目录 → `p.exists()` 预检 → `os.open(p, O_CREAT|O_EXCL|O_WRONLY, 0o644)` 原子创建；`FileExistsError` 与预检存在均抛 `TargetExistsError`；写入失败清理已新建目标后抛 `GatewayError`。
  - 新增 `TargetExistsError(PermitError)`，归入 `PermitError`，入口既有 `except PermitError → denied` 映射不变。
  - 入口 `WRITE` 分支按 payload 标志 `create_only=True` 走 `write_bytes_new`；默认无标志仍走原 `write_bytes`，既有覆盖语义保留（writer 走 `METADATA_WRITE`，不受影响）。
  - 服务层 `archive()` 删除业务层 `exists()` 预检；写入 payload 带 `"create_only": True`。存在性检查完全落在适配器内部，与创建同处入口目标锁（`_target_lock`）保护范围。
- 边界：进程内同目标串行由入口目标锁保证；**跨进程并发仍列为后续专题**，本轮不做跨进程锁。未修改 M5b 已验收安全契约；新增受控创建能力沿用原有 WRITE 许可、PathGuard 与执行凭证验证。

### P1-2 修复空 / 非法哈希导致的虚假 verified

- 问题：旧 `_probe_copy()` 仅在 `expect_archive_sha` 为真时比较哈希；空哈希跳过校验，可能返回 verified。
- 整改：
  - 模块级 `_SHA256_RE = re.compile(r"[0-9a-f]{64}")` + `_valid_sha256(value)` 辅助函数。
  - 统一严格顺序：无路径 → `missing`；路径不可解析 → `missing`；副本不存在 → `missing`；`archive_sha` 必须为合法 64 位小写十六进制，否则 `mismatch`；`source_sha` 同样校验，否则 `mismatch`；重算实际副本哈希；`actual != archive_sha` → `mismatch`；`archive_sha != source_sha` → `mismatch`；全部通过才 `verified`。
  - 缺失字段、长度非法、非十六进制字符均不得跳过比较；`verify_book`、duplicate 复用、`reconcile_pending` 三处共用同一严格核验逻辑。

### P2 `_mark_verified` 不得静默成功

- 问题：记录不存在时旧 `_mark_verified()` 不抛异常，调用方仍可能返回成功。
- 整改：
  - `entry_id` 不存在：抛 `RuntimeError("待核验归档条目不存在")`。
  - 状态守卫：仅允许 `pending → verified`；非 `pending`（如 `mismatch / missing`）抛 `RuntimeError("条目状态为 X，仅 pending 可转 verified，拒绝改写")`。
  - 事务提交失败由会话上下文回滚并上抛；`archive()` 既有 `except Exception → uncertain` 捕获，调用方不得在状态转换未成功时返回归档成功。

## 三、源码变更清单

| 文件 | 变更 |
| --- | --- |
| `src/ncm2/core/local_gateway.py` | 新增 `write_bytes_new()` 创建式写入；导入 `TargetExistsError`；既有 `write_bytes` / `write_text` / `copy` / `rename` 等方法未改语义 |
| `src/ncm2/security/errors.py` | 新增 `TargetExistsError(PermitError)`；其余错误类型未动 |
| `src/ncm2/security/entry_point.py` | `WRITE` 分发按 `payload.create_only` 选择 `write_bytes_new`；许可校验、对象预检查、目标锁、异常映射链未改 |
| `src/ncm2/library/archive_service.py` | 删除服务层 `exists()` 预检；WRITE payload 加 `create_only: True`；`_probe_copy` 严格哈希校验（正则 + 辅助函数）；`_mark_verified` 抛异常 + 状态守卫；新增 `import re` |
| `tests/test_archive_service.py` | 新增 12 例（23 → 35）；导入 `threading`；新增 helper `_first_archive`、`_rewrite_entry_hash` |

未改动：M5b 入口 / 适配器许可契约、M6 任务中心 / 调度器 / 恢复、HashService、PathGuard、ORM 表结构与既有批次 C / fix1 其他源码。

## 四、新增 / 修改测试清单

修改 `tests/test_archive_service.py`（fix1 23 例 + 本轮新增 12 例，合计 35 例）：

| 新增用例 | 覆盖复核要求 |
| --- | --- |
| `test_second_archive_same_target_rejected_and_bytes_kept` | 目标原本已存在：归档拒绝，原文件哈希 / 字节不变 |
| `test_concurrent_archive_same_target_at_most_one_wins` | 双线程 `Barrier` 并发归档同一资料同一版本目标：最多一个成功，另一个拒绝，落盘副本字节 == 源内容 |
| `test_gateway_create_only_rejects_existing_target` | 适配器直调 `write_bytes_new`：已存在抛 `TargetExistsError`，原文件不改 |
| `test_empty_archive_sha_not_verified` | `archive_sha256` 为空不能 verified |
| `test_empty_source_sha_not_verified` | `source_sha256` 为空不能 verified |
| `test_bad_archive_sha_format_not_verified` | `archive_sha256` 长度非法（63 位）不能 verified |
| `test_bad_source_sha_format_not_verified` | `source_sha256` 含非十六进制字符（`z`×64）不能 verified |
| `test_mismatch_empty_hash_stays_mismatch_after_verify` | 原本 mismatch 的空哈希记录经 `verify_book` 后仍不得变成 verified |
| `test_mark_verified_pending_transitions_to_verified` | pending 记录存在，正常转 verified |
| `test_mark_verified_missing_entry_raises` | `entry_id` 不存在抛异常，返回 uncertain / failed，不返回 success |
| `test_mark_verified_non_pending_not_overwritten` | 记录已为 mismatch，直调不能被改成 verified，状态仍 mismatch |
| `test_mark_verified_commit_failure_not_false_success` | 注入提交失败，返回 uncertain / failed，无 verified 记录 |

并发用例重复跑 5 次无 flaky。`tests/test_gateway.py`、`tests/test_entry_point.py`、`tests/test_archive_task.py` 本轮未改。

## 五、全量回归

- 原始日志：`docs/stage2c_pytest_result_fix2.txt`
- 结果：**266 passed, 1 skipped in 15.07s**（fix1 基线 254 passed / 1 skipped + 本轮新增 12 例；原始逐行日志见日志文件）。
- 环境：`F:\NCM\rt\venv\Scripts\python.exe`（Python 3.13.18，PySide6 / Qt 6.12.0，SQLAlchemy 2.1.9，pytest 9.2.0），`QT_QPA_PLATFORM=offscreen`，工作目录 `F:\NCM\ncm2`。

## 六、隔离边界证据

| 项 | 实测 / 记录 |
| --- | --- |
| 正式库 `F:\NCM\data\Database\library.db` | 绝对路径 `F:\NCM\data\Database\library.db`；大小 **919,183,360 字节**；mtime **2026-12-18 15:54:33**（早于本轮 12-19，本轮未被触碰）；`schema_version=1`；`books=40789`、`book_files=42285`；与本轮开始前基线逐项一致 |
| 正式库连接 / 写入情况 | 本轮探针以 `file:...?mode=ro` 只读 URI 打开，未开写连接、未提交写事务；测试代码与脚本路径均指向隔离库。**证据口径说明**：进程内是否存在其他写连接无法从本进程独立证明，mtime / size 未变为未写入的旁证；此项按报告证据记录，不写作"实测无任何写连接" |
| 隔离库 `F:\NCM\data_ncm2\Database\ncm2.db` | 184,320 字节，`schema_version=5`；`books / book_files / book_archive_entries` 均 **0 行**；mtime 2026-12-19 13:15:32（测试运行产生）；测试副本落在用例临时目录 |
| 旧版 `app/novelcloud/`、`dev/` | 本轮 `git add` 严格限定 `ncm2/` 路径；未纳入、未修改任何旧版文件；工作区残留改动均为历史遗留，时间戳早于本轮 |
| 云端动作 | 未接入云盘账户；无上传 / 下载 / 同步 / 云端删除；无回收站 / 批量清理 / 正式迁移 |
| 文件副作用 | 源读取经 M5b `READ_ONLY_QUERY`；副本写入经 M5b `WRITE`（创建式）；归档服务不直连适配器 |

## 七、归档目录与文件清单（fix2 提交内）

```
ncm2/
├── src/ncm2/core/local_gateway.py              (修改)
├── src/ncm2/security/errors.py                 (修改)
├── src/ncm2/security/entry_point.py            (修改)
├── src/ncm2/library/archive_service.py         (修改)
├── tests/test_archive_service.py                (修改, 23 → 35 例)
└── docs/
    ├── stage2c_批次C设计说明.md                (追加 §十一 fix2 口径)
    ├── stage2c_fix2_交付说明.md                 (新增, 本文件)
    └── stage2c_pytest_result_fix2.txt           (新增, 全量原始日志)
```

## 八、已知问题、未实现内容与后续依赖

1. 跨进程 / 多写者并发版本锁：本轮仅进程内目标锁串行；跨进程同一目标的并发创建式竞争归后续专题。
2. 纯孤儿副本（副本已落盘、`pending` 条目也未落库）的目录扫描识别归后续专题；本轮不自动删除无法确认身份的文件。
3. 失败副本（回读 mismatch / 写入失败）是否自动清除暂存副本，沿用批次 C / fix1 口径留后续明确；本轮不新增删除路径。
4. 归档浏览 UI、版本差异可视化、归档打包 / 分片 / ZIP 全局索引，均沿用批次 C 未决项，本轮不补。
5. 正式库迁移须等 02 专题批准方案；隔离库 schema 升级与正式库结构对齐不在本轮范围。

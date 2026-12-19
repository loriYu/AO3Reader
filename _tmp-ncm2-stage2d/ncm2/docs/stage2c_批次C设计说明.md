# NCM 2.0 批次 C 设计说明：本地归档、版本留痕与内容一致性核验

- 分支：`feat/ncm2-base`
- 上游基线：批次 B fix3（本地 `08f61af`；归档 `89e5847`），226 passed / 1 skipped
- 范围：本地资料归档、版本留痕、归档前后 / 版本间一致性核验、M6 任务接入
- 隔离边界：只做本地归档与版本留痕；不接云盘账户，不做云端上传 / 下载 / 同步 / 删除，不实现回收站或批量清理，不迁移 / 接管正式数据库，不改正式资料目录，不顺手重构旧版 `app/`、`dev/`，不修改 M5b、M6 已验收核心安全契约。

## 一、现状盘点（先复用，不重复造轮子）

| 既有能力 | 位置 | 批次 C 复用方式 |
| --- | --- | --- |
| SHA256 原始字节哈希 | `core/hash_service.py` `HashService` | 归档前 / 后 / 历史版本一致性核验唯一依据；不看文件名、扩展名、mtime |
| 路径边界与 TOCTOU 快照 | `core/path_guard.py` `PathGuard` | 源路径、归档目标路径解析与越界 / 重解析点复核 |
| 受控本地读写 | `core/local_gateway.py` `LocalFileGateway` | 源字节只读；副本可逆写入；覆盖替换走受保护副作用 |
| 归档暂存 / 回读 / 安全替换 | `core/archive_storage.py` `ArchiveStorage` | 副本暂存回读校验、既有归档安全替换（失败保留旧副本） |
| 统一副作用执行入口 | `security/entry_point.py` `ProtectedOperationEntry` | 许可签发、要素校验、对象哈希预检查、目标串行锁、单次凭证消费 |
| 隔离库元数据写 | `core/metadata_gateway.py` `MetadataGateway` | 既有 books 写回；本批归档记录为本地可逆留痕，按服务层事务落库（见 §五） |
| 任务中心 | `tasks/repository.py / scheduler.py / recovery.py` | 批量 / 耗时归档任务登记、进度日志、失败留痕、中断恢复口径 |
| 隔离路径 | `config.py` `Ncm2Paths` | `Library`（源）、`Archive`（副本）、`Temp`（暂存）、隔离库 |

### 既有缺口（本批落地）

- 无资料文件身份与归档 / 版本记录模型；books 表仅台账元数据，正文文件路径未建模。
- 无归档编排流程（核验 → 暂存 → 回读校验 → 留痕）。
- 无版本历史与重复 / 变化判定。
- 无归档副本与历史版本的一致性核验与审计记录。
- 归档批量任务未接入 M6。

## 二、数据模型（隔离库，SCHEMA_VERSION 4 → 5）

对齐旧版 v0.4.207 五级身份（资料 / 文件 / 版本 / 副本 / 远端对象）的本地最小子集；远端对象身份本批不建模。

### 2.1 `book_files`：文件身份与当前文件指纹

| 字段 | 类型 | 约束 / 说明 |
| --- | --- | --- |
| `file_id` | String(32) | 主键 |
| `book_id` | String(32) | 索引，关联台账资料 |
| `source_path` | Text | 隔离 Library 内源文件路径（相对 / 可解析绝对路径） |
| `sha256` | String(64) | 原始字节 SHA256，索引 |
| `size` | Integer | 字节数 |
| `original_name` | String(400) | 源原始文件名（展示用，不参与一致性判定） |
| `created_at` / `updated_at` | DateTime | 留痕时间 |
| 唯一约束 | — | `(book_id, source_path)` |

### 2.2 `book_archive_entries`：归档副本与版本留痕

| 字段 | 类型 | 约束 / 说明 |
| --- | --- | --- |
| `entry_id` | String(64) | 主键 |
| `book_id` | String(32) | 索引，关联台账 |
| `file_id` | String(32) | 可空，关联 `book_files` |
| `version_id` | String(64) | 索引；同一资料内的版本标识 |
| `version_no` | Integer | 该资料第几个版本（从 1 起） |
| `archive_path` | Text | Archive 内副本路径 |
| `source_sha256` | String(64) | 归档前源内容哈希 |
| `archive_sha256` | String(64) | 回读副本哈希（核验后填写） |
| `size` | Integer | 副本字节数 |
| `kind` | String(20) | `initial` 首个版本 / `changed` 内容变化新版本 / `duplicate` 内容未变化重复记录 |
| `status` | String(20) | `verified` 核验通过 / `pending` 待核验 / `mismatch` 哈希不一致 / `missing` 副本缺失 / `rejected` 身份或内容不可确认 |
| `parent_entry_id` | String(64) | 可空，指向上一版本条目（版本关联链） |
| `task_id` | String(64) | 可空，索引，关联 M6 任务 |
| `note` | Text | 失败原因 / 核验备注 |
| `created_at` | DateTime | 留痕时间 |

约束与口径：
- 版本关联：`parent_entry_id` 指向同 `book_id` 上一已留痕条目；历史版本可沿链追溯。
- 一致性判定只认 `source_sha256` 原始字节哈希；文件名、扩展名、mtime、大小不作为一致 / 变化依据。
- `duplicate` 条目复用既有已核验副本，不新建副本、不覆盖既有归档。

## 三、版本与重复判定（C2）

对同一 `book_id`：
1. 取最近一条 `verified` 条目作为基线版本。
2. 无基线 → `kind=initial`，`version_no=1`。
3. 基线存在且本次源哈希 == 基线 `source_sha256` → `kind=duplicate`：内容未变化，不产生新副本，记重复留痕供审计。
4. 基线存在且哈希不同 → `kind=changed`，`version_no=基线+1`，`parent_entry_id=基线 entry_id`。
5. 源缺失、台账无记录、路径越界、路径为目录、内容不可读 → `status=rejected`，不写成功归档记录。

## 四、一致性核验（C3）

- **归档前**：台账存在 → 路径经 `PathGuard` 解析并在隔离根内 → 存在、非目录 → 计算源哈希与大小。
- **归档后**：回读副本重算哈希，与源哈希比对；一致 → `verified`；不一致 → `mismatch`，清理暂存副本，**不标成功**，原始资料保留不动。
- **历史核验**：`verify_book(book_id)` 逐条重算副本哈希：
  - 副本路径不存在 → `missing`；
  - 副本哈希与记录 `archive_sha256` 不符 → `mismatch`；
  - 一致 → `verified`；与当前源哈希相同 → 标注 `duplicate`。
- 身份或内容无法确认（哈希读不出、路径不可解析、台账缺失）→ `rejected` / 待核验；核验失败结果不得记为成功。
- 核验结果全部落 `book_archive_entries` 留痕，可审计。

## 五、归档安全流程（C1）

1. **前置核验（只读）**：台账 → 路径 → 存在性 → 源哈希 / 大小，构造 `ArchiveChange`（预览不落库）。
2. **版本比对**：按 §三 判定 initial / changed / duplicate。
3. **副本写入**：
   - 新内容：源字节经入口只读取出，副本经 `WRITE` 可逆写入 Archive 目标；先落临时暂存再原子替换，避免半截文件。
   - 既有归档目标已存在：不静默覆盖；覆盖须经 `DESTRUCTIVE` 归档安全替换（`ArchiveStorage.safe_replace`），替换前再次回读校验暂存内容，失败保留旧副本。
4. **回读校验**：副本哈希 == 源哈希 → `verified`；不等 → `mismatch`，清理暂存、保留源。
5. **落留痕**：`book_files` 指纹 + `book_archive_entries` 版本 / 核验记录在服务层事务内落库。
6. **原始资料不丢失**：归档只复制，绝不删除、移动或覆盖源文件。

副作用边界：文件读取 / 复制 / 写入 / 覆盖替换全部经 M5b 统一入口与受控适配器；归档 / 版本记录为本地可逆数据库留痕，在服务层会话事务内落库，不直连正式库。

## 六、M6 接入（C4）

- 任务类型：`archive-books`；参数 `{ "ids": [...], "source_paths": {book_id: path} }`（原始参数持久化进任务记录，恢复时读 `params_json`，不重新生成预览或快照）。
- handler 经归档服务逐条处理：逐条核验、留痕、进度 `update_progress`；单条失败不阻断其余条目；失败对象在结果与记录中明确原因，不用旧预览 / 假定结果冒充实际结果。
- 批量 / 耗时归档登记 M6；单条即时归档走服务层，文件副作用仍经 M5b。
- 中断口径沿用 M6：`RUNNING / CANCEL_REQUESTED` 转 `INTERRUPTED`，不自动重放；待核验任务须显式核验后经 `requeue_and_schedule` 重排。

## 七、异常与并发处理

| 情形 | 处理 |
| --- | --- |
| 重复执行 | 调度器按类型 + 参数指纹去重；服务层 `duplicate` 幂等，不重复建副本 |
| 并发修改同一资料 / 目标 | 入口目标串行锁；版本比对与留痕在会话事务内按最近 verified 基线进行 |
| 源文件缺失 | 归档前置核验拒绝，`rejected`，不产生副本 |
| 归档过程中源被改 | 入口对象哈希预检查；预览快照与执行时哈希不符即拒绝 |
| 副本哈希不一致 | `mismatch`，清理暂存，保留源与旧归档，不标成功 |
| 磁盘 / IO 失败 | 落 `FAILED / mismatch`，不留半截副本；记录失败原因 |
| 归档目标已存在 | 未确认不覆盖；覆盖走受保护安全替换并回读校验 |

## 八、测试覆盖规划（对应任务书测试要求）

正常归档；重复归档；归档前源文件变化；归档过程中源缺失；归档目标已存在；哈希不一致；同一资料多版本；内容未变化的重复版本处理；并发修改冲突；任务中断与重启恢复；隔离环境与正式环境边界；所有失败场景不误报成功、不丢源。

## 九、已知边界与后续依赖（本批不补）

- 不迁移旧版完整五级身份关系（`book_contents` / `file_locations` 远端对象）；本地副本身份为本批最小子集。
- 归档目录分组 / 分片 / 全局索引、ZIP 打包、远端副本归后续专题。
- 归档浏览界面、版本差异可视化、归档清理 / 恢复按钮归后续 UI 专题；本批 UI 按既有范式最小追加归档入口与只读记录查询。
- 正式库迁移方案须等 02 专题批准；`SCHEMA_VERSION` 本批升至 5，仅隔离库建表。

## 十、fix1 定向整改口径（独立复核后）

本轮只修复复核点名的四类问题，不重新实现 M5b / M6，不塞入未完成 UI、跨进程锁、ZIP 分片等后续专题。

### 10.1 目录创建受控化（P1）

- 服务层 `_target_path()` 只派生目标 `Path`，不再执行 `mkdir(parents=True, exist_ok=True)`；源码静态断言服务层无 `mkdir / makedirs / unlink / shutil.copy` 等直接副作用调用。
- 副本写入所需父目录由经 M5b `WRITE` 下发的受控本地适配器在 `PathGuard` 守卫目录内部创建；目录创建未被挪到其他服务类规避。
- 无合法许可时入口 `denied`，目标父目录不落地。

### 10.2 duplicate 复用前核验共享副本（P1）

- 新增 `_probe_copy(archive_path, expect_archive_sha, expect_source_sha)`：路径先经 `PathGuard` 解析 → 存在性 → 重算副本哈希，比对记录 `archive_sha256`、`source_sha256`，返回 `verified / missing / mismatch`。
- duplicate 分支复用既有副本前先调 `_probe_copy`：副本缺失标 `missing`、哈希不符标 `mismatch`、记录自身副本 / 源哈希不一致标 `mismatch`；核验通过才落 `duplicate + verified`。
- 不健康时落一条状态异常的 duplicate 条目供审计，返回 `failed`，不新建副本、不静默覆盖旧副本。
- `verify_book()` 移除对 duplicate 的无条件跳过，所有条目统一走 `_probe_copy` 核验；重复条目可共享副本，但状态反映副本真实情况。

### 10.3 留痕分阶段与异常补偿（P2）

- 副本回读校验通过后，在**同一事务**内 `_stage_pending()` 落 `book_files` 指纹 + 一条 `pending` 条目；再由独立短事务 `_mark_verified()` 转 `verified`。
- `_stage_pending` 事务异常 → 返回 `uncertain`，副本保留、不记成功；`_mark_verified` 异常 → 返回 `uncertain`，条目停留 `pending`。
- 新增 `reconcile_pending(book_id=None)`：扫描 `pending` 条目逐条复核，健康转 `verified`、缺失标 `missing`、不一致标 `mismatch`；**不删除任何副本文件**，身份不可确认的副本保留待人工处置。
- 未覆盖的极端情形：副本已写盘但连 `pending` 条目都未落库的纯孤儿目录，本轮仅靠目录扫描识别归后续专题；本轮不自动删除无法确认身份的文件。

### 10.4 读取 / 哈希安全边界核对（P2）

- `HashService.hash_file` 为无状态纯只读计算（`rb` 流式分块、无写删副作用），归允许的只读例外；调用路径必须先经 `PathGuard.resolve` 校验，对象身份（执行前未被替换）由入口 `object_hash` 预检查承担。
- 用于复制的源字节读取仍经 M5b `READ_ONLY_QUERY`；副本写入经 M5b `WRITE`。未修改 HashService，未改动 M5b 已验收核心契约。

## 十一、fix2 定向整改口径（第二轮独立复核后）

本轮只处理复核点名的两个 P1 与一个 P2，不重构 ArchiveService、不重写 M5b、不新增归档 UI、不提前做跨进程锁或 ZIP 分片。

### 11.1 创建式受控写入，禁止并发覆盖目标副本（P1-1）

- 旧 `write_bytes()` 用临时文件 + `os.replace(tmp, p)` 无条件覆盖；归档服务在 M5b 执行前做 `exists()` 预检，检查与写入之间存在 TOCTOU 窗口。
- 适配器新增 `write_bytes_new(path, data)`：`PathGuard` 解析 → 守卫目录内创建父目录 → `p.exists()` 预检 → `os.open(p, O_CREAT|O_EXCL|O_WRONLY, 0o644)` 原子创建；`FileExistsError` 与预检存在均抛 `TargetExistsError`；写入失败清理已新建目标后抛 `GatewayError`。
- 新增错误类型 `TargetExistsError(PermitError)`，归入 `PermitError` 以便入口既有 `except PermitError → denied` 映射；未改入口异常链与 M5b 契约。
- 入口 `WRITE` 分支按 payload 标志 `create_only=True` 走 `write_bytes_new`；默认无标志仍走原 `write_bytes`（既有覆盖语义保留，writer 走 `METADATA_WRITE` 不受影响）。
- 服务层 `archive()` 删除业务层 `exists()` 预检；写入 payload 带 `"create_only": True`。存在性检查完全落在适配器内部，与创建同处入口目标锁（`_target_lock`）保护范围。
- 进程内同目标串行由入口目标锁保证；**跨进程并发仍列为后续专题**，本轮不做跨进程锁。

### 11.2 严格哈希核验：空 / 非法哈希不得 verified（P1-2）

- 模块级 `_SHA256_RE = re.compile(r"[0-9a-f]{64}")` + `_valid_sha256(value)` 辅助函数。
- `_probe_copy` 统一顺序：无路径 → `missing`；路径不可解析 → `missing`；副本不存在 → `missing`；`archive_sha` 非空且合法 64 位小写十六进制，否则 `mismatch`；`source_sha` 同样校验，否则 `mismatch`；重算实际副本哈希；`actual != archive_sha` → `mismatch`；`archive_sha != source_sha` → `mismatch`；全部通过才 `verified`。
- 缺失字段、长度非法、非十六进制字符均不得跳过比较；`verify_book`、duplicate 复用、`reconcile_pending` 三处共用同一严格核验逻辑。

### 11.3 `_mark_verified` 不得静默成功（P2）

- `entry_id` 不存在：抛 `RuntimeError("待核验归档条目不存在")`，不静默跳过。
- 状态守卫：仅允许 `pending → verified`；非 `pending`（如 `mismatch / missing`）抛 `RuntimeError("条目状态为 X，仅 pending 可转 verified，拒绝改写")`。
- 事务提交失败由会话上下文回滚并上抛，`archive()` 既有 `except Exception → uncertain` 捕获，调用方不得在状态转换未成功时返回归档成功。


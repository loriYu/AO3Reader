# NCM2.0 UV-6 后台九类入口核查 · A1/A2 迁移状态归档台账

> 性质：**纯文档归档**。本轮不改 `src/ncm2/`、不改 `tests/`、不改既有留证记录；只把 A1、A2 的实际迁移状态在迁移矩阵与本台账中准确归档。
> 归档基线：NCM2 HEAD `a70aa0d623f78e9bf32e9470ad2dac288bc95404`（= `origin/main`，开工前平齐；工作区除 `__pycache__/`、`dev/`、`logs/`、两份 UV-7A/7B 待独立复核 md 外干净）。
> 环境：vm Linux；Python 3.12.11；pytest 9.2.0；SQLAlchemy 2.1.9；PySide6 6.12.1；`QT_QPA_PLATFORM=offscreen`；未连接真实后端、未写正式资料库。
> 批次归属：蓝图矩阵 10 待开发 3「后台九类入口行为核查（启动恢复/定时/重试/续跑/监控/拆分子任务/手动重跑等）」之 A 类第 1 项（A1）、第 2 项（A2）。
> 状态口径：本台账「PASS / CLOSED」仅指**隔离环境内**通过独立复核并关闭；不等于生产环境验收通过，不解除任何真实环境挂账（见 §4）。

## 1. 归档矩阵（A1 / A2）

| 子项 | 迁移内容（NCM1 真实行为 → NCM2 落点） | 状态档 | 隔离内证据 | 固定提交 |
| --- | --- | --- | --- | --- |
| **A1 单次监控目录扫描** | 对齐 NCM1 `modules/importer.py` 监控扫描规则，做**单次**扫描判定与候选记录登记：① 枚举给定目录内可受理文件；② 文件大小稳定性判断（满 `stable_seconds` 才放行）；③ 历史指纹去重（完整 fingerprint：路径 + 大小 + 纳秒级修改时间，仅统计 `import-books` 任务）；④ 活动导入任务路径去重（仅活动态 `import-books`）；⑤ 可读性检查；⑥ 放行条目在既有受控仓储登记一条 `import-books` 候选记录（PENDING，不入队、不 confirm、不调度）。空/None/纯空白目录项 fail-closed：不落到当前工作目录、不进 `_walk()`、记错误使整轮失败；无效项不阻断其他合法目录扫描。 | **PASS / CLOSED（隔离环境）** | `src/ncm2/library/ingest/watch_scanner.py`；`tests/test_uv6_a1_watch_scanner.py`（27 例） | 生产基线 R1.3 `b664bb9da700c3a9fb0ff15c7ec6498ecac738ca`；R1.4 测试提交 `ec1ab8d824882babc7ebf5f9ec420f09f95050a4`；R1.4 留证 `98de85bc8ab6cfa067efdf90534dc5c1b2e63db8` |
| **A2 批量逐条重试编排** | 对齐 NCM1 `core/tasks.py` `retry_many()` 真实行为迁入 NCM2 `TaskActionService.retry_many()`：① 批量选择多个可重试任务；② 普通可重试任务逐条走 N2 既有单任务 `retry_failed()` 门禁（状态 / 审计 / 授权句柄口径不变）；③ 单条处理按阶段隔离（仓储读取 / 参数读取 / 分类 / 状态校验 / 重试 / 结果登记），可归属单条的异常只记该条目 `failed`，保留 `task_id / 阶段 / 异常类型 / 原因`，不中断、不掩盖其余条目，不伪装 skipped / success；④ 结果 `results` 逐项保留 `task_id / category / outcome / phase / reason`，成功条目另带 `new_task_id`，汇总 `retried / failed / skipped` 与 results 实际条目严格一致；⑤ 定版 / 版本更新类按 N1 真实类型标识 `version_update` 识别（不靠载荷字段名反推），本轮统一标记跳过，原因「定版合并链路尚未迁入 N2」，不新建可执行任务、不以归档写入代替；⑥ 失败条目异常原因经既有 `redact()` 脱敏后再返回，保留阶段与异常类型；⑦ 原有审计、状态、次数门禁保持不变。 | **PASS / CLOSED（隔离环境）** | `src/ncm2/tasks/action_service.py`；`tests/test_uv6_a2_retry_many.py`（17 例） | 首版功能 `662c16ecac78449d2cbbe185e9d7f015e1aaca24` / 留证 `a6f708e98c4d485a94243decd05ef70987858bc1`；R1 功能 `84bfa503cab4819f55c926ff3a0fa78756ca2581` / 留证 `75c2b2055a3e4b4f10e8e8b7e4265bb65cd3907e`；R2 功能 `328cfdefea0eeb39dd0311f53f957a0416729d4c` / 留证 `a70aa0d623f78e9bf32e9470ad2dac288bc95404` |

### 1.1 A1 落地要点对照（R1.1–R1.4 收敛）

- 去重语义：历史重复按完整 fingerprint（路径 + 大小 + 纳秒级 `st_mtime_ns`）；同路径但大小 / 修改时间变化产生新 fingerprint 的新版本文件不被旧历史记录永久挡住；历史指纹只统计 `import-books`。
- 活动任务路径去重仅统计活动态 `import-books`；已完成 / 已失败历史任务与其他任务类型不按路径阻止新文件被发现。
- 符号链接：监控根目录、子目录与文件符号链接一律不跟随；根目录链接直接拒绝并记可区分错误，不扫入目录之外的链接目标，避免循环链接。
- 空目录参数 fail-closed：`None` / `""` / `"   "` 不构造 `Path(".")`、不进入 `_walk()`；`cwd` 误扫描回归用例在隔离临时目录（`monkeypatch.chdir`）内放置可受理 TXT，并用 spy 断言无效参数未触发 `_walk`。

### 1.2 A2 落地要点对照（R1 / R2 收敛）

- 定版识别：`_VERSION_UPDATE_TYPES = frozenset({"version_update"})`，取 N1 `constants.py` 真实枚举 `TaskType.VERSION_UPDATE`；不凭载荷 `items / book_id / keep_file_id` 等通用字段反推。
- 单项异常隔离：仓储读取 / 参数读取 / 分类 / 状态校验 / 单任务重试 / 结果登记六阶段各自 try 隔离；批次级参数错误与系统级不可恢复错误不隔离、照常上抛。
- 脱敏：`_batch_failed()` 原因经 `redact(exc)`（复用 `security/audit_service.py`，不另造规则）；凭据 / 令牌键值对与邮箱替换为 `<redacted>`，键名保留；普通错误文本保持可读。
- 门禁不变：重试只允许从 `FAILED` 发起；旧失败记录保留为历史、不覆盖不复活；剥离旧授权句柄；审计 fail-closed。

## 2. 交付文件指纹（归档基线 HEAD `a70aa0d`）

| 文件（git 跟踪完整相对路径） | 字节 | 物理行数 | SHA256 | Git blob SHA |
| --- | --- | --- | --- | --- |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/watch_scanner.py` | 12804 | 309 | `c839caaae5b2f39de4f10cbdb14c9d24e93c7f956db450ecc5a27dbd3292d7fc` | `b9a6e96ba5cc0da93d7737544cf98684ae9b6d52` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a1_watch_scanner.py` | 23536 | 654 | `7984935e0286e0e8b20261815bc794af0a0e281260b768bc62add82bb3d65435` | `e833ed30a7e816e4c7383ffe3852be4765953e38` |
| `_tmp-ncm2-stage2d/ncm2/src/ncm2/tasks/action_service.py` | 20418 | 450 | `1bcadce0d56f8739d91d98df829b96d08c13127f15f09b0fc3df672e096e5fb9` | `b7aeef77eaa17739a1242a037bf4ce0ed958513e` |
| `_tmp-ncm2-stage2d/ncm2/tests/test_uv6_a2_retry_many.py` | 20465 | 568 | `ce3ad202f8223085cab8c4918de33509a394565f8708fd26f535c0c81dd5ec80` | `b1a7bbc9af7c7ee38cbbea0f7ddd426cf5aff8ca` |

物理行数按字节内换行符计数；Git blob SHA = `sha1("blob <size>\0" + body)`。逐字节 Raw 核验结果见配套 Raw 指纹核验记录。

## 3. 自测读数（豆包隔离环境，非 ChatGPT 独立验证）

> 以下为本轮归档基线在隔离环境复跑读数，**仅为豆包隔离环境自测**，不得称为 ChatGPT 独立验证；独立复核结论以复核方独立读取源码 / Raw 与复跑结果为准。

| 范围 | 命令 | 结果 | 退出码 |
| --- | --- | --- | --- |
| A1 + A2 测试文件 | `QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_uv6_a1_watch_scanner.py tests/test_uv6_a2_retry_many.py -q` | 44 passed（A1 27 + A2 17），0 failed | 0 |
| 全量测试 | `QT_QPA_PLATFORM=offscreen python3 -m pytest tests/ -q` | 2584 passed / 17 skipped / 0 failed | 0 |

## 4. 必须保留的未完成事项（挂账，不销账、不标已迁移、不永久排除）

1. **定版 / 版本更新批量合并语义仍是后续迁移项**：N1 `retry_many()` 对多条失败定版任务合并为一条批量定版任务的合并语义，N2 尚未迁入独立定版任务链路；当前 `merged_tasks / merged_books` 恒为 0，属挂账扩展位置。不得标记已迁移，也不得永久排除；未来链路迁入后再回填合并编排。
2. **真实目录长期监控 / 实际文件移动与占用等真实环境验证继续挂账**：A1 为单次扫描纯逻辑，未建常驻监控线程 / 周期定时器 / 目录监听；真实落盘触发、文件占用与稳定性在真实资料目录下的行为尚未验证。
3. **Windows 实机及 junction / reparse point 验证继续单独挂账**：A1 符号链接拒绝仅在 Linux symlink 隔离测试验证，不可替代 Windows 实机 junction / 重解析点结论。
4. **其他 UV-6 D 类真实环境证据不得因 A1/A2 通过而销账**：定时周期检查、中断自动续跑、拆分子任务、失败自动重试调度器、真实云端 / 正式资料库侧行为等仍按原挂账保留。
5. **隔离环境 PASS ≠ 生产环境验收通过**：A1/A2 均为隔离 SQLite + 临时目录 + Mock / 夹具验证；真实后端往返、真实授权上下文、真实资料库与并发线性化不在本批结论范围内。

## 5. 本轮边界（纯文档归档）

- 只更新本台账与既有迁移矩阵 / 挂账台账的对应登记；不改生产源码、不改既有测试、不重开 A1 / A2 及其他已通过批次。
- 不新增功能、不新增任务类型 / handler；不启动 A3 或其他未经批准的子项；不启动 F-4c / G。
- 不连接真实云端、不操作正式资料库或用户数据；不执行真实导入；不改变既定总体实施蓝图顺序。

## 6. 既有逐轮 Raw 指纹核验记录索引

- A1：`stage2d-impl_NCM2-UV-6-A1_监控目录扫描纯逻辑_Raw指纹核验记录.md`；`stage2d-impl_NCM2-UV-6-A1_R1_去重语义与枚举fail-closed_Raw指纹核验记录.md`；`stage2d-impl_NCM2-UV-6-A1_R1.1_精度类型链接_Raw指纹核验记录.md`；`stage2d-impl_NCM2-UV-6-A1_R1.2_根链接与纳秒证据_Raw指纹核验记录.md`；`stage2d-impl_NCM2-UV-6-A1_R1.3_空目录项fail-closed_Raw指纹核验记录.md`；`stage2d-impl_NCM2-UV-6-A1_R1.4_cwd误扫描回归补强_Raw指纹核验记录.md`。
- A2：`stage2d-impl_NCM2-UV-6-A2_批量逐条重试编排_Raw指纹核验记录.md`；`stage2d-impl_NCM2-UV-6-A2_R1_定版识别与异常隔离_Raw指纹核验记录.md`；`stage2d-impl_NCM2-UV-6-A2_R2_失败原因脱敏_Raw指纹核验记录.md`。

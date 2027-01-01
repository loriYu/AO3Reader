# S3-R1 B-1（外部 7-Zip CLI 解压适配器）独立审核留证

> 状态：等待 ChatGPT 独立审核；审核通过前不合并 main、不推进 B-2/B-3/B-4，不启动 C/D1/E。
> 基线：main `b3c55f7ab101c0de310ab93eb03a13e373322f74`（本地与 origin/main 平齐，未变化）。
> 功能分支：`feature/zip-password-extract`。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；隔离临时目录 + 隔离 SQLite；未触正式库、正式资料目录、真实云端与真实凭据。VM 无 7-Zip 可执行文件，适配器经注入假 runner 隔离测试，真实 7z 行为留 Windows 实机 B-4 验证。

## 一、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 功能提交（初版） | `5e1654b44f0e7b68b21cb08c995d22ef666baca8` | B-1 适配器源码 + 定向测试（src/tests） |
| 功能提交（第二轮修订） | `2fff0a24ab1b8c363e92ccf3d2d699595240819f` | `used_password` 设 `repr=False`，补成功结果 repr 测试 |
| 阻断澄清文档提交 | `a98fd080b1e6841485a454c87eff15bdc53ad6e0` | 7-Zip 密码通道阻断点与 B 子批次分解（纯文档，src/tests 零改动） |
| 本测试留证提交 | 见本节末"交付说明"（提交后由交付清单给出） | 本留证文档 |

分支历史（`origin/main..feature/zip-password-extract`）：

```
2fff0a2 fix(S3-R1 B-1): used_password 设 repr=False，避免成功结果 repr 泄露明文口令
5e1654b feat(S3-R1 B-1): 外部 7-Zip CLI 解压适配器（定位/识别/按序/分类/口令不落结果）
a98fd08 docs(S3-R1 B): 记录 7-Zip 密码通道阻断点与 B 子批次分解（纯文档，未改源码）
```

### 第二轮审核反馈闭环

- 审核指出：`SevenZipResult.used_password` 保存实际密码，dataclass 默认 repr 会带出该字段；初版测试只覆盖失败结果 repr，未覆盖成功结果。
- 修订：`used_password` 字段加 `repr=False`，dataclass 默认 repr 不再包含该字段；属性仍可在内存读取，嵌套继承与保存询问设计不变。
- 补成功结果测试：成功时 `result.used_password` 可取到正确密码，且 `repr(result)` 不含明文口令。

## 二、审核裁决口径（已并入实施）

用户明确：NCM2.0 为个人本机使用软件，接受明文密码短暂出现在本机进程 argv。

- 采用原生 7-Zip CLI 作为加密 ZIP 主解密路线，允许 `-p<PASSWORD>` 参数传密码；不改 libarchive，不再做该后端选型。
- 密码不写入任务日志、任务结果、操作记录、审计事件或错误提示。
- 密码库加密存储、保存须用户主动选择——属 B-2 范围，本批未做。
- 隔离暂存、路径穿越、文件数/大小/嵌套深度限制；失败/不完整/超限不删原包；原包删除须单独确认——穿越/软链/限额/深度复核留 B-3 落地，适配器不选路径、不删原包。

## 三、功能范围（B-1：服务层适配器，未接 service/UI）

- **可执行定位** `find_seven_zip`：配置指定路径 → `PATH` 中可执行名 → Windows 常见安装位置；找不到返回 `None`。
- **加密识别** `archive_is_encrypted`：读 ZIP 中央目录加密标记（flag bit 0）；归档打不开（非 ZIP/损坏）保守判 `False`，不在此臆断加密状态。
- **候选排序** `ordered_candidates`：按"上层继承成功密码 → 用户选定列表 → 临时口令"分组顺序合并，去重、保序、剔除空串。
- **适配器** `SevenZipAdapter`：runner 可注入以便隔离测试；单个口令尝试 `extract`，按序候选 `extract_with_candidates`。
- **失败分类**（`SEVENZIP_STATUSES`）：`ok` / `wrong_password` / `tool_missing` / `corrupt` / `unsupported` / `timeout` / `error`。工具缺失与密码错误严格分离，缺工具不计入密码尝试。
- **口令不落结果**：口令仅用于构造 argv；结果对象不保存 argv；`reason` 只保留脱敏后的 7z 尾部少量行；OSError 分支只留异常类型名，不带消息文本；成功口令仅在 `used_password` 内存回传，供 B-3 嵌套继承与 B-4 保存询问，不进日志/落库/对外报告。
- ZipCrypto 与 AES(method 99) 都由 7z 处理；纯 Python stdlib `zipfile` 仍只解非加密包，不作加密包兜底。

## 四、改动文件清单与指纹

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/library/ingest/archive/sevenzip.py` | 12604 | 353 | `8d917dc09c91bbddc7acece8ba6c28621561113060d61f366d53629c67652127` | `e73064bd6073e1e6d1f8b6950bee09c07cb035a7` |
| `src/ncm2/library/ingest/archive/__init__.py` | 1541 | 52 | `c476d3b22ded83c3a425a9a0fa33dc9fa9ab41d71dd3d35638df3a73bc0e175c` | `3625add52be3f9604040a57936a5cf6d602de9b6` |
| `tests/test_sevenzip_adapter.py` | 8710 | 241 | `cbf7649db71e7056acd9d3b2df739a2247d975e0a9fd7f1005e903ac2f35f90f` | `a82415cfd5dbade9abf059d3aa3841b06740ee16` |

> 第二轮修订后指纹：`sevenzip.py`、`test_sevenzip_adapter.py` 为本轮版本；`__init__.py` 本轮未改，沿初版指纹。blob SHA 与仓库内对象一致，跨环境复核以 `git hash-object <file>` 比对。

## 五、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 5.1 定向（适配器）

- 命令：`QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_sevenzip_adapter.py -q`
- 结果：**19 passed**，耗时 1.05s，0 failed。
- 覆盖：定位优先级/缺失、加密识别（明文 ZIP / 损坏保守判 False）、候选去重保序、成功回传、成功结果 repr 不含口令且属性可读、密码错误归类、工具缺失非密码错误、损坏、不支持算法、超时、OSError、口令不入结果与 repr、凭据键对脱敏、候选按序成功、全部密码错误聚合、无候选裸跑一次。

### 5.2 相邻归档与流水线回归

- 命令：`QT_QPA_PLATFORM=offscreen python3 -m pytest tests/test_ingest_archive.py tests/test_archive.py tests/test_archive_service.py tests/test_archive_task.py tests/test_ingest_pipeline.py -q`
- 结果：**120 passed**，1 warning（既有 `Duplicate name` 警告，与本批无关），0 failed。

## 六、边界与未覆盖（不越界申报）

- 适配器尚未接入 `IngestService._ingest_archive` 与任何 UI；当前仅有服务层，**不申报 B 完成**。
- 解压后产物的路径穿越 / 软链 / 文件数 / 总大小 / 压缩比 / 嵌套深度复核，复用既有 `safety` / `limits`，在 B-3 递归链路落地。
- 密码库持久化（加密存取、CRUD、按序、成功保存询问）属 B-2；嵌套递归与上层密码继承属 B-3；service 接线、手动输入/保存询问/多选按序/管理页与 Windows 实机真实解压验证属 B-4。
- 未扩展 RAR/.7z/tar/gz 等其他格式；RAR 维持既有 unsupported。
- 未跑全量回归；未连云端、正式数据库、真实凭据；未清空库、未覆盖资料。

## 七、Raw 链接（按分支固定）

- 适配器：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-password-extract/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/sevenzip.py`
- 包导出：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-password-extract/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/__init__.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-password-extract/_tmp-ncm2-stage2d/ncm2/tests/test_sevenzip_adapter.py`
- 初版功能 patch：`https://github.com/loriYu/AO3Reader/commit/5e1654b44f0e7b68b21cb08c995d22ef666baca8.patch`
- 第二轮修订 patch：`https://github.com/loriYu/AO3Reader/commit/2fff0a24ab1b8c363e92ccf3d2d699595240819f.patch`

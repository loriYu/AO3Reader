# S3-R1 B-4b（ZIP 解压密码交互接入 UI）独立审核留证

> 状态：等待 ChatGPT 独立审核（第三轮：批量保存原子性后）；审核通过前不合并 main、不推进 B-4 后续、不启动 C/D1/E。
> 基线：main `de4b1cb6de1dc83f54d935a773d90ca83a89e3d6`（B-4a 已合并，本地 main 未变化，未合并 B-4b）。
> 功能分支：`feature/zip-import-ui`（从 main `de4b1cb` 切出，未合并）。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；对话框工厂在隔离测试中注入脚本化 fake，未触正式库、正式资料目录、真实云端、真实凭据，未依赖本机真实 7-Zip。

## 一、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 首轮功能提交 | `d01ce6dc2c2f664135eb36ae7ab104eac52809b1` | ZIP 密码交互 UI + 线程桥接 + 装配注入 + 隔离测试（src/tests） |
| 第二轮修复提交 | `ad495336eebaf2d92eeb8675595f9215dd16333c` | 保存确认去口令明文展示；未解锁/保存失败给出明确脱敏反馈（src/tests） |
| 第三轮修复提交 | `884be0118e0c4e8671fa5a7ae1631d12dd275d95` | 多层成功密码改单事务批量保存，失败整体回滚不留部分写入（src/tests） |
| 本留证提交 | 见交付清单（提交后由交付清单给出） | 本留证文档（纯文档，src/tests 零改动） |

分支历史（`main..feature/zip-import-ui`，自底向上）：

```
884be01 fix(S3-R1 B-4b): 多层成功密码改为单事务批量保存，失败整体回滚不留部分写入
62f873e docs(S3-R1 B-4b): 保存确认去明文/未解锁反馈 第二轮独立审核留证
ad49533 fix(S3-R1 B-4b): 保存确认去口令明文展示，未解锁/保存失败给出明确脱敏反馈
db1e363 docs(S3-R1 B-4b): ZIP 密码交互接入 UI 独立审核留证（首轮）
d01ce6d feat(S3-R1 B-4b): ZIP 解压密码交互接入 UI（手动/多选/保存确认/密码库管理/线程桥接与装配注入）
de4b1cb docs(S3-R1 B-4a): 各层成功密码归集保存独立审核留证（main HEAD）
```

## 一之二、第二轮定向修复（ChatGPT 复核发现项）

复核指出两处问题，本轮严格限定保存确认 / 反馈链路，不改解压逻辑、不动已通过的 B-1/B-2/B-3/B-4a 规则：

1. **保存确认窗口明文上屏**：首轮 `ZipSaveConfirmDialog` 把各层口令逐条渲染进 `QLabel`。本轮删除该明文循环，对话框只展示口令数量与通用说明；`passwords` 仅用于取长度，不向任何控件文本写入明文。
2. **Vault 未解锁时的误导**：装配的 Vault 保持未解锁，保存本应 fail-closed；但首轮对所有异常统一兜底，不区分"未解锁 / 用户拒绝 / 写入失败"，也无可读说明，任务回看可能误以为已保存。本轮：
   - `ZipPasswordService` 补只读 `is_unlocked` 接缝（委托既有 `VaultService.unlocked`，不解密、不返回口令）。
   - flow 保存环节改为返回 `(是否已保存, 脱敏说明)`，分四态：未装配、未解锁、用户拒绝、写入失败；成功另成一态。
   - 未解锁时**不再弹出保存确认**（避免误以为可以保存）、不落库；说明明确"密码库未解锁，本次解压口令未保存（不影响本次解压结果）"。
   - 保存抛错时标记未保存成功，说明"解压口令保存失败：密码库暂不可用或写入失败，未确认已保存"，不冒充成功；已解压产物不回滚。
   - `ZipUnpackResult.save_note` 经 `IngestService` 归档条目 `reason` 透传，供任务回看；说明文本只含状态与通用原因，不含口令明文。
   - 手动口令解压路径不经密码库，不受 Vault 锁定影响；用户拒绝保存时一个口令都不落库。

## 一之三、第三轮定向修复（批次保存原子性）

复核指出：首轮/第二轮 `_maybe_save()` 逐个调用 `save_success_password()`，前一条已提交、后续失败会留下部分保存状态。本轮严格限定密码库批量保存接口与 flow 调用链，不改解压、递归、UI 对话框与线程桥接：

1. **新增批量接口 `ZipPasswordService.save_success_passwords(passwords, source)`**：批次内去重保序、空口令沿用既有口径跳过；在**同一个数据库事务**内完成既有口令解密比对、合并备注/来源、新口令加密与建行；全部成功才由 session 上下文提交。
2. **失败整体回滚**：任一项加密 / 写入异常，随事务上下文 `rollback`，不落任何一条；flow 层捕获后仍按既有脱敏反馈标记未保存成功，不冒充已保存。
3. **已存在口令正常去重**：命中既有条目只合并备注/来源、启用，不阻止同批其他新口令入库；批次内重复口令只计一条。返回 `{"added": n, "existing": m}` 计数，不含明文。
4. **flow 改为整批一次性提交**：`_maybe_save()` 不再循环逐条保存，改为单次调用批量接口；用户拒绝仍一个不落；Vault 未解锁仍在询问前 fail-closed，不进入保存。
5. **沿用既有规则**：Vault 加密存储、脱敏（repr / 日志 / 任务结果 / 操作记录 / 审计 / 错误文本不含明文）、既有单条 `save_success_password` 接口保留未删。

## 二、本批范围（B-4b：服务能力接入真实用户界面）

把 B-1/B-2/B-3/B-4a 的服务能力经既有装配链路接入桌面 UI；本批不新增解压后端、不改服务层业务规则。

- **新增 `ui/zip_prompts.py`**
  - `ZipPasswordDialog`：单层口令询问——手动口令输入（可留空）+ 密码库条目多选（勾选集合按库内排序行序参与尝试）；Vault 未解锁时库列表禁用并给出可读锁定提示，手动输入路径不依赖 Vault。
  - `ZipSaveConfirmDialog`：解压成功后询问是否保存本次各层成功口令；用户放弃则一个都不落库。
  - `ZipVaultManagerDialog`：密码库管理——查看、新增、启用 / 停用、上移 / 下移排序、删除；视图不含库内明文；未解锁整窗 fail-closed 禁用全部写操作。
  - `ZipDialogFactory`：真实对话框工厂，可被 fake 替换（隔离测试用）。
  - `ZipPromptBridge`：后台解压线程 → 主线程对话框的阻塞应答桥接。worker 侧 `ask_password` / `ask_save` 经 Qt 信号投递到本对象所在线程（主线程），槽内模态应答，结果经 `threading.Event` 回传；工厂可注入。应答结果仅在内存往返，桥接不记录口令、不写日志或审计事件。
- **装配注入**
  - `context.py`：新增 `zip_password_service` 槽位与 `attach_zip_password_service` 接缝；复用既有 Vault 与同一隔离库；缺 Vault / 数据库即在装配期拒绝，不留部分装配状态。
  - `ui/app.py`（生产）与 `ui/trial_app.py`（隔离试用）：先挂 Vault（保持未解锁 fail-closed），再构造 ZIP 密码库、桥接、`ZipImportFlow(password_service, probe=bridge.ask_password, save_probe=bridge.ask_save)`，并把 `zip_flow` 传入 `IngestService`；窗口拿到密码库服务与桥接句柄。
  - `ui/main_window.py` / `ui/pages/import_page.py`：透传服务与桥接；导入页在密码库服务已装配时显示"密码库管理"入口。
- **沿用既有服务层规则**（B-1/B-2/B-3/B-4a，本批不改）：逐层询问、上一层成功口令优先继承、每层可用不同口令；选定条目按勾选顺序取明文，未勾选 fail-closed，**不自动遍历整个密码库**；复用既有路径穿越、软链接、文件数 / 大小 / 嵌套深度限额；解压失败 / 不完整 / 超限不删除原压缩包；口令 repr、任务结果、操作记录、审计事件、错误提示均不含明文。

## 三、改动文件清单与指纹（首轮快照；第二轮当前指纹见 3.1）

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/ui/zip_prompts.py` | 16640 | 448 | `727e3d67e89eba944b24c095bc50d5adfcf8e7622fb71772c4ac540ec99002dd` | `3f6f6351fce113921a0c8f8e8c21c128cdb537ad` |
| `tests/test_ui_zip_prompts.py` | 8433 | 237 | `ff8640d6826dfd7585474ce7c11363f307f742c31f4d8523377b25708c2147a2` | `5d2c5c31ccd4eff807d6ccc89408630f3856a04c` |
| `src/ncm2/context.py` | 34055 | 662 | `2ae76b75f5002ea3862d013d59db24eb3d423e0dd679bcd7cbbc0199761121a5` | `c55521b923ba4b5446e5f595ff1783547f32e414` |
| `src/ncm2/ui/app.py` | 17684 | 333 | `f1dc41055e0ad8e384a20f047dd465954fd387a2483947d3d9b544091edec3a2` | `ec0fea92755c76c03835a1e985679e1f420ff2c2` |
| `src/ncm2/ui/main_window.py` | 26146 | 608 | `295bd5827b4f6aedb58364c7b5d0be1eabc25c7297543ffbea8b81c9200c23f3` | `4258f6243e4286a0d062c6e8647729b9be917dc0` |
| `src/ncm2/ui/pages/import_page.py` | 17615 | 459 | `8f44eadfb9871b12a38cb8d09245a640e8f2e52a9cb4ccf1c233d553f5dbe9b3` | `544be2d10b5d6b039eada5bc256dc9e444c9793f` |
| `src/ncm2/ui/trial_app.py` | 8998 | 206 | `9f324ce3bccd01d494b38123638ffb50e3a56c7ebea631bf1d12b59cc46f6b3c` | `3cd2ddbdb186c4abee4c01fc1dcc2ab660e4c346` |

> blob SHA 与仓库内对象一致，跨环境复核以 `git hash-object <file>` 比对。`context.py` 仅新增槽位与装配方法；`app.py` / `trial_app.py` / `main_window.py` / `import_page.py` 仅新增装配透传与管理入口，既有非加密 ZIP 导入流程与其他页面接线零改动。

### 3.1 第二轮修复改动文件指纹（提交 `ad49533`）

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/library/ingest/archive/zip_flow.py` | 11204 | 238 | `13b59011ce634b8c4d812f85f6f161e053df2f489c9da7fb72dc6601229e8687` | `db9c31cefb2bafc4841615de714b19d3d1d768ef` |
| `src/ncm2/library/ingest/service.py` | 48863 | 1117 | `1d333e4e1f4882966c54634701d9b499a92196b01a6a92943e0659865ebd224a` | `ceb4593626db3bf3573ad5d34d98a0e61e3b3748` |
| `src/ncm2/security/zip_passwords.py` | 9887 | 252 | `e537489f35b93df2fd2340e8ae7fb83fde2aa240b0ffbf69fbe386bfef8fde42` | `566faa7547ea7b403593d29ef34155e5ccd5502b` |
| `src/ncm2/ui/zip_prompts.py` | 16635 | 448 | `a811da2d9b1d300277fbf57437bf246118578ddf52d474d4025dda9aaeb7e406` | `437911fec90bd6af7d6551945fa3961a3a8cfaa0` |
| `tests/test_ui_zip_prompts.py` | 8734 | 242 | `d4ba7ca28c79bad1af923f28679d156f69c5a1e38809df3e1b71497d6ad51c76` | `f2400e347f15f0c4268307903a24fb9abc95447a` |
| `tests/test_zip_import_flow.py` | 20456 | 513 | `d2b8e92c196735b30197e44de5db278dde63ef268042c2302d2cd50f2e3a49ab` | `816780f28280b2231f4c4b01061dc9448f437c13` |

> 上表为全文件指纹（含首轮既有内容）；blob SHA 已与提交 `ad49533` 的 `git ls-tree` 对象逐一枚举核对一致。本轮未改动首轮的 `context.py` / `app.py` / `main_window.py` / `import_page.py` / `trial_app.py`。

### 3.2 第三轮修复改动文件指纹（提交 `884be01`）

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/security/zip_passwords.py` | 12405 | 313 | `2d082f98d500b5c7f63f519ce04eba503acfdfde9d15740ddf1f58a00563465d` | `463ef63b674b512ebed7172fb0ece9a07c44fa8a` |
| `src/ncm2/library/ingest/archive/zip_flow.py` | 11265 | 238 | `2c82844e84db1c5554667048ea645a50f70652c426edc56d261d129b9090ea24` | `b3473ccdb2e77d3f927de14aae04aa612c6ac01b` |
| `tests/test_zip_password_service.py` | 8707 | 253 | `c29e252fb7a6221d604e817f39b7997ed8d4b8e6dcedb6cf2fce4bbb0c218eae` | `97dfc87fc4438d21845cb3ea5a8780a5c0727148` |
| `tests/test_zip_import_flow.py` | 21356 | 531 | `1a796b4e5cbbb6f45a4e6e3ed4cb1baa163fc7375d99476632a0709bd4f365f0` | `7521b6990abdb2f3a3634ddbc9a812850f213420` |

> blob SHA 已与提交 `884be01` 的 `git ls-tree` 对象逐一枚举核对一致；本轮未改 service.py、UI 对话框、桥接与装配层。

## 四、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 4.0 第二轮复测（提交 `ad49533` 之后，隔离环境自测）

- **定向 UI/flow**：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_ui_zip_prompts.py tests/test_zip_import_flow.py -q` → **25 passed**，约 4.7s，0 failed。
- **相邻服务层**：`... tests/test_nested_extractor.py tests/test_zip_password_service.py tests/test_sevenzip_adapter.py -q` → **41 passed**，约 3.1s，0 failed。
- **UI 装配 / 归档相邻**：`... tests/test_archive_service.py tests/test_ingest_archive.py tests/test_archive.py tests/test_archive_task.py tests/test_d7_f_trial_e4_assembly.py tests/test_ui_trial_import_loop.py tests/test_ui_import_d83.py tests/test_ui_app.py tests/test_context.py tests/test_d7_e4r1_vault_unlock.py -q` → **142 passed**，1 warning，约 22.3s，0 failed。

第二轮新增 / 加强用例：

- 保存确认对话框遍历全部 `QLabel` 文本，断言不含任一口令明文，仅出现数量；
- Vault 未解锁：flow 返回未保存、不落库、`save_probe` 回调不被调用、`save_note` 含"未解锁"；
- 保存抛错：`saved_password=False`、`save_note` 含"失败"且不等于成功文案、不含口令明文；
- 归档条目回带 `save_note`，任务回看可明确未保存状态；
- fake 编排器透传 `saved_password` / `save_note`。

### 4.4 第三轮复测（提交 `884be01` 之后，隔离环境自测）

- **定向 UI/flow/服务**：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_ui_zip_prompts.py tests/test_zip_import_flow.py tests/test_zip_password_service.py -q` → **39 passed**，约 6.3s，0 failed。
- **相邻服务层 / 装配 / 归档**：`... tests/test_nested_extractor.py tests/test_sevenzip_adapter.py tests/test_archive_service.py tests/test_ingest_archive.py tests/test_archive.py tests/test_archive_task.py tests/test_d7_f_trial_e4_assembly.py tests/test_ui_trial_import_loop.py tests/test_ui_import_d83.py tests/test_ui_app.py tests/test_context.py tests/test_d7_e4r1_vault_unlock.py -q` → **171 passed**，1 warning，约 21.9s，0 failed。

第三轮新增 / 加强用例：

- 真实隔离 SQLite + Vault：两新口令 + 一既有 + 批次内重复 + 空口令 → 批量返回 `added=2 / existing=1`，行数 3，候选可取全部；
- 第二批加密抛错：真实事务整体回滚，第一条不得残留（`_rows(db) == []`）；
- flow 层：同意保存时整批单次调用批量接口（`batch_calls` 仅一条、按层级顺序）；批次失败时 `saved` 为空、无残留；
- Vault 锁定清单补充批量接口，未解锁 `VaultLockedError` 拒绝。

### 4.1 定向（B-4b UI 交互与桥接，首轮快照）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_ui_zip_prompts.py -q`
- 结果：**11 passed**，约 4.6s，0 failed。
- 覆盖：桥接口令选择 / 保存结论回传与入参透传；工厂返回 None 时兜底空选择；密码对话框手动口令 + 勾选顺序取值；空选择返回空；未解锁 fail-closed 提示；保存确认接受 / 放弃；密码库新增 / 停用 / 下移排序 / 未解锁禁用；trial 装配接线（flow 就位、probe/save_probe 就位、导入页持有服务与桥接句柄）。

### 4.2 相邻回归（B-1/B-2/B-3/B-4a 服务层）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_zip_import_flow.py tests/test_nested_extractor.py tests/test_zip_password_service.py tests/test_sevenzip_adapter.py -q`
- 结果：**52 passed**，约 3.9s，0 failed。

### 4.3 UI 装配 / 导入 / Vault 相邻回归

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_d7_f_trial_e4_assembly.py tests/test_ui_trial_import_loop.py tests/test_ui_import_d83.py tests/test_ui_app.py tests/test_d7_batch_d_r2_application_boot.py tests/test_context.py tests/test_d7_e4r1_vault_unlock.py tests/test_d7_e4r1_vault_migration_assembly.py -q`
- 结果：**79 passed**，约 23.7s，0 failed。

> 说明：隔离无头环境下个别既有交互 / Windows 向用例在 pytest 进程内静默终止（main 基线同现象，与本批改动无关）；本批以 4.1/4.2/4.3 定向与相邻回归为准，未据此申报全量通过。

## 五、边界与未覆盖（不越界申报）

- **Vault 解锁 / 初始化入口未在本批实现**：装配的 Vault 仍保持未解锁状态；密码库读写在未解锁时 fail-closed，UI 给出可读锁定提示，不自动解锁、不生成兜底口令。真实可用前提是后续接入既有 E4 Vault 解锁 / 初始化流程，本批不代为实现主秘密体系。
- **实机验证挂账**：真实 7-Zip 进程、真实加密 ZIP（ZipCrypto / AES）、嵌套多层不同密码、保存后再次取用、GUI 实际点按操作，均留 Windows 实机阶段验证；隔离环境仅 offscreen + fake 工厂。
- **线程并发行为留实机**：`ZipPromptBridge` 在隔离测试中按同线程验证信号投递与事件回传；真实后台 worker 线程阻塞等待主线程模态应答下的并发时序、主线程事件循环不被阻塞，留实机观察。
- **事务原子性验证范围**：批量保存的单事务提交 / 失败回滚在隔离 SQLite 文件库用伪造的第二条加密失败验证；真实掉电、进程崩溃、多进程并发写入下的事务可见性与回滚，不在本批宣称，留实机与后续真实库阶段观察。
- 未改已通过的 A、B-1、B-2、B-3、B-4a 服务层源码；未扩展 RAR/.7z/tar/gz；未连云端、正式数据库、真实凭据；未清空库、未覆盖资料。
- 密码库多选顺序当前按库内排序行序确定，勾选决定参与集合；逐点击顺序重排在本批不做。

## 六、Raw 链接（按分支固定）

- 交互与桥接：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/zip_prompts.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/tests/test_ui_zip_prompts.py`
- 上下文接缝：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/context.py`
- 生产装配：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/app.py`
- 主窗口：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/main_window.py`
- 导入页：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/pages/import_page.py`
- 试用装配：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/trial_app.py`
- 首轮功能 patch：`https://github.com/loriYu/AO3Reader/commit/d01ce6dc2c2f664135eb36ae7ab104eac52809b1.patch`

### 6.1 第二轮修复链接（提交 `ad49533`）

- flow：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/zip_flow.py`
- 归档汇总：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/service.py`
- 密码库服务：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/zip_passwords.py`
- 交互对话框：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/ui/zip_prompts.py`
- UI 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/tests/test_ui_zip_prompts.py`
- flow 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/tests/test_zip_import_flow.py`
- 修复 patch：`https://github.com/loriYu/AO3Reader/commit/ad495336eebaf2d92eeb8675595f9215dd16333c.patch`

### 6.2 第三轮修复链接（提交 `884be01`）

- 密码库服务：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/zip_passwords.py`
- flow：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/zip_flow.py`
- 服务层测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/tests/test_zip_password_service.py`
- flow 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-ui/_tmp-ncm2-stage2d/ncm2/tests/test_zip_import_flow.py`
- 修复 patch：`https://github.com/loriYu/AO3Reader/commit/884be0118e0c4e8671fa5a7ae1631d12dd275d95.patch`

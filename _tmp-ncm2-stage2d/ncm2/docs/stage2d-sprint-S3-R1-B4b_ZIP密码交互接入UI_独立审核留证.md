# S3-R1 B-4b（ZIP 解压密码交互接入 UI）独立审核留证

> 状态：等待 ChatGPT 独立审核；审核通过前不合并 main、不推进 B-4 后续、不启动 C/D1/E。
> 基线：main `de4b1cb6de1dc83f54d935a773d90ca83a89e3d6`（B-4a 已合并，本地 main 未变化）。
> 功能分支：`feature/zip-import-ui`（从 main `de4b1cb` 切出，未合并）。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；对话框工厂在隔离测试中注入脚本化 fake，未触正式库、正式资料目录、真实云端、真实凭据，未依赖本机真实 7-Zip。

## 一、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 功能提交 | `d01ce6dc2c2f664135eb36ae7ab104eac52809b1` | ZIP 密码交互 UI + 线程桥接 + 装配注入 + 隔离测试（src/tests） |
| 本留证提交 | 见交付清单（提交后由交付清单给出） | 本留证文档（纯文档，src/tests 零改动） |

分支历史（`main..feature/zip-import-ui`）：

```
d01ce6d feat(S3-R1 B-4b): ZIP 解压密码交互接入 UI（手动/多选/保存确认/密码库管理/线程桥接与装配注入）
de4b1cb docs(S3-R1 B-4a): 各层成功密码归集保存独立审核留证（main HEAD）
```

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

## 三、改动文件清单与指纹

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

## 四、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 4.1 定向（B-4b UI 交互与桥接）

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
- 功能 patch：`https://github.com/loriYu/AO3Reader/commit/d01ce6dc2c2f664135eb36ae7ab104eac52809b1.patch`

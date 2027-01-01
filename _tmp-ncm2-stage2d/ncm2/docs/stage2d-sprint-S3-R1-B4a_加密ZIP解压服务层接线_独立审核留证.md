# S3-R1 B-4a（加密 ZIP 解压服务层接线）独立审核留证

> 状态：等待 ChatGPT 独立审核；审核通过前不合并 main、不推进 B-4b（UI），不启动 C/D1/E。
> 基线：main `29408110dad7d8499f8b248e0f7396c106d98e3a`（B-3 已合并，本地 main 未变化）。
> 功能分支：`feature/zip-import-flow`（从 main `2940811` 切出，未合并）。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；解压回调 / 编排器全部注入假对象，未触正式库、正式资料目录、真实云端、真实凭据，未依赖本机真实 7-Zip。

## 一、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 功能提交 | `606c3dbf6987a2952a50a9ab8f5cd2c29dfe7cd0` | 加密 ZIP 服务层接线 + 隔离测试（src/tests） |
| 本测试留证提交 | 见交付清单（提交后由交付清单给出） | 本留证文档（纯文档，src/tests 零改动） |

分支历史（`main..feature/zip-import-flow`）：

```
606c3db feat(S3-R1 B-4a): 加密 ZIP 解压服务层接线（密码提供回调注入/编排归集/成功产物入库/失败分类脱敏，未接入 UI）
2940811 docs(S3-R1 B-3): 嵌套递归解压与密码继承独立审核留证（main HEAD）
```

## 二、本批范围（B-4a：服务层接线，UI 未接入）

- **新增** `archive/zip_flow.py`：`ZipImportFlow` 编排归集器 + `PasswordChoice` / `ZipUnpackResult` / `PasswordProbe` / `SaveProbe` 契约。
  - 密码由上层（UI）经可注入 `probe` 提供：可手动输入口令，可勾选密码库条目；协调器不弹对话框、不持有 UI。
  - 选定条目经 `ZipPasswordService.candidate_passwords` 按勾选顺序取明文；未勾选 fail-closed，**不自动遍历整个密码库**。
  - 解压结果脱敏归集：可读文本不含口令；`used_password` 仅内存回传，`repr=False`。
  - 成功口令须经 `save_probe` 返回 True（用户确认）才受控保存；保存失败不回滚已解压产物。
- **`IngestService` 接线**：`_ingest_archive` 识别加密 ZIP（B-1 `archive_is_encrypted`）后分流到 `_run_encrypted_flow`；未注入编排器时加密 ZIP 保守跳过（不试空口令、不遍历全库、不删原包）；成功产物按既有 `_ingest_file` 入库；失败按 B-3 分类留痕。
- **非加密 ZIP 路径保持既有 `extract_zip` 单层流程不变**，本批未改动其受理 / 限额 / 拒绝口径。

## 三、改动文件清单与指纹

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/library/ingest/archive/zip_flow.py` | 6286 | 149 | `6d8bd7d23e790440e6d869b8006053eeae56e50ff386562ccc6f15f8ba932b61` | `5a4ea2ce36a2a106d70e087b6f24b2c07acd91f2` |
| `src/ncm2/library/ingest/archive/__init__.py` | 2366 | 87 | `835e12c3d0cc42b88e2f89d25405b1df66fb726003cadee0783986b07d9cc7b6` | `1da020ca95b97ba91c174a335c68e7edf696782f` |
| `src/ncm2/library/ingest/service.py` | 48678 | 1110 | `bd7dda3916a15ded8a7971052e1a48fe9a1d1161b98a344cb335070400c13e19` | `04b37c283ead130d80cc8326f299c6edcc25595e` |
| `tests/test_zip_import_flow.py` | 8820 | 224 | `4082aeec3b09f571e832ad684d4d7278fe8433d8e7c1f0a017aba4466d3fb059` | `ea55a4a99c5f4dc8403a4e214f10c37907784600` |

> blob SHA 与仓库内对象一致，跨环境复核以 `git hash-object <file>` 比对。`service.py` 既有非加密 ZIP 逻辑零改动，仅新增加密分流分支与两个私有方法；`__init__.py` 仅追加 B-4 导出。

## 四、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 4.1 定向（B-4 服务层）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_zip_import_flow.py -q`
- 结果：**6 passed**，约 1.3–1.75s，0 failed。
- 覆盖：未接入编排器时加密 ZIP 保守跳过且原包保留；注入编排器成功产物入库；口令失败分类透传且结果不含明文；手动口令优先、选定条目按序取用；未勾选不遍历全库；保存询问拒绝则不保存；结果 repr 不含口令。

### 4.2 相邻回归（B-1/B-2/B-3 + 既有归档导入）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_zip_import_flow.py tests/test_ingest_archive.py tests/test_nested_extractor.py tests/test_sevenzip_adapter.py tests/test_zip_password_service.py -q`
- 结果：**88 passed**，0 failed（既有 Duplicate name UserWarning 与本批无关）。

### 4.3 更广关键词回归（ingest/archive/zip/nested/sevenzip/vault/credential）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/ -k "ingest or archive or zip or nested or sevenzip or vault or credential" -q`
- 结果：**383 passed**，2295 deselected，0 failed。

## 五、边界与未覆盖（不越界申报）

- **B-4b（尚未开工）**：密码输入对话框、库内多选按序对话框、保存确认对话框、密码库管理对话框；后台任务线程到 UI 的回调桥接；`ZipPasswordService` 与 `ZipImportFlow` 在 app / trial 装配层的注入。
- 本批 service 可注入 `zip_flow`，但装配层尚未构造该实例；隔离测试以 fake flow 代替。
- 真实 7-Zip 进程、真实加密 ZIP（ZipCrypto / AES）、多层不同密码、GUI 实际点按与再次使用，均留 Windows 实机阶段验证。
- 标准库无法写出带加密 flag 的 ZIP 字节，service 分流识别在隔离测试中以 patch `archive_is_encrypted` 验证；真实中央目录识别留实机。
- 未扩展 RAR/.7z/tar/gz；未改已通过的 A、B-1、B-2、B-3 源码（除 service 新增分支与包导出）。
- 未连云端、正式数据库、真实凭据；未跑全量回归；未清空库、未覆盖资料。

## 六、Raw 链接（按分支固定）

- 编排归集：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/zip_flow.py`
- 包导出：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/__init__.py`
- 服务：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/service.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/tests/test_zip_import_flow.py`
- 功能 patch：`https://github.com/loriYu/AO3Reader/commit/606c3dbf6987a2952a50a9ab8f5cd2c29dfe7cd0.patch`

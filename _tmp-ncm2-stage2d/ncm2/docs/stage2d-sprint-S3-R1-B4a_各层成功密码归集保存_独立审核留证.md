# S3-R1 B-4a（各层成功密码归集保存）独立审核留证

> 状态：等待 ChatGPT 独立审核；审核通过前不合并 main、不推进 B-4b（UI），不启动 C/D1/E。
> 基线：main `29408110dad7d8499f8b248e0f7396c106d98e3a`（B-3 已合并，本轮未合并、main 未变化）。
> 功能分支：`feature/zip-import-flow`（未合并）。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；解压回调 / 编排器全部注入假对象，未触正式库、正式资料目录、真实云端、真实凭据，未依赖本机真实 7-Zip。

## 一、本轮修复背景（B-4a 复核缺陷）

上一版 `ZipImportFlow._maybe_save()` 只读取最终 `result.used_password`（最后一层成功口令）。
外层密码 A、内层密码 B 的嵌套链，用户确认保存时只能落库 B，外层 A 会丢失。`NestedExtractResult`
已在各层 `LayerReport.used_password` 保留口令，但归集流程没有读取。

## 二、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 功能提交 | `0f9f5d83cb41d875cab6874e26e25067eaa9e2bb` | 各层口令归集保存 + 隔离测试（src/tests） |
| 本测试留证提交 | 见交付清单（提交后由交付清单给出） | 本留证文档（纯文档，src/tests 零改动） |

分支历史（`main..feature/zip-import-flow`，自底向上）：

```
0f9f5d8 feat(S3-R1 B-4a): 各层成功密码按层级顺序进入保存流程
ed88936 docs(S3-R1 B-4a): 逐层密码询问接入递归层独立审核留证
9c92efc feat(S3-R1 B-4a): 逐层密码询问回调接入嵌套递归层
e971f8a docs(S3-R1 B-4a): 加密 ZIP 解压服务层接线独立审核留证（上一版）
606c3db feat(S3-R1 B-4a): 加密 ZIP 解压服务层接线（上一版）
2940811 docs(S3-R1 B-3): 嵌套递归解压与密码继承独立审核留证（main HEAD）
```

## 三、本批范围（只补各层口令归集保存，不扩功能）

- **归集各层口令**：新增 `_collect_layer_passwords()`，遍历 `result.levels` 按层级顺序取
  `LayerReport.used_password`，保序去重、过滤空值；口令原样保留，不 strip 首尾空格。
- **保存确认契约演进**：`SaveProbe` 由 `Callable[[str], bool]` 改为 `Callable[[Sequence[str]], bool]`，
  一次性把本次各层成功口令交给用户确认；回调只拿到内存中的口令序列。
- **受控落库**：用户同意（probe 返回 True）后，按层级顺序逐个调用
  `ZipPasswordService.save_success_password`；用户拒绝则一个都不落库。相同口令在 flow 层先去重，
  不重复写入（B-2 库内另有明文查重兜底）。
- **结果脱敏**：`ZipUnpackResult` 新增 `used_passwords`（tuple，`repr=False`）内存回传各层口令；
  口令仍不进 repr / 日志 / 任务结果 / 操作记录 / 审计事件 / 错误提示。
- **既有逻辑保持不变**：逐层询问、密码继承、失败分类、深度上限、路径穿越 / 软链 / 限额防护、
  原包保护、未勾选不遍历全库，本轮零改动。

## 四、改动文件清单与指纹

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/library/ingest/archive/zip_flow.py` | 10330 | 228 | `c028351727b4c3728dcfb150d88d1bbe3b0272193e2ccc4f790fb55e3ea0edeb` | `25d33000dcc050ed116f2a4ddea367ea6c2bbcbc` |
| `tests/test_zip_import_flow.py` | 17109 | 431 | `5b737076e56dee758a51db88844ebf355d4264f5820682001e6cc51e785825eb` | `de7f5d154e945c5b454b6b90ef77c2cdbd0165a9` |

> blob SHA 与功能提交 `0f9f5d8` 内对象一致，跨环境复核以 `git hash-object <file>` / `git ls-tree 0f9f5d8` 比对。
> `nested.py`、`service.py`、`archive/__init__.py`、B-1 适配器、B-2 密码服务本轮零改动。

## 五、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 5.1 定向（B-4 服务层）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_zip_import_flow.py -q`
- 结果：**11 passed**，0 failed。
- 覆盖：外层 A、内层 B 同意保存后两层口令按序全部落库；拒绝时两层口令一个都不落库；
  外层内层同一口令只写一条；保存确认流程拿到的是各层口令序列；结果 repr 不含口令；
  既有逐层询问、继承失败再询问、归集顺序、未勾选不遍历全库等用例保持通过。

### 5.2 相邻回归（B-1/B-2/B-3 + 既有归档导入链路）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_sevenzip_adapter.py tests/test_zip_password_service.py tests/test_nested_extractor.py tests/test_zip_import_flow.py tests/test_archive.py tests/test_archive_service.py tests/test_ingest_archive.py tests/test_ingest_pipeline.py tests/test_d7_f1_local_ingest_chain.py -q`
- 结果：**175 passed**，0 failed（既有 Duplicate name UserWarning 与本批无关）。

### 5.3 更广关键词回归（archive/zip/sevenzip/nested/ingest/password/extract）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/ -q -k "archive or zip or sevenzip or nested or ingest or password or extract"`
- 结果：**360 passed**，2323 deselected，0 failed。

## 六、边界与未覆盖（不越界申报）

- **B-4b（尚未开工）**：密码输入对话框、库内多选按序对话框、保存确认对话框、密码库管理入口；
  后台任务线程到 UI 的回调桥接；`ZipPasswordService` 与 `ZipImportFlow` 在 app / trial 装配层的注入。
  本轮 `SaveProbe` 契约虽已接收口令序列，但对话框展示与确认仍属 B-4b。
- 本批为服务层归集，**不能以服务层测试代替 UI 验收**；真实 7-Zip 进程、真实加密 ZIP（ZipCrypto / AES）、
  多层不同密码、GUI 实际点按与再次使用，均留 Windows 实机阶段验证。
- 未扩展 RAR/.7z/tar/gz；未改已通过的 A、B-1、B-2、B-3 源码。
- 未连云端、正式数据库、真实凭据；未跑全量回归；解压失败 / 不完整 / 超限仍不删除原压缩包。

## 七、Raw 链接（按分支固定）

- 编排归集：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/zip_flow.py`
- B-4 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/tests/test_zip_import_flow.py`
- 功能 patch：`https://github.com/loriYu/AO3Reader/commit/0f9f5d83cb41d875cab6874e26e25067eaa9e2bb.patch`

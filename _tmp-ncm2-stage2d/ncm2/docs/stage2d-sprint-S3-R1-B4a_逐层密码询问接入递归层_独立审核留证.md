# S3-R1 B-4a（逐层密码询问接入嵌套递归层）独立审核留证

> 状态：等待 ChatGPT 独立审核；审核通过前不合并 main、不推进 B-4b（UI），不启动 C/D1/E。
> 基线：main `29408110dad7d8499f8b248e0f7396c106d98e3a`（B-3 已合并，本轮未合并、main 未变化）。
> 功能分支：`feature/zip-import-flow`（未合并）。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；解压回调 / 编排器全部注入假对象，未触正式库、正式资料目录、真实云端、真实凭据，未依赖本机真实 7-Zip。

## 一、本轮修复背景（B-4a 复核缺陷）

上一版 `ZipImportFlow.unpack()` 只在入口调用一次 `PasswordProbe`（层级固定 0），把这一轮
chosen/inherited 传给 `NestedExtractor.extract()`；递归内层 ZIP 继承密码失败后没有再次询问
用户，导致内层无法输入本层新密码。本轮把密码询问机制真正接到递归层。

## 二、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 功能提交 | `9c92efceaf4894a40030dc917b47d4d2e44eab35` | 逐层回调接入递归层 + 隔离测试（src/tests） |
| 本测试留证提交 | 见交付清单（提交后由交付清单给出） | 本留证文档（纯文档，src/tests 零改动） |

分支历史（`main..feature/zip-import-flow`）：

```
9c92efc feat(S3-R1 B-4a): 逐层密码询问回调接入嵌套递归层（继承失败就本层再询问，每层独立）
e971f8a docs(S3-R1 B-4a): 加密 ZIP 解压服务层接线独立审核留证（上一版）
606c3db feat(S3-R1 B-4a): 加密 ZIP 解压服务层接线（上一版）
2940811 docs(S3-R1 B-3): 嵌套递归解压与密码继承独立审核留证（main HEAD）
```

## 三、本批范围（只修逐层询问接入，不扩功能）

- **接缝演进**：`NestedExtractor` 一层解压回调签名由 `(archive, dest, candidates)` 改为
  `(archive, dest, level, inherited, candidates)`；编排器在 `_walk` 调用层回调时透传层级序号
  与上层继承口令。`LayerExtractor` 类型契约同步更新。**B-3 递归逻辑、深度上限、失败分类聚合不变。**
- **层回调接入**：`ZipImportFlow` 默认编排器注入本协调器的 `_layer_callback`；外部注入 extractor
  时仍由其自带回调接管，互不覆盖。
- **逐层询问策略**：
  - 每层先尝试继承口令 / 既有候选；
  - 仅当判定为口令不正确（`NESTED_WRONG_PASSWORD`）且存在 probe 时，才就**当前层**再次调用
    probe，传入归档名、实际层级、是否存在继承口令；
  - 用户可为当前层手动输入新密码，或明确勾选密码库候选，按选择顺序尝试；
  - 重试候选在既有候选上保序去重追加，**原样保留首尾空格，不 strip**；
  - 缺工具 / 损坏 / 超限 / 超时重试无意义，不再询问；
  - 不把上一层手动输入的口令强当作整条嵌套链的唯一口令；每层独立处理。
- **归集与脱敏**：手动口令优先，其次勾选库内条目按序取明文；未勾选 fail-closed，**不自动遍历
  整个密码库**；口令仅内存回传，不进 repr / 日志 / 任务结果 / 操作记录 / 审计事件 / 错误提示。
- **非加密 ZIP 路径保持既有 `extract_zip` 单层流程不变**；本轮未改动其受理 / 限额 / 拒绝口径。

## 四、改动文件清单与指纹

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/library/ingest/archive/nested.py` | 12195 | 309 | `12d619bf7cb250896cd3c20f8f50cbe6732397abe6910ce377e01b7800fd5ad5` | `85a730ebbcf59bdfdfe22a6ba77690fb2b268d25` |
| `src/ncm2/library/ingest/archive/zip_flow.py` | 9288 | 212 | `4d8eec038ca6020307db290ff245dfe7e1e6ad6a9fc5e42adbcd934e2fb59d4d` | `cc6b536d6e5e5f04d2a6d5c85312154390a65a50` |
| `tests/test_nested_extractor.py` | 8696 | 249 | `22c2e7ef62805278038fc164566da1f86dbccc1b943ce305f6b4c26c8e2092e5` | `92b159db01871612c79afba8e1fbceb0d365a9d3` |
| `tests/test_zip_import_flow.py` | 13556 | 339 | `d89e2ac4f11dbd8d1b3731061f091792f06470a15928febe1c95fe2ce0624c4a` | `5402b44c41065d8ba9e0a7eff357a3c139b6658c` |

> blob SHA 与功能提交 `9c92efc` 内对象一致，跨环境复核以 `git hash-object <file>` / `git ls-tree 9c92efc` 比对。
> `nested.py` 本轮仅做回调签名与透传演进，递归编排逻辑零改动；`service.py`、`archive/__init__.py` 本轮零改动（沿用 B-4a 既有版本）。

## 五、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 5.1 定向（B-4 服务层）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_zip_import_flow.py -q`
- 结果：**8 passed**，0 failed。
- 覆盖：外层密码正确、内层继承失败后再次询问用户输入另一密码并最终成功；回调收到正确层级与归档名；
  单层归集手动优先 / 库内按序；未勾选不遍历全库；保存询问拒绝不保存；结果 repr 不含口令；
  外部注入 extractor 时旁路层回调且入口不再预先统一归集。

### 5.2 相邻回归（B-1/B-2/B-3 + 既有归档导入链路）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_sevenzip_adapter.py tests/test_zip_password_service.py tests/test_nested_extractor.py tests/test_zip_import_flow.py tests/test_archive.py tests/test_archive_service.py tests/test_ingest_archive.py tests/test_ingest_pipeline.py tests/test_d7_f1_local_ingest_chain.py -q`
- 结果：**172 passed**，0 failed（既有 Duplicate name UserWarning 与本批无关）。

### 5.3 更广关键词回归（archive/zip/sevenzip/nested/ingest/password/extract）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/ -q -k "archive or zip or sevenzip or nested or ingest or password or extract"`
- 结果：**357 passed**，2323 deselected，0 failed。

## 六、边界与未覆盖（不越界申报）

- **B-4b（尚未开工）**：密码输入对话框、库内多选按序对话框、保存确认对话框、密码库管理入口；
  后台任务线程到 UI 的回调桥接；`ZipPasswordService` 与 `ZipImportFlow` 在 app / trial 装配层的注入。
- 本批为服务层接线，**不能以服务层测试代替 UI 验收**；真实 7-Zip 进程、真实加密 ZIP（ZipCrypto / AES）、
  多层不同密码、GUI 实际点按与再次使用，均留 Windows 实机阶段验证。
- 标准库无法写出带加密 flag 的 ZIP 字节，service 分流识别在隔离测试中以 patch `archive_is_encrypted`
  验证；真实中央目录识别留实机。
- 未扩展 RAR/.7z/tar/gz；未改已通过的 A、B-1、B-2 源码；B-3 仅做回调签名接缝演进，未改其编排逻辑。
- 未连云端、正式数据库、真实凭据；未跑全量回归；未清空库、未覆盖资料；解压失败 / 不完整 / 超限仍不删除原压缩包。

## 七、Raw 链接（按分支固定）

- 嵌套编排：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/nested.py`
- 编排归集：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/zip_flow.py`
- B-3 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/tests/test_nested_extractor.py`
- B-4 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-import-flow/_tmp-ncm2-stage2d/ncm2/tests/test_zip_import_flow.py`
- 功能 patch：`https://github.com/loriYu/AO3Reader/commit/9c92efceaf4894a40030dc917b47d4d2e44eab35.patch`

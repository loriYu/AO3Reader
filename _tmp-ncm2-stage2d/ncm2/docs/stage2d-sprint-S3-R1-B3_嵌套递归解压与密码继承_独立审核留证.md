# S3-R1 B-3（ZIP 嵌套递归解压与密码继承）独立审核留证

> 状态：等待 ChatGPT 独立审核；审核通过前不合并 main、不推进 B-4，不启动 C/D1/E。
> 基线：main `4404eb1a9c2ef74af2bc74a10d3fe155ffbdd30c`（B-2 已合并，本地 main 未变化）。
> 功能分支：`feature/zip-nested-extract`（从 main `4404eb1` 切出，未合并）。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；一层解压回调全部注入假对象，未触正式库、正式资料目录、真实云端、真实凭据，未依赖本机真实 7-Zip。

## 一、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 功能提交 | `762be3b6e46463c8b6f4b91ab3f3f07556c401a5` | 递归编排服务层 + 隔离测试（src/tests） |
| 本测试留证提交 | 见本节末交付清单（提交后由交付清单给出） | 本留证文档（纯文档，src/tests 零改动） |

分支历史（`main..feature/zip-nested-extract`）：

```
762be3b feat(S3-R1 B-3): 嵌套 ZIP 递归解压与密码继承服务层（深度上限/继承优先/每层可不同密码/失败分类聚合，不遍历全库、不删原包）
4404eb1 docs(S3-R1 B-2): ZIP 密码库持久化独立审核留证（main HEAD）
```

## 二、审核裁决口径（已并入实施）

- 递归展开归档直到最终小说文件；嵌套深度上限由 `limits.max_nesting_depth` 给定（默认 5，对齐 NCM1 `extract_max_depth=5`），超限 fail-closed，不继续向下展开。
- 候选密码顺序：**上层成功密码（继承）优先**，其次上层传入的用户选定候选；本组件不持有密码库、不读取凭据表，**不未经用户选择自动遍历整个密码库**。
- **每层允许使用不同密码**：下一层继承口令 = 本层成功密码；本层未成功时沿用上一层口令，不假设整条嵌套链共用一个密码。
- 一层解压复用既有 `extract_zip`（非加密）与 B-1 `SevenZipAdapter`（加密）；路径穿越 / 软链 / 条目数 / 大小 / 压缩比复核仍由既有 `safety` / `limits` 在一层解压内完成，本批不另造防护。
- 只读输入归档，只写任务级隔离暂存根目录；失败、不完整、递归中断都**不删除原始压缩包**；本批不接导入 service、不弹 UI，不申报 B 完成。

## 三、功能范围（B-3：服务层，未接 service/UI）

- **新增** `NestedExtractor.extract(archive, dest_root, chosen_passwords, inherited)`：递归编排入口，按深度优先展开层级目录。
- **层级产物分流**：归档后缀进递归分支；小说后缀（默认 `.txt`）计入 `novels`；其余计入 `others`；忽略文件名（Thumbs.db / desktop.ini / .DS_Store 等）跳过。
- **候选合并** `_merge_candidates`：多组口令保序、去重；首尾空格原样保留（不 strip）；不枚举密码库。
- **失败聚合** `_Collect.mark_fail`：多失败状态按优先级聚合（口令错误 > 工具缺失 > 损坏 > 不支持 > 超时 > 超限 > 深度超限 > 其余）；`NestedExtractResult.reason` 为可读文本，不含口令。
- **递归留痕**：每层一条 `LayerReport`（层级 / 归档名 / 状态 / 内存成功口令）；`used_password` 系列字段 `repr=False`，不进 repr / 日志 / 落库。
- **不支持格式**：RAR/.7z/tar/gz 等非 `.zip` 归档只留痕跳过，不向下展开；本批不扩展这些格式。
- **深度上限**：到达 `max_nesting_depth` 后再遇归档，记 `depth_exceeded` 并 skip，不创建更深一层。

## 四、改动文件清单与指纹

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/library/ingest/archive/nested.py` | 11962 | 303 | `1502c095f19063bc5acbd177a4e9461582a14f4b2b7a74c35c8903e90bbb2a31` | `d40c11ebf2879822c722a7306184f13d3ce3940d` |
| `src/ncm2/library/ingest/archive/__init__.py` | 2203 | 82 | `ea07cc593eb3ba030e084607cb75b0d2a1fffb390b639339cb5264663cf2e5c3` | `f162c2583d6ef961eb76b642aa9c8d9fb07b987c` |
| `tests/test_nested_extractor.py` | 8589 | 245 | `38852176cd3368144af420cfe6e4367b7ccd4a74e6d9625193388547fce26c50` | `a74a4b192ceac6db5b5c909e740f7e6ce8ecffa0` |

> blob SHA 与仓库内对象一致，跨环境复核以 `git hash-object <file>` 比对。`__init__.py` 仅追加 nested 导出，既有 B-1/B-2 导出零改动。

## 五、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 5.1 定向（嵌套递归编排）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_nested_extractor.py -q`
- 结果：**10 passed**，耗时 0.78s，0 failed。
- 覆盖：单层小说/其他分流、两层递归与继承口令首位、每层可不同密码、深度超限 fail-closed 且不再向下解压、子层口令错误聚合、输入归档不被删除、候选保序去重与空格原样、不支持格式留痕、忽略项跳过、repr 不含口令且内存值可取回。

### 5.2 相邻复用（7z 适配器 / 解压链路 / 归档服务 / 密码库 / 忽略规则）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_nested_extractor.py tests/test_sevenzip_adapter.py tests/test_ingest_archive.py tests/test_archive.py tests/test_archive_service.py tests/test_zip_password_service.py tests/test_ingest_ignore_j1.py -q`
- 结果：**138 passed**，0 failed（既有 Duplicate name UserWarning 与本批无关）。

### 5.3 更广关键词回归（ingest / archive / zip / nested / sevenzip / writer / reader）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/ -k "ingest or archive or zip or nested or sevenzip or writer or reader" -q`
- 结果：**420 passed**，2252 deselected，0 failed。

## 六、边界与未覆盖（不越界申报）

- 服务层尚未接入解压链路与任何 UI；**不申报 B 完成**。密码手动输入、保存询问、多选按序、密码库管理页、结果展示属 B-4。
- 未接解压进程；隔离暂存目录的真实建立、路径穿越/软链/文件数/大小/嵌套深度复核在一层解压内复用既有实现，本批以注入回调验证编排语义，真实防护行为留 Windows 实机阶段验证。
- 归档识别目前按后缀；未做文件头探测。
- 未扩展 RAR/.7z/tar/gz 等其他格式。
- 未跑全量回归；未连云端、正式数据库、真实凭据；未清空库、未覆盖资料。
- 本批未改动已通过的 A、B-1、B-2 源码。

## 七、Raw 链接（按分支固定）

- 嵌套编排：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-nested-extract/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/nested.py`
- 包导出：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-nested-extract/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/ingest/archive/__init__.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-nested-extract/_tmp-ncm2-stage2d/ncm2/tests/test_nested_extractor.py`
- 功能 patch：`https://github.com/loriYu/AO3Reader/commit/762be3b6e46463c8b6f4b91ab3f3f07556c401a5.patch`

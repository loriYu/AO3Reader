# D8-3 / C1 本地导入页 · NCM1 → NCM2 功能迁移对照表（待独立复核）

> NCM1 参考基线：`eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`（`_tmp-ncm1-source-audit/source/novelcloud/`）。
> 口径：只迁本地导入范围既有能力；任务结果、状态、分组均来自任务中心真实落库记录，UI 不补造。
> 状态标记：**已迁入** / **暂缓** / **明确不支持（含原因）**。

## 一、入口与动作

| # | NCM1 能力（依据） | NCM2 C1 落点 | 状态 | 说明 / 边界 |
|---:|---|---|---|---|
| 1 | 导入文件…（多选文件）`ui/pages.py:3079` `_pick_files` → `importer.enqueue_many` | `ui/pages/import_page.py` `ImportPage._pick_files` → 既有 `import-books` 调度链路（`ingest/handler.py` → `IngestService.import_paths`） | **已迁入** | 选择器仅暴露后端已支持的 `.txt / .zip`；其余类型后端留痕 unsupported，不进选择器。 |
| 2 | 导入文件夹…（递归）`ui/pages.py:3205` `_pick_folder` → `enqueue_folder(recursive=True)` | `ImportPage._pick_folder` → 文件夹路径入队；`IngestService.import_paths` 递归枚举，逐项重新过守卫 / 来源根，软链拒绝 | **已迁入** | 来源根收窄为隔离 Library 目录（既有后端边界，未放宽）。 |
| 3 | 打开 Inbox `ui/pages.py:2992`（系统文件管理器打开 inbox 目录） | `ImportPage._open_inbox` → `QDesktopServices` 打开本地资料目录（隔离 Library） | **已迁入（形态对齐）** | 隔离形态下为只读本地目录浏览；不连接真实云盘、不打开正式资料目录。 |
| 4 | 看上一批结果 `ui/pages.py:3053` `_show_last_import_result`（只读回看 `review_books/duplicates/others/failed`） | `ImportPage._show_last_result` → `TaskReader.get_result` 读最近一条 `import-books` 终态结果；`ImportResultDialog` 按真实条目状态分组 | **已迁入** | 分组口径对齐 NCM2 条目状态：已入库 / 待确认 / 重复 / 路径幂等跳过 / 不支持 / 待复核 / 失败 / 归档容器；明细以 `task_results.detail_json` 为准，无记录时兜底提示。 |
| 5 | 最近导入任务表 `ui/pages.py:3035`（时间 / 状态 / 说明 / 进度，过滤 `import / baidu_share`） | `ImportPage.refresh`：`TaskReader.list_tasks(task_type="import-books")`，列 创建时间 / 状态 / 说明 / 进度 | **已迁入** | 仅过滤 `import-books`；不展示百度分享类型（该通道未迁入）。 |
| 6 | 提交反馈（提交 N 个任务 / 未提交项名称与原因）`ui/pages.py:3086–3097` | 提交成功反馈条目数；逐条未受理原因由后端流水线留痕为 unsupported / failed，在批次结果回看中展示 | **部分迁入** | UI 不在提交前补造“未提交”清单；不支持格式、读取失败等原因以真实任务结果为准。 |

## 二、明确不支持（本批排除，不用简化版替代）

| # | NCM1 能力（依据） | 状态 | 排除原因 / 前置 |
|---:|---|---|---|
| 7 | 按包正则导入… `ui/pages.py:3099` `_pick_archive_with_rule`（本包文件名正则清洗 / 命名分组取字段） | **明确不支持** | 归属规则 / 识别整理链路；规则入库口径【待确认】，归 C2 / 后续批次；本批不引入正则规则。 |
| 8 | 百度分享导入… `ui/pages.py:3168` `_import_baidu_share` | **明确不支持** | 独立历史例外通道；办公默认禁止，不并入临时授权通道；授权态与连通性未联网核实。 |
| 9 | 百度账号… `ui/pages.py:3151` `_configure_baidu_account`（Cookie 凭据录入） | **明确不支持** | 同上；凭据存储 / 加密链未迁入。 |
| 10 | 监控目录：添加 / 移除、立即扫描、强制重新导入、启用监控开关 `ui/pages.py:3218–3295` | **暂缓** | 后台 watcher 自动导入；是否夹带云端触发【待核实】，范围梳理列为 D8-3 排除项；本批不迁入后台自动扫描线程。 |
| 11 | RAR 解压（外部 7-Zip CLI）`modules/archive.py` | **明确不支持（后端维持 unsupported）** | 外部解压后端条目限额 / 路径穿越 / 软链 / 隔离目录安全校验未通过；`archive/rar.py` 统一返回不可用。 |
| 12 | 7z / iso / tar / gz / bz2 / xz 压缩包 | **明确不支持（后端维持 unsupported）** | 对应解析后端与安全校验未接入；`service.py` 分类留痕。 |
| 13 | EPUB / MOBI / PDF / AZW / AZW3 解析 | **明确不支持** | `parsers/` 仅有 TXT 解析线；其余解析后端未迁入。 |

## 三、后端受理分类与状态（既有流水线，未改判定口径）

| 后缀 / 类型 | NCM2 归类 | 落点 |
|---|---|---|
| `.txt` | collected → 编码回收 / 元数据 / 查重 / 落库 | `ingest/service.py` `_classify` / `_process_one` |
| `.zip` | archives → 内置 `zipfile` 安全解压（限额 / 穿越 / 软链 / 嵌套归档校验） | `ingest/archive/zip_extractor.py`、`_ingest_archive` |
| `.json` | sidecar 随同名 TXT 配对，不单独入库 | `_classify` |
| `.rar` | unsupported（`rar_unsupported_reason`） | `ingest/archive/rar.py` |
| `.7z / .tar / .gz / .bz2 / .xz` | unsupported（待后续批次） | `_classify` |
| 其余后缀 | unsupported（暂不支持的文件类型） | `_classify` |

## 四、条目结果状态（回看分组依据，`ingest/models.py`）

| 状态 | 含义 | 回看分组标签 |
|---|---|---|
| `ingested` | 新资料正式入库 | 已入库 |
| `candidate` | 同名同作者内容不同 / 路径身份冲突，登记候选待人工对照 | 待确认 |
| `duplicate` | 同内容哈希已存在，为既有书补登来源 | 重复 |
| `skipped` | 同路径同哈希已登记，路径幂等跳过 | 路径幂等跳过 |
| `unsupported` | 压缩包 / 暂不支持格式，留痕待后续批次 | 不支持 |
| `unreliable` | 编码可信度不足，不落正常入库记录，待人工复核 | 待复核（编码可信度不足） |
| `failed` | 编码不可救 / 读失败 / 落库异常，单条失败不阻断其余 | 失败 |
| `archive` | 归档容器记账条目（不建书、不计正文入库计数） | 归档容器（汇总） |

## 五、安全与兼容边界（本批遵守）

- 任务创建唯一可信入口为 `GrantedTaskService`；隔离旧链（`grant_tasks=None`）沿用既有隔离测试链直调调度器。**生产形态**注入 `grant_tasks` 时，挂账①（ModeRegistry / 上下文提供者 / PolicyGate 生产链未装配 + 新入库对象授权快照模型未定型）未接通，本页不在无授权绑定下创建入库任务，handler 既有 fail-closed 分支未改。
- 未改 D4–D7 安全机制；未放宽授权、审计、一次性许可或 fail-closed；未解除生产门禁。
- 未改 D8-1 Schema 13→14 迁移；本批无数据库列变更，`schema_version` 保持 14。
- 未新增自动清洗、自动查重、自动批量修改；未新增云端上传 / 下载 / 删除 / 覆盖 / 迁移 / MOVE / 补缺。
- 不连正式数据库、正式资料或真实云盘；隔离 SQLite + 临时目录 + 虚构数据；缤纷 S3 继续暂停。

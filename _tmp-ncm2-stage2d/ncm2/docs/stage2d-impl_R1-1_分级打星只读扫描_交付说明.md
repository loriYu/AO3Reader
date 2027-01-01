# NCM2.0 · R1-1 分级打星只读扫描（dry-run）交付说明

> 阶段：阶段 1 开发完成，**暂停等待 ChatGPT 独立审核**；审核通过前不合并 `main`、不打包交付。
> 功能分支：`feature/rating-scan-dryrun`（从基线 `fc32f13821ec19c7bede6349d02bff69916d465a` 之后的 `21ecf270c8e4a21c12ca6e8e15b931791c4e53a9` 切出）。
> 本批为只读扫描子集；未接通 UI、未做受控回填（apply 后置）。

## 一、开发流程机制落地（本轮调整）

按「大功能逐项开发 → 独立审核 → 审核后合并 → 立即交付试用」模式，本批落地如下机制：

### 1. 分支与合并闸
- 功能开发在独立分支 `feature/<scope>-<name>` 进行；`main` 为交付基线。
- **未经 ChatGPT 明确审核通过，不得把功能分支合并进 `main`**；审核不通过只修复本轮问题，修复后重新提交等待再审核。
- 审核通过后才执行合并、构建、启动与试用交付；不在审核前连续堆叠多个功能。

### 2. 隔离试用环境（既有 S-2 形态，本批复用不重建）
- 试用形态 `--trial`：独立 SQLite（`ncm2_trial.db`）+ 独立试用根目录（`data_ncm2_trial`），只读 `NCM2_TRIAL_DATA_DIR`，不读 `NCM2_DATA_DIR`。
- 试用根与生产根规范化后 disjoint 校验：相同 / 互为父子 / 软链解析重叠一律 `TrialPathConflictError` fail-closed，不回退生产目录。
- 不连接 NCM1 正式库、正式资料目录、真实云端；不使用真实凭据；不清空数据库、不覆盖真实资料。

### 3. 构建与启动机制（既有在位）
- 源码启动：`scripts/run_trial.ps1`（Windows）/ `scripts/run_trial.sh`（Linux），创建 `.venv-trial` 隔离 venv、安装 `requirements.txt`、依赖导入校验后以 `main.py --trial` 启动。
- 打包：`packaging/ncm2_trial.spec`（PyInstaller 6.x）+ `packaging/trial_launcher.py`，固定装配隔离试用链，不进生产形态。
- **环境限制（如实标注）**：隔离 VM 为无头 Linux，无显示环境，不能在 VM 实际弹出 GUI；应用装配 / 业务服务 / 隔离测试在 VM 验证，真实可运行版本的打开与试用在 Windows 本机完成。本批服务层结果不等于打包验证通过或用户试用可用。

### 4. 边界（持续有效）
- 不重做已通过批次；不因 F-4c 阻断冻结无关业务功能；不擅自改原蓝图依赖；不引入企业级 / 多人 / 跨机器要求。
- 不连真实生产库、不执行真实云端写删；小蓝 Cloudreve/WebDAV 优先，缤纷 S3 继续暂停。
- UV-10、部署专题、F-4c 维持 BLOCKED；本批不启动 F-4c 本体，不进入 G。

## 二、本批功能：分级打星只读扫描（dry-run）

对齐 NCM1 `modules/rating_scan.py` 铺底定级口径，按 NCM2 当前数据模型适配的**只读子集**：

- 取在册候选（排除待确认 `needs_confirm`）一本一行；台账字段 + 按需只读本地正文做编码 / 样本判定。
- 四档：`0 未评/存疑`、`1 待删候选`、`2 普通`、`3 重点`；**程序不产生重点档**（人工抬）。
- 判据：空书名存疑挂批；字数 < 1500 过短残篇；正文填零损坏；编码不可救（低可靠）候选；同哈希重复副本（正本 keep / 副本 copy）；GB18030/UTF-16 等换码救回不压档。
- 两星内部风险分层：review（人工瞄一眼）/ auto（自动洗 + 抽检），不改三档定级。
- 来源平台经 `detect_source` 仅作画像标签，不作定级 / 清洗 / 删除依据。
- **只读保证**：不构造 Writer，不写 `books.rating` 及任何元数据；不写文件、不触云端；扫描前后库字段与文件字节 / 数量不变。

### 代码与测试清单

| 类型 | 路径 | 说明 |
| --- | --- | --- |
| 服务 | `src/ncm2/library/rating_scan_service.py` | `RatingScanService`：`scan` / `scan_one` / `summarize`；副本聚合、定级、风险信号、编码判定 |
| 数据结构 | `src/ncm2/library/models.py` | 新增 `RatingScanResult` 与处置 / 分层 / 副本标记常量（`RATING_DISP_*`、`RATING_TIER_*`、`DUP_KEEP/COPY`） |
| 测试 | `tests/test_rating_scan_service.py` | 12 用例：分档全分支 + 副本 + 编码救回 + 乱码 + 填零 + 只读保证 + 汇总口径 |

### 后置项（不在本批）
- `apply` 受控回填（写 rating / reason / platform / author_pending / title_flagged）：后置到受控写回批次，复用既有 Writer + 审计闸门。
- 服务接入任务中心 / 复核页 UI：审核通过后的合并阶段再接既有页面链路。
- 正文广告密度、排版破碎等需通读正文的判据：后续钩子；归档包内条目 / 云端位置本批不扫描。

## 三、自测读数（豆包隔离环境，非独立验证）

| 范围 | 命令 | 结果 |
| --- | --- | --- |
| 定向 | `pytest tests/test_rating_scan_service.py -q` | 12 passed / 0 failed / 0 skipped |
| 相邻回归 | reader / 完结扫描 / 识别服务 / 作者回退 | 54 passed |
| 全量 | `pytest -q` | 2596 passed / 17 skipped / 0 failed（基线 2584 + 新增 12） |

详见 `stage2d-impl_R1-1_分级打星只读扫描_Linux定向_result.txt` 与 `..._full_regression.txt`。

## 四、待 ChatGPT 独立审核要点

1. 定级口径是否对齐 NCM1 `rating_scan.assess`：处置与评级分开、重点档程序不给、元数据不全不压档、救回不压档、平台仅画像标签。
2. 只读边界：服务内无 Writer 调用、无任何库写 / 文件写 / 云端调用；用例快照断言扫描前后不变。
3. 副本聚合优先级（有本地路径优先，其次 book_id 序）与空哈希不计。
4. 编码 / 填零判定复用 `decode_bytes` 既有口径，未另造冲突判据。
5. 候选范围排除待确认书，与 NCM1 `needs_confirm = 0` 一致。

审核通过后再进入合并、构建、启动与试用交付；本批不自行宣布通过。

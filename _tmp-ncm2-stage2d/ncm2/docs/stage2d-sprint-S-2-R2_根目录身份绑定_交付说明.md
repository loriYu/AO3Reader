# S-2-R2 · 注入 Context 根目录身份绑定整改 · 交付说明

> 复核基线（开工前本地 = `origin/main`）：`0f31710c020ae0e8bde1708f9e00e147f469d2fc`。
> 对照基线：NCM1 v0.4.207 固定 SHA `eaa3665830a91b8944e3c68ff9f96152f7ec4eb4`。
> 前置：S-2-R1 隔离边界整改已交付；ChatGPT 独立复核发现一项剩余隔离缺陷，本批只修这一项并补回归测试。
> 状态：停在待 ChatGPT 独立复核；不自行宣布 S-2 通过，不启动下一批。

## 一、复核发现的缺陷与修复方式

### 缺陷：注入 Context 未绑定配置试用根目录

- **问题**：`config.validate_trial_paths()` 以外部注入的 `paths.root` 自身作为 `trial_root`，只检查其子路径是否在该 root 内、以及是否与生产根重叠，却没有确认这个 root 就是配置指定的试用根目录 `_trial_root()`。这会允许外部注入一个与生产根不重叠、但也不属于配置试用根的独立目录作为 Context，绕过试用目录边界。
- **修复**（`src/ncm2/config.py`，`validate_trial_paths()`）：
  1. 从配置解析出预期试用根 `_trial_root()`（可经 `expected_root` 显式覆盖，测试用）。
  2. 将外部注入的 `paths.root` 规范化后与预期试用根比较；不一致抛 `TrialPathConflictError`，fail-closed。
  3. 两者一致后，才继续检查 Library / Archive / Temp / Database / logs / db_path 是否全部位于预期试用根内。
  4. 继续执行与生产根不相交检查。
  5. 软链接解析后指向同一实际目录可以通过；指向其他目录必须拒绝。
  6. 路径解析异常一律拒绝（`_norm` 捕获解析异常并抛 `TrialPathConflictError`），不回退生产路径、不放行。
- 装配顺序未变：`build_trial_application` 在 `attach_database()` 之前调用 `validate_trial_paths`，拒绝发生在连接 / 创建外部数据库之前。

## 二、新增 / 调整的测试（`tests/test_config_trial_isolation.py`）

**根目录身份绑定（5 例）**
1. 配置 `NCM2_TRIAL_DATA_DIR=A`，注入 Context 根为独立目录 B（B 不与生产根重叠）：拒绝。
2. 配置试用根 A，注入根为 A：通过路径校验。
3. 配置试用根 A，注入根为指向 A 的软链接：规范化后相同，允许通过。
4. 配置试用根 A，注入根为指向 B 的软链接：拒绝。
5. 外部 context 指向独立目录：`build_trial_application` 抛 `TrialPathConflictError`，且断言 `db_path` 文件未被创建（拒绝先于 `attach_database()`）。

**保留并继续通过**：生产根重叠、数据库越界、子目录软链逃逸、生产库名拒绝等既有 R1 用例；导入分流 4 例；根目录分离与不相交 7 例；既有 TXT / ZIP / 文件夹真实导入链路、退出重建重读、越界 / 软链 / 非支持格式拒绝、幂等、目录外无写入、生产 fail-closed、隐私脱敏，均在全量回归中通过。

## 三、源码与测试改动清单

| 文件 | 改动 |
|---|---|
| `src/ncm2/config.py` | `_norm` 捕获解析异常转 `TrialPathConflictError`；`validate_trial_paths` 增加 `expected_root` 参数并先做根身份一致性比对，再做库名 / 子目录 / 生产根不相交校验。 |
| `tests/test_config_trial_isolation.py` | 新增 5 例根身份绑定 / 软链 / 装配前拒绝用例；既有构造根与配置试用根对齐（补 `NCM2_TRIAL_DATA_DIR`）。 |

未改：Writer、ORM、Schema、Gateway、Cloud、调度器、生产授权模型；未解除生产授权挂账①。

## 四、测试结果（隔离 SQLite + 临时目录，Linux offscreen）

环境：Python 3.12.11，pytest 9.2.0，QT_QPA_PLATFORM=offscreen，SQLAlchemy 2.1.9；`PYTHONPATH=src`，工作目录 `_tmp-ncm2-stage2d/ncm2`；跑前清理 `__pycache__`。

- **定向**：49 passed，0 failed（隔离边界 + 既有导入 / 入库链路 + 装配用例），见 `…Linux定向_result.txt`。
- **全量**：1750 passed, 2 skipped, 107 warnings, **0 failed**（321.45s），见 `…full_regression.txt`。2 skipped 为既有 Windows 专用用例，与 S-2-R1 基线一致。

### 未验证环境

- Windows / NTFS **未运行**：根目录规范化、软链 / 重解析点解析后同一性判定在 Windows 盘符、路径分隔符、文件锁定与中文目录名下的表现待后续单独实测；详见 `…windows_未运行记录.txt`。Linux offscreen 结果不替代 Windows 验证。

## 五、安全 / 隐私 / 数据完整性风险与残余局限

- 未连正式库、正式资料目录或真实云端；未触发上传 / 下载 / 删除 / 覆盖 / 迁移 / 对账 / 修复；缤纷 S3 继续暂停，既有对象不动。
- 试用形态复用既有隔离执行入口豁免链（`isolated_test=True`）；不关闭、不绕过生产 `grant_tasks` / PolicyGate / D4–D7 闸门。
- **残余风险（挂账①）**：生产入库对象授权快照模型为结构性缺口，试用豁免链是过渡口径，生产解锁属后续单独授权里程碑，本批不擅自拍板。
- RAR / 7z / EPUB / MOBI / PDF / AZW 等继续拒绝，不宣称支持。

## 六、明确边界（本批不做）

- 只修根目录身份绑定及对应测试；不改 Writer、ORM、Schema、Gateway、Cloud、调度器、生产授权模型。
- 不解除生产授权挂账①；不接生产数据库、正式资料目录、真实云端；缤纷 S3 继续暂停。
- 不改变 S-1-R1 已通过结论；不启动下一批功能迁移。

## 七、当前 HEAD 与推送状态

- 提交父子链、固定 SHA、Raw 逐字节核验见 `stage2d-sprint-S-2-R2_根目录身份绑定_Raw指纹核验记录.md`；HEAD 与 `origin/main` 一致性在收口笔回填。

## 八、下一批与距离可试用版本

- 本批仅收紧 Context 根目录身份绑定，不新增业务能力。
- 剩余关键阻塞（需授权后开工）：阻塞 B——待整理原因细分 / 完结回写 / 识别归组（B1 档 2）；阻塞 C——广告规则管理 → 诊断 → 预览 → 确认 → 清洗 → 结果验证闭环；阻塞 D——删除工作流；阻塞 E——云端副本与凭据迁移；阻塞 F——定版 / 拆书。

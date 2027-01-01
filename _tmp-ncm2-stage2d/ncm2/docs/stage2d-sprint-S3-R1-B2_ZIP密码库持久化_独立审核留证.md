# S3-R1 B-2（ZIP 密码库持久化）独立审核留证

> 状态：等待 ChatGPT 独立审核；审核通过前不合并 main、不推进 B-3/B-4，不启动 C/D1/E。
> 基线：main `a9b1b07b2171ff2c50eab6b381afd030baf869c0`（本地与 origin/main 平齐，未变化）。
> 功能分支：`feature/zip-password-vault`。
> 环境：隔离 Linux VM（无头），`QT_QPA_PLATFORM=offscreen`；隔离临时目录 + 隔离 SQLite；未触正式库、正式资料目录、真实云端与真实凭据。

## 一、提交记录

| 角色 | 完整 SHA | 说明 |
|---|---|---|
| 保全 WIP 快照 | `424dbd50e9450c51c9181d8892e1e0194d653447` | B-2 服务层半成品保全（未测试/未审核），仅为跨机器续作快照 |
| 功能提交 | `915e016f56edf41ec4779402444d84b22a78f826` | 服务层收口 + 隔离测试（src/tests） |
| 本测试留证提交 | 见本节末交付清单（提交后由交付清单给出） | 本留证文档（纯文档，src/tests 零改动） |

分支历史（`origin/main..feature/zip-password-vault`）：

```
915e016 feat(S3-R1 B-2): ZIP 密码库服务层（加密存取/启停/重排/按序取用，未选择不遍历全库）
424dbd5 wip(S3-R1 B-2): ZIP 密码库服务层半成品保全（未测试/未审核，不合 main）
a9b1b07 docs(S3-R1 B-1): 第二轮 repr 修复留证（main HEAD）
```

## 二、审核裁决口径（已并入实施）

- 密码库**加密存储**：条目只持久化 Vault 会话密钥加密后的 `encrypted_payload`；明文不落库、不在行内缓存，仅在受控取用瞬间解密返回。
- 保存密码须由用户主动选择；`save_success_password` 只做受控保存，**不代替用户的"是否保存"确认动作**（询问 UI 归 B-4）。
- **不允许未经用户选择自动遍历整个密码库**：`candidate_passwords` 仅按用户显式勾选的 id 顺序取用；未选择（None / 空）fail-closed 返回空列表。
- Vault 未解锁一律 fail-closed，不降级到明文配置或默认口令。
- 与云盘凭据表 `credential_entries` 隔离：本表是独立的解压口令集合，不复用后端/账户/用途语义。

## 三、功能范围（B-2：服务层，未接 service/UI）

- **新增** `ZipPasswordService.add`：明文去重（逐条解密比对，Fernet 密文随机加盐不可直接比对）；重复明文合并备注/来源并返回既有 id，不重复建行；空口令拒绝。
- **列表** `list_entries`：返回 `ZipPasswordView` 只读视图（id/备注/来源/启停/排序/计数），视图不含明文；可选排除停用项。
- **启停** `set_enabled`：停用条目不进入候选集合。
- **重排** `reorder`：按传入的完整 id 顺序重排；未传入条目接在末尾，不丢顺序。
- **删除** `remove`：物理删除一条；不存在静默忽略。
- **按序取用** `candidate_passwords`：严格按传入 id 顺序取存在且启用的条目；不存在/停用 id 忽略；解密失败条目跳过；返回值不缓存到实例字段。
- **成功保存** `save_success_password`：已存在返回 False、新增成功返回 True；空口令返回 False。
- **尝试计数** `record_attempt`：命中条目更新尝试/成功次数与最近来源；匹配不到不登记。
- **存储**：新表 `zip_password_entries` + `ZipPasswordEntryRow`；Vault 加 `encrypt_secret` / `decrypt_secret`；`SCHEMA_VERSION` 推进到 19（新表由 `create_all` 建出，无补列迁移）。

## 四、改动文件清单与指纹

| 文件（相对仓库根 `_tmp-ncm2-stage2d/ncm2/`） | 字节 | 行数 | SHA256 | blob SHA |
|---|---:|---:|---|---|
| `src/ncm2/db/database.py` | 7614 | 169 | `26057f4a58784d382d399a48e44097f34906af5aba2102e8a7fb60c7f7708689` | `52c049a1e4dd4f82438c9e41fc0ae44c5d43d68e` |
| `src/ncm2/library/orm.py` | 56335 | 1074 | `189e78bc54c952bd66813499df1ed0d90729d6cf5f4658ce8dc19c48152516b2` | `25dd0b8e260ea708423e516790f90d01d53e756a` |
| `src/ncm2/security/vault.py` | 16882 | 433 | `28b02574d6d76b8f11284161e58d237fe2886fcd742f560b5d6a64f60814f4a8` | `e90d7fdcc7b71b7114501c401729431284259eee` |
| `src/ncm2/security/zip_passwords.py` | 9701 | 247 | `a81cfb49286cd838a18557fa6bc1c7ceabeba639bc7aaa49749ffa5485206bfc` | `da1cca48ae4270812f3731bd1b93ec28f1727a47` |
| `tests/test_zip_password_service.py` | 7186 | 211 | `1a19c26791a343780d0f06caff389fcdc74c8e8df4e1fb8ea1ee41be4f299a08` | `c525a0fee4c0dda98266bbddcd457fc7697f466c` |

> blob SHA 与仓库内对象一致，跨环境复核以 `git hash-object <file>` 比对。`database.py` / `orm.py` / `vault.py` 指纹与保全快照一致；`zip_passwords.py` 为本轮收口后版本。

## 五、测试报告（隔离环境自测，非 ChatGPT 独立验证）

### 5.1 定向（密码库服务）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_zip_password_service.py -q`
- 结果：**12 passed**，耗时 3.54s，0 failed。
- 覆盖：视图不含明文且 repr 不带口令、落库载荷为密文且可解回明文、重复明文合并备注只留一条、空口令拒绝、停用排除、按序取用、未知/停用 id 忽略、未选择不遍历全库、成功保存新增/重复/空口令、尝试与成功计数、锁定 Vault 拒绝全部访问、未初始化 Vault 拒绝读取。

### 5.2 相邻复用（Vault / crypto / 凭据 / database / schema / 7z 适配器）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/test_d7_e4r1_vault_unlock.py tests/test_d7_e4_vault_migration.py tests/test_d7_e4_crypto_vault.py tests/test_d7_e1_r3_credential_scheme.py tests/test_database.py tests/test_schema_migration.py tests/test_sevenzip_adapter.py -q`
- 结果：**93 passed**，0 failed。

### 5.3 更广回归（security / 凭据 / writer / reader / backup / entry 关键词）

- 命令：`QT_QPA_PLATFORM=offscreen PYTHONPATH=src python3 -m pytest tests/ -k "vault or credential or crypto or writer or reader or backup or entry" -q`
- 结果：**485 passed**，2177 deselected，0 failed（既有 SADeprecationWarning / Duplicate name 警告与本批无关）。

## 六、边界与未覆盖（不越界申报）

- 服务层尚未接入解压链路与任何 UI；**不申报 B 完成**。密码手动输入对话框、保存询问、多选按序、密码库管理页属 B-4。
- 嵌套 ZIP 递归、上层成功密码继承、每层可不同密码属 B-3。
- 未接解压进程，不涉及隔离暂存目录、路径穿越/软链/文件数/大小/深度复核（复用既有 safety/limits，留 B-3）。
- 未扩展 RAR/.7z/tar/gz 等其他格式。
- 未跑全量回归；未连云端、正式数据库、真实凭据；未清空库、未覆盖资料。
- 批量粘贴导入（参照 NCM1 `parse_bulk_lines`）未纳入本批；如 B-4 需要再评估。

## 七、Raw 链接（按分支固定）

- 服务：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-password-vault/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/zip_passwords.py`
- Vault 助手：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-password-vault/_tmp-ncm2-stage2d/ncm2/src/ncm2/security/vault.py`
- ORM：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-password-vault/_tmp-ncm2-stage2d/ncm2/src/ncm2/library/orm.py`
- schema：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-password-vault/_tmp-ncm2-stage2d/ncm2/src/ncm2/db/database.py`
- 测试：`https://raw.githubusercontent.com/loriYu/AO3Reader/feature/zip-password-vault/_tmp-ncm2-stage2d/ncm2/tests/test_zip_password_service.py`
- 功能 patch：`https://github.com/loriYu/AO3Reader/commit/915e016f56edf41ec4779402444d84b22a78f826.patch`

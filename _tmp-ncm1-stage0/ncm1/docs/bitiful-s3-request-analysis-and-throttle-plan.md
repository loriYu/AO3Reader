# NCM 1.0 缤纷云备份盘（S3 兼容后端）单本请求次数拆解与降频改造方案（2026-12-21）

> 文档性质：源码只读核查 + 计费口径核对 + 降频方案整理，供外部复核研究。本轮**未改动生产代码**，未连接真实云盘、未写正式库、未执行任何上传/删除/覆盖。
> 证据标注约定：**【代码事实】**= 可在现有源码行号复核；**【方案】**= 拟议改造，尚未实施；**【待实测】**= 需隔离真机/后端协议验证，当前无证据。
> 脱敏说明：账户名称、后端类型、源码路径与行号保留；站点端点、账户内部标识、凭据与本机路径均已脱敏。

## 一、背景与目标

- 场景：个人书库本地正本 → 云盘备份。账户配置【代码事实】：

| 账户 | 类型 | 角色 | 地址 |
| --- | --- | --- | --- |
| 小蓝云盘 | `cloudreve`/v4 | primary（过渡盘） | 主盘站点地址（已脱敏） |
| 缤纷云备份盘 | `s3` | backup（已完结正本备份盘） | 备份站点地址（已脱敏） |

- 诉求：在免费额度内运行，避免超量产生按量计费；疑问：控制台按对象聚合，单本书请求 5~8 次，需要拆解成因并给出可优化点。
- 边界：本轮只做源码只读核查与方案整理；备份账户当前处于欠费暂停状态，解封前不重试、不发请求、不删对象。

## 二、官方计费口径（来源：备份服务官方文档，链接见第十一节）

### 2.1 免费额度（实名账户，每月重置）

| 计费项 | 每月免费 | 每日上限（防滥用） | 超量后单价 |
|---|---|---|---|
| 存储容量 | 前 50 GiB | 无日限 | 超 50GB 后 0.065 元/GB·月起（阶梯） |
| S4 出口流量 | 10 GB | 5 GB/日 | 0.26 元/GB 起，闲时 00–08 点 8 折 |
| CDN 回源流量 | 10 GB | 5 GB/日 | 0.10 元/GB 起 |
| CDN 出口流量 | 10 GB（大陆、海外各 10） | 5 GB/日 | 大陆 0.12、海外 0.46 元/GB 起 |
| S4 请求 | 10 万次 | 1 万次/日 | 0.02 元/万次 |
| S4 回源请求 | 10 万次 | 1 万次/日 | 0.02 元/万次 |
| CDN 请求 | 10 万次（大陆、海外各 10） | 1 万次/日 | 0.035 元/万次（闲时 0.02） |
| LE 证书 | 前 5 个单域名 | — | — |

### 2.2 计费与欠费机制【代码事实】（官方文档口径）

- 后付费、按小时出账、实时扣款；请求按千次/账户取整，存储按 1GB/账户取整，流量按 1MB/小时/账户取整。
- 余额 < 待结算账单 → 欠费，暂停所有桶对外访问；数据保留但仍占存储、继续累积计费；31 天内不补齐则删除全部数据、不可恢复；余额为正后自动恢复。
- 非服务质量原因不退款。

### 2.3 本次观察到的用量（控制台观察值，非账单实测；分项精确值以扣费账单为准）【待实测】

- 存储 587.8 MB；S4 出口 1.6 MB（监控总流量 7.69 MB）；S4 请求 2588 次；监控存储桶请求 1.17 万次。
- 判断：存储、流量远低于免费线；请求月线 10 万次内，但需按天核对是否触日限 1 万次/项。1.17 万次是统计周期内累计还是单日累计，需在"观测 › 用量统计"按天曲线确认。

## 三、请求计数口径【代码事实】

- S3 兼容后端每个 API 调用计 1 次请求：HEAD（stat/exists）、GET（download/_hash_remote）、PUT（上传/COPY 复制）、DELETE、LIST（list_dir）、分片 initiate/part/complete。
- 流量归属：HEAD/LIST/COPY 基本不占出口流量；GET 既占请求又占 S4 出口流量；PUT 占请求、上行一般不计出口流量。
- move 里的 COPY 是服务端拷贝，不计下行流量，但计 1 次请求。

## 四、单本请求拆解（源码现码，相对路径 `app/novelcloud/modules/`）

### 4.1 链路总览【代码事实】

- 账户 kind=s3 → `UploadRouter.__init__` 中 `self.api=client=self.webdav=S3Client`（upload.py L102–113）；`should_use_api` 命中（L129）；`router.upload` → `S3Client.upload`（L150、L1478）。
- 任务管线 `UploadPipeline.__call__`（L1345）：预检 → 幂等判定 → 上传 → 回读 → 旧版归档。

### 4.2 场景 A：全新上传（≤8MiB 单段 PUT，书库文件基本都在这档）【代码事实】

| 步骤 | 代码位置 | S3 调用 | 计次 | 备注 |
|---|---|---|---|---|
| 覆盖预检 | pipeline `client.stat(remote_path)`（upload.py L1379） | HEAD | 1 |  |
| 客户端内部存在性预检 | `S3Client.upload` 内 `exists→stat`（s3.py L377） | HEAD | 1 | 与上一步重复，结果未复用 |
| 实际上传 | `PUT`（s3.py L392） | PUT | 1 |  |
| 回读大小校验 | `stat`（s3.py L408） | HEAD | 1 |  |

合计 **3 HEAD + 1 PUT = 4 次**。

### 4.3 场景 B：远端已有、大小一致（幂等复用，不重传）【代码事实】

- 预检 HEAD 1 次（L1379）；`_hash_verify`（L1306）：S3Client 无 `remote_sha256` 方法（仅 CloudreveAPI L424 有）→ 返回 unsupported，不发 GET。
- 合计 **1 HEAD**。

### 4.4 场景 C：覆盖上传 + 旧版挪入 `_旧版`【代码事实】

主副本仍是场景 A 的 4 次。旧版归档 `archive_cloud_copy`（upload.py L55）→ `S3Client.move`（s3.py L633），中止前已发出以下请求：

| 步骤 | 位置 | 调用 |
|---|---|---|
| 目标名占用检查 | `stat(candidate)`（upload.py L76） | HEAD |
| move 目标预检 | `stat(dst)`（s3.py L635） | HEAD |
| move 源预检 | `stat(src)`（L637） | HEAD |
| 源内容回读算 SHA | `_hash_remote(src)`（L643） | **GET（整书下载 1 遍）** |
| 复制到临时键 | `_copy_object(src, tmp)`（L651） | COPY PUT |
| 临时键校验 | `_verify_object(tmp)`（L652）：stat（L612）+ `_hash_remote(tmp)`（L618） | HEAD + **GET（整书再下载 1 遍）** |
| 提升前复核源身份 | `stat(src)`（L655） | HEAD |
| 提升前目标复核 | `stat(dst)`（L662） | HEAD |
| 条件创建能力未确认 | `CONDITIONAL_CREATE_SUPPORTED=False`（L49）→ L667 抛冲突中止，不提升、不删源 | — |
| 异常清理临时键 | `_safe_delete(tmp)`（L676） | DELETE（可能含前置 stat） |

小计约 **5 HEAD + 2 GET + 1 COPY + 可能 1 DELETE**。

说明：当前为安全降级，move 未完成旧版迁移；但校验性 GET、COPY 请求在中止前已经发出。

### 4.5 场景 D：超过 8MiB 分片上传【代码事实】

- 预检 HEAD×2；分片初始化 POST×1（`_initiate_multipart` L431）；N 个分片 PUT（`_upload_part` L446，N=ceil(size/8MiB)，`PART_SIZE` L40）；完成 POST×1（`_complete_multipart` L460）；回读 stat HEAD×1（L499）。
- 合计 **3 + N + 2 次**。

### 4.6 场景 E：复核 / 对账 / 重跑【代码事实】

- reconcile：逐对象 `stat` HEAD；目录 `list_dir` 发 ListObjectsV2 列举（可能分页多页，s3.py L288）。
- `unknown` / `pending_hash` 条目重跑复核，再发 HEAD/GET。

## 五、5~8 次成因归类【代码事实】+【方案】

1. **基础 4 次**：两趟预检 HEAD + PUT + 回读 HEAD（场景 A）。
2. **重复 HEAD**：pipeline 预检与 upload 内部 `exists` 未复用，每本多 1 次 HEAD。
3. **旧版挪移**：move 流程在中止前叠加 HEAD 若干 + 2 次整书 GET + 1 COPY；新旧两个对象的请求在控制台按书名聚合后，单本容易看到 5~8 次。
4. **分片**：片数 + init/complete/回读。
5. **复核重跑**：对账 HEAD/GET 叠加。
6. **目录列举**：list_dir 是目录级请求，聚合展示时可能分摊到邻近对象。

## 六、发现的问题点（按请求/流量浪费排序）

| 编号 | 问题 | 现状 | 浪费类型 | 位置 | 性质 |
|---|---|---|---|---|---|
| P1 | 重复预检 HEAD | 两次 stat 未复用 | HEAD 1 次/本 | upload.py L1379 ↔ s3.py L377 | 【代码事实】 |
| P2 | 回读 HEAD 可复用响应头 | PUT 成功响应通常带 Content-Length/ETag，仍另发 stat | HEAD 1 次/本 | s3.py L408 | 【代码事实】/【待实测】响应头可用性 |
| P3 | move 中止前已发两次整书 GET + COPY | 条件能力未确认应先轻量探测，再决定是否进入内容回读 | GET×2 整书 + COPY | s3.py L643/L651/L652/L618 | 【代码事实】 |
| P4 | 校验性 GET 下载两遍 | 源 + 临时键各回读一次 | GET 整书×2 | s3.py L643/L618 | 【代码事实】 |
| P5 | 对账列举/重试未节流 | reconcile/list_dir 逐对象 stat、重跑重复 HEAD/GET | LIST/HEAD | reconcile / list_dir（s3.py L288） | 【代码事实】 |
| P6 | 分片阈值固定 8MiB | 大对象分片请求数随片数增长 | PUT×N | s3.py L40/L475 | 【代码事实】 |

## 七、降频改造清单（方案，待授权后实施；本轮未动生产代码）

### 7.1 P0：合并重复预检 HEAD【方案】

- 现状：pipeline 先 stat 一次，S3Client.upload 内部 exists 再 stat 一次。
- 改法：upload 增加可选参数 `existing`（已取得的 RemoteItem 或 prechecked 标志）；pipeline 把已取得的 stat 结果传入，跳过内部 exists 预检。
- 预期：每本省 1 次 HEAD。
- 风险/验证：传入对象需反映最新状态；并发同键场景仍需在 PUT 侧兜底；补幂等与冲突负向测试。

### 7.2 P1：PUT 响应头复用，省回读 HEAD【方案】

- 现状：PUT 200 后再 stat 回读大小。
- 改法：优先用 PUT 响应头 Content-Length 核对大小；响应头缺失或不一致再回读 stat。
- 预期：每本省 1 次 HEAD；保留回读兜底路径。
- 风险：部分 S3 兼容网关响应头不可靠；需实测确认响应头可用性后再默认开启【待实测】。

### 7.3 P1：move 前置条件探测，避免无效 GET/COPY【方案】

- 现状：进入 move 后先回读源内容、复制临时键、再回读校验，最后才在条件创建保护处中止。
- 改法：在任何 GET/COPY 之前先做能力探测（条件创建/条件删除是否受支持）；能力未确认时，旧版归档直接标记"待人工核对"，不发内容回读与 COPY。
- 预期：中止类旧版归档省去 2 GET + 1 COPY 及相关 HEAD。
- 风险：人工核对队列需要可追溯；不得因此跳过必要的一致性保护。

### 7.4 P2：校验回读去重【方案】

- 现状：源对象与临时键各回读一遍整书算 SHA。
- 改法：临时键为服务端 COPY，源哈希已由后端复制保证；可仅对临时键做一次大小/ETag 核对，内容哈希在必要时再回读。
- 预期：省 1 次整书 GET。
- 风险：服务端 COPY 的一致性承诺需后端确认【待实测】；弱身份（ETag 空）场景保留回读。

### 7.5 P2：对账与重试节流【方案】

- 现状：reconcile/list_dir 逐对象 stat、unknown/pending_hash 重跑。
- 改法：对账分批、错峰；重试间隔退避；同一对象短时间内不重复 HEAD；目录列举分页复用。
- 预期：降低复核期 LIST/HEAD 峰值，避免触日限。

### 7.6 P2：分片阈值与片大小复核【方案】

- 现状：PART_SIZE=8MiB 固定。
- 改法：按后端分片限制与对象大小分布复核阈值；大对象在"分片请求数 vs 单片大小"之间权衡。
- 预期：减少大对象分片请求数（或保持稳健）。

## 八、开放问题（供外部复核研究，当前源码未确认）【待实测】

1. 该 S3 后端是否支持 `If-None-Match:*` 条件创建、`If-Match` 条件删除（对应 `CONDITIONAL_CREATE_SUPPORTED` / `CONDITIONAL_DELETE_SUPPORTED` 开关）？
2. PUT 响应是否稳定返回 Content-Length、ETag（MD5/多段标识）？可用于免回读 HEAD？
3. 服务端 COPY 是否保证字节一致，是否需要二次回读哈希？
4. 远端对象是否支持直接返回 SHA256，或 ETag 可映射本地摘要？（当前 S3 无 remote_sha256）
5. LIST 请求计费口径：按前缀列举一次计 1 次，还是按返回对象数计？分页多页如何计？
6. HEAD 请求是否与 GET/PUT 同档计入"请求次数"免费额度？
7. 免费额度日限（1 万次/项）的统计周期是自然日还是滚动 24h？跨天边界如何计？

## 九、边界与现状声明

- 备份账户当前欠费暂停；数据保留期约 31 天（自欠费日起），到期不补款删除不可恢复；解封前不重试、不发请求、不删对象。
- 本地正本 + 另一过渡盘已有副本；备份盘覆盖度尚未逐项核对。
- 本轮未改动生产代码；改造清单为方案，实施需授权并在隔离环境验证。
- 文档内源码行号基于本轮只读核查；后续源码变更需重新对齐。

## 十、源码索引（相对路径）

| 文件 | 函数 / 符号 | 行号 | 职责 |
|---|---|---|---|
| modules/s3.py | `PART_SIZE` | 40 | 分片大小 8MiB |
| modules/s3.py | `CONDITIONAL_CREATE_SUPPORTED` | 49 | 条件创建能力开关（当前 False） |
| modules/s3.py | `stat` | 266 | HEAD 查对象属性 |
| modules/s3.py | `exists` | 282 | HEAD 存在性判定 |
| modules/s3.py | `list_dir` | 288 | LIST 列举目录 |
| modules/s3.py | `upload` | 354 | 单对象上传（预检/PUT/回读） |
| modules/s3.py | `_initiate_multipart` | 431 | 分片初始化 |
| modules/s3.py | `_upload_part` | 446 | 分片上传 |
| modules/s3.py | `_complete_multipart` | 460 | 分片完成 |
| modules/s3.py | `_multipart_upload` | 475 | 分片上传主流程 |
| modules/s3.py | `download` | 518 | GET 下载 |
| modules/s3.py | `_hash_remote` | 551 | GET 流式回读算 SHA256 |
| modules/s3.py | `delete` | 570 | DELETE 删除 |
| modules/s3.py | `_copy_object` | 596 | 服务端 COPY 复制 |
| modules/s3.py | `_verify_object` | 611 | stat + 哈希回读校验 |
| modules/s3.py | `move` | 633 | 旧版移动（含安全降级中止） |
| modules/upload.py | `archive_cloud_copy` | 55 | 旧版归档路径计算与调用 |
| modules/upload.py | `_hash_verify` | 1306 | 幂等哈希核验分流 |
| modules/upload.py | `UploadPipeline.__call__` | 1345 | 任务管线主流程 |
| modules/upload.py | 预检 stat | 1379 | 覆盖预检 |
| modules/upload.py | 幂等核验 | 1407 | 大小一致走哈希核验 |
| modules/upload.py | `router.upload` | 1478 | 路由到后端上传 |
| modules/upload.py | `_archive_old_cloud` | 1593 | 旧版归档编排 |
| modules/upload.py | `_mark_verified` | 1634 | 登记已校验 |
| modules/cloudreve_api.py | `remote_sha256` | 424 | 远端哈希（仅 v4 后端有，S3 无） |

## 十一、官方文档链接

- 计费概述 / 免费额度：https://docs.bitiful.com/prices/basic
- 欠费规则：https://docs.bitiful.com/prices/arrearage
- 请求单价：https://docs.bitiful.com/prices/detail/requests-prices
- 存储单价：https://docs.bitiful.com/prices/detail/storage-prices
- 流量单价：https://docs.bitiful.com/prices/detail/transfer-prices
- 退款规则：https://docs.bitiful.com/prices/refund

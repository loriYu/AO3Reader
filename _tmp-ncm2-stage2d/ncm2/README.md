# NCM 2.0 基础层工程（隔离）

基于 r5b 第一批架构基线的 2.0 新架构隔离工程，与旧版 v0.4.207 正式包 `F:\NCM\app\novelcloud` 分离。

## 目录

```
ncm2/
├── main.py              # 骨架入口（M0）
├── requirements.txt
├── src/ncm2/
│   ├── __init__.py      # 应用标识与版本
│   ├── config.py        # 隔离路径配置（不读正式配置）
│   ├── context.py       # AppContext 装配容器与生命周期
│   ├── core/            # M2 PathGuard / M3 HashService / M4 适配
│   ├── security/        # M5a 契约 / M5b 执行入口与许可
│   ├── db/              # M1 数据层
│   └── tasks/           # M6 任务中心
└── tests/               # 2.0 隔离测试（pytest）
```

## 隔离与保护

- 数据根目录：`F:\NCM\data_ncm2`（环境变量 `NCM2_DATA_DIR` 可覆盖）；不读写旧版 `F:\NCM\data`。
- 分支：`feat/ncm2-base`；旧版 main 保持可用。
- M0 不连正式库、不连云端、不装配业务服务。

## 隔离试用版启动

- Linux / macOS：`./scripts/run_trial.sh`；Windows：`.\scripts\run_trial.ps1`（源码启动，已在 Win11 实机实测）；Windows 绿色版打包见 `docs/stage2d-impl_R-merge1_第一版隔离试用交付说明.md`。
- 试用形态独立 SQLite（`ncm2_trial.db`）+ 独立试用根目录，不连正式库 / 正式资料目录 / 真实云端；生产 fail-closed 不变。
- 安装与启动说明、功能清单、已知限制与安全边界：`docs/stage2d-impl_R-merge1_第一版隔离试用交付说明.md`。

## 模块进度

| 阶段 | 模块 | 状态 |
|---|---|---|
| M0 | 工程骨架与 AppContext 装配基础 | 已完成 |
| M1 | 隔离数据层 | 已完成 |
| M2 | PathGuard | 已完成 |
| M3 | HashService | 已完成 |
| M5a | 安全执行契约 | 已完成 |
| M4 | Gateway / ArchiveStorage / BackupStorage 占位 | 已完成 |
| M5b | 统一执行入口及许可机制 | 已完成（r12 收口，复审验收通过） |
| M6 | 任务中心基础框架 | 已完成（M6-1 模型状态机 / M6-2 调度器 / M6-3 进度日志 / M6-4 异常恢复 / M6-5 入口集成） |

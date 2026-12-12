# 托管项目日常巡检

`./agent sync-plan` 巡检当前注册表中的所有项目。`./agent sync-plan --project forge` 和 `./agent agent-context --project forge` 使用同一套有界采集，输出为 Forge 单项目诊断。当前注册范围是 gcode-core、flutter-forge、boundarylens 和 esp-controller。

```sh
./agent sync-plan
./agent agent-context --project forge --profile maintenance
./agent sync-plan --project forge --previous /absolute/path/to/forge-before.json --output /absolute/path/to/forge-after.json
```

- 默认 profile 为 `maintenance`，每个项目最多读取 64 个证据文件，必要指南、清单和分析共用预算。注册配置和 Git 路径元数据用于选定显式候选，观察使用冻结文本。
- stdout 是简明 JSON 汇总，包括产物路径、项目、分支、HEAD、dirty、捕获完成时间、缺口数、差异和责任项目的下一步。该路径上的 `sync-plan.v1` 保存选中文件、指纹、完整缺口、证据状态及差异明细。
- 默认全量产物位于忽略目录 `.maintenance/registry/`，单项目产物位于 `.maintenance/project-diagnostic/`。文件名由注册入口、项目集合、profile、预算、需求和显式 checkpoint 路径确定。再次运行会读取对应的上次默认产物作比较。需要归档时请保留指定产物副本。
- `--output` 继续支持指定导出路径。需要比较指定导出时同时传 `--previous`。跨项目集合、全量与诊断、profile、预算、需求或 checkpoint 范围会标记不可比。项目选取规则或运行根变化会使对应项目不可比。旧 `sync-plan.v1` 缺少范围证明时也标记不可比。
- 新观测与上一轮比较选中文件的哈希、HEAD、分支、dirty、依赖 pin、缺口和证据状态。新增或离开采样范围记作 newly/no longer observed。旧 HEAD 与当前 HEAD 不同时，旧观测标记为历史 SHA。dirty 覆盖已跟踪变更及本轮明确读取的未跟踪文件，未跟踪目录没有扫描。
- 退出码维持 `0 SUCCESS`、`1 PARTIAL`、`2 BLOCKED 或入口错误`。必需输入缺失导致所属项目 BLOCKED，可选输入缺失导致 PARTIAL，其他项目继续采集。巡检始终为 PLAN_ONLY。SUCCESS 表示所选源码事实齐备。软件测试、CI/发布和真机分别记录，源码采集本身不执行这些验收。

## 迁移和回退

在仓库中查到的运行调用方是根 `agent` 的 `sync-plan` 和 `agent-context`，以及读取返回对象的 `scripts/project_inventory.py`。inventory 继续只向 stdout 输出。依赖历史 README 示例中 `workspace/sync-plan.json` 默认路径的调用方改读 stdout 的 `output`，或传工作区外的固定 `--output`。跟踪的 `workspace/sync-plan.json` 和 `workspace/agent-context.json` 保留作历史记录，入口会拒绝覆盖它们。注册基线目录及已有异范围报告也有防覆盖检查。

重置某个比较基线时，可以先归档对应 JSON，再移走该文件，随后重跑同一命令。需要回退实现时，逆向应用本次对 `.gitignore`、`agent`、`agent_context.py`、`sync_plan.py` 和 `test_sync_plan.py` 的修改，并移除本次新增的 `maintenance_inspection.py` 与本文档。不要恢复整棵工作树，Hub 原有本地改动与历史快照应原样保留。

## 2026-11-26 本机演练

基于 Hub `main` 的 `6a1f5dd` 和当时本地注册表。在改动前单独导出一次真实全量观测，变更后重复运行新入口。四个项目的 HEAD、选中文件及指纹、结果、缺口和依赖 pin 与改动前一致。

| 项目 | 分支 / HEAD | Dirty | 已读 / 缺口 | 结果 | 责任项目下一步 |
|---|---|---|---:|---|---|
| gcode-core | `dev` / `2b429d3` | 否 | 40 / 0 | SUCCESS | 保留历史验收记录，随后用相同范围比较下一轮 |
| flutter-forge | `dev` / `fff8e40` | 否 | 64 / 60 | PARTIAL | 用单项目诊断核对因预算未覆盖的工作流，先看 Pages 部署声明 |
| boundarylens | `feature/ide-stdout-single-file` / `9169db3` | 是 | 64 / 39 | PARTIAL | 核对预算未覆盖的主 CI 工作流与缺失的目标注册缓存 |
| esp-controller | `main` / `2a7725a` | 否 | 64 / 21 | PARTIAL | 核对预算未覆盖的 macOS 文件与缺失的目标注册缓存 |

- 三次全量捕获均覆盖恰好四个项目，退出 1。后两次输出移除捕获时间及上一轮时间后完全一致；每项目均无事实差异。Forge 诊断显式使用全量报告作前次输入，返回不可比。诊断前后全量文件 SHA256 均为 `023d7da5ddcdbd5d9f0ef20a58d7dd3fc7c790e3417c123d7bf31d2b6b234378`，这是最终演练中完成隔离验证时的哈希。
- Forge 的 `pubspec.lock` 绑定 gcode_core `v0.3.0`，解析提交 `4fa361fc0fd3e243e633f90e9e86e4b0aa9c4a58`。gcode-core 的独立 checkout HEAD 如上表。
- gcode-core 捕获的 0.2.1 验收和 11 月 19 日混合 GPU 报告作为未绑定当前 SHA 的证据保留。gcode-core 和 Forge 使用 9 月缓存，缓存与本轮 HEAD 的绑定未验证。BoundaryLens 和 ESP 使用显式根单元回退。
- ESP-Hi 0.1.0 内测真机结果为维护者确认。本轮没有重新验收，也未据此记录当前 SHA 的自动验收。四个项目的业务测试、实际 CI、发布和平台结果仍待验证。
- 注册检查通过。`tests.test_sync_plan` 19 项通过，maintenance 53 项通过。定向 fixture 和本机演练禁用 walk、glob、rglob、全量注册刷新及源码发现。对照仓库前后的 HEAD、分支、Git 状态和改动内容指纹，四个业务 checkout 一致。Hub 原有本地文件和跟踪快照的内容指纹一致。

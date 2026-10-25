---
status: accepted
---
# Agent Hub 定位收敛为受控 Agent 工作台

Hub 从 langGraph 试点起步，逐步生长出多张领域编排图。本记录把定位收敛为一句话：**Hub 是注册项目的受控 Agent 工作台——有界地读（`agent-context`/`sync-plan`）、受门禁地写（`dispatch`，以及既有 decomposition/release 车道）、可审计地发（`release_hosting`），三段全部绑定证据预算、冻结契约与决策记录。** 编排本身不是产品；证据门禁才是。此后新需求一律走 `dispatch-spec.v1` 声明，不再新增领域图。

## 投资冻结清单

以下图停止功能新增，保留现有测试绿即可，不删除（历史不可变用于追溯）：

- `shadow_benchmark`、`migration_planning`、`migration_execution`：服务于既有拆解程序的规划机器，随 decomposition 一并冻结。
- `capability_analysis`、`context_analysis`：仅作为 `agent-context`/`sync-plan` 的既有支撑维护，不在域内扩展新能力。
- `development`：单仓库重构车道保持现状，新任务不再录入。

## Forge decomposition 程序冻结

`decomposition` 中由 adapter 冻结的 Forge 封板任务序列（`responsive_navigation_policy`、`pc_window_lifecycle_baseline`、`pc_build_matrix`、`android_mobile_navigation_baseline`、`android_host_readiness`）自 2026-10-24 起**不是** feature-expansion 阶段的计划基线：Forge 的 dev 分支上工作流/GenUI 方向已领先于该序列。解冻需要一次新的显式决策并重新核对 dev 分支事实；在此之前不向该程序录入或重排任务。

## 日常工作流（Forge 维护）

1. 开工先取有界快照：`./agent agent-context --project flutter-forge --profile workflow --max-files 40 --requirement "<关键词>" --output <仓库外临时路径>`。
2. 改动以 dispatch spec 声明（首个真实负载：`plans/dispatch-specs/wf2-01.json`，2026-10-24 PLAN_ONLY 校验通过、未执行）。集成写运行时 checkout，要求干净树与派发时冻结的 HEAD；Forge dev 分支脏树期间任务会在集成前挂起，属预期行为。
3. 风险分级不变：MEDIUM/HIGH 必须经 `dispatch-decide`；`auto-low-risk` 只对 LOW 且全门通过的任务生效。
4. 发布仍走 `release_hosting`，不受本次收敛影响。

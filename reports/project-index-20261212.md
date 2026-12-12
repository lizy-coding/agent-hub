# 托管项目索引 · 2026-12-12

通过 `./agent sync-plan` 更新 maintenance 有界观察，每项目预算 64 个文件。执行时禁止 walk/glob/rglob、WorkspaceRegistry.refresh 和 discover，未触发递归发现。

| 项目 | 分支 | HEAD | Dirty | 文件 | 缺口 | 状态 |
|---|---|---|---|---:|---:|---|
| gcode-core | dev | `2b429d33327df2c126f460ad2dfa7ee4327cf785` | True | 45 | 0 | SUCCESS |
| flutter-forge | dev | `261000f3b45169fc3972eb1362110b0c60be49e6` | True | 64 | 60 | PARTIAL |
| boundarylens | feature/ide-stdout-single-file | `9169db3a19d57cf573b0ec121de70f48671f9167` | True | 64 | 39 | PARTIAL |
| esp-controller | main | `2a7725a589650ef7dcb202f39bade3b758abf5f3` | True | 64 | 22 | PARTIAL |

本轮为 PLAN_ONLY：1 SUCCESS、3 PARTIAL、0 BLOCKED。SUCCESS 仅表示采样事实完整；预算缺口、dirty 工作树、缓存和未绑定当前 SHA 的历史验收仍保留未知。未运行业务测试、CI、发布或平台验收。ESP 真机项仅沿用历史维护者确认，未绑定当前 SHA。

详细观察保存在忽略目录 `.maintenance/registry/`；跟踪的 workspace 快照保留历史内容，不覆盖为本轮结果。

验证：`tests.test_sync_plan` 19 项通过，`./agent maintenance-test --profile maintenance` 53 项通过。

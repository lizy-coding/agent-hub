# Current bounded Agent context — 2026-10-02

> 2026-10-25 更新：当前注册项目为 `flutter-forge`（别名 `forge`）、`gcode-core`、`boundarylens`（别名 `flutterguard`，2026-10-24 由 FlutterGuard 更名）。下文为 2026-10-02 快照，项目名与身份以 `workspace/projects.json` 为准。

Registered projects: `flutter-forge` (alias `forge`), `gcode-core`, and `flutterguard`. Run `./agent agent-context --max-files 24` to use the existing context/capability graphs with explicit paths. The scoped snapshot is `workspace/agent-context.json`; it preserves unknowns and never represents full-registry refresh or runtime acceptance.

The current run selected 59 files (24 Forge, 11 gcode-core, 24 FlutterGuard). Forge owns its split generator, app/theme shell and shared popup/table contracts; gcode-core owns its GPU-only package and records matching-version maintainer confirmation separately from historical reports; FlutterGuard is a read-only executable CLI project with an independent IDE adapter boundary.

Forge pins `gcode_core v0.2.1 / 22d76ad` and `flutterguard_cli 9f9be84`. FlutterGuard's working checkout `b3beced` does not replace that consumer pin. Business worktrees and missing detailed evidence remain explicit. See `docs/reports/AGENT_CONTEXT_REFRESH-20261002.md` for scope, validation and gaps.

The entries below are historical observations; consult the scoped snapshot for this update's current evidence.

---

# Workspace Registry P2 report

## macOS release asset policy (2026-09-29)

Flutter Forge macOS releases now use a compressed HFS+ DMG with an `Applications` shortcut. The Release workflow names the file `FlutterForge-<version>-macos-x64.dmg`, verifies it with `hdiutil verify`, and uploads it as the `flutter_forge-macos-x64.dmg` Actions artifact. Agent Hub's staging convention remains `release/<version>/`; the matching macOS asset is the versioned DMG. Builds are unsigned and not notarized until a Developer ID signing identity is configured.

## Cross-platform foundation v1 (2026-09-12)

Flutter Forge has entered the `cross-platform-foundation-v1` baseline for Windows, macOS, Android and Web. Agent Hub now carries the four targets in one release build matrix and freezes the existing host, navigation, capability-filtering and platform fallback work as a completed foundation milestone. This is a support baseline, not a claim that every device-specific extension has passed on every physical device: Android physical USB/keyboard behavior and Web hosted-path/cold-trace work retain their own evidence boundaries.

The next stage is `feature-expansion` with status `READY_FOR_PROPOSALS`. Its intake task is deliberately `PLANNED` with no writable repository paths. Each new feature must first name its capability owner, supported/unavailable platforms, candidate paths, regression tests and release evidence before a concrete proposal may become executable.

### Flutter Scene 3D capability refresh (2026-09-18)

The current Forge checkout at `7972ffb` has advanced beyond the original module-creation proposal. Agent Hub now discovers `interactive-flutter-scene-3d-viewer` from the module-owned `AI_ANALYSIS.md`, including its `/flutter-scene-3d` route, `flutter_scene` and `vector_math` dependencies, and admitted Android, macOS and Windows platforms. The application remains the sole owner; this capability is not promoted to a reusable package.

The acceptance index intentionally separates availability from proof. The macOS cuboid baseline is complete. Camera/picking behavior has automated coverage but retains macOS visual pointer acceptance; Windows catalog and desktop-flow coverage retain Windows host/GPU/DPI/installer evidence; Android is admitted only in view-only mode and retains host-build/GPU-first-frame evidence. These three open boundaries are indexed as `PARTIAL`, grant no write paths, and must not be reported as full native-device passes.

The same refresh records the current platform-module boundary: online video now advertises Android, macOS, Windows and Web, but Android remains `PARTIAL` until real playback evidence exists. USB remains indexed as an app-owned capability while its generated contract admits no host routes; the older Android permission-boundary task is therefore `SUPERSEDED`, not evidence that the current USB route is available.

### Orchestration projection refresh (2026-09-22)

Agent Hub now projects all 20 entries from Forge's generator-owned `REFACTOR_PLAN.md` into `project_work_queue`. This projection carries priorities, project statuses, dependencies, targets, acceptance criteria and evidence, but grants no repository paths: every executable change still requires a separately frozen proposal. The current additions are Android file-picker admission (`pending`) and immutable platform-snapshot/guarded routes (`completed`).

The capability inventory also reads the current file-picker, module-registry and application contracts. It records Android file picking while preserving the explicit iOS exclusion, the process-immutable platform snapshot and stable guarded routes, and the adaptive creator/navigation shell described by ADR 0012. The shell, refined learning home and search keyboard shortcut are committed through Forge revision `9019c1c`; inventory records the exact source revision and clean/dirty state without promoting application code to completed device evidence.

## G-code GPU project inventory

The `gcode-core` project uses the dedicated `gcode_core` adapter. At committed revision `e219cd1`, the repository has moved beyond the earlier single "parsing and trajectory preview" inventory: Flutter GPU is the sole renderer, the example owns its extracted session/playback controller and adaptive UI, Android has a host and build lane, and CI separates quality, Android, macOS, and platform-contract checks. The adapter therefore indexes parsing/toolpath modeling, GPU rendering, and example session playback as distinct capabilities while keeping the root package as their canonical reusable owner.

The current checkout also contains an uncommitted platform-contract tightening. Agent Hub observes it without treating it as committed evidence: Android is API 29+ and ARM64-only, with an ARM64 APK/ABI check in progress. macOS retains durable GPU runtime evidence and is indexed as `RUNTIME_VALIDATED`; Android is `BUILD_READY_RUNTIME_PENDING` until API 29/API 35 ARM64 device runs establish picker behavior, GPU first frame, and frame/memory measurements. iOS, Linux, Windows, and Web remain unsupported. Both platform tasks are plan-only and grant no write paths; inventory must not promote a successful build to native runtime acceptance. Forge retains its separately pinned Git dependency until an explicit dependency update is requested.

## WebView module inventory (2026-09-06)

Forge commits `89735f6` and `8a2ce96` integrate and normalize the app-owned `/webview` module for Android, macOS and Windows. The adapter discovers its module contract as `embedded-webview-navigation`, maps `webview_flutter` and `webview_windows` to the app, and records the reachable integration commit as DONE without reopening write permissions. Project-owned types use canonical `WebView*` names; `WebViewFlutterBackend` owns Android/macOS and `WebView2Backend` owns Windows. The upstream `webview_plugin` snapshot is provenance, not another managed runtime repository. Native device acceptance is not inferred from inventory or the module's ready status.

Forge commit `64c9c01` adds the Flutter Web application host, followed by browser compatibility and delivery work through `553af16`. Agent Hub indexes that host separately as `flutter-web-application-host`, owned by `apps/flutter_forge`, with `web_host_readiness` depending on the existing responsive navigation policy. The release graph includes the checked Web build target. This does not add Web support to `embedded-webview-navigation`: WebView remains a native embedded-browser capability and is unavailable in the browser module matrix.

## Independent G-code ownership (2026-09-05)

`gcode-core` is an independent project (dedicated `gcode_core` adapter), whose primary repository is `gcode_core` at `/Users/forest/code/langGraph/gcode_core`. Forge sees that repository as a read-only reference. Its app consumes `https://github.com/lizy-coding/gcode_core.git` pinned to `7a5228126d6e43b0cb9175b035cd2e1701950779`; this is a Git dependency, not a pub.dev release. Older consolidation records below are historical.

The independent package no longer requires Pub workspace resolution. Its 30 tests pass. The decomposition graph freezes `consume-independent-gcode-core` and validates/integrates the current-session Worker diff as commit `1b604fb03c204a5f7537f6fb82e33325f8e85d37`. External Codex Worker invocation failed because its CLI did not support the configured model; no external Worker success is claimed. Forge's app tests continue to cover the G-code consumer while package tests belong to the independent repository.

**Status: READY_FOR_CONTEXT_RESOLVER**

## Registry architecture

`WorkspaceRegistry` implements the read-only pipeline:

```text
bootstrap input -> discover -> normalize -> compare -> persist
```

Discovery uses resolved-path containment before every workspace walk. It detects Git roots, manifest-backed units (`pubspec.yaml`, `pyproject.toml`, `Cargo.toml`, `package.json`, and `CMakeLists.txt`), and standalone manifest projects outside Git roots. Dependencies are created only when a supported manifest specifies a resolvable local path target. The persisted registry is `workspace/registry.json`; the API is storage-independent and exposed from `agent_hub.projects.api`.

Each discovered record has evidence (`source`, workspace-relative evidence path, timestamp/detail) and freshness. Registry persistence retains the empty `manual_overrides` boundary from any previous registry rather than overwriting it.

## Current discovery

After the repository migration and rename, discovery reports:

| Repository | Type | Development units |
|---|---|---:|
| `flutter_forge` | Git repository | 10 |

The managed runtime boundary contains one primary Git repository (`flutter_forge`) with its application, four internal `packages/*` workspace members, and platform/example components. `workspace/config.json` names only `flutter_forge` as the managed, writable primary repository. The obsolete archival snapshot remains excluded so it cannot re-enter discovery if restored locally.

## Dependency overview

Four direct `path_dependency` edges were discovered, all with a manifest evidence path:

- `flutter_forge:.` -> its four declared Pub workspace path packages.

No dependency is inferred from a repository or directory name. Reverse `dependents` are derived from those same evidence-bearing edges.

## Rule files and validation

- Rule discovery found `flutter_forge/AGENTS.md`, stored only with its path, directory scope, and `filesystem` provenance.
- No `AGENTS.override.md` was found.
- Dart/Flutter manifest units expose format/analyze/test candidates when their runtime/test evidence exists.
- CMake units have no guessed validation command.

## Unknown and ambiguous facts

- The three Windows CMake development units have `capabilities: ["unknown"]`; their directory names are not treated as capabilities.
- No ambiguous repository or dependency edge was produced in the current refresh.
- External or unresolved manifest paths do not generate dependency edges.

## Refresh diff example

The test suite creates temporary workspace changes and verifies:

- a newly discovered repository appears in `added`;
- a removed repository appears in `removed`;
- manifest content changes appear in `changed` through content-hash provenance;
- an unchanged second refresh reports the same repositories in `unchanged`.

The persisted `workspace/registry.json` is refreshed from this active boundary; historical migration and benchmark artifacts may still mention `flutter_study`, but they are not runtime repository registrations.

## Test results

The focused runtime, project configuration, refactor runner, and workspace registry suites pass. Together they cover bootstrap compatibility; registry load/discovery; a multi-unit Git repository; dependency and dependent queries; AGENTS discovery; path lookup; refresh add/remove/change; invalid path dependencies; normal/escape/symlink path boundaries; and no guessed edge outside the workspace.

The bootstrap graph also succeeds with one registered repository: `flutter_forge`.

## Context Resolver readiness

The Registry supplies a stable, queryable Workspace/Repository/DevelopmentUnit API with evidence, freshness, dependencies, dependents, rules, validation, and safe path lookup. It therefore satisfies Context Resolver input conditions. No Context Resolver, planner, developer/reviewer agent, RAG, or business code change was implemented.

## Milestone: flutter_forge v1.2.1

Released 2026-08-23 (installer structure completed). Ships a macOS unsigned zip and a Windows Inno Setup `.exe`. Identity is placeholder `com.flutterforge.preview`, pending assignment of the real bundle identity. `INSTALL_GUIDE` covers both platforms; release notes are structured by platform. Current flutter_forge HEAD is `6a6cad8`. Registry refreshed to 2026-08-23 reflecting this state.

## Capability update: Windows resilient online video playback

Observed at flutter_forge `432ad04` on 2026-08-25. The app-owned `online_video_player` capability now uses `video_player_win` on Windows, performs a `dio` reachability precheck, rebuilds and safely disposes controllers across retries, and rejects stale asynchronous opens with a generation guard. The error state exposes an explicit retry action, with adapter regression coverage in the business repository. Agent Hub records this as `windows-resilient-online-video-playback`, owned by `apps/flutter_forge`; it remains an app/platform capability rather than a reusable package candidate.

The untracked `.hermes/fix-usb-detector-subscription.codex.json` file is a pending external task input and is intentionally excluded from the active capability record until its business change is committed. Current flutter_forge HEAD is `432ad04`; Windows device acceptance remains outstanding per that commit's checklist.

## Current maintainability baseline (2026-08-27)

Flutter Forge now has a responsive navigation policy: Android/iOS/Web and compact windows use in-app navigation; only large supported desktop windows may create category windows. Android host and APK smoke validation passed on an Android 15 AOSP ARM64 emulator; Windows build evidence remains host-dependent.

The current Flutter Forge implementation commits are `58defb5`, `7ac3d92`, and `d581db5`. Agent Hub records the next PC封板 tasks as `pc_window_lifecycle_baseline` and `pc_build_matrix`, followed by the non-blocking Android compatibility tasks. The business-module intake remains gated by module contracts, tests, and adapter-frozen paths.

## Capability update: Windows build restored and release shape changed (2026-08-29)

Observed at flutter_forge `14273f6` / `8e15ad5`. The standalone Windows USB plugin (`usb_detector_windows`) was removed after five rounds of CMake include-path fixes failed to resolve the C1083 `flutter/plugin.h` compile error in the symlinked plugin build chain. The `usb_detector` module is now Android-only (`supportedPlatforms: {TargetPlatform.android}`), displays an explicit unavailable state in the catalog on Windows, and its route is not registered there. The USB removal restored the Windows release build: run 33225421217 (dev=14273f6) and run 33226619709 (dev=8e15ad5) both succeeded on the windows-latest job after the previous five consecutive failures.

Release shape: Windows now publishes `flutter_forge-setup-x64.exe` only — the zip portable package step was removed from `release.yml` (macOS keeps the zip). Current flutter_forge HEAD is `8e15ad5`; the remaining Windows acceptance is the device-side checklist in `docs/reports/WINDOWS_TEST_CHECKLIST-20260827.md` (install/launch/uninstall, video online/offline/retry, multi-window, integration_test).

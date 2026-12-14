# 待补跑回归清单（快速档跳过项）

> 用途：走「快速档」的轮次，把本轮**没跑**的验收脚本登记在这里；**出 Windows kit / 里程碑 / 连续 3 轮快速档后**必须清空——逐条补跑、勾掉、写回执。
> 规则来源：`docs/交接-新会话-2026-12-10-v4.67.md` §9（2026-12-10 产品定 · 方案 A：纯文案/小字类改动只跑直接相关脚本 + 1 张截图，其余回归后置）。

## 清单

| 登记轮次 | 未跑脚本 | 原因 | 状态 |
|---|---|---|---|
| v4.81 | `verify_v463_s3_ui.py` / `s4s5` / `s8` / `v465`–`v477` 全量 | 快速档：只改壳层（新增 Tauri app 命令 `set_material_theme` + `frame.js` 的 Tauri-only 早退守卫） | ✅ 已由 v4.82 标准档全量补跑（2026-12-12 全绿，清单清空） |


| 登记轮次 | 未跑脚本 | 原因 | 状态 |
|---|---|---|---|
| v4.73 | `verify_v463_s8_ui.py` / `verify_v465.py` / `v466` / `v467` / `v468` | 快速档：页头搜索框布局修复（页头 svg/input 两行样式），已跑 `verify_v472.py` 155/155 + `s3` 125 / `s4s5` 125 / `v469` 40 / `v470` 31 | ✅ 已由 v4.74 标准档全量补跑（2026-12-10 全绿），清单清空 |
| v4.71 | `verify_v463_s3_ui.py` / `s4s5` / `s8` / `verify_v465.py` / `v466` / `v467` / `v468` / `v469` | 快速档：仅滚动条宽度样式微调（10→6px），已跑 `verify_v470.py` 31/31 | ✅ 已由 v4.72 标准档全量补跑（2026-12-10 全绿），清单清空 |

## 参考：最后一次全量（2026-12-14 · v0.9.6 P0 修复与工程化，28 套全绿）

本批（A1 导入保护 / A2 任务状态 / A3 音画 / A6a 测试入库+runner / A6b 构建溯源 / A6c CI 文档）为标准档，
全量已跑（临时实例/临时库，不碰真实 library 与 8765；runner 已改为失败非零退出）：

- **28 套 EXIT 0 / 0 FAIL / 缺套件 0**，总耗时 844s：
  `update_core` **88/88**、`update_gate` 50、`onboarding` 11、`shell_diagnostics` **84/84**、`update_shell` 24、
  `desktop_shell` **43/43**、`mac_tauri` 31、`v483` 159、`v482` 51、`v479` 62、`v474` 135、`v472` 155、
  `s3` 125、`s4s5` 125、`s8` 91、`v465` 35、`v466` 20、`v467` 15、`v468` 41、`v469` 40、`v470` 31、
  `v475` 75、`v476` 101、`v477` 53、**`build_info` 58/58**、**`p0_import` 24/24**、**`p0_task_status` 34/34**、**`p0_av` 33/33**
- 新增 4 套（#25–28）：`verify_build_info`、`verify_p0_import`、`verify_p0_task_status`（ui 标签）、`verify_p0_av`；
  runner 默认集 24 → **28 套**，日志头写日期/HEAD/平台/Python/ffmpeg，`exit $fail` 真实退出码。
- 本轮前两次全量各出现 1–2 个失败，均为**测试自身问题**（非产品回归），已修并复跑全绿：
  ① `verify_desktop_shell` / `verify_shell_diagnostics` 崩溃恢复用例：杀 sidecar 时撞上壳「启动期 sidecar 退出」分支
  （报「没有就绪」而非 W1「意外退出」）——改为先等壳日志「健康检查通过」再模拟崩溃；
  ② `verify_v465` / `verify_sub` 硬编码 `user_version=4`，A2 升到 5 后过时——期望值同步到 5。
- 渲染旧套件单独复跑（A3 改动后）：`verify_c3` / `verify_c1` / `verify_c2` / `verify_bgm` 全部 EXIT 0。
- 日志 `work/audit/logs/v0.9.5-final-regression.log`；报告 `work/audit/v0.9.6-p0-fix-report.md`
- 干净检出：worktree 全量 **28/28 EXIT 0**（835s）；全新 clone 子集 6/6（夹具库生效）。详见报告 §5.1；
  **本轮不升版（0.9.5）、不重打 dmg/kit**；Windows 真机清单待出包后执行。
- 清单状态：截至本轮无待补跑项。

## 参考：最后一次全量（2026-12-14 · 应用 0.9.5 退出修复 + 应用内自更新，24 套）

0.9.5 追加批次「退出卡顿修复 + Windows 应用内自更新」（壳退出路径/Job Object、后端下载器+3 API、壳 apply_update +
PowerShell helper、更新进度卡 UI、DESIGN v4.85）为标准档，全量已跑（临时实例/临时库，不碰真实 library）：

- 首轮 **23/24 EXIT 0**；`verify_v463_s3_ui` 失败原因是**测试前置**：脚本默认连开发机 8765，而当时 8765 已停。
  已修脚本：无 `WAMX_BASE_URL` 且 8765 不可用时**自动起临时实例**（真实库快照，跑完销毁），复跑 **125/125**。
- 其余 23 套：`update_core` 88、`update_gate` 50、`onboarding` 11、`shell_diagnostics` 83、`update_shell` 24、
  `desktop_shell` 42、`mac_tauri` 31、`v483` 159、`v482` 51、`v479` 62、`v474` 135、`v472` 155、`s4s5` 125、`s8` 91、
  `v465` 35、`v466` 20、`v467` 15、`v468` 41、`v469` 40、`v470` 31、`v475` 75、`v476` 101、`v477` 53
- 日志 `work/audit/logs/v0.9.5-selfupdate-regression.log`（+ `tmp-s3.log` 复跑）；报告 `work/audit/v0.9.5-quit-and-selfupdate-report.md`
- 注：本轮只进源码，**dist-kit / dist-mac 仍是改动前产物**；等 UI 改版后统一重打（且 kit 目录已含新的 program zip 步骤，zip 未重出）

## 参考：最后一次全量（2026-12-14 · 应用 0.9.5 启动失败诊断，24 套全绿）

0.9.5 追加批次「启动失败诊断 + Windows Selector 事件循环」（壳 + 后端 + 新增 diagnostics 模块 + 3 个 Tauri 命令，动壳/接口）为标准档，
全量已跑（临时实例/临时库，不碰真实 library 与 8765）：

- 24 套 **EXIT 0 / 0 FAIL / 无 SKIP**：`update_core` 77、`update_gate` 21、`onboarding` 11、**`shell_diagnostics` 74**、
  `update_shell` 24、`desktop_shell` 42、`mac_tauri` 31、`v483` 159、`v482` 51、`v479` 62、`v474` 135、`v472` 155、
  `s3` 125、`s4s5` 125、`s8` 91、`v465` 35、`v466` 20、`v467` 15、`v468` 41、`v469` 40、`v470` 31、`v475` 75、`v476` 101、`v477` 53
- 日志 `work/audit/logs/v0.9.5-final-regression.log`；报告 `work/audit/v0.9.5-shell-diagnostics-report.md`
- 注：本轮只进源码，**dist-kit / dist-mac 仍是改动前产物**；等 UI 改版后统一重打（交接 §5 P0-0）

## 参考：最后一次全量（2026-12-14 · 应用 v0.9.5 Mac 平台更新适配，23 套全绿）

0.9.5 双端发布准备（单 manifest 多平台 + 版本升 0.9.5 + Mac 重打包，动后端接口/发布工具/壳测试）为标准档，全量已跑
（临时实例/临时库，不碰真实 library 与 8765；脚本 `bash work/audit/run_regression_v095.sh`）：

- 23 套 **EXIT 0 / 0 FAIL / 无 SKIP**：`update_core` **77/77**、`update_gate` **21/21**、`onboarding` 11/11、`update_shell` **24/24**、`desktop_shell` 42/42、`mac_tauri` 31/31、`v483` 159、`v482` 51、`v479` 62、`v474` 135、`v472` 155、`s3` 125、`s4s5` 125、`s8` 91、`v465` 35、`v466` 20、`v467` 15、`v468` 41、`v469` 40、`v470` 31、`v475` 75、`v476` 101、`v477` 53
- 日志 `work/audit/logs/v0.9.5-mac-platform-regression.log`；报告 `work/audit/v0.9.5-mac-platform-report.md`
- 另有真实 `.app` 端到端复验（冻结局 + 生产公钥）：Mac 0.9.5 拿到 `WAMX-0.9.6-arm64.dmg`（见报告 §2.3）

## 参考：最后一次全量（2026-12-13 · 应用 v0.9.2 Margin 授权，21 套全绿）

v0.9.2 Margin 激活码 / 试用期（新增壳 SDK 接入层 + 4 个 Tauri 命令 + Web 门禁/激活页/试用提示 + 版本 0.9.2 + DESIGN v4.84，tokens 仍 v9.5）为标准档，全量已跑（临时实例/临时库，不碰真实 library 与 8765）：

- `verify_license_ui.py` **134/134**（fake bridge：纯函数 + 门禁/激活页 + 试用/浮层/到期）、`verify_license_shell.py` **7/7**（debug 壳真实 IPC 链路 + 本地假授权服务，不联网）
- `update_core` **57/57**、`update_shell` **17/17**、`desktop_shell` **30/30**
- `v483` 159、`v482` 51、`v479` 62、`v474` 135、`v472` 155、`s3` 125、`s4s5` 125、`s8` 91、`v465` 35、`v466` 20、`v467` 15、`v468` 41、`v469` 40、`v470` 31、`v475` 75、`v476` 101、`v477` 53
- 21 套全绿、0 FAIL；`update_core` 首轮 EXIT 1 系测试脚本漏 `--allow-version-mismatch`（版本升 0.9.2 后 `--no-mandatory` 构建写 0.9.1 被发布工具拒绝），已修并复跑 57/57
- 日志 `work/audit/logs/v0.9.2-license-regression.log`；报告 `work/audit/v0.9.2-license-report.md`；截图 `work/ui-shots/v4.84/`

## 参考：最后一次全量（2026-12-13 · 应用 v0.9.1 强制更新，20 套全绿）

v0.9.1 强制更新（manifest mandatory + 后端/页面/壳/发布工具 + 版本 0.9.1，动后端接口与壳）为标准档，全量已跑（临时实例/临时库，不碰真实 library 与 8765）：

- `update_core` **57/57**、`update_shell` **17/17**、`desktop_shell` **30/30**
- `v483` 159、`v482` 51、`v479` 62、`v474` 135、`v472` 155、`s3` 125、`s4s5` 125、`s8` 91、`v465` 35、`v466` 20、`v467` 15、`v468` 41、`v469` 40、`v470` 31、`v475` 75、`v476` 101、`v477` 53
- 20 套全部 EXIT 0、0 FAIL；日志 `work/audit/logs/v0.9.1-forced-update-regression.log`；报告 `work/audit/v0.9.1-forced-update-report.md`

## 参考：最后一次全量（2026-12-13 · 应用 v0.9.0 / 设计 v4.83 ↔ tokens v9.5，全绿）

新会话开工检查（交接 `docs/交接-新会话-2026-12-13-v0.9.0-热更新与公测准备.md` §4/§7）补跑；上一轮 v4.83 全量是在 `backend/qcmix/update.py` 超时 5s→8s + `main.rs` 一行日志改动**之前**，本次已补跑全部 UI 套（本地临时实例/临时库，不碰真实 library 与 8765）：

- 18 套全绿、0 FAIL、全部 EXIT 0：`verify_v483.py` **159/159**、`verify_v482.py` 51/51、`verify_update_core.py` 52/52、`verify_v479.py` 62/62、`verify_v474.py` 135/135、`verify_v472.py` 155/155、`s3` 125/125、`s4s5` 125/125、`s8` 91/91、`v465` 35/35、`v466` 20/20、`v467` 15/15、`v468` 41/41、`v469` 40/40、`v470` 31/31、`v475` 75/75、`v476` 101/101、`v477` 53/53
- 壳侧：`cargo build --release` 已最新（0.70s 完成）、`verify_desktop_shell.py` **30/30**、`verify_update_shell.py` **13/13**
- 版本/口径：`version.py` / `tauri.conf.json` / `pyproject.toml` 三处均为 **0.9.0**；`cmp design/design-tokens.css web/static/tokens.css` 一致（tokens v9.5）
- 日志：`work/audit/logs/v0.9.0-startup-regression.log`、`work/audit/logs/v0.9.0-startup-shell.log`（runner 的 SUMMARY 段有串行污染，以日志末尾「修正摘要」节为准）
- 清单状态：截至本轮无待补跑项

## 参考：上一次全量（2026-12-12 · v4.83，全绿）

v4.83 玻璃强度「只透外壳」+ 默认 Acrylic（动 tokens v9.5 + 壳层材质顺序）为标准档，全量已跑（本地临时实例/临时库，不碰真实 library）：

- `verify_v483.py` **158/158**（本轮新增：tokens v9.5 单源值 + 设计/网页副本一致、四页浮片 .42、筛选栏 .72、内容纸 .80、柔化层 .22/.30、solid/系统降级、壳源码守卫生效）
- `verify_v482.py` 51/51（标题带玻璃断言 .42）、`verify_v479.py` 62/62（柔化层 .22/.30；品牌底对比 4.85/4.77）、`verify_v474.py` 135/135（浮片 .42）
- `verify_v472.py` 155/155、`verify_v463_s3_ui.py` 125/125、`s4s5` 125/125、`s8` 91/91
- `verify_v465.py` 35/35、`v466` 20/20、`v467` 15/15、`v468` 41/41、`v469` 40/40、`v470` 31/31、`v475` 75/75、`v476` 101/101、`v477` 53/53
- `verify_desktop_shell.py` **30/30**（重编 release 后）
- 旧脚本适配 3 处：`verify_v474` 浮片 alpha .55→.42；`verify_v479` 柔化层 .40/.45→.22/.30（含 `?window=1&glass=native` 深色断言）；`verify_v482` 标题带 .55→.42
- 日志 `work/audit/logs/v483-regression.log`（v479 首轮 61/62 为断言仍写旧值 .45，改 .3 后补跑 62/62）；报告 `work/audit/v4.83-glass-strength-report.md`

## 参考：上一次全量（2026-12-12 · v4.82，全绿）

v4.82 满窗卡片窗口（动壳层窗口尺寸/形态 + 页面全局根布局 + tokens v9.4）为标准档，全量已跑（本地临时实例/临时库，不碰真实 library）：

- `verify_v482.py` **51/51**（本轮新增：窗口=卡片/圆角描边/32px 标题带/双端窗口按钮/最大化/减少透明/品牌浅底/抽屉弹窗落卡片内/1366×800·1024×700 × 浅深 × 四页 console 0）
- `verify_desktop_shell.py` **30/30**（sidecar 契约 + 壳冒烟 + frameless 参数 + IPC 探针 + 退回标题栏）
- 独立复核（本会话另跑）：v482 51/51、v479 62/62、v472 155/155、v474 135/135、v477 53/53、s3 125/125、s4s5 125/125、壳冒烟 30/30 全绿
- ⚠️ `verify_v480.py` 已 **DEPRECATED**（留缝形态不存在），不要再跑


- `verify_v480.py` **37/37**（本轮新增：frameless 参数/留缝/圆角/投影/包含块、窗口按钮尺寸与 aria、浏览器 IPC 降级、最大化态、两种减少透明、品牌浅底画卡片、抽屉弹窗落卡片内、1390×838 与 1048×738 × 浅深 × 四页 console 0）
- `verify_desktop_shell.py` **30/30**（本轮扩充：IPC 探针 `WAMX-IPC-PROBE-ok`、frameless 参数/冒烟字段、`WAMX_FRAMELESS=0` 退回标题栏）
- `verify_v479.py` **62/62**（v4.79 玻璃回归：壳参数 → data-shell/data-glass、native/brand 两态、减少透明降级、抽屉弹窗不透明、`?window=1&glass=native` 终态预览）
- `verify_v463_s3_ui.py` 125/125、`verify_v463_s4s5_ui.py` 125/125、`verify_v463_s8_ui.py` 91/91
- `verify_v465.py` 35/35、`verify_v466.py` 20/20、`verify_v467.py` 15/15、`verify_v468.py` 41/41、`verify_v469.py` 40/40、`verify_v470.py` 31/31、`verify_v472.py` 155/155、`verify_v474.py` 135/135、`verify_v475.py` 75/75、`verify_v476.py` 101/101、`verify_v477.py` 53/53

上一轮（2026-12-12 · v4.79）基线：`verify_v479.py` 62/62、`verify_desktop_shell.py` 22/22 + 同上一套全量全绿。

更早（2026-12-11 · v4.77）基线：`verify_ratio.py` 44/44、`verify_v477.py` 53/53 + 同上一套全量全绿。
- 后端：`verify_c1.py` 57、`verify_c2.py` 41、`verify_c3.py` 28、`verify_b.py` 22、`verify_music.py` 101、`verify_bgm.py` 186、`verify_asr.py` 70、`verify_sub.py` 262
- 旧脚本适配 3 处：`verify_bgm` / `verify_sub` 的陈旧 `SCHEMA_VERSION=3` 断言改 4（v4.65 起已过时）；`verify_v476` 第一步溢出阈值 80→120（v4.77 开关行 +36px，有意新增）
- 日志留存 `work/.cache/regress_backend.log`、`regress_ui.log`、`regress_fix.log`；报告 `work/audit/v4.77-ratio-fill-report.md`

### 历史：v4.74 全量记录（2026-12-10，全绿）


v4.74 页头工具浮片玻璃化（B 薄雾玻璃，动 token + 共享样式）为标准档，全量已跑（本地临时实例/临时库，不碰真实 library）：

- `verify_v474.py` **135/135**（本轮新增：页头浮片 alpha 0.55 / blur24 saturate1.5 / 内高光 / 边框 / 主按钮例外 / solid+系统降级 / 抽屉按钮不参与 / 搜索框图标回归 / ?window=1）
- `verify_v472.py` 155/155（内容纸玻璃 + 搜索框图标）
- `verify_v463_s3_ui.py` 125/125、`verify_v463_s4s5_ui.py` 125/125、`verify_v463_s8_ui.py` 91/91
- `verify_v465.py` 35/35、`verify_v466.py` 20/20、`verify_v467.py` 15/15、`verify_v468.py` 41/41、`verify_v469.py` 40/40、`verify_v470.py` 31/31
- 日志留存 `work/.cache/reg-v474/*.log`；报告 `work/audit/v4.74-chip-glass-report.md`

### 历史：v4.72 全量记录（2026-12-10，全绿）

v4.72 内容纸玻璃 + 卡片悬浮（Phase A）为标准档，全量已跑（本地临时实例/临时库，不碰真实 library）：

- `verify_v472.py` **139/139**（本轮新增：玻璃 alpha/blur、三层卡柔影、抽屉弹窗不透明、`.content-sub` 归零、solid 与系统减少透明降级、1366/1024 × 浅深 × 四页、`?window=1`）
- `verify_v463_s3_ui.py` 125/125、`verify_v463_s4s5_ui.py` 125/125（2 处 content-sub 断言已适配 v4.72 删除行为）、`verify_v463_s8_ui.py` 91/91
- `verify_v465.py` 35/35、`verify_v466.py` 20/20、`verify_v467.py` 15/15、`verify_v468.py` 41/41、`verify_v469.py` 40/40、`verify_v470.py` 31/31
- 报告：`work/audit/v4.72-glass-phase-a-report.md`；日志留存 `work/.cache/reg-v472/*.log`

### 历史：v4.70 全量记录

- `verify_v468.py` 41/41（本轮新增）
- `verify_v463_s3_ui.py` 125/125
- `verify_v463_s4s5_ui.py` 125/125
- `verify_v463_s8_ui.py` 91/91
- `verify_v465.py` 35/35
- `verify_v466.py` 20/20
- `verify_v467.py` 15/15
- `verify_v468.py` 41/41、`verify_v469.py` 40/40、`verify_v470.py` 31/31（v4.70 全量）
- 更早：`verify_c1.py` 57、`verify_c2.py` 41、`verify_c3.py` 28、`verify_b.py` 22、`verify_bgm.py` 186、`verify_asr.py` 70、`verify_sub.py` 262、`verify_music.py` 101（出包前按需补跑）

## 清空条件（全绿后在此打勾）

- [x] 出 Windows kit 前：本表无未勾条目 + 上表回归全部重跑通过（v4.83 已全量，2026-12-12）
- [ ] 连续 3 轮快速档后：做一次全量并更新「最后全量」记录

| 登记轮次 | 未跑脚本 | 原因 | 状态 |
|---|---|---|---|
| v0.9.0 之后（2026-12-13） | `verify_v483` / `verify_v482` / `v463_s3` / `s4s5` / `s8` / `v465`–`v479`（UI 各套） | 本轮只改了 `backend/qcmix/update.py`（更新检查默认超时 5s→8s）+ `main.rs` 一行 `update-dialog:` 日志；已补跑 `verify_update_core` 52/52、`verify_update_shell` 13/13、`verify_desktop_shell` 30/30 | ⏳ 新会话开工时补跑一次全量（约 25 分钟）后清空 |

## 参考：v0.9.0 热更新一期全量（2026-12-12，全绿）

应用版本 0.1.0 → 0.9.0（新增后端 update/minisign/ed25519、页面 update.js、壳 dialog/opener 插件、发布工具），标准档已全量：

- `verify_update_core.py` **52/52**（新增）、`verify_update_shell.py` **13/13**（新增，壳三态）、`verify_desktop_shell.py` **30/30**
- `verify_v483.py` 159、`verify_v482.py` 51、`v463_s3` 125、`v463_s4s5` 125、`v463_s8` 91、`v465` 35、`v466` 20、`v467` 15、`v468` 41、`v469` 40、`v470` 31、`v472` 155、`v474` 135、`v475` 75、`v476` 101、`v477` 53、`v479` 62
- 日志 `work/audit/logs/w3-regression.log`；报告 `work/audit/v0.9.0-hotupdate-phase1-report.md`；方案 `docs/热更新一期.md`

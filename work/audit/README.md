# work/audit · WAMX 验收脚本与回归套件

0.9.12 的选材和裁剪专项另列，原有 33 套默认集合保持不变。使用临时数据根、库和输出目录，确认当前 Python 从本树的 `backend` 导入，指定 FFmpeg 所在目录，清空 `WAMX_BASE_URL` 和 `WAMX_TAGS`，确保回环请求不走代理。运行环境和各项证据见[本轮验收](../../docs/验收-2026-12-25-WAMX-0.9.12-选材与精细裁剪.md)。

```sh
WAMX_SUITES="verify_library_paths verify_clips verify_picker_clips_ui verify_clips_ui verify_clip_render verify_clip_seek verify_clip_export verify_clip_export_ui verify_clip_journey verify_clip_volume" \
  bash work/audit/run_regression_v095.sh
```

用 `verify_clip_recovery` 验证旧版重开和成对恢复，需要本地 Git 中的 0.9.11 固定提交。在 macOS 另跑 `verify_clip_webkit`，需要本机 Swift 和 WebKit。设置 `WAMX_CLIP_BENCH=1` 记录浏览器连续保存，`WAMX_CLIP_RENDER_PAIRS=1` 在万条库上交替测五组成片任务。导出、渲染和长片测试实际调用 FFmpeg。测试脚本使用临时库或本工作副本的测试缓存，不应指向日常目录。

0.9.11 将本轮素材库和剪映测试接入已有的 Windows 构建。新增 `verify_library_paths.py` 验证新旧库、改名、归并、换盘、重新关联、改类、重拆保护和历史剪辑来源。`verify_library_ui.py` 验证切回前台、预览取消和确认、菜单及规则拉取。更新入口的文件检查见 `verify_windows_update.py`，无参时只使用临时文件。

沿用 `verify_otio_timeline.py` 检查时间线与配乐窗口，`verify_otioz.py` 检查流式归档与越界，`verify_jianying_queue.py` 检查选中 ID、预检和受限派发，`verify_jianying_ui.py` 用替身检查网页队列。`verify_selection_*.py` 覆盖命名、重跑和出片记录，迁移用例另见 `verify_p0_task_status.py`。上述脚本不替代剪映真机验收。参见[双端发布](../../docs/双端发布.md)。

> 本目录是 WAMX 的**验收 / 回归测试集**，包括 `verify_*.py`、1 个临时实例启动器
> （`launch_c1_ui_server.py`）、3 个设计出图工具（`make_*`）、各轮交接报告（`*.md`）。
>
> - 一键标准档回归：`bash work/audit/run_regression_v095.sh`（默认 **33 套**；失败或**缺套件**都非 0 退出）。
> - 运行产物（`logs/`、`shots/`、`__pycache__/`、`work/.cache/`、`work/ui-shots/`）**不入库**；
>   报告 `.md` 与脚本入库（`.gitignore` 对 `work/` 走白名单，见仓库根 `.gitignore`）。

---

## 1. 快速开始

### 1.1 环境（新 clone 必读）

```bash
# 1) Python ≥ 3.11 + 依赖（ffmpeg 不随 pip 安装，见下）
python3 -m venv .venv
.venv/bin/pip install -e .                 # pyproject 依赖（fastapi/uvicorn/av/scenedetect/faster-whisper…）
.venv/bin/pip install playwright 'pillow>=10.1' numpy httpx    # UI、选片接口与音画检查
.venv/bin/python -m playwright install chromium   # 首次装浏览器（约 150MB，装到 ~/Library/Caches/ms-playwright）

# 2) ffmpeg / ffprobe（媒体相关套件必需；仓库不入库）
#    macOS 可 brew install ffmpeg；或用环境变量指向已有目录（目录里要有 ffmpeg 与 ffprobe）：
export QCMIX_FFMPEG_DIR=/path/to/ffmpeg-dir
#    打包/开发机约定：tools/ffmpeg/<平台标签>/（如 darwin-arm64），已 gitignore。

# 3) 可选：whisper 模型（models/ 不入库；缺模型时 verify_asr / verify_sub 的真机基准段会跳过）
#    .app / Tauri 壳：mac 标签套件需要已构建的壳（cargo build --release）或 dist-mac/WAMX.app
```

> 没有 `.venv` 时 runner 会打印建环境指引并退出 3；也可用 `WAMX_PY=/path/to/python` 指定解释器。

### 1.2 跑法

```bash
# 全量 33 套（约 16–26 分钟，M1 Pro 实测粗估）
bash work/audit/run_regression_v095.sh

# 单套（直接跑，脚本自己起临时实例/临时库）
.venv/bin/python work/audit/verify_v467.py
# 或走 runner（日志/计时/汇总一致）
WAMX_SUITES=verify_v467 bash work/audit/run_regression_v095.sh
WAMX_SUITES="verify_v467,verify_v468 verify_v470" bash work/audit/run_regression_v095.sh

# 按标签
WAMX_TAGS=backend  bash work/audit/run_regression_v095.sh   # 纯 Python/ffmpeg，无 UI
WAMX_TAGS=ui       bash work/audit/run_regression_v095.sh   # Playwright 全量
WAMX_TAGS=mac      bash work/audit/run_regression_v095.sh   # 需要 macOS + 已构建壳

# 排除某几套 / 自定义日志 / 自定义解释器
WAMX_SKIP_SUITES="verify_mac_tauri verify_desktop_shell" bash work/audit/run_regression_v095.sh
WAMX_REGRESSION_LOG=/tmp/reg.log bash work/audit/run_regression_v095.sh
WAMX_PY=/path/to/python bash work/audit/run_regression_v095.sh
```

### 1.3 runner 约定（`run_regression_v095.sh`）

| 项 | 说明 |
|---|---|
| 退出码 | `0` = 全部通过；`非 0` = **失败套件数（含缺套件）**。缺 `.py` 会打印「缺套件 <name>」并记为失败，**不静默跳过**。 |
| 默认套件 | 33 套（见 §2），顺序即执行顺序；`WAMX_SUITES` 可跑**任意已有脚本**（可带 `.py` / 路径，脚本必须存在）。 |
| 过滤 | `WAMX_SUITES`（逗号或空格）→ 覆盖默认集；`WAMX_SKIP_SUITES` → 从选择集排除；`WAMX_TAGS`（`backend`/`ui`/`mac`，可逗号/竖线/空格多选）→ 按标签过滤。 |
| 日志头 | 日期、`git rev-parse HEAD`（+ 工作树是否 dirty）、`uname -sm`、Python 版本、ffmpeg 首行版本、选择集。 |
| 计时 | 每套记录 `EXIT <code> <耗时>s`；末尾打印 PASS/FAIL/缺套件与总耗时。 |
| set -e | **不用**：一套失败不中断，跑完所有套件再汇总；只用 `set -u`。 |
| 壳共存 | 统一 `export WAMX_SKIP_SINGLE_INSTANCE=1`（壳测试可与运行中的 WAMX 客户端共存）。 |
| 失败定位 | 看日志中该套 `===== [i/N] suite =====` 到 `EXIT` 之间；脚本内断言行含 `PASS/FAIL/SKIP` 与期望值。 |

> 新增套件：脚本放进 `work/audit/` 后，若要进默认集，在 runner 顶部 `DEFAULT_SUITES` 加一行、
> 在 `tags_of()` 登记标签，并更新本 README。

---

## 2. 默认 33 套（`run_regression_v095.sh`）

依赖简写：`Py` = 纯 Python（临时库 + 临时端口），`PW` = Playwright（chromium），`FF` = ffmpeg/ffprobe，
`壳` = 已构建 Tauri 壳，`.app` = `dist-mac/WAMX.app`。耗时为本机（Mac arm64）粗估，打 ⏱ 的是实测。

| # | 套件 | 测什么 | 依赖 | 预计耗时 | 标签 |
|---|---|---|---|---|---|
| 1 | `verify_update_core` | 热更新核心：Ed25519/minisign、发布工具、update.py 各分支、单 manifest 多平台、版本口径 | Py | ⏱ 11s | backend |
| 2 | `verify_update_gate` | 更新 UX：强制进度卡 / 可选浮层 / 失败重试 / 无更新不打扰 + 壳命令守卫 | PW | ~25s | ui |
| 3 | `verify_onboarding` | 首次启动引导（?shell=tauri 才出现、记忆标记、可重放、无 console 报错） | PW | ~15s | ui |
| 4 | `verify_shell_diagnostics` | 启动失败诊断：正常日志、端口冲突、sidecar 崩溃、错误页渲染、源码/ACL 守卫 | PW + 壳 | ~90s | ui |
| 5 | `verify_update_shell` | 壳层更新三态（`WAMX_UPDATE_PROBE` 探针）、双平台 manifest、坏签名不提示 | 壳 | ~40s | mac |
| 6 | `verify_desktop_shell` | sidecar 契约：起停/端口冲突/退出释放/单实例 + 壳冒烟 + frameless 参数 | Py + 壳 | ~60s（无壳 SKIP） | mac |
| 7 | `verify_mac_tauri` | macOS 客户端：.app 结构/Info.plist/资源/签名/冒烟/数据隔离 | .app | ~40s | mac |
| 8 | `verify_v483` | 玻璃强度「只透外壳」+ 默认 Acrylic：tokens 单源、四页浮片/筛选栏/内容纸 alpha、降级 | PW | ⏱ 38s | ui |
| 9 | `verify_v482` | 满窗卡片窗口：窗口=卡片、圆角描边、64px 共享标题带、窗口按钮、1024/1366 × 浅深 | PW | ~30s | ui |
| 10 | `verify_v479` | 原生透明窗口：?shell=?glass= 属性、native/brand 两态、减少透明降级、抽屉不透明 | PW | ~30s | ui |
| 11 | `verify_v474` | 页头浮片玻璃化（薄雾 B 方案）：alpha/blur/边框/高光、主按钮例外、搜索框回归 | PW | ~40s | ui |
| 12 | `verify_v472` | 内容纸玻璃 + 卡片悬浮：内容纸 .80、卡片柔影 hover、抽屉弹窗不透明、降级三态 | PW | ~45s | ui |
| 13 | `verify_v463_s3_ui` | 左轨/任务第一步/C 全屏抽屉 5 分区 + 焦点键盘 + 提交选片摘要与原包装字段（自起实例） | PW + FF | ~40s | ui |
| 14 | `verify_v463_s4s5_ui` | 音乐库 S4（列表/试听/上传/四态）+ BGM S5（四范围/选曲/裁剪/音量/淡入淡出）+ 真实任务落库 | PW + FF | ⏱ 103s | ui |
| 15 | `verify_v463_s8_ui` | 字幕 S8：原片字幕遮挡框选/预设/键盘 + 生成字幕样式预览 + 摘要同源 | PW | ~90s | ui |
| 16 | `verify_v465` | 音乐库多选 + 标签分域迁移三分支 + UI 两库不串台 + 出片卡不动 | PW + FF | ~40s | ui |
| 17 | `verify_v466` | 音乐标签右键菜单 + 拖拽排序（F2/Shift+F10/Alt+↑↓）+ 素材库回归 | PW | ⏱ 18s | ui |
| 18 | `verify_v467` | 任务页移除「输出与包装」摘要条 + 抽屉入口 + Ctrl/⌘+Enter 快捷出片 | PW | ⏱ 10s | ui |
| 19 | `verify_v468` | 输出/画面/音频/字幕/包装抽屉去说明小字（16 处文案）与 title 化 | PW | ~30s | ui |
| 20 | `verify_v469` | 页头浮片内部垂直居中（四页 ±1px） | PW | ~25s | ui |
| 21 | `verify_v470` | 滚动条「滚动出现、停手隐藏」+ 无布局抖动 + 三类容器触发 | PW | ⏱ 24s | ui |
| 22 | `verify_v475` | 搜索框聚焦态（冷光外扩）+ 页头/弹窗两处焦点语言一致 | PW | ~40s | ui |
| 23 | `verify_v476` | 6 项 UI 待定：CTA/BGM 卡组宽、镜像两档、全部关闭按钮等 | PW | ~50s | ui |
| 24 | `verify_v477` | 比例过滤放宽（跨比例自动填充开关）+ payload/可访问性 + 出片 | PW | ~35s | ui |
| 25 | `verify_build_info` | 构建溯源：字段/注入优先级/git fallback/`--write`/`--expect-commit`/manifest build 对象 | Py | ⏱ 8s | backend |
| 26 | `verify_p0_import` | A1 同名导入保护：A/B/坏文件/大小写/无 `.part`/重扫幂等 | Py + FF | ~10s | backend |
| 27 | `verify_p0_task_status` | A2 任务状态：迁移 v4→v5 / 全跳过 / 部分 / 渲染中取消 / UI 文案 | PW + FF | ~25s | ui |
| 28 | `verify_p0_av` | A3 音画：混音轨 / 慢放+水印 / BGM 时长 / 落库自检 / 快路径 | Py + FF | ~40s | backend |
| 29 | `verify_library_ui` | 素材完整显示、列表、连续审片、多选、排序、按标签检索与加入框架 | PW + FF | ~15s | ui |
| 30 | `verify_production_ui` | 候选矩阵、实时选材检查、分组补缺及多尺寸出片一致性 | PW + FF | ~30s | ui |
| 31 | `verify_selection_plan` | 全轮唯一、任意前缀均衡、旧配置、预检、超量、快照失效和故障注入 | Py + httpx | ~2s | backend |
| 32 | `verify_selection_ui` | 两排设置、浅深色、换批、超量、快捷键、重跑与换组后的真实片段和完整配置 | PW + FF + 选片依赖 | ~25s | ui |
| 33 | `verify_selection_render` | 编号视频、四模式对照、重复轮次、跨比例、字幕水印与四层配乐。逐槽解码核对画面和音轨 | FF + 选片依赖 | ~45s | backend |

上述三套在导入后端前指向独立临时库和输出目录。选片依赖包括 httpx、PyAV、NumPy 和 Pillow ≥ 10.1。FFmpeg 需要 libx264、AAC、libass 和 ffprobe。字幕烧录样本使用预置识别缓存，真实模型推理由 `verify_asr` 与 `verify_sub` 单独覆盖。可指定独立目录，保留截图、逐条统计、抽帧图和去重的 36 条 MP4 压缩包。

```bash
WAMX_SELECTION_UI_DIR="$PWD/work/ui-shots/selection" \
WAMX_SELECTION_ARTIFACTS="$PWD/work/.cache/selection-render" \
WAMX_SUITES="verify_selection_plan verify_selection_ui verify_selection_render" \
bash work/audit/run_regression_v095.sh
```

没有对应构建产物时，壳测试中的 SKIP 项应单独记录。没有已构建的 WAMX.app 时用 `WAMX_SKIP_SUITES=verify_mac_tauri` 排除安装包验收。壳测试通过 `WAMX_SKIP_SINGLE_INSTANCE=1` 隔离运行。

---

## 3. 其他可用套件（不在默认 33 套，按需单跑或加进 `WAMX_SUITES`）

| 套件 | 测什么 | 依赖 | 预计耗时 | 标签 |
|---|---|---|---|---|
| `verify_c1` | C1 基础剪辑：命名/音量归一/画面填充/封面帧 + v1→v2 迁移 | Py + FF | ~90s | backend |
| `verify_c2` | C2：水印九宫格/透明度 + 片尾 CTA + assets CRUD + 端到端 | Py + FF | ~70s | backend |
| `verify_c3` | C3：候选级每段裁剪（时长/切点/音画同步）+ 裁剪+水印组合 | Py + FF | ~60s | backend |
| `verify_b` | 成片管理：批量重命名/删除/导出 CSV/回传素材库 | Py + FF | ~40s | backend |
| `verify_music` | 音乐库后端：上传/列表/标签/改名/试听/删除 + v2→v3 迁移 | Py + FF | ~60s | backend |
| `verify_bgm` | BGM 全链路：校验/持久化/混音/循环/淡入淡出/裁剪/让位/迁移 | Py + FF | ~180s | backend |
| `verify_asr` | ASR：模型定位/纯函数/SRT/缓存 + 真机基准（有模型时） | Py + FF + 模型 | ~30s（无模型更快） | backend |
| `verify_sub` | 原片字幕遮挡 + ASR 生成字幕渲染链路（白盒 + 迁移 + 帧级校验） | Py + FF + 模型* | ~180s | backend |
| `verify_ratio` | 比例过滤放宽 + 1:1 语义（7 项）+ `_pick_slot_candidate` 单元 | Py + FF | ~120s | backend |
| `verify_license_ui` | Margin 激活码/试用期 UI + 纯函数（fake bridge，不联网） | PW | ~40s | ui |
| `verify_license_shell` | 壳层授权真实链路（debug 壳 + 本地假授权服务，不联网） | 壳 | ~30s | mac |

> `verify_p0_import` / `verify_p0_task_status` / `verify_p0_av`（P0 修复验收）与 `verify_build_info`（构建溯源）
> 已纳入默认集（#25–28）。只想跑 P0 批次：`WAMX_SUITES="verify_p0_import verify_p0_task_status verify_p0_av"`；
> CI 无 Playwright 时用 `WAMX_TAGS=backend`（`verify_p0_task_status` 是 ui 标签，会被排除）。

## 4. 已废弃（保留文件仅作历史回归，不要纳入默认集）

| 套件 | 原因 |
|---|---|
| `verify_b_ui` / `verify_c1_ui` / `verify_c2_ui` / `verify_c3_ui` | v4.63 起任务页改为「创建第一步 + C 全屏抽屉」，旧选择器失效；改用 `verify_v463_s3_ui` / `s4s5` / `s8` |
| `verify_v480` | v4.82 起窗口改满窗卡片（无留缝/投影），断言已不存在；改用 `verify_v482` |

## 5. 夹具与工具

| 文件 | 用途 |
|---|---|
| `launch_c1_ui_server.py` | 临时实例启动器：`QCMIX_PORT=8799` + 临时 `QCMIX_LIBRARY_DIR/QCMIX_OUTPUT_DIR` 起 uvicorn（各 UI 套件复用；**不碰真实 library/、不碰 8765**）。 |
| `make_fix_shots.py` | 设计样张 01–06 修复复截 + 自检（file:// 离线 Playwright）。 |
| `make_license_shots.py` | 授权界面各状态截图（fake bridge，不联网）。 |
| `make_v473_shots.py` | 搜索框重叠修复前后对比截图（自起临时实例）。 |
| `samples/`（仓库根） | 后端验收用的固定小样（`sA/sB/sC.mp4`、`sample_source.mp4`、`make_sample.sh`），已入库。 |

## 6. 数据与端口纪律

- **不碰真实 `library/`**：所有脚本用临时库（`work/.cache/<suite>/…`、系统临时目录或 `QCMIX_*_DIR` 指向的副本）。
- **不起停用户 8765**：UI 套件自起临时实例（随机/分配端口），通过 `WAMX_BASE_URL` 或脚本内自带端口连接。
- **截图**：写 `work/ui-shots/…`（`shots/` 为老目录），均不入库，按需重跑脚本生成。
- **临时数据**会累积在 `work/.cache/`，可随时整目录删除。
- 壳测试：runner 统一 `WAMX_SKIP_SINGLE_INSTANCE=1`；回执/退出链路自测用 `WAMX_CLOSE_PROBE=1`（见交接文档）。

## 7. CI 可跑性

| 标签 | Windows | Linux | macOS | 说明 |
|---|---|---|---|---|
| `backend` | ✅ | ✅ | ✅ | 只需 Python + ffmpeg（+ 可选 whisper 模型）。`verify_update_core` 是最稳的 CI 冒烟项。 |
| `ui` | ⚠️ | ⚠️ | ✅ | 需 `pip install playwright` + `playwright install chromium` + ffmpeg；无显示器时 Playwright 走 headless。 |
| `mac` | ❌ | ❌ | ✅ | 需要 macOS + 已构建 Tauri 壳 / `dist-mac/WAMX.app`；Windows CI 请 `WAMX_SKIP_SUITES` 或 `WAMX_TAGS=backend`。 |

CI 里建议：`WAMX_TAGS=backend bash work/audit/run_regression_v095.sh`（失败即非 0，可直接做门禁）。

## 8. 报告索引

`*.md` 报告按轮次命名（`v4.xx-*-report.md`、`v0.9.x-*-report.md`），证据分级与验收结论见各报告；
**最后一次全量记录与待补跑清单见 [`pending-regression.md`](pending-regression.md)**。

# WAMX v0.9.2 · Windows 真机验收清单（一页）

> 用途：产品在 Windows 测试机上按此逐项打勾，回传日志与截图。
> 范围：0.9.2 包 = Margin 授权 + 强制更新 + 满窗卡片窗口 + 玻璃 v4.84。
> 详细背景：`docs/交接-新会话-2026-12-13-v0.9.2-Margin授权与Windows打包.md`、`docs/授权-Margin-接入.md` §5.2。

## 0. 前置

- 产物：`out\WAMX_0.9.2_x64-setup.exe`（安装器）+ `out\portable\WAMX.exe`（便携版）+ `build-log.txt` + `env-report.txt`
- 构建日志末应含「冒烟通过：页面加载成功、退出码 0、sidecar 已清理」
- 测试机：建议一台**从没跑过 WAMX** 的 Win10/11（授权试用按电脑算，跑过会影响 D 组结果）
- 排障开关（命令行启动时设置环境变量）：`WAMX_FRAMELESS=0` 退系统标题栏；`WAMX_GLASS=brand` 强制品牌浅底；`WAMX_MATERIAL=acrylic|mica|blur` 强制材质
- 日志：壳 `logs\desktop-shell.log`，后端 `logs\wamx-*.log`

## A. 窗口与形态（满窗卡片）

- [ ] 打开 = 圆角卡片本身：无系统标题栏、无外圈 Mica/桌面「底」
- [ ] 四角圆角 + 1px 描边；拖动正常；双击标题带最大化；最大化贴屏直角
- [ ] 右上三枚窗口按钮可点；关闭 = 退出，任务管理器无 `wamx-server.exe` 残留
- [ ] 四边/四角可缩放；Aero Snap（拖到屏幕边缘）生效
- [ ] 高 DPI（125% / 150%）不模糊不串位
- [ ] 浅/深主题切换，标题带/内容纸/玻璃跟随

## B. 材质与玻璃（v4.83 默认 Acrylic）

- [ ] 系统「透明效果」开 + 设置里「减少透明」关 → 窗口有玻璃透桌面感（不是纯实底）
- [ ] `WAMX_MATERIAL=mica` 对比：记录「Mica 近不透明 / Acrylic 更透」的实际观感
- [ ] 设置「减少透明」打开 → 整窗回实底、圆角取消（预期行为）
- [ ] 筛选栏副标 / 搜索框 placeholder 可读（对比度 4.49 边缘）
- [ ] Acrylic 下拖动是否卡顿（Win10/部分 Win11 可能）

## C. 安装器

- [ ] 安装器双击安装 → 可启动；开始菜单 / 桌面快捷方式正常
- [ ] 卸载后无残留（安装目录、开始菜单、`%LOCALAPPDATA%`）
- [ ] 便携版双击即用；关窗后无 `wamx-server.exe` 残留

## D. 授权（Margin）

- [ ] 第一次打开直接进主界面 + 筛选栏「试用版 · 剩 N 天/小时」胶囊
- [ ] `desktop-shell.log` 有 `[license] 授权模块就绪` + `启动校验：trial（ends_at=…）`
- [ ] 点胶囊开激活浮层；Esc / 点外可关
- [ ] 输测试码激活：成功提示席位数 → 主界面，胶囊消失；重启直接进主界面
- [ ] 断网重启已激活：照常进主界面（365 天离线宽限）
- [ ] 输错码 / 席位已满：中文提示 + 「管理设备」能打开 Margin 页面
- [ ] 管理员移除设备 / 作废码 / 试用到期：按 `docs/授权-Margin-接入.md` §5.2 第 1–9 项
- [ ] 回传：`desktop-shell.log`（含 `[license]` 行）+ 授权界面截图

## E. 更新三态（本地 http；**不要用 file://**）

> `file://` 在 Python 3.11 下会报「HTTP None」（2026-12-13 已修 `update.py`，但**当前 0.9.2 包不含该修复**）。本组一律用本地 http 服务。

1. 把 `dist-release\test-manifests-v0.9.2\` 三个目录复制到 `D:\wamx-update\`
2. 起服务（每态一个）：

```powershell
py -m http.server 18771 --directory D:\wamx-update\01-update-mandatory
py -m http.server 18772 --directory D:\wamx-update\02-uptodate
py -m http.server 18773 --directory D:\wamx-update\03-update-optional
```

3. 用便携版带环境变量启动（PowerShell）：

```powershell
$env:WAMX_UPDATE_URL="http://127.0.0.1:18771/manifest.json"
$env:WAMX_UPDATE_SIG_URL="http://127.0.0.1:18771/manifest.json.minisig"
$env:WAMX_UPDATE_TTL="0"
.\WAMX.exe
```

- [ ] 01 强制：弹「WAMX 需要更新」，**只有「去下载」没有「稍后」**；点「去下载」打开浏览器下载页
- [ ] 02 无更新：不弹窗
- [ ] 03 可选：弹窗有「去下载 / 稍后」；点「稍后」→ 重启不再弹
- [ ] 断网 / 删掉 manifest：不弹窗、不报错，应用正常
- [ ] `desktop-shell.log` 出现 `[shell] update-dialog: version=0.9.3 current=0.9.2 mandatory=…`
- [ ] 回传：三态截图 + 壳日志

## F. 老功能回归（冒烟）

- [ ] 扫描 / 导入素材 → 拆条 → 标签 → 框架 → 候选 → 出片（含效果 / BGM / 字幕 / 水印 / 片尾）
- [ ] 成片管理：预览、批量重命名/删除、导出清单、回传素材库
- [ ] 1024 窗口 + 深色主题无横向滚动 / 错位
- [ ] 音乐库：导入音乐、试听、多选、标签

## G. 回传清单

`build-log.txt`、`env-report.txt`、`desktop-shell.log`、`wamx-*.log`、截图（浅/深窗口、材质对比、授权页/胶囊、更新三态、安装器）。

## H. 通过口径

A–E 全绿 + F 关键路径无阻塞 + 全程无崩溃，即视为 0.9.2 真机通过；有失败项按日志定位后回 kit 重打。

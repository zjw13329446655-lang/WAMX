---
name: margin-license
description: 给桌面软件接入 Margin 激活码和试用期：放 SDK（Rust）或按协议自己实现（其他语言）、写授权接入层、启动校验门禁、激活页、试用状态与剩余时间、运行中到期、测试和联调验收。用户说「接 Margin 激活码」「接激活码」「接试用期」「做激活页」「授权校验」「license」，或拿到了 Margin 给的软件代号和公钥要接入时使用。只做授权流程，不做换品牌和打包。
---

# 接入 Margin 激活码和试用期

Margin（`https://margin.rightkey.studio`）负责卖激活码、管席位和设备、算试用期。你要做的是在桌面软件里把这套流程接好：启动时校验，没授权停在激活页，试用期内放行并显示剩余时间，到期后要求输码。

本 skill 只管授权流程。软件的名字、图标、安装包、其他功能都不在范围内，不要顺手改。

## 开工前：向 Margin 管理员拿三样东西

| 东西 | 说明 |
|---|---|
| 软件代号 `app` | 管理员在 Margin 后台登记软件时定的，2–32 位小写字母、数字或 `-` |
| 公钥 | Ed25519 公钥，标准 base64，内置进软件。公钥可以公开，**私钥永远在服务端，不要索取也不要放进仓库** |
| 测试激活码 | 一两个，用来联调；联调完由管理员作废 |

还要和管理员确认**试用天数**（后台设，0 表示没有试用）。联调时可以请管理员先设成 1 天，方便看到期效果。

还没拿到时可以先开工：公钥先放占位值，软件应当打开激活页并提示「无法校验授权」，不能崩溃。拿到后替换常量即可。

## 怎么用这份 skill

1. 读完本文件，再按步骤读 `references/` 里的文件。
2. 先看项目：用什么语言和界面框架、入口在哪、主窗口怎么创建、有没有设置/日志/翻译体系。再动手。
3. 一步一个提交，提交信息写清改了什么。每步提交前项目自己的测试和 lint 要过。
4. 这几件事停下来等人：拿代号和公钥；激活页和试用提示的样式要不要先出设计稿给人看；真机验收（要真实的激活码和时间流逝）。

## 步骤

| 步骤 | 内容 | 参考 |
|---|---|---|
| 1 | 放 SDK：Rust 项目引用 `sdk/license`；其他语言按协议实现 | `sdk/README.md`、`references/protocol.md` |
| 2 | 授权接入层：把 SDK 包成软件自己的接口，界面不直接依赖 SDK | `templates/licensing.rs`、本文件「接入层」 |
| 3 | 启动门禁：启动时后台校验，按结果进主界面或停在激活页 | `references/flow-and-ui.md` 第 1–2 节 |
| 4 | 激活页：输码、激活、各种出错提示 | `references/flow-and-ui.md` 第 3–4 节 |
| 5 | 试用期：试用中放行并显示剩余时间和激活入口；到期处理 | `references/flow-and-ui.md` 第 5–6 节 |
| 6 | 测试和联调验收，交付清单 | `references/testing.md` |

## 必须遵守的规则

- **联网调用一律放后台线程**。`status()` 和 `activate()` 都会阻塞联网，放在界面线程会卡死窗口。
- **只认验签通过的结果**。网络错误、非 200、验签失败、`app` 或 `device_id` 对不上，都按「连不上」处理，不能因此把已授权的用户踢回激活页。Rust SDK 已经做好；自己实现协议时照 `protocol.md` 的处理顺序。
- **离线宽限**：激活过的电脑断网 365 天内照常可用；试用没有宽限，断网时按上次拿到的到期时间和本机时钟判断，时钟被往回调过算到期。
- **发布版不能改服务器地址和公钥**。调试版可以用环境变量指向测试服务、换数据目录模拟另一台电脑；发布版必须忽略这些变量，否则别人用自己的密钥搭个假服务就能伪造授权。
- **授权文件按 `<厂商>/<软件代号>` 放在系统数据目录**（macOS `~/Library/Application Support/`，Windows `%APPDATA%`）。厂商名用软件开发方自己的公司名，定了就别改，改了用户要重新激活。
- **试用按电脑算**：SDK 只上传机器 ID 的哈希。重装软件、删授权文件都不会重新开始试用，界面上不要暗示可以。
- **到期不打断正在进行的工作**。运行中试用到期，只把试用提示变成「已结束」，允许保存当前文件；下次启动再停在激活页。
- **试用期内开放哪些功能由软件自己定**，默认全部开放。
- **链接只放 Margin 的**：「没有激活码？前往 Margin 购买」指向 `https://margin.rightkey.studio/shop/<软件代号>`；席位已满时的「管理设备」用服务端返回的 `manage_url`，不要写死。
- 不改 SDK 源码。SDK 有问题或协议有疑问，记下现象找 Margin 管理员。

## 接入层

界面层只依赖一个软件自己定义的小接口，接入层用 SDK 实现它，测试用假实现替换。建议的形状（Rust 写法，其他语言照这个意思）：

```rust
pub enum Check { Licensed, Trial { ends_at: u64 }, Unlicensed(Reason) }
pub enum Reason { NoCode, InvalidCode, Revoked, Removed, NeedsOnline, TrialEnded, Unavailable(String) }
pub enum ActivateFailure { InvalidCode, Revoked, SeatsFull { manage_url: String }, RateLimited, Unreachable }

pub trait Licensing: Send + Sync {
    fn status(&self) -> Check;                                  // 启动校验，会联网
    fn activate(&self, code: &str) -> Result<u32, ActivateFailure>; // 成功返回席位数，会联网
    fn checks_online(&self) -> bool;                            // 启动校验会不会联网（决定先显示什么）
    fn last_code(&self) -> Option<String>;                      // 上次输过的码，预填输入框
    fn device_name(&self) -> String;                            // 设备列表里显示的电脑名
    fn trial_days(&self) -> u32;                                // 后台设的试用天数，只用来画剩余比例
}
```

`templates/licensing.rs` 是这个接口基于 Rust SDK 的完整实现：改顶部的常量（代号、公钥、厂商名、试用天数、环境变量前缀），放进项目即可。SDK 拒绝配置（公钥填错）时它返回一个 `Broken` 实现，激活页照常打开并提示「无法校验授权」。

`trial_days` 只影响界面上剩余比例的显示，真正何时到期只听服务端的。后台改了试用天数，顺手改这个常量。

## 完成标准

下面每一项都实际确认过（做不到的如实写明）：

1. 单元测试覆盖 `references/testing.md` 第 1 节列出的情况，全部通过。
2. 用管理员给的代号、公钥和测试码，在真机上走通 `references/testing.md` 第 2 节的验收清单。
3. 发布版构建里，授权相关的环境变量不起作用。
4. 按 `references/testing.md` 第 3 节把交付说明交给 Margin 管理员。

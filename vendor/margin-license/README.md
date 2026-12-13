# margin-license

给桌面软件接入 Margin 激活码和试用期的 Claude Code skill，附 Rust SDK 和客户端协议。交给软件开发方，照着把激活页、试用期、到期处理接好。

| 文件 | 内容 |
|---|---|
| `SKILL.md` | 接入步骤、必须遵守的规则、授权接入层的接口 |
| `references/flow-and-ui.md` | 启动流程、激活页、提示文案、试用期和到期的行为规范 |
| `references/testing.md` | 单元测试清单、真机联调验收、交付给管理员的内容 |
| `references/protocol.md` | 客户端协议，不用 Rust 的自己按它实现 |
| `sdk/license/` | Rust SDK 0.2.0（不依赖界面库，阻塞网络，无需异步运行时） |
| `templates/licensing.rs` | 基于 SDK 的授权接入层模板 |

SDK 不随任何开源许可授权，仅供接入 Margin 使用。

## 安装

把整个目录放到 `~/.claude/skills/margin-license`（或项目的 `.claude/skills/margin-license`），在 Claude Code 里说「接 Margin 激活码」即可。不用 Claude Code 的，直接读 `SKILL.md` 照做。

开工前向 Margin 管理员要：软件代号、公钥、一两个测试激活码，并确认试用天数。

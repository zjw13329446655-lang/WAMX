# 激活码客户端协议

给不用 Rust SDK、要自己实现的客户端看。Rust 客户端直接用 `sdk/license` 这个 crate，下面这些已经在 SDK 里实现。

## 概念

| 名称 | 说明 |
| --- | --- |
| 软件 `app` | 软件代号。每个软件一对 Ed25519 密钥，公钥内置在客户端里 |
| 激活码 `code` | `XXXXX-XXXXX-XXXXX-XXXXX`，20 位 Crockford Base32。输入时大小写、空格和连字符都不影响，`I`/`L` 当作 `1`，`O` 当作 `0` |
| 席位 | 一个码能激活几台设备。同一台设备重复激活不多占 |
| 设备 `device_id` | 客户端首次运行时生成的随机 UUID，存在本地 |
| 机器 `machine_id` | 系统机器 ID（macOS `IOPlatformUUID`、Windows `MachineGuid`）按 `SHA-256("<app>:<原值>")` 取小写十六进制，只用于试用。重装软件不变，重装系统才变 |
| 试用 | 软件设了试用天数时，一台机器第一次出现起算，到期前没有有效的码也可以用。试用期内开放哪些功能由客户端自己决定 |

## 接口

| Method | Path | 登录 | 用途 |
| --- | --- | --- | --- |
| `POST` | `/api/v1/license/activate` | 否 | 用户输码后激活这台设备 |
| `POST` | `/api/v1/license/verify` | 否 | 软件启动时校验一次 |

服务地址 `https://margin.rightkey.studio`。按 IP 限速（每秒 5 次、每分钟 60 次）；激活另外按 IP 每分钟 30 次、按码每分钟 10 次限流。

请求体：

```json
POST /api/v1/license/activate
{"app": "demo", "code": "ABCDE-FGHJK-MNPQR-STVWX", "device_id": "2f0c…", "device_name": "我的 MacBook Pro", "os": "macos", "machine_id": "9a3e…"}

POST /api/v1/license/verify
{"app": "demo", "code": "ABCDE-FGHJK-MNPQR-STVWX", "device_id": "2f0c…", "machine_id": "9a3e…", "device_name": "我的 MacBook Pro", "os": "macos"}
```

`device_id`、`device_name`、`machine_id` 最长 128 字节，`os` 最长 32 字节。两个接口的 `machine_id` 都是选填，旧客户端不带也照常工作，只是拿不到试用信息。激活时带上它，设备记录会关联这台机器；校验时 `device_name`、`os` 也是选填，用来更新后台机器列表里的名称。

校验的 `code` 可以为空：还没输过码的客户端每次启动也调一次校验，只为问试用期，结果是 `no_code`。

### 成功响应（HTTP 200）

响应体**不包**统一信封 `{code, message, data}`，整个响应就是一段 JSON 原文和对它的签名：

```json
{
  "payload": "{\"app\":\"demo\",\"device_id\":\"2f0c…\",\"result\":\"ok\",\"seats\":5,\"issued_at\":1795858535}",
  "signature": "1eupMz5l…（标准 base64，64 字节 Ed25519 签名）"
}
```

客户端处理顺序：

1. 用内置公钥对 `payload` 原文的 UTF-8 字节验签（不要先解析再序列化）。
2. 解析 `payload`，确认 `app` 和 `device_id` 与本机一致。
3. 按 `result` 处理。

| `result` | 含义 | 附带字段 |
| --- | --- | --- |
| `ok` | 已授权 | `seats` |
| `invalid_code` | 码不存在，或不属于这个软件 | — |
| `revoked` | 码已失效（退款、被重置、后台作废） | — |
| `not_activated` | 只出现在校验：这台设备不在名单里（被移除了） | — |
| `seats_full` | 只出现在激活：席位已满 | `manage_url`，设备管理页地址 |
| `no_code` | 只出现在校验：请求没带码 | — |

校验的结果不是 `ok`、请求带了 `machine_id`、软件又提供试用时，payload 多一个 `trial_ends_at`（Unix 秒）：大于 `issued_at` 就是还在试用期，否则试用已结束。没有这个字段表示软件不提供试用。试用结束时间按软件**当前**的试用天数算，后台改天数对已经开始试用的机器也生效。

`issued_at` 是服务端签名时间（Unix 秒）。`ok` 的那份响应原样缓存到本地，它的 `issued_at` 就是「上次成功校验时间」。

只有**验签通过的否定结果**会让客户端退回未激活。下面这些都按「连不上」处理，走宽限：

- 网络错误、超时
- 非 200 的 HTTP 状态
- 验签失败
- `app` 或 `device_id` 对不上

试用期也只认验签通过的应答。离线时用本地缓存的那份带 `trial_ends_at` 的应答，按本机时钟判断；本机时钟早于那份应答的 `issued_at`（被往回调过）时按试用已结束处理。试用不享受 365 天的离线宽限。


### 不带签名的错误

| HTTP | code | 场景 |
| --- | --- | --- |
| `400` | 10002 | 缺 `app` / `device_id`，字段过长，请求体不是 JSON |
| `404` | 25001 | `app` 不存在（或软件已停用，仅激活） |
| `429` | 10006 | 激活太频繁 |
| `503` | 25005 / 10007 | 签名密钥不可用，或服务不可用 |


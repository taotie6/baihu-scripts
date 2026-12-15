# iios.fun 每日签到

适配白虎面板声明式应用规范 v1，支持：

- 单账号与多账号签到
- WASM 请求签名和响应解密
- 每个账号独立 Token、Cookie、User-Agent
- 签到结果展示当前积分余额
- Manifest 声明式通知与任务失败状态

## 安装

在白虎面板中通过远程 Manifest 安装：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/iios-checkin/app.yaml
```

默认每天 `08:10` 执行，Cron 为六位表达式 `0 10 8 * * *`，并有最多
5 分钟的随机延迟。

## 单账号

填写以下应用变量：

| 变量 | 类型 | 说明 |
| --- | --- | --- |
| `IIOS_TOKEN` | 机密 | `Authorization` 请求头，可带或不带 `Basic ` |
| `IIOS_COOKIE` | 机密 | 可选，浏览器请求中的完整 Cookie |
| `IIOS_USER_AGENT` | 普通变量 | 抓取 Token 时浏览器的完整 User-Agent |

## 多账号

只需填写机密变量 `IIOS_SESSIONS`。配置后它优先于单账号变量：

```json
[
  {
    "label": "账号1",
    "token": "token-1",
    "cookie": "cf_clearance=...",
    "userAgent": "Mozilla/5.0 ..."
  },
  {
    "label": "账号2",
    "token": "token-2",
    "cookie": "cf_clearance=...",
    "userAgent": "Mozilla/5.0 ..."
  }
]
```

如果账号来自不同浏览器或设备，每项必须填写抓取该 Token 时对应的完整
`userAgent`，否则可能出现 HTTP 412。HTTP 403 通常表示 Token/Cookie 已失效，
或请求被 Cloudflare 拦截。如果服务端签名响应明确表示“今日已签到”，
脚本会将该账号记为成功；普通 403 仍会报错。

脚本会在本地状态中保留当日已成功账号的非敏感指纹。当其他账号失败导致
白虎重试整个任务时，已成功账号会直接跳过，不会被重复签到的 403
覆盖为失败。

签到成功或服务端返回“今日已签到”后，脚本会额外查询一次当前积分余额，
并在任务结果中展示为“当前积分余额：N”。余额查询失败不会影响签到成功
结果，只会显示“积分余额查询失败”；同一账号当日重试使用缓存摘要，不会
重复签到或重复查询余额。

## Token 动态更新

服务端返回新 Token 时，脚本会立即把登录信息写回白虎机密：

- 只配置 `IIOS_TOKEN` 时，更新 `IIOS_TOKEN`。
- 配置了 `IIOS_SESSIONS` 时，更新 `IIOS_SESSIONS`，并只替换对应账号的 Token。
- 写入依赖内置 `baihu.upsertSecret`，任务环境需要能使用 `BHPKG_OPENAPI_TOKEN` 鉴权。
- 账号指纹使用 label、Cookie 和 User-Agent 计算，Token 刷新不会导致重试时重复签到或丢失当日成功缓存。

## 获取登录信息

1. 登录 `https://www.iios.fun/`。
2. 打开浏览器开发者工具的 Network 面板。
3. 找到 `/api/` 请求，复制 `authorization`、`cookie` 和 `user-agent`。
4. 将它们只保存到白虎的变量机密中。

`x-signature` 与 `x-timestamp` 无需填写，脚本会在执行时生成。

## 通知

应用通过 Manifest 声明通知规则。安装或更新时，请在应用配置页为必填的
`default` 槽位选择通知渠道；成功通知的标题和正文分别使用 `iios_title`、
`iios_message`，失败和超时通知会附带尾部任务日志。

## 文件

- `main/run.cjs`：任务入口。
- `main/baihu-shim.cjs`：白虎/Node.js 兼容层。
- `main/iios-original.js`：签到逻辑和 WASM 运行时。

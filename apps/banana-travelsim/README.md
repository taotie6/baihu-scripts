# Banana Travel SIM 流量查询

适配白虎面板声明式应用规范 v1。原 Quantumult X 脚本依赖 BoxJS，本版本改为：

- 从白虎机密变量读取多张 SIM/eSIM 配置
- 调用 Banana Travel SIM 查询接口
- 多卡并行查询，通过 Manifest 声明式通知发送汇总
- 任意卡片查询失败时，任务返回失败状态，便于白虎重试和失败告警
- 日志与通知只显示 ICCID 后四位

## 安装

在白虎面板中通过远程 Manifest 安装：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/banana-travelsim/app.yaml
```

默认每天 `09:00` 执行，Cron 为六位表达式 `0 0 9 * * *`，并有最多
5 分钟的随机延迟。

> **接口状态（2026-12-05）**：Banana 官方查询接口近期发生变更，旧接口
> `simcheck.bananatravelsim.com` 当前可能返回 `502 Bad Gateway`。官方新接口
> `www.bananatravelsim.com/api/storefront/sim-check` 需要 CAP 人机验证，
> 白虎定时任务无法自动完成验证。遇到 502/403 时请先使用下方官网手动查询，
> 不要反复重试。

## 手动查询

在 Banana 官网完成 CAP 验证后可直接查看套餐、状态、总量、剩余量和到期日：

<https://www.bananatravelsim.com/zh-Hant/pages/simcheck>

官网返回的时间按 **GMT+0** 显示。

## 配置

在应用变量中填写机密变量 `BANANA_TRAVELSIM_CARDS`：

```json
[
  {
    "name": "主卡",
    "iccid": "8986xxxxxxxxxxxxxxxx",
    "simType": "eSIM"
  },
  {
    "name": "备用卡",
    "iccid": "8986xxxxxxxxxxxxxxxx",
    "simType": "SIM"
  }
]
```

字段说明：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `name` | 否 | 显示名称，留空时显示为 `SIM 1`、`SIM 2` |
| `iccid` | 是 | SIM/eSIM 的 ICCID，可带空格 |
| `simType` | 是 | `SIM` 或 `eSIM`，不区分大小写 |

也支持单张卡直接填写 JSON 对象，或使用 `{"cards":[...]}` 包装格式。由于
ICCID 是个人设备标识，整个配置必须保存在白虎机密变量中，不要写入普通变量、
脚本或仓库。

## 常见问题

### `HTTP 502 Bad Gateway`

通常是 Banana 旧接口或上游网关异常，不是 ICCID 填错，也不是白虎配置问题。
请先到官网手动查询；如果官网正常但旧接口仍 502，需要等待 Banana 恢复旧接口。

### `HTTP 403 TURNSTILE_REQUIRED`

表示请求被 Banana 新接口的 CAP/Turnstile 人机验证拦截。CAP token 通常有效期很短，
不应写入脚本或仓库，也无法作为稳定的每日定时任务凭据。

### 如何确认 ICCID

- iPhone：设置 → 通用 → 关于本机，查看对应 SIM/eSIM 的 ICCID。
- Android：设置 → 关于手机 → SIM 卡状态，查看 ICCID。
- 实体卡：查看 SIM 卡背面或大卡包装。
- eSIM：查看购买邮件、订单详情或安装说明。

## 通知

应用通过 Manifest 声明通知规则。安装或更新时，请在应用配置页为必填的
`default` 槽位选择通知渠道；成功通知使用 `banana_summary` 和 `banana_report`
渲染一条汇总消息，失败和超时通知会附带尾部任务日志。

通知正文包含每张卡的套餐名称、剩余流量、总量、已用量、订单状态、到期日和
激活日期。日期按 Banana 的 **GMT+0** 显示；若接口返回空订单，会显示“未查询到订单”。

## 文件

- `main/run.cjs`：白虎任务入口与查询逻辑。
- `test/banana-travelsim.test.cjs`：配置解析、格式化与请求测试。

本地测试：

```bash
node --test apps/banana-travelsim/test/banana-travelsim.test.cjs
```

# Banana Travel SIM 流量查询

适配白虎面板声明式应用规范 v1。原 Quantumult X 脚本依赖 BoxJS，本版本改为：

- 从白虎机密变量读取多张 SIM/eSIM 配置
- 直接调用 Banana Travel SIM 官方查询接口
- 多卡并行查询，合并为一条白虎原生通知
- 任意卡片查询失败时，任务返回失败状态，便于白虎重试和失败告警
- 日志与通知只显示 ICCID 后四位

## 安装

在白虎面板中通过远程 Manifest 安装：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/banana-travelsim/app.yaml
```

默认每天 `09:00` 执行，Cron 为六位表达式 `0 0 9 * * *`，并有最多
5 分钟的随机延迟。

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

## 通知

脚本调用白虎内置通知模块发送一条汇总消息。安装后请在任务的“通知配置”中
选择通知渠道，并开启成功、失败和超时事件。

通知正文包含每张卡的套餐名称、剩余流量、总量、已用量、订单状态、到期日和
激活日期。若接口返回空订单，会显示“未查询到订单”。

## 文件

- `main/run.cjs`：白虎任务入口与查询逻辑。
- `test/banana-travelsim.test.cjs`：配置解析、格式化、请求与通知测试。

本地测试：

```bash
node --test apps/banana-travelsim/test/banana-travelsim.test.cjs
```

# 且慢顾投计划同步

白虎面板应用：读取且慢公开页面接口的顾投计划持仓与调仓记录，将摘要
输出到任务日志，由白虎任务通知推送；Token 到期任务可独立直推提醒。
飞书多维表格是可选输出。

## 安装

在白虎面板中导入远程 Manifest：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/qieman-sync/app.yaml
```

默认在工作日 `20:30` 执行，最多随机延迟 5 分钟。日志摘要包含资产配置、前五持仓和
最近 3 批调仓记录。

## 计划配置

默认同步长赢指数 150 和长赢指数 S 两个计划，无需任何必填变量：

```text
LONG_WIN:长赢指数150计划,LONG_WIN_S:长赢指数S计划
```

`QIEMAN_PLANS` 是完整覆盖而不是追加。例如只同步 150 计划：

```text
QIEMAN_PLANS=LONG_WIN:长赢指数150计划
```

- `QIEMAN_HISTORY_LIMIT`：数字变量，任务日志中保留的最近调仓批次数，默认 `3`。

`QIEMAN_TIMEZONE`：普通变量，默认 `Asia/Shanghai`，用于净值和调仓日期。

## 白虎通知配置

「且慢顾投计划同步」主任务仍使用白虎任务通知。打开该任务的“通知配置”：

1. 选择已创建的通知渠道。
2. 开启成功、失败和超时通知。
3. 开启携带尾部日志，让通知包含持仓、调仓与飞书同步摘要。

独立的「且慢 Token 到期提醒」任务使用脚本直推，配置方式见下一节。不要给
这个任务同时开启“成功时”通知，否则可能收到重复消息。

## 可选分红方式同步

持仓表的“分红方式”来自且慢账户接口，公开计划接口不包含这项账户数据。需要同步时，
在白虎“变量机密”中配置：

- `QIEMAN_ACCESS_TOKEN`（机密变量）：且慢 `access_token` 的原始 JWT，不要添加
  `Bearer ` 前缀，也不要填写 `access_token=`。

请在且慢官方页面正常登录后自行获取 Token，不要配置账号密码，也不要把 Token 发到
聊天、issue 或日志中。脚本会检查 JWT 有效期，通过用户属性接口匹配各计划的资金账户，
再通过只读接口获取当前生效的分红方式；待生效的修改不会提前写入。枚举映射为
`0 = 红利再投`、`1 = 现金分红`。

Token 本身也是账户凭据，并不天然是只读权限。脚本仅实现白名单内的 GET 请求，不实现
交易或修改分红方式接口，也不会读取交易密码。日志不会输出 Token、资金账户 ID 或带查询
参数的完整请求 URL。Token 过期或账户未持有目标计划时任务会明确报错，需要重新登录并
更新机密变量。

未配置 Token 时，原有公开持仓与历史同步不受影响，“分红方式”字段留空。该字段表示
**Token 对应账户的当前设置**，不是主理人的 `planDividendMethod`。

## Token 到期提醒

白虎任务不能自动刷新且慢 Token，因此应用包含独立的每日任务「且慢 Token 到期提醒」，
默认每天 `09:00` 检查 JWT 到期日。脚本只在以下情况直推提醒：到期前第 7 天、
第 3 天、到期当天、已经过期或 Token 格式异常；其他日期只写日志，不发送消息。
日志会稳定输出：

```text
NOTIFY_TOKEN_EXPIRY=1 且慢访问令牌将在 7 天后到期
NOTIFY_TOKEN_EXPIRY=1 且慢访问令牌将在 3 天后到期
NOTIFY_TOKEN_EXPIRY=0 且慢访问令牌剩余 N 天
```

### 设置脚本直推

1. 在白虎「消息推送 → 渠道列表」创建并测试通知渠道，复制渠道 **ID**。
2. 在白虎「消息推送 → 脚本调用说明」生成并复制通知 **Token**。
3. 打开且慢应用或「且慢 Token 到期提醒」任务的「变量机密」，添加：
   - `BHPKG_NOTIFY_TOKEN`：机密变量，填白虎通知 Token。
   - `BHPKG_NOTIFY_CHANNEL`：普通变量，填通知渠道 ID。
   - `BHPKG_NOTIFY_URL`：通常不用填；默认
     `http://localhost:8052/api/v1/notify/send`，面板地址不同才修改。
4. 确认 `QIEMAN_ACCESS_TOKEN` 是且慢 `access_token` 的原始 JWT，不要带
   `Bearer ` 前缀，也不要写成 `access_token=...`。
5. 手动执行一次测试：

   ```bash
   python sync_qieman.py --test-notify
   ```

   收到“且慢 Token 到期提醒测试”说明 Token、渠道和接口地址均正确。

### 任务通知怎么设

使用脚本直推时，「且慢 Token 到期提醒」任务只需要保留失败和超时通知，关闭
“成功时”通知。到期提醒由脚本发送，不依赖日志正则。

如果暂时不配置直推，也可在任务通知中用日志变量正则 `NOTIFY_TOKEN_EXPIRY=1`
作为发送条件；但该方式受面板版本和全局过滤规则影响，可靠性不如脚本直推。

Token 已过期、格式异常或白虎同名机密变量拼接时，标记为 `1`，并每天提醒直到
更新；未配置 Token 时为 `0`，不发送提醒，也不影响原有同步任务。

## 可选飞书同步

同时配置以下三个变量才会启用飞书写入；全部留空时自动跳过：

- `FEISHU_APP_ID`（普通变量：飞书应用标识，不是密钥）
- `FEISHU_APP_SECRET`（机密变量）
- `FEISHU_TABLE_TOKEN`（机密变量）

### 获取 FEISHU_TABLE_TOKEN

`FEISHU_TABLE_TOKEN` 是多维表格的 `app_token`，可以从浏览器地址栏中取得。

普通多维表格的地址通常类似：

```text
https://example.feishu.cn/base/AbCdEfGh...?table=tbl123...
```

此时配置：

```text
FEISHU_TABLE_TOKEN=AbCdEfGh...
FEISHU_TOKEN_TYPE=bitable
```

`?table=tbl123...` 中的 `tbl123...` 是单个数据表的 `table_id`，不是
`FEISHU_TABLE_TOKEN`，不要填入该变量。

如果多维表格位于知识库中，地址通常类似：

```text
https://example.feishu.cn/wiki/wikcnXXXX...
```

此时配置：

```text
FEISHU_TABLE_TOKEN=wikcnXXXX...
FEISHU_TOKEN_TYPE=wiki
```

脚本会通过 Wiki 节点 Token 自动解析底层多维表格的 `app_token`。

如果报错 `app secret invalid`，说明脚本尚未进入 Wiki Token 解析：请确认
`FEISHU_APP_ID` 和 `FEISHU_APP_SECRET` 从同一个飞书自建应用复制，Secret 没有填成
Verification Token、Encrypt Key 或其他凭据。该错误与 `FEISHU_TABLE_TOKEN` 无关。

App Secret 和 Table Token 必须使用白虎机密变量；App ID 是普通变量。从旧版更新时，
请在应用配置页重新确认三个值后再应用更新。若检测到同名记录被白虎用 `&` 拼接，
脚本会停止执行并提示清理，不再尝试猜测或回退。

飞书应用需要多维表格读写权限和知识库节点读取权限（仅 Wiki Token 模式），并需要被添加为目标多维表格的协作者。

### 数据表与增量规则

每个计划对应两张表，不同计划不会混写：

| 数据表 | 主要字段 | 同步规则 |
| --- | --- | --- |
| `计划名称` | 基金代码、基金名称、资产类别、目标占比、计划份数、单位净值、净值日期、主理人持有单价、分红方式 | 以“基金代码”为唯一键；已有记录更新，新标的新增 |
| `计划名称-买卖记录` | 调仓 ID、基金代码、基金名称、操作类型、品种、成交净值、净值日期、交易份数、交易日期 | 以“调仓 ID + 基金代码”为复合唯一键；已存在且成交净值为 0 的记录会补更新真实净值，其余已存在记录跳过 |

脚本每次会读取全量已有键用于对比，再以最多 500 条一批请求飞书。表和字段只在缺失时创建：建表时一次性带出全部列及字段说明，后续只为缺失的列补建字段。已有字段的说明、类型和显示属性（如数字/日期格式）不会被读取或修改，也不会删除记录。

### 日志怎么看

启用飞书后，日志会按计划分两阶段输出：

- `[1/2]` 显示持仓表的目标数、已有数、新增数和更新数。
- `[2/2]` 显示历史表的已有数、且慢全量数、新增数、补更新数（成交净值为 0 的已有记录）和已有跳过数。
- Wiki 模式会显示节点类型和脱敏后的 Token，不会输出完整 Token 或 App Secret。

连续运行时，持仓通常显示全部更新，历史则显示“新增 0，跳过 N”，这是正常的幂等结果；若且慢后续回填了真实成交净值，下次运行会显示“补更新 N”。

### 常见问题

- `app secret invalid`：App ID 与 App Secret 不匹配，或把 Verification Token / Encrypt Key 当成了 Secret。
- `Wiki 节点不是多维表格`：Wiki Token 指向的不是 Base 节点，或应用无权读取节点。
- 列表、字段或记录接口报权限错误：确认已发布应用权限，并把应用添加为该 Base 的协作者。
- 部分 `FEISHU_*` 变量存在：脚本会拒绝模糊执行并列出缺少项；如不需要飞书，请将它们全部留空。

## 本地检查

```bash
python apps/qieman-sync/main/sync_qieman.py --no-notify --no-feishu
```

其中 `--no-notify` 仅为旧版兼容参数，已不产生效果。加 `--json` 可额外输出完整的整理后数据。且慢接口属于公开页面接口，若上游接口
结构或访问策略变化，任务会以非零状态退出并在日志中给出错误。

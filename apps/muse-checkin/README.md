# Muse 工作台每日签到

适配白虎面板声明式应用规范 v1，通过 Muse 官方 HTTP API 完成每日积分签到：

- 直接使用浏览器 Cookie 登录，无需账号密码
- 自动查询今日签到状态，已签到时不重复提交
- 服务端返回“今天已经签到过了”时按幂等成功处理
- 独立任务检测 Cookie/Token 是否有效，并在积分超过 100 时提醒
- 元旦活动期间自动领取「元旦限定奖励」，每人一次，已领取时幂等跳过
- Cookie 失效、限流和服务异常均有明确日志
- Cookie 不会写入日志或仓库，服务端异常回显也会被脱敏

## 安装

在白虎面板中通过远程 Manifest 安装：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/muse-checkin/app.yaml
```

默认每天 `08:10` 执行签到（Cron `0 10 8 * * *`，最多随机延迟 5 分钟），
每天 `09:00` 执行 Token 检测与积分提醒（Cron `0 0 9 * * *`）。
元旦活动任务在每年 `1 月 1 日–7 日 08:15` 执行（Cron `0 15 8 1-7 1 *`），
仅当服务端返回标题为「元旦限定奖励」且状态为 `active` 时领取。

## 获取 Cookie

1. 在 Brave 或其他浏览器中登录 `https://muse.hmgpro.shop/`。
2. 打开开发者工具的 Network 面板并刷新页面。
3. 选择任意 `/api/` 请求，在 Request Headers 中找到 `Cookie`。
4. 复制 `__Host-muse_sid=...` 整段，保存到白虎机密变量 `MUSE_COOKIE`。
5. 也可以只填写 `__Host-muse_sid` 等号后面的值，脚本会自动补全名称。

Cookie 是账号登录凭证，请勿发送给他人，也不要提交到 Git。若日志提示
Cookie 无效或已过期，请退出网页并重新登录，然后再次获取 Cookie。

## 运行结果

- 今日未签到：调用签到接口，并输出获得积分、当前积分、连续签到天数。
- 今日已签到：直接输出当前积分和签到统计，不发送签到请求。
- Cookie 失效：任务返回失败，并提示重新获取 `__Host-muse_sid`。
- HTTP 429 或 5xx：自动进行有限次数重试。

## 通知

应用通过 Manifest 声明通知规则。安装或更新时，请在应用配置页为必填的
`default` 槽位选择通知渠道；每日签到任务的 Manifest 规则会发送成功、失败和
超时通知。

应用还包含独立任务「Muse Token 检测与积分提醒」，默认每天 `09:00` 运行
`monitor.py`。任务会先校验 Cookie/Token，再读取当前积分。脚本只输出稳定的
`NOTIFY_MUSE` 标记和 `muse_message` 变量，由 Manifest 的 `send_when` 日志
正则决定是否发送成功提醒：积分超过 `100` 或 Cookie/Token 异常时标记为 `1`
并通知，积分未超过 `100` 时标记为 `0`，不发送成功提醒。

日志最后一行为稳定标记，便于排查：

```text
NOTIFY_MUSE=1 当前积分：120，超过 100
NOTIFY_MUSE=0 当前积分：80，未超过 100
NOTIFY_MUSE=1 Cookie 无效或已过期，请更新 MUSE_COOKIE
NOTIFY_MUSE=1 积分查询失败：HTTP 500 请求失败
```

条件提醒正文使用 `{{muse_message}}`。检测任务失败或超时时，Manifest 的独立
规则仍会发送通知并附带尾部任务日志。

## 文件

- `main/checkin.py`：签到入口与 HTTP 请求逻辑。
- `main/monitor.py`：Cookie/Token 检测、积分读取与提醒门控。
- `main/campaign.py`：元旦限定奖励任务入口；活动 ID 从 `/api/overview` 动态读取。
- `test/test_checkin.py`：Cookie 规范化、签到状态、幂等、重试和脱敏测试。
- `test/test_monitor.py`：Token 检测、积分阈值和提醒标记测试。

本地测试：

```bash
python3 -m unittest discover -s apps/muse-checkin/test -p 'test_*.py'
```

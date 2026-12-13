# Muse 工作台每日签到

适配白虎面板声明式应用规范 v1，通过 Muse 官方 HTTP API 完成每日积分签到：

- 直接使用浏览器 Cookie 登录，无需账号密码
- 自动查询今日签到状态，已签到时不重复提交
- 服务端返回“今天已经签到过了”时按幂等成功处理
- 独立任务检测 Cookie/Token 是否有效，并在积分超过 100 时提醒
- Cookie 失效、限流和服务异常均有明确日志
- Cookie 不会写入日志或仓库，服务端异常回显也会被脱敏

## 安装

在白虎面板中通过远程 Manifest 安装：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/muse-checkin/app.yaml
```

默认每天 `08:10` 执行签到（Cron `0 10 8 * * *`，最多随机延迟 5 分钟），
每天 `09:00` 执行 Token 检测与积分提醒（Cron `0 0 9 * * *`）。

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

如需签到结果通知，请在白虎任务的“通知配置”中选择通知渠道，并开启成功、
失败和超时事件。

## Token 检测与积分提醒

应用包含独立任务「Muse Token 检测与积分提醒」，默认每天 `09:00` 运行
`monitor.py`。任务会先校验 Cookie/Token，再读取当前积分，日志最后一行为：

```text
NOTIFY_MUSE=1 当前积分：120，超过 100
NOTIFY_MUSE=0 当前积分：80，未超过 100
NOTIFY_MUSE=1 Cookie 无效或已过期，请更新 MUSE_COOKIE
NOTIFY_MUSE=1 积分查询失败：HTTP 500 请求失败
```

打开该任务的“通知配置”：

1. 选择通知渠道。
2. 开启成功事件和携带尾部日志。
3. 用日志变量正则 `NOTIFY_MUSE=1` 作为发送条件。

这样只在积分超过 100、Cookie 失效或检测失败时推送；正常且积分未超过
100 时输出 `NOTIFY_MUSE=0`。预期内的检测结果会让任务以成功状态退出，
避免同一提醒同时触发成功和失败通知。

## 文件

- `main/checkin.py`：签到入口与 HTTP 请求逻辑。
- `main/monitor.py`：Cookie/Token 检测、积分读取与提醒门控。
- `test/test_checkin.py`：Cookie 规范化、签到状态、幂等、重试和脱敏测试。
- `test/test_monitor.py`：Token 检测、积分阈值和提醒标记测试。

本地测试：

```bash
python3 -m unittest discover -s apps/muse-checkin/test -p 'test_*.py'
```

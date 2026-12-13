# Muse 工作台每日签到

适配白虎面板声明式应用规范 v1，通过 Muse 官方 HTTP API 完成每日积分签到：

- 直接使用浏览器 Cookie 登录，无需账号密码
- 自动查询今日签到状态，已签到时不重复提交
- 服务端返回“今天已经签到过了”时按幂等成功处理
- Cookie 失效、限流和服务异常均有明确日志
- Cookie 不会写入日志或仓库，服务端异常回显也会被脱敏

## 安装

在白虎面板中通过远程 Manifest 安装：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/muse-checkin/app.yaml
```

默认每天 `08:10` 执行，Cron 为六位表达式 `0 10 8 * * *`，并有最多
5 分钟的随机延迟。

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

## 文件

- `main/checkin.py`：签到入口与 HTTP 请求逻辑。
- `test/test_checkin.py`：Cookie 规范化、签到状态、幂等、重试和脱敏测试。

本地测试：

```bash
python3 -m unittest discover -s apps/muse-checkin/test -p 'test_*.py'
```

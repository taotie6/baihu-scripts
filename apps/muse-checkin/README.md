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
`monitor.py`。任务会先校验 Cookie/Token，再读取当前积分。脚本自身判断是否
需要提醒：只有积分大于 `100`、Cookie/Token 失效或检测失败时才直推一条白虎
通知；积分小于等于 `100` 时不发送消息。

日志最后一行为稳定标记，便于排查：

```text
NOTIFY_MUSE=1 当前积分：120，超过 100
NOTIFY_MUSE=0 当前积分：80，未超过 100
NOTIFY_MUSE=1 Cookie 无效或已过期，请更新 MUSE_COOKIE
NOTIFY_MUSE=1 积分查询失败：HTTP 500 请求失败
```

### 配置白虎脚本直推

白虎的日志正则只负责提取变量，不能可靠地控制“匹配才发送”，因此推荐直接
配置脚本调用。依次完成：

1. 在白虎「消息推送 → 渠道列表」创建并测试一个通知渠道，复制渠道 **ID**。
2. 在白虎「消息推送 → 脚本调用说明」生成并复制通知 **Token**。
3. 打开 Muse 应用或任务的「变量机密」，添加：
   - `BHPKG_NOTIFY_TOKEN`：选择机密类型，填通知 Token。
   - `BHPKG_NOTIFY_CHANNEL`：填通知渠道 ID。
   - `BHPKG_NOTIFY_URL`：通常不用改，默认
     `http://localhost:8052/api/v1/notify/send`。
4. 手动执行一次通知测试：

   ```bash
   python monitor.py --test-notify
   ```

   收到“Muse 通知测试”说明配置正确。未配置完整时脚本会明确报错，不会静默
   跳过。更新应用后如果面板没有自动出现上述变量，请手动在变量机密中新增。

直推成功后日志会显示 `白虎直推：已发送`。如果仍保留该任务的“成功时”通知
并配置了 `NOTIFY_MUSE=1` 过滤，会额外收到一条重复消息；使用直推时请关闭
该任务的“成功时”通知，只保留失败和超时通知即可。

### 旧版过滤方式

如果暂时不使用脚本直推，也可以继续在任务通知配置中使用
`NOTIFY_MUSE=1` 正则筛选；但该方式的效果取决于面板版本及全局过滤规则，
不如直推可靠。直推和任务通知配置不要同时开启成功通知，以免重复推送。

## 文件

- `main/checkin.py`：签到入口与 HTTP 请求逻辑。
- `main/monitor.py`：Cookie/Token 检测、积分读取与提醒门控。
- `test/test_checkin.py`：Cookie 规范化、签到状态、幂等、重试和脱敏测试。
- `test/test_monitor.py`：Token 检测、积分阈值和提醒标记测试。

本地测试：

```bash
python3 -m unittest discover -s apps/muse-checkin/test -p 'test_*.py'
```

# YeeMagine 每日签到

使用 YeeMagine 的 Bearer Token 自动签到，并在白虎通知中显示签到结果与最新 Credit 余额。

## 配置

在白虎面板中导入 `app.yaml`，将浏览器登录后的 `localStorage.token` 填入机密变量
`YEEMAGINE_TOKENS`。单账号直接粘贴 token；多账号可以填写：

```json
[
  {"label": "账号1", "token": "eyJ..."},
  {"label": "账号2", "token": "eyJ..."}
]
```

脚本不会打印或写入 Token。默认每天 08:35 执行，白虎会按 Manifest 的 `default` 通知槽位
发送摘要，例如“签到成功，+10 Credit，余额 30.00 Credit”。

## 接口行为

- 先请求 `/api/daily-checkin/status`；如果今日已签到，不重复提交。
- 未签到时提交 `POST /api/daily-checkin`，请求体为 `{"mode":"fixed"}`。
- 签到结果和余额通过 `[BHP_VAR] summary=...` 交给白虎通知模板。

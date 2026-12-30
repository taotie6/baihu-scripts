# 且慢顾投调仓提醒

白虎面板应用：工作日 `14:40` 调用且慢公开页面的“最新调仓”接口，
当天存在调仓批次时输出 `NOTIFY_UPDATE=1` 标记日志，由 Manifest 声明式
通知的日志条件规则实现“有更新才通知”。

且慢长赢计划的调仓公告通常在交易日午间或午后发布、`15:00` 截止跟车，
`14:40` 检查正好留出操作窗口；任务随机延迟已收敛到 60 秒内。

## 安装

在白虎面板中导入远程 Manifest：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/qieman-adjust-alert/app.yaml
```

默认在工作日 `14:40` 执行，无需任何必填变量。

## 判定规则

读取每个计划的 `plan/adjustments/latest`：

- `adjustTxnDate`（交易日，北京时间）等于今天 → 当天有更新；
- 同一批次调仓会按 `adjustmentId` 去重（长赢 150 与 S 计划通常同批发车）；
- 通知内容包含摘要（如“买入1份广发A500”）、涉及计划、跟车截止时间
  （窗口内提示 `截止 HH:MM`，过期提示 `已截止`）与公告链接；
- 判定基于交易日而非公告分钟，盘前公告当天执行、隔晚公告次日执行
  两种情况都会命中。

## 白虎通知配置

脚本始终以退出码 0 结束正常执行，日志最后一行输出稳定标记：

```text
NOTIFY_UPDATE=1 #841 买入1份广发A500（截止15:00）   ← 有更新
NOTIFY_UPDATE=0 今日无调仓更新                        ← 无更新
```

应用通过 Manifest 声明通知规则。安装或更新时，请在应用配置页为必填的
`default` 槽位选择通知渠道。成功规则仅在日志匹配 `NOTIFY_UPDATE=1` 时发送，
正文使用 `{{summary_markdown}}` 并声明 `format: markdown`：飞书会渲染为
Markdown 富文本卡片（纯文本渠道自动回退为等价文本），包含调仓摘要、涉及计划、
跟车截止时间和公告链接；输出 `NOTIFY_UPDATE=0` 时不会发送成功提醒。失败和
超时规则会发送通知并附带尾部任务日志，便于暴露接口异常。

## 计划配置

默认检查长赢指数 150 和长赢指数 S 两个计划，`QIEMAN_PLANS` 是完整覆盖
而不是追加，格式同 `qieman-sync`：

```text
LONG_WIN:长赢指数150计划,LONG_WIN_S:长赢指数S计划
```

`QIEMAN_TIMEZONE` 是普通变量，默认 `Asia/Shanghai`，只有在需要按其他 IANA 时区
判断交易日时才修改。

## 调试与本地检查

```bash
# 模拟某个发车日（例如 2026-10-22 有 #841 批次）
python apps/qieman-adjust-alert/main/check_adjust.py --date 2026-10-22

# 无视日期，用最新批次强制走有更新分支，验证 NOTIFY_UPDATE=1 标记
python apps/qieman-adjust-alert/main/check_adjust.py --force-notify

# 额外输出整理后的完整 JSON
python apps/qieman-adjust-alert/main/check_adjust.py --json
```

且慢接口属于公开页面接口，若上游接口结构或访问策略变化，任务会以
非零状态退出并在日志中给出错误。

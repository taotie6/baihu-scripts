# 应用 Manifest 声明式通知配置方案

- 状态：Proposed，已完成两轮子代理评审，结论均为“有条件批准”
- 日期：2026-11-26
- 影响仓库：`baihu-panel`、`baihu-scripts`
- 首个使用方：`qieman-sync`

## 1. 背景

当前白虎应用 Manifest 可以声明环境变量、任务、Cron、运行语言和场景，但不能声明任务通知配置。核心限制如下：

- `internal/services/app/manifest.go` 的 `AppManifest`、`AppTaskItem` 没有通知字段。
- 通知绑定保存在 `notify_bindings` 表，目前只由面板 UI 写入。
- 一个任务当前只能选择一个通知渠道，支持成功、失败、超时三类事件。
- `BindingExtra.CustomVars` 只负责提取模板变量，不是“满足条件才发送”的开关。
- `NotifyFilter` 是全局 silent/custom 过滤器，不适合作为应用级正向门控。
- 应用卸载、任务删除和任务通知 UI 的批量保存会删除任务的**全部**绑定，无法区分手工绑定和应用绑定。

因此，只修改本仓库的 `app.yaml` 不足以实现该能力。必须依次修改 Baihu 面板核心、本仓库 Manifest 构建器，最后再发布使用该协议的应用。

## 2. 目标与非目标

### 目标

1. Manifest 可声明通知槽位、事件、日志策略、发送条件、模板和自定义变量。
2. Manifest 只声明通知意图，不包含实际渠道 ID、Webhook、Token 或其他凭据。
3. 用户在应用安装/配置页面把逻辑槽位映射到已有白虎通知渠道。
4. 映射属于安装实例配置，应用更新、回滚、场景切换和重建后仍保留。
5. 应用管理的绑定必须可查询、可幂等调和，不能覆盖用户手工绑定。
6. 支持任务级正向门控，例如仅当标准化提醒标记命中时发送。
7. 旧应用和旧数据库无需迁移即可继续工作。
8. 新面板能识别通知能力；旧面板无法自我提示的限制必须在发布说明中明确。

### 非目标

- 不在 Manifest 中保存通知渠道配置或渠道凭据。
- 不允许应用静默修改、覆盖或删除用户手工通知绑定。
- 不在 MVP 中支持复杂条件组合、多实例、多槽位多渠道或条件组合逻辑。
- 不替代白虎全局通知过滤规则。

## 3. Manifest Schema v1

新增顶层可选字段 `notifications`，并单独声明通知扩展版本：

```yaml
notifications:
  schema_version: 1

  slots:
    - id: default
      label: 且慢提醒渠道
      description: 用于且慢同步结果与 Token 到期提醒
      required: true

  rules:
    - id: token-expiry
      task_id: check-qieman-token-expiry
      slot: default
      events:
        - task_success
      include_log: false
      variables:
        - qieman_token_notice
      send_when:
        field: log
        regex: '(?m)^\[BHP_VAR\] qieman_token_reminder=1$'
      title_template: 且慢 Token 到期提醒
      content_template: '{{qieman_token_notice}}'
```

### 3.1 槽位 `slots`

| 字段 | 必填 | 语义 |
| --- | --- | --- |
| `id` | 是 | 应用内唯一槽位 ID，只允许 `[A-Za-z0-9_-]` |
| `label` | 是 | 安装页面显示名称 |
| `description` | 否 | 用途说明 |
| `required` | 否 | 是否要求安装时完成渠道映射，默认 `false` |

实际渠道映射只保存在安装实例中：

```go
type AppTaskConfig struct {
    NotificationSchemaVersion int               `json:"notification_schema_version,omitempty"`
    NotificationChannels      map[string]string `json:"notification_channels,omitempty"`
    NotificationPendingSlots  []string          `json:"notification_pending_slots,omitempty"`
}
```

示例：

```json
{
  "notification_schema_version": 1,
  "notification_channels": {
    "default": "ch-existing-channel-id"
  },
  "notification_pending_slots": []
}
```

`required: true` 时，安装/更新若没有有效渠道映射，必须阻断应用配置并提示用户选择，不能静默安装成“看似有提醒、实际不发送”。

### 3.2 规则 `rules`

| 字段 | 必填 | 语义 |
| --- | --- | --- |
| `id` | 是 | 应用内唯一规则 ID，用于稳定更新与清理 |
| `task_id` | 是 | 引用 Manifest 任务 ID，不使用显示名称 |
| `slot` | 是 | 引用已声明槽位 |
| `events` | 是 | `task_success`、`task_failed`、`task_timeout` 的非空子集 |
| `include_log` | 否 | 是否附带日志，默认 `false` |
| `log_limit` | 否 | 日志字符数，默认 `1000`，范围 `100..10000` |
| `send_when` | 否 | 正向发送条件；省略时始终发送 |
| `title_template` | 否 | 规则级标题模板 |
| `content_template` | 否 | 规则级正文模板 |
| `variables` | 否 | 规则预期从标准协议 `[BHP_VAR]` 提供的变量名 |
| `custom_vars` | 否 | 兼容旧脚本的日志正则变量提取规则 |

MVP 不支持规则级 `scenarios`。场景过滤需要通知服务能判断当前应用场景，并需要在场景切换时重新调和绑定；未实现运行时语义前不能只做 YAML 校验。

### 3.3 发送条件

MVP 只支持：

```yaml
send_when:
  field: log
  regex: '(?m)^\[BHP_VAR\] qieman_token_reminder=1$'
```

语义固定为：

- `log` 指任务原始 stdout/stderr，在追加 `[执行日志]` 之前匹配。
- 使用 Go RE2，部署时编译校验。
- 不命中时只跳过当前绑定，不影响同事件的其他绑定。
- 条件规则不改变任务退出码。
- 后续版本再增加 `content`；`all` 明确定义为“日志和正文同时匹配”后才会引入。

## 4. Baihu 面板核心改造

### 4.1 Manifest 解析与校验

在 `internal/services/app/manifest.go` 增加：

- `AppNotifications`
- `AppNotificationSlot`
- `AppNotificationRule`
- `AppNotifyCondition`

在 `AppManifest` 增加 `Notifications *AppNotifications`，并在 `Validate()` 中校验：

- `schema_version == 1`。
- slot/rule ID 唯一且格式合法。
- `task_id` 引用 Manifest 任务 ID。
- `slot` 存在。
- `events` 非空且属于任务事件白名单。
- `send_when.field == "log"`，正则可编译。
- `custom_vars` 名称合法、唯一、不得覆盖系统变量，并限制数量和长度。
- `log_limit` 在允许范围。
- 模板变量只允许内置白名单变量、`variables` 声明的标准协议变量和本规则声明的 `custom_vars`。
- `variables` 声明用于校验 `[BHP_VAR]` 输出，不能替代 `send_when` 发送条件。
- Manifest 中不能出现实际渠道 ID、Webhook、Token 等运行时凭据。

### 4.2 稳定的 Manifest 任务映射

Manifest 的 `task_id` 和运行时数据库任务 ID 不同。当前编排任务按显示名称查找，无法作为通知绑定的稳定引用。

必须在运行时子任务上增加稳定字段，例如：

```go
ManifestTaskID string `json:"manifest_task_id,omitempty" gorm:"size:64;index"`
```

要求：

- 应用编排按 `(owner app instance, manifest_task_id)` 查找和更新子任务。
- `NotifyBinding.DataID` 使用运行时子任务 ID。
- 任务显示名称变化不得生成重复任务或丢失通知绑定。
- 安装、更新、回滚、场景切换、重建统一使用 `manifest task_id -> runtime task ID` 映射。

### 4.3 应用资产持久化

槽位映射写入 `AppTaskConfig.NotificationChannels`，随主任务 `unified_config` 持久化。

`saveMasterAppTask()` 更新应用时必须显式继承：

- `NotificationSchemaVersion`
- `NotificationChannels`
- `NotificationPendingSlots`

所有 Apply 入口都必须透传这些值：

- 安装/部署：`app_controller.go`
- 更新：`update_service.go` 的 `assembleUpdateApplyOptions()`
- 回滚：`update_service.go`
- 场景切换：`app_service.go` 的 `SwitchScenario()`
- 重建：`app_controller.go`
- 应用市场安装：`app_service.go`

### 4.4 绑定所有权

不能只把所有权写进不透明的 `BindingExtra`。给 `NotifyBinding` 增加可查询字段：

```go
type NotifyBinding struct {
    ID       string
    Type     string
    Event    string
    WayID    string
    DataID   string
    Extra    BigText

    OwnerType       string // "" / manual / app
    OwnerAppID      string // Manifest ID
    OwnerInstanceID string // 主应用运行时 task ID
    OwnerRuleID     string // Manifest rule ID
}
```

迁移规则：

- 旧数据全部视为 `manual`。
- 唯一性至少覆盖 `DataID + Event + OwnerInstanceID + OwnerRuleID`。
- 应用更新只处理 `OwnerType=app AND OwnerInstanceID=当前应用实例`。
- 手工任务通知 UI 的批量保存只替换 `OwnerType=manual`。
- 应用卸载只删除对应 `OwnerInstanceID` 的应用绑定；如果子任务本身被删除，则其所有绑定随任务删除，避免死引用。

`BindingExtra` 只保存运行时策略：

```go
type BindingExtra struct {
    EnableLog       bool
    LogLimit        int
    CustomVars      []CustomVarRule
    SendWhen        *AppNotifyCondition
    TitleTemplate   string
    ContentTemplate string
}
```

必须修改所有可能删除绑定的路径：

- `NotificationService.BatchSaveBindings()`
- `TaskNotificationConfig.saveConfig()`
- `TaskService.DeleteTask()` 和批量删除
- 应用更新、回滚、卸载和重建

### 4.5 应用部署生命周期

在 `orchestrateTasks()` 完成后新增通知调和阶段，因为只有此时才能得到运行时 task ID。

`ApplyOptions` 增加：

```go
NotificationChannels         map[string]string
ReconcileNotifications       bool
OverwriteOwnedNotifications  bool
```

`ApplyResult` 增加：

- `CreatedNotificationBindings`
- `UpdatedNotificationBindings`
- `RemovedNotificationBindings`
- `PendingNotificationSlots`

调和算法：

1. 按 Manifest task ID 解析运行时 task ID。
2. 根据槽位映射生成应用绑定。
3. 按 `OwnerInstanceID + OwnerRuleID + Event` 幂等更新。
4. 删除当前 Manifest 中已不存在的旧应用绑定。
5. 保留所有手工绑定。
6. 渠道缺失时把槽位加入 pending，不自动改用其他渠道。
7. 调和服务失败时，应用状态不能显示为“通知配置成功”；应返回明确 warning 或部署失败。

### 4.6 通知发送执行顺序

必须兼容现有全局 `NotifyFilter` 语义，同时增加 binding 级门控：

1. 解析全局基础事件信息及原始/脱敏日志。
2. 提取标准协议变量（`[BHP_VAR]`、`[BHP_JSON]` 等）和规则声明的正则变量。
3. 按现有语义执行一次全局 `NotifyFilter`：
   - `silent` 拦截整个事件并终止；
   - `custom` 修改全局标题/正文，并标记为全局覆盖。
4. 对每个 binding 独立提取 `custom_vars`，防止变量跨规则泄漏。
5. 按 `send_when` 匹配原始日志；不命中只跳过当前 binding。
6. 如全局 `custom` 未覆盖，渲染 binding 级标题/正文模板。
7. 如启用 `include_log`，截断并追加日志。
8. 发送到该 binding 的渠道。

优先级必须明确：

- 未设置 `send_when` 时保持官网描述的原行为：每次任务事件都发送。
- 全局 `NotifyFilter=silent` 仍拦截整个事件，不改成逐 binding。
- 全局 `NotifyFilter=custom` 优先于 binding 模板，保持现有全局覆盖能力。
- `send_when` 在追加 `[执行日志]` 前判断，且 `include_log=false` 不影响门控读取日志。
- 标准协议变量用于模板，`send_when` 才是发送条件。
- 每个 binding 的变量单独作用域。
- 通知发送失败只记录日志，不改变任务退出码。

当前官网写有 `{{log}}`，但任务事件 payload 实际使用 `output`。实现模板白名单前必须二选一：增加 `payload["log"] = rawOutput`，或从官网与校验器中移除 `{{log}}`。

### 4.7 Web/API/UI

需要同步扩展：

- `web/src/api/index.ts`：Manifest 通知结构、Apply 请求渠道映射、`NotifyBinding` 新字段。
- `ApplyDialog.vue`：安装/更新时显示槽位与渠道选择；不能再把 Manifest ID 当作运行时 task ID。
- `TaskNotificationConfig.vue`：
  - 只编辑 `OwnerType=manual` 的绑定。
  - 应用管理的绑定显示为只读，并标明所属应用和规则。
  - 保存时不得删除应用绑定。
  - 一个任务存在多个规则时不能继续用 `taskBindings[0]` 推导全部配置。

服务端必须校验请求中的渠道映射：

- slot ID 属于当前 Manifest。
- channel 存在且已启用。
- 只能绑定当前用户可用的通知渠道。

### 4.8 渠道删除与禁用

`DeleteChannel()` 不能静默删除应用绑定后留下无效的槽位映射。

推荐策略：

- 如果渠道被应用槽位引用，删除前提示并列出引用应用。
- 用户确认删除时保留槽位映射，但标记 `missing_channel` / pending。
- 应用配置页显示待修复状态。
- 更新应用时不得自动切换到其他渠道。

### 4.9 能力协商

增加以下任一机制：

- `notifications.schema_version`
- Manifest 顶层 `features: ["notifications-v1"]`
- 或 `min_panel_version`

要求：

- 新面板识别并执行通知调和，并在能力不足时明确提示。
- 旧面板解析器会忽略未知字段，无法通过 Manifest 单方面让它显示警告；因此不能承诺旧面板会主动报错。
- 发布说明必须明确：通知 Manifest 要求支持该能力的新面板。
- 发布顺序必须是：先发布 Baihu 核心支持，再发布带 `notifications` 的应用版本。
- 若维护者要求旧面板硬失败，需要提升 Manifest `spec_version` 并让旧面板拒绝未知版本；仅新增可选字段无法做到。

### 4.10 为什么不使用内置通知 API 作为长期方案

官网还提供 `baihu.notify()` / `/api/v1/notify/send` 路径，可以作为 qieman-sync 的临时局部 fallback，但不适合作为 Manifest 通知协议：

- `BHPKG_NOTIFY_TOKEN` 是全局发送凭据，不只是单渠道凭据，必须作为机密变量保存。
- 直接 API 不经过任务绑定、全局 `NotifyFilter`、统一模板和 `send_when`。
- 容易与任务成功通知重复发送。
- 会让每个应用重复实现渠道选择、重试和脱敏逻辑。
- 当前官网 HTTP 示例与实现存在 `format` 位置差异，应优先使用 `baihu.notify()` 封装。

若短期只解决 qieman 提醒，可使用该路径作为明确的临时方案；长期应使用本 Manifest 协议。

## 5. 本仓库改造

### 5.1 `build-all.py`

- 将 `notifications` 加入 `INDEX_KEYS`，写入 `apps.json`。
- 增加 schema_version、slot/rule 引用、事件、正则、任务 ID 等校验。
- 保持未知字段兼容，但通知字段主动严格校验。
- 确定性构建结果不变。

### 5.2 `qieman-sync/app.yaml`

```yaml
notifications:
  schema_version: 1
  slots:
    - id: default
      label: 且慢提醒渠道
      required: true
  rules:
    - id: token-expiry
      task_id: check-qieman-token-expiry
      slot: default
      events: [task_success]
      variables:
        - qieman_token_notice
      send_when:
        field: log
        regex: '(?m)^\[BHP_VAR\] qieman_token_reminder=1$'
      title_template: 且慢 Token 到期提醒
      content_template: '{{qieman_token_notice}}'
```

脚本只在到期前第 7/3 天输出：

```text
[BHP_VAR] qieman_token_reminder=1
[BHP_VAR] qieman_token_notice=且慢访问令牌将在 3 天后到期
```

普通日期不得输出 `qieman_token_reminder=1`。今天到期、已过期、Token 格式异常需要请求推送时，必须使用独立标记和独立规则，不能复用 7/3 天提醒规则。脚本继续采用白虎标准变量协议，不直接调用通知 API。

## 6. 生命周期语义

### 安装

- 必选槽位未映射：拒绝完成通知配置。
- 任务创建完成后才创建应用绑定。
- 绑定失败必须显式报告。

### 更新

- 保留已有槽位映射。
- 只调和当前应用实例拥有的绑定。
- 规则新增、修改、删除均幂等处理。
- 手工绑定不变。

### 回滚

- 按旧 Manifest 重新调和应用绑定。
- 槽位到实际渠道的映射属于实例配置，不随 Manifest 回滚。
- 渠道不可用时进入 pending，不自动替换。

### 场景切换和重建

- 当前 MVP 不使用规则级 `scenarios`。
- 所有 Apply 入口都执行同一次通知调和，避免切换场景或重建后规则丢失。

### 卸载

- 应用管理绑定按 `OwnerInstanceID` 清理。
- 被删除子任务上的手工绑定随任务删除，避免死引用。
- 保留其他任务上的手工绑定。

## 7. 安全要求

1. Manifest 不保存实际渠道 ID 和渠道凭据。
2. 渠道必须由已登录用户在安装/更新时选择。
3. 正则使用 Go RE2，并在部署前编译校验。
4. 模板使用变量白名单，禁止执行代码或读取环境变量。
5. 日志和通知继续经过白虎凭据脱敏。
6. 通知失败不改变任务退出码。
7. `send_when` 不匹配时不能发送仅含日志的通知。

## 8. 测试计划

### Manifest 与校验

- 无 `notifications` 的旧 Manifest。
- 空 slots/rules、重复 ID、非法 ID。
- 不存在的 task/slot。
- 非法事件、非法 schema version、非法 `send_when`。
- 非法、超长、重复 custom var。
- 模板引用未知变量。
- Manifest 中出现疑似渠道凭据。

### 应用生命周期

- 必选槽位未映射、非必选槽位跳过。
- 首次安装选择渠道。
- 更新后映射保留。
- 规则和槽位新增、删除、修改。
- 任务重命名、任务删除。
- 手工绑定与应用绑定共存。
- 应用更新不修改手工绑定。
- 回滚恢复旧应用规则并保留渠道映射。
- 卸载只清理正确范围的绑定。
- 渠道删除/禁用进入 pending。
- `overwrite_task=false`、场景切换、重建。
- 旧数据库迁移后绑定均为 manual。

### 通知执行

- `[BHP_VAR] qieman_token_reminder=1` 仅在第 7/3 天发送，普通日期不发送。
- 今天到期、已过期、格式异常不会误触发 7/3 天规则。
- `[BHP_VAR]` 变量能被模板使用，且未在 `variables` 中声明的变量被校验拒绝。
- 空日志、ANSI、多行、Unicode 日志。
- 一个 binding 不匹配不影响其他 binding。
- `include_log`、`log_limit`。
- binding 模板与全局模板优先级。
- 全局 `NotifyFilter=silent/custom`。
- custom vars 不跨 binding 泄漏。
- 通知失败不影响任务退出码。

### 兼容组合

1. 旧面板 + 旧 Manifest。
2. 旧面板 + 新 Manifest：记录已知限制，不允许宣称通知已生效。
3. 新面板 + 旧 Manifest：不破坏手工绑定。
4. 新面板 + 新 Manifest：完整生效。
5. 旧数据库升级、备份恢复。
6. 同一渠道被手工和应用绑定同时使用。
7. 同一任务有多个规则和事件。
8. 应用更新/卸载与通知发送并发。

## 9. MVP 与阶段拆分

### MVP

1. 一个应用实例、一个槽位。
2. 一个任务规则，仅 `task_success`。
3. `send_when.field` 仅支持 `log`。
4. 支持规则级 `title_template/content_template/variables/log_limit`，并兼容 `custom_vars`。
5. `NotifyBinding` 增加显式 owner 字段。
6. 槽位映射保存到 `AppTaskConfig`。
7. 安装、更新、回滚、卸载、重建共用通知调和函数。
8. 增加 Manifest 能力协商。
9. 完成旧数据迁移和手工绑定保护。

### 后续阶段

- 多槽位、多规则、多渠道。
- `send_when.field=content/all`。
- 场景级规则启停。
- 复杂条件组合。
- 多应用实例。
- 应用通知审计与历史版本。
- 将通知 Manifest 抽象为可复用协议模块。

## 10. 验收标准

- 安装 `qieman-sync` 时可以选择通知渠道。
- 必选渠道缺失时不会静默完成。
- 更新、回滚、重建后渠道映射仍存在。
- 仅第 7/3 天输出提醒标记时才发送。
- 普通日期不发送。
- 应用规则与手工规则互不覆盖。
- 卸载后无死绑定或误删无关绑定。
- 新面板正确检查通知能力，旧面板限制在发布说明中明确。
- 清单、目录和日志中无通知凭据。

## 11. 子代理评审结论

独立评审认为方案方向正确，两轮结论均为**有条件批准**。已采纳的第一轮 P0 修改：

- 增加稳定 `ManifestTaskID`、运行时 task ID 映射。
- 将槽位映射落到 `AppTaskConfig.NotificationChannels`。
- 给 `NotifyBinding` 增加可查询 owner 字段并定义迁移。
- 修改任务通知 UI 和批量保存逻辑，解决应用/手工绑定冲突。
- 明确逐 binding 的执行顺序、custom var 隔离和模板优先级。
- MVP 删除未实现的场景级规则，仅支持 `send_when.field=log`。
- 明确渠道删除、必选槽位、卸载和 pending 状态语义。
- 增加 Manifest 能力协商和兼容性测试。
- 明确所有 Apply 入口和旧数据迁移。

第二轮基于官方在线通知文档复审后，又确认并已采纳：

- 现有任务绑定每次事件都会发送；自定义变量只负责提取，不能实现严格 7/3 天门控。
- 全局 `NotifyFilter` 只能作为脆弱的全局黑名单 workaround，不能作为应用级条件。
- qieman 应使用 `[BHP_VAR]` 标准协议输出提醒文本，同时保留 `send_when`。
- 7/3 天提醒、今天到期、已过期和格式异常必须拆分语义，不能共用一个 `=1` 标记。
- Manifest 增加 `variables` 声明，允许校验 `[BHP_VAR]` 提供的模板变量。
- 全局 `NotifyFilter` 保持事件级原有语义，不做破坏性改为逐 binding。
- `{{log}}` 文档与实现的 `output` 字段差异必须在实现前解决。
- qieman README 中“日志变量正则发送条件”的现有表述需要修正，因为它不是发送门控。
- 旧面板会忽略未知字段，无法仅靠 Manifest 让它主动提示能力不足；该限制已写入方案。

进入实现前仍需 Baihu 维护者确认：

1. 是否接受给任务增加 `ManifestTaskID`、给 `notify_bindings` 增加 owner 字段的数据库迁移。
2. 是否接受规则级 `title_template/content_template/variables` 契约。
3. 能力协商采用 `notifications.schema_version`、`features` 还是 `min_panel_version`。
4. 是否接受 binding 级 `send_when`，并保持全局 `NotifyFilter` 继续在 binding 循环前执行。
5. 是否为 `{{log}}` 增加正式 payload 映射，还是修正官方文档并禁止该变量。

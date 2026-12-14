# 且慢小组帖子归档

白虎面板应用：每天 `21:30` 抓取且慢小组（`QIEMAN_GROUPS` 可配置多个，默认
43 长赢同路人）的帖子和评论，双通道持久化——本地 Markdown（默认开启）与
飞书知识库文档（配置机密变量后开启），可同时启用。日志末行输出
`NOTIFY_POSTS` 标记，由 Manifest 声明式通知的日志条件规则实现“有新帖才
通知”。

且慢小组接口为公开接口（X-sign 签名即可），无需任何登录凭据。

## 安装

在白虎面板中导入远程 Manifest：

```text
https://raw.githubusercontent.com/taotie6/baihu-scripts/main/apps/qieman-group-sync/app.yaml
```

默认每天 `21:30` 执行（含周末，帖子多发于晚间），最多随机延迟 5 分钟。
无需任何必填变量即可按文件通道运行。

## 小组配置

- `QIEMAN_GROUPS`：逗号分隔的 `小组ID:名称`，默认 `43:长赢同路人`。
- `QIEMAN_TIMEZONE`：普通变量，默认 `Asia/Shanghai`，用于帖子时间与归档日期。

```text
QIEMAN_GROUPS=43:长赢同路人,58:其他小组
```

- 小组 ID 是小组页面地址 `qieman.com/content/group-detail/43` 中的数字；
  名称用于日志和飞书目录。格式非法（非数字 ID、缺名称、重复 ID）时任务
  直接报错退出。
- 多小组完全隔离：文件通道各写 `qieman_posts_<小组ID>` 子目录，飞书索引
  按小组独立文件（`feishu_index_<小组ID>.json`），互不干扰。
- `QIEMAN_CONCURRENCY` 是数字变量，控制同时抓取的帖子数量，默认 `4`，范围 `1-16`；
  也可临时使用 `--concurrency N`。文件和飞书写入仍在主线程顺序执行，避免
  索引与目录创建竞争。
- `--limit N` 对每个小组分别生效，全量回填时逐小组分批。
- `--groups "43:A,58:B"` 参数可临时覆盖变量。

## 持久化通道

### 文件通道（默认开启）

- 各小组输出到 `qieman_posts_<小组ID>/{帖子ID}_{作者}_{标题}.md`，含 front
  matter、正文（图片保位）与全部评论/回复。
- 增量：已有帖子 ID 的文件不再重写；旧帖的新评论不回填（与原版脚本一致）。
- 建议将 `QIEMAN_POSTS_DIR` 指向面板宿主机的持久目录；归档丢失后一次
  运行即可自动全量重建。
- `QIEMAN_SAVE_FILES` 是布尔变量，关闭后可进入纯飞书模式。

### 飞书知识库文档通道（配置机密后开启）

同时配置以下三个变量才会启用；全留空跳过，部分配置会报错拒绝模糊执行：

- `FEISHU_APP_ID`（普通变量：飞书应用标识，不是密钥）
- `FEISHU_APP_SECRET`（机密变量）
- `FEISHU_DOC_TOKEN`（机密变量，推荐新增）：指向**文档归档根节点**，例如
  `feishu.cn/wiki/wikcnXXXX` 中的 `wikcnXXXX`。配置后优先于
  `FEISHU_TABLE_TOKEN` 使用，适合把归档树放在 qieman-sync 表格节点的上一层。
- `FEISHU_TABLE_TOKEN`（机密变量）：可选兼容变量；未配置
  `FEISHU_DOC_TOKEN` 时沿用 `qieman-sync` 同名变量。解析顺序：

  1. `FEISHU_DOC_TOKEN` 是**知识库节点 token** → 归档树建在该节点下；
  2. `FEISHU_TABLE_TOKEN` 是**知识库节点 token**（`feishu.cn/wiki/wikcnXXXX`
     中的 `wikcnXXXX`）→ 归档树建在该节点下；
  3. 值是**知识库空间 ID**（`feishu.cn/wiki/space/?spaceId=...` 中的数字串）
     → 归档树建在空间顶层；
  4. 都不是（例如 qieman-sync 填的多维表格 `app_token`）→ 自动选择机器人
     **唯一可见**的知识库空间建树；可见空间多于一个时报错并列出空间名，
     此时改用 `FEISHU_DOC_TOKEN` 指向根节点，或填知识库空间 ID。

  若检测到同名记录被白虎用 `&` 拼接，脚本会停止执行并提示清理，不会猜测或合并。

归档目录以**知识库节点树**组织（不再使用云空间文件夹；目录树中的分类层
是普通空文档节点）：

```text
投资文章/                     ← FEISHU_DOC_TOKEN 优先指向的节点（或空间顶层）
└── 且慢小组/                 ← QIEMAN_FEISHU_CATEGORY，可改名
    └── {小组名}/             ← 各小组独立节点
        └── {博主名}/
            └── {日期时间}-{标题}   ← 一帖一篇文档，如 2026-10-23 14.48-发车说明
```

- 文档内容与 Markdown 文件同源：作者+日期标题、原文链接、正文（图片默认
  真实上传为图片块，`QIEMAN_FEISHU_UPLOAD_IMAGES=false` 降级为链接）、
  评论列表（楼中楼用 `↳ A > B：` 前缀保留层级）。
- `QIEMAN_FEISHU_TEXT_LIMIT` 是数字变量，默认 `9000`，控制单个飞书文本块的最大字符数。
- `QIEMAN_FEISHU_UPLOAD_IMAGES` 是布尔变量，默认开启；关闭后图片降级为文本链接。
- 文档创建后只写不改；每帖写完才登记本地索引（`feishu_index_<小组ID>.json`），
  中断重跑自动补缺不重复。
- 增量：稳态无新帖时飞书零调用；索引丢失时自动扫描知识库节点按文档名
  （确定性命名）重建，也可手动 `--rebuild-feishu-index`。

### 飞书应用前置条件

- 自建应用开通「知识库」读写权限（知识空间节点创建/编辑、文档读写、
  上传多媒体文件）并发布版本。
- 把应用机器人添加为目标知识库的**可编辑协作者**，否则无法在其下
  创建节点和文档。

## 白虎通知配置

任务日志末行稳定输出标记：

```text
NOTIFY_POSTS=1 新帖 2 篇：ETF拯救世界《...》；...   ← 有新帖
NOTIFY_POSTS=0 今日无新帖                            ← 无新帖
```

应用通过 Manifest 声明通知规则。安装或更新时，请在应用配置页为必填的
`default` 槽位选择通知渠道。成功规则仅在日志匹配 `NOTIFY_POSTS=1` 时发送，
正文使用 `{{summary}}`；输出 `NOTIFY_POSTS=0` 时不会发送提醒。列表抓取失败、
全部通道写入失败或任务超时时，独立规则会发送通知并附带尾部任务日志。

## 调试与本地检查

```bash
# 只看流程，处理最新 2 篇待归档帖子，输出到临时目录
python apps/qieman-group-sync/main/fetch_group_posts.py \
  --posts-dir /tmp/qieman_posts_43 --limit 2

# 首次全量回填建议分批
python apps/qieman-group-sync/main/fetch_group_posts.py --limit 50

# 强制从飞书知识库重建本地索引（修复用）
python apps/qieman-group-sync/main/fetch_group_posts.py --rebuild-feishu-index
```

`--full` 仅对文件通道全量重写；飞书文档只增不改，不受影响。
`--json` 逐帖输出处理数据。若且慢接口开始要求登录（HTTP 401/403），
配置 `QIEMAN_BEARER_TOKEN` 机密变量（浏览器请求头中的 Bearer Token）。

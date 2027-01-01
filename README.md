# Watchtower

> **已并入 `my-cron`**：定时检查由 `yehuoshun/my-cron` 的 `watchtower` 任务接管，本仓库不再启用 CI 定时任务，也**不要重复并入**。并入记录见 `my-cron` 仓库 `docs/watchtower.md`。

每天北京时间 **10:00** 检查一次指定网页，**页面内容有变化就发钉钉机器人消息**。

- 纯 GitHub Actions 运行，不需要服务器
- 监控目标集中在 `targets.json`，当前已配置：API搜公益站点列表（`https://apisou.com/?type=%E5%85%AC%E7%9B%8A&sort=new`）
- 只提取页面站点列表区域（`section.board`），顶部统计、导航、页脚变化不会误报
- 首次检查只记录基线不通知；之后发现变化时，把变化差异（diff）发到钉钉
- 钉钉发送失败时状态不回写，下一轮会自动重试；通知保证不丢

## 一次性配置

1. **钉钉机器人**：打开钉钉群 → 群设置 → 智能群助手 → 添加机器人 → 自定义。
   - 安全设置选「自定义关键词」，关键词填：`监控更新`（本程序发出的所有消息都包含这个词）
   - 或者选「加签」并保存密钥
   - 复制 Webhook 地址（`https://oapi.dingtalk.com/robot/send?access_token=...`）
2. **GitHub Secrets**：仓库 Settings → Secrets and variables → Actions → New repository secret
   - `DINGTALK_WEBHOOK`（必填）：钉钉机器人 Webhook 地址
   - `DINGTALK_SECRET`（选填）：如果机器人用「加签」才需要
3. **首次运行**：Actions → Watchtower 监控 → Run workflow（或推送 main 后自动触发）。
   - 第一次只记录基线，不会发消息；以后内容变化才会发。

## 查看监控状态

`state/state.json` 保存每个目标的最近快照（截断后）与上次变化时间，每轮有变化时由工作流自动提交回 `main`。

## 本地运行

```bash
python -m pip install -r requirements.txt
python -m monitor validate
python -m monitor check --dry-run    # 只抓取并比较，不通知、不写状态
```

配置好通知后本地完整跑一次：

```powershell
$env:DINGTALK_WEBHOOK = "https://oapi.dingtalk.com/robot/send?access_token=..."
$env:DINGTALK_SECRET  = "SEC..."   # 加签时填
python -m monitor check
```

运行测试（不联网）：

```bash
python -m unittest discover -s tests -v
```

## 修改监控目标

编辑 `targets.json`：

```json
{
  "targets": [
    {
      "id": "apisou-gongyi",
      "name": "API搜 · 公益站点（最新）",
      "type": "html",
      "url": "https://apisou.com/?type=%E5%85%AC%E7%9B%8A&sort=new",
      "selector": "section.board",
      "enabled": true
    }
  ]
}
```

| 字段 | 说明 |
|---|---|
| `id` | 唯一标识（字母/数字/`_`/`-`） |
| `name` | 通知里显示的标题 |
| `url` | 要监控的网页地址 |
| `selector` | CSS 选择器，只监控页面这一块；不写则取整个 `<body>` |
| `enabled` | 是否启用，默认 `true` |
| `headers` | 可选，请求头；值里可用 `${ENV_NAME}` 引用环境变量 |
| `ignore_patterns` | 可选，正则数组，比较前删掉匹配片段（用于忽略时间戳等） |

## 目录结构

```
watchtower/
├── monitor/
│   ├── __main__.py    # 命令行：validate / check
│   ├── checkers.py    # 抓网页、提取正文、生成差异
│   ├── config.py      # 校验 targets.json
│   ├── engine.py      # 巡检编排
│   ├── fetch.py       # HTTP 请求（超时、大小上限、gzip）
│   ├── notify.py      # 钉钉机器人通知（关键词 / 加签）
│   └── state.py       # 状态读写
├── state/state.json   # 监控状态
├── targets.json       # 监控目标
├── tests/             # 单元测试
└── .github/workflows/monitor.yml
```

## 说明

- 定时任务由 GitHub Actions 调度，实际触发时间可能有几分钟延迟。
- 首次检查只记录基线不通知；新增目标同理。
- 页面上限 3 MB、超时 30 秒；快照最多保留 12000 字符，差异最多显示 80 行。
- 仓库里不含任何密钥，只通过 GitHub Secrets 传入。

## License

[MIT](LICENSE)

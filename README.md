# cnBeta 去重聚合（官网 RSS）

从 cnBeta 官网 RSS（`https://rss.cnbeta.com.tw/`）抓最新文章，按原文地址去重后推到你 Telegram 私聊。
**部署后不在你电脑上跑，不消耗任何 token，每 5 分钟自动汇总一次。**

> 2026-12-20：上游 cnBeta Telegram 频道把全部文章链接错配成 `/articles/soft/…`，
> 该路径现在直接 404，导致点不开也生成不了 Instant View。已改为直接抓官网 RSS，
> 使用 RSS `<link>` 的正确栏目地址（tech / game / science / movie）；卡片不再显示「分类：」行。

> 链路：Cloudflare Worker（cron `*/5`，秒级准时）→ `workflow_dispatch` → GitHub Actions
> 抓取去重推送。Actions 自带的 schedule 会被节流成几小时一次，只留作兜底。
>
> **仓库必须保持 Public**：私有仓库的 Actions 按分钟计费，`*/5` 会在 7 天内烧光额度。
> 详见「触发频率」。

---

## 它做什么

```
https://rss.cnbeta.com.tw/ → 解析 title/link/description/pubDate
        → 按原文地址归组 → 与历史比对 → 完整卡片 → 你的私聊
```

### 数据源：官网 RSS（默认）

- URL：`https://rss.cnbeta.com.tw/`（官网首页「订阅资讯」/RSS 链接）
- 最新 150 条，覆盖约 43 小时（`max_age_hours=36` 足够覆盖）
- `<link>` 是官网正确栏目地址（`/articles/tech|game|science|movie/…`），不是上游频道的 `/soft/`
- `<description>` 提供摘要；配图由 Telegram 抓原文页 `og:image` 生成
- 不再按 5 个 Telegram 频道抓取，也不再推断「精选/技术/商业/娱乐/八卦」分类

> 历史模式 `source: "channels"` 仍保留在代码中（`collect_channels`），但上游链接已坏，默认不再使用。
> 2026-11-04 的历史数据（100 条、85 篇、15% 重复）仍可作为去重测试样本。

---

## 去重怎么做的

三层，从硬到软：

1. **原文地址（主键）**——RSS 的 `<link>` 是官网正确栏目地址；归一化忽略协议/主机名
   （`cnbeta.com` / `cnbeta.com.tw` / `m.` / `www.`）、查询串和末尾斜杠。
2. **文章 ID（二级键）**——同一篇文章换栏目路径后地址不同，但数字 ID 相同
   （历史 `/articles/soft/…` 与正确栏目路径也共用同一 ID）；额外用文章 ID 判重。
3. **标题指纹（兜底）**——地址缺失或换域名时用；只在 **6 小时**窗口内生效，
   防止把「同名不同文」（系列报道）误杀。
4. **同轮归组**——RSS 若出现同地址/同 ID 的重复条目，先合并再决定发不发；
   代表条目取摘要最长的那条。

状态存 `output/state.json`，由工作流提交回仓库；只保留 7 天、上限 4000 条。

### 历史频道模式实测（2026-11-04 抓的 5 个页面）

| 指标 | 数值 |
|---|---|
| 抓到帖子 | 100 条（每频道 20 条） |
| 唯一文章 | 85 篇 |
| 合并掉重复 | 15 条（15%） |
| 跨频道重复篇数 | 13 篇，最多同时出现在 3 个频道 |
| 预估日更 | 约 80 篇（合并后） |
| 各频道日更 | tech 42 / business 21 / buzz 19 / 精选 10 / media 4 |

> 注意：`cnbeta_com` 不是其余四个的超集，只是「精选」子集。五个频道**各有独家**，
> 所以要做并集，不能只跟总频道。

---

## 触发频率：Worker 定时器 + 5 分钟节奏

Actions 的 `schedule` 只是「请求」而不是「定时器」。同账号下另一个仓库（同样写 `*/5`）
最近 60 次定时运行的真实间隔：

| 指标 | 实测值 |
|---|---|
| 间隔中位数 | **4.7 小时** |
| 最短 / 最长 | 1.9 小时 / 10.3 小时 |
| 换算 | 约 **5 次/天**，而非理论上的 288 次 |

**解决办法**：`cloudflare-cron/` 里的 Worker 用 Cloudflare 的 cron 准确地调
`workflow_dispatch`（秒级准时），Python 逻辑一行不用改，Worker 只负责「戳一下」。
Actions 里的 `schedule` 保留每天三场作为兜底：Worker 万一挂了，还能收到三次。

> **前提：仓库必须是 Public。** 公开仓库的 Actions 不计分钟；一旦改成 Private，
> 规则立刻变化——按分钟计费，且**每个 job 不足 1 分钟也按 1 分钟算**：

| 频率 | 每天次数 | 每月计费 | 私有仓库下的结果 |
|---|---|---|---|
| `*/5` | 288 | 8,640 分钟 | ❌ 约 7 天耗尽 2,000 分钟免费额度，随后**工作流停摆** |
| `*/15` | 96 | 2,880 分钟 | ❌ 仍超额度 |
| `*/30` | 48 | 1,440 分钟 | ✅ 留 23% 余量 |

额度耗尽且 spending limit 为 $0（默认）时，工作流是**直接不跑**，不是变慢。
所以如果哪天要把仓库转 Private，必须先把 Worker 的 cron 降到 `*/30`。

> `max_push_per_run` 默认 **1**（2026-12-21 从 60 降到 2，再降到 1）：调度 5 分钟一轮，所以发布间隔约 **5 分钟一条**。
> cnBeta 会在几分钟内连续发十几篇（如 07:32–07:37 发 13 篇）；13 篇会摊到 65 分钟，减少 Telegram 预览限流。
> `max_age_hours: 36` 不变。批次抬头（“上午场 · N 条”）已在 2026-12-21 删除。

### 部署 Worker

**已上线**：`cnbeta-dedupe-cron`，cron `*/5`。

首次部署用的是 Cloudflare REST API（`PUT /workers/scripts/{name}` + `/schedules` + `/secrets`），
因为 wrangler 3/4 在当前环境都报错。以后改 `worker.js` 只需重新 PUT 上传，不需要动 cron 和 secret。

命令行方式（供参考）：

```bash
cd cloudflare-cron
npx wrangler login                 # 浏览器授权
npx wrangler deploy
npx wrangler secret put GH_TOKEN
```

`GH_TOKEN` 是 fine-grained PAT，只需对 `cnbeta-tg-channel-dedupe` 一个仓库的
**Actions: Read and write**；建议 90 天有效期。

> **两个坑**：
> 1. 本地代理会缓存 `api.cloudflare.com` 的 GET 响应，表现为「写入成功但读不到」，
>    调用 API 时加 `--noproxy '*'` 直连。
> 2. `*.workers.dev` 在国内直连不通（同账号另一个 Worker 也一样），但 cron 是 Cloudflare
>    内部触发，**不影响**；要用 `?key=TRIGGER_KEY` 手动触发请走代理。

---

## 卡片样式

正文只有一行粗体标题链接（**2026-12-20 起不再显示「分类：」行**），**下面的图、标题、描述全部由 Telegram 的链接预览生成**。

```
标题链接 → https://telegra.ph/...（Telegraph 镜像页，带正文 + 图）
┌──────────────────────────────────┐
│ [文章配图 + 标题 + 摘要]            │   ← Telegraph 页面自动预览
│ 即时预览                           │   ← Instant View
└──────────────────────────────────┘
[ 阅读原文（cnBeta） ]                ← inline 按钮，链接 cnbeta 原文
```

2026-12-21 起：**标题链 Telegraph 镜像页，原文放 inline 按钮**。Telegram 给 cnbeta
原链接不出任何基础预览，但 Telegraph 页面能正常自动预览 + Instant View（6705/6707 实测）。
消息里**不传 `link_preview_options`**——实测 `sendMessage` 返回没有 `web_page` 也不代表
没有预览，不能再拿它判断/删消息重试。
Telegraph 页面由 `telegraph.py` 抓文章 `div#artibody` 生成（段落 + 图片 + 原文链接）。
镜像失败时退回原文链接发送（至少不丢消息）。

---

## 部署

### 第 1 步：建一个空仓库

GitHub 上新建，**不要勾 README / .gitignore / license**，名字随意（如 `cnbeta-dedupe`）。

### 第 2 步：配置

```bash
cp config.example.json config.json
python tools/setup_bot.py <BOT_TOKEN> <你的数字ID>
```

**用独立的 bot，不要和其他订阅共用一个**——私聊是一条时间线，共用会把不同内容混在一起。
脚本会依次校验 token、验证能否私聊（没点 START 会 403）、写回 `config.json`。

### 第 3 步：推送

```bash
python tools/deploy.py https://github.com/<用户名>/cnbeta-dedupe.git
```

脚本会校验 `config.json` 已被忽略、提交、走代理推送，最后把要填的 Secrets 打印出来。

### 第 4 步：填两个 Secrets

仓库 → Settings → Secrets and variables → Actions → New repository secret：

| 名称 | 值 |
|---|---|
| `TG_BOT_TOKEN` | 第 2 步的 bot_token |
| `TG_CHAT_ID` | 第 2 步的 chat_id |

然后 Actions 标签页 → `cnbeta-dedupe` → Run workflow 手动跑一次。

> **首次运行只建立基线，不补发历史**；RSS 当前 150 条，首次会建立约 150 篇基线。
> 日志里出现 `[冷启动] 建立基线 … 篇，未推送` 就是正常。

---

## 本地调试

```bash
# 回归测试（解析 / RSS / 归一化 / 归组 / 跨轮去重，39 项）
python tests/test_dedupe.py

# notifier 回归（Telegraph 标题链接 + 原文按钮，16 项，离线）
python tests/test_notifier.py

# Telegraph 正文转换回归（12 项，离线）
python tests/test_telegraph.py

# 主流程回归（冷启动 / 切换数据源基线 / 批次 / 上限 / 全失败报错，16 项，离线跑）
# 注意：fixtures 超过 36h 时默认会触发过期保护，需用 RUNBOOK 的冻结时钟方式
python tests/test_flow.py

# 只看判定，不发消息
python src/service.py --dry-run

# 配置新 bot（校验 token、验证能否私聊、写回 config.json）
python tools/setup_bot.py <BOT_TOKEN> <你的数字ID>

# 发 3 条样卡到私聊（不动去重状态，改样式后用它验收）
python tools/preview.py 3

# 只打印卡片不发送
python tools/preview.py 3 --no-send

# 检查 bot token
python src/service.py --check
```

本地跑要开代理（`config.json` 的 `proxy`）；云端直连即可，无需代理。

---

## 配置项

| 字段 | 默认 | 说明 |
|---|---|---|
| `bot_token` | — | BotFather 给的 token |
| `chat_id` | — | 接收私聊的数字 ID |
| `proxy` | — | 本地代理，云端留空 |
| `source` | `rss` | `rss`=官网 RSS（默认）；`channels`=历史 Telegram 频道模式（链接已坏，仅回退/对照） |
| `pages` | 1 | 仅 `source=channels` 时每频道抓几页 |
| `max_push_per_run` | 1 | 单轮最多推几条，超出留下轮（每 5 分钟约 1 条，减少 Telegram 预览限流） |
| `max_age_hours` | 36 | 超过这个时长的旧闻只记账不推送（防停机后刷旧闻） |
| `telegraph_mirror` | true | 发前生成 Telegraph 镜像，标题链镜像页、原文放按钮 |
| `preview_large_media` | true | 已不使用（等 Telegraph 自动预览），保留兼容 |
| `silent` | true | 静音推送（不弹通知） |
| `dry_run` | false | 只判定不发送 |

---

## 文件结构

```
cnbeta-dedupe/
├── src/
│   ├── parser.py     cnBeta RSS 解析 + 历史 t.me/s 页面解析
│   ├── dedupe.py     归一化 / 指纹 / 归组 / 状态
│   ├── notifier.py   卡片渲染 + sendMessage（Telegraph 链接 + 原文按钮）
│   ├── telegraph.py  cnBeta 正文 → Telegraph 镜像页
│   └── service.py    主流程（RSS → 归组 → 去重 → 镜像 → 推）
├── tools/
│   ├── preview.py    样卡预览（验收样式用）
│   ├── setup_bot.py  新 bot 配置助手
│   ├── diagnose_preview.py  逐篇检查 OG 标签与 TelegramBot 抓取结果
│   └── deploy.py     一键推 GitHub
├── tests/
│   ├── test_dedupe.py      39 项回归（解析/RSS/去重）
│   ├── test_notifier.py    16 项回归（Telegraph 链接/原文按钮）
│   ├── test_telegraph.py   12 项回归（正文→Telegraph 节点、404 重试、预热）
│   ├── test_flow.py        16 项回归（主流程，离线；时间敏感）
│   └── fixtures/           RSS 样本 + 5 个历史频道页快照
├── .github/workflows/aggregate.yml
├── cloudflare-cron/
│   ├── worker.js    每 5 分钟戳一次 workflow_dispatch
│   └── wrangler.toml
├── config.json      本地配置（含 token，已 gitignore）
└── output/state.json  去重状态（由工作流回写）
```

---

## 常见问题

**为什么改抓官网 RSS？**
2026-12-20 上游 cnBeta Telegram 频道把全部文章链接错配成 `/articles/soft/…`，该路径现在直接 404，
点标题打不开，Telegram 也生成不了 Instant View。官网 RSS `https://rss.cnbeta.com.tw/` 的 `<link>`
带正确栏目地址，且最新 150 条覆盖约 43 小时（`max_age_hours=36`），因此直接作为主数据源；不需要任何账号授权。

**会不会重复推？**
不会。发成功才记账（`dd.mark` 在 `send_card` 返回 ok 之后），失败的下一轮重试；
状态文件随工作流提交回仓库，跨次运行有效。

**想改成别的频率？**
改 `.github/workflows/aggregate.yml` 的 cron 即可（UTC 时间，北京时间 = UTC+8），
但请记住它只是「请求」：实测能跑到的上限约 5 次/天，写更密不会有更多次运行。
真正的定时来自 `cloudflare-cron/` 的 Worker（5 分钟）。

**为什么不用 Telegram 对 cnbeta 的链接预览了？**
实测（2026-12-21）：
- cnbeta 页面 200、OG 齐全；但**不管传不传 `link_preview_options`，cnbeta 原链接的卡片都没有基础预览/IV**（消息 6706 无预览）。
- `sendMessage` 返回里没有 `web_page` **不代表**没有预览：消息 6705 有即时预览但字段缺失 → 不能拿它判断/删重发。
- 同一条 Telegraph URL 通过本 bot 自动预览（不传 `link_preview_options`）可以正常显示即时预览（6705）；我们生成的页面编码后的 URL 也可以（6707）。
- 只有 cnbeta 原链接不行；以前所谓的“web_page 缺失重试”是误判。

**2026-12-21 最终方案（Telegraph 镜像）**：
1. `telegraph.py` 抓 `div#artibody` 正文（段落 + 图片）→ Telegraph 建页 → 返回 `%E` 编码 URL。
2. 标题链接指向 Telegraph 镜像页；原 cnbeta 链接放 inline 按钮「阅读原文（cnBeta）」。
3. **不传 `link_preview_options`**，让 Telegram 自动生成基础预览 + Instant View；sendMessage 只发一次（不再按 `web_page` 删重试），429 仍按 `retry_after`。
4. 单轮上限 `max_push_per_run=1`、无批次抬头；cf 调度 5 分钟一轮 ≈ 5 分钟一条。
5. Telegraph API 偶发 404（13:55/14:00 实测）→ `make_mirror` 重试 3 次（3s/6s）；文章正文抓取失败时用 RSS 摘要建页；最终仍失败才退回原文链接发送（不丢消息，但可能没预览）。
6. 2026-12-29：多数新 Telegraph 链接消息没有预览、但页面 200/OG 齐全；成功样本 6707 发送前被手动 GET 过。→ `make_mirror` 建页后立即 GET 预热页面（已有测试）。

`telegraph_mirror` 可设为 false 关闭镜像（走原文链接）。首次会临时 `createAccount` 建 Telegraph 账号（可设 env `TELEGRAPH_TOKEN` 复用固定账号）。

> 注：2026-12-20 起 cnbeta 的 `/articles/soft/xxx.htm` 直接返回 404（不再 301 到正确栏目），
> 所以必须使用 RSS 的 `<link>`；去重仍按文章数字 ID 兜底，历史 state 里的旧 `/soft/` 键不会导致重发。

**发现重复或漏推怎么办？**
- 重复：把地址加进 `dedupe.normalize_url` 的主机别名表，或调小 `TITLE_WINDOW_SEC`
- 漏推：多半是 `max_age_hours` 或 `max_push_per_run` 卡住了，看 Actions 日志里的计数

**改了卡片样式怎么验？**
改 `src/notifier.py` 的 `build_card`，然后 `python tools/preview.py 3` 实发三条看效果。

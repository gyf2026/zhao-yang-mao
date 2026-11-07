---
name: deal-hunter
description: 帮用户把"想要的东西"买到最佳优惠，顺带把能白拿的羊毛找出来。核心是全网比价与历史价格核对——确认这一单对这件商品而言是不是此刻最优（历史最低、券后到手价最低、大额券、大幅让利），而不是只盯着错价。覆盖什么值得买、爱Q生活网、V2EX 优惠区、慢慢买、赚客吧、LINUX DO、X(Twitter) 等站点，也支持按关注清单（如动态血糖仪）定点盯某个品类，以及银行立减金、话费红包、免费试用、AI 免费额度这类羊毛。优先用浏览器登录态访问网页，只读不下单。首次使用会先自检浏览器控制能力与已装浏览器，再询问关注方向和推送频率来设定扫描计划。适用于一次性找好价、按关键词比价找最低价，以及定时自动巡检推送。触发词：找羊毛、薅羊毛、好价、最佳优惠、最划算、便宜、低价、比价、什么值得买、smzdm、值得买、历史低价、全网最低、错价、bug价、优惠券、免费领、免费试用、AI免费额度、银行立减金、话费羊毛、红包、帮我盯着、关注清单、巡检好价、扫一轮好价、环境自检。
agent_created: true
---

# deal-hunter：羊毛与好价巡查

**这个技能只做一件事：让你想买的东西拿到此刻最好的价，顺带把能白拿的羊毛捞回来。**

所以评判标准是"这一单对这件商品是不是最优解"，**不是"是不是错价"**。错价一年遇不上几回、遇上还常被砍单；日常真正有用的，是正常商品的真优惠——历史最低、券后到底、比常卖价低一大截。详见 `## 推送门槛`。

## 红线（任何模式都适用）

- **全程只读**：禁止下单、领券、加购、发帖、点赞、关注、私信、提交表单、输入个人信息或凭据。发现好价只报告，由用户自己去领。
- **登录由用户完成，且不碰账密**：需要登录态时，让用户在浏览器窗口里自己登录（扫码 / 验证码）。**Agent 不保存、不读取、不输入账号密码**，只在登录成功后导出一次 cookie 用于下次免登（`scripts/browser.py cookies --save …`）；cookie 只是让浏览器免于再次登录，等同于本机浏览器原本就有的登录态。
- **时效核验是硬门槛**：没核验过的条目不推。宁可少推，不推死链接。
- **同款只推一次**：同一商品（换店铺、换链接、换标题都算同一件）推过一次就不再推，**除非这次价格真的更低**。判定交给 `ledger.py check`，不凭印象。
- **不虚构**：抓不到就写抓不到，禁止凭印象补价格、补"历史低价"。

## 命令怎么写（先看这段）

同一条命令在不同系统上**不是同一行**，照抄会直接失败：

| | macOS / Linux | Windows |
|---|---|---|
| 解释器 | `python3` | **`python`**（python.org 安装包默认只装 `python.exe`，很多机器根本没有 `python3`） |
| 路径分隔符 | `/` | `\` |

本文所有命令块都写两份：标 `bash` 的是 macOS/Linux，标 `powershell` 的是 Windows。行内只写脚本路径（如 `scripts/_paths.py`），按上表加解释器。

Windows 上另外三个必踩的点（完整版见 `references/windows.md`）：路径含空格要加引号、`curl` 要写 `curl.exe`、用管道传中文前先对齐 `$OutputEncoding`。

## 第 0 步：先自检，缺什么自己补（首次必做，换机器必做）

**不要一上来就抓数据。** 这个技能的 A 段靠直连脚本，但 B 段（X / LINUX DO / 券）和大部分时效核验**全靠真浏览器 + 登录态**。这一环断了，技能不会报错，只会安静地少推几条——用户以为在盯，其实半瞎。

```bash
# macOS / Linux
python3 scripts/doctor.py --plan   # 先看缺什么（JSON，按阻塞优先级排好）
python3 scripts/doctor.py --fix    # 自动补安全项（建目录、初始化台账），不装软件
python3 scripts/doctor.py          # 补完复检，退出码 0=能跑 1=有缺失 2=致命
```
```powershell
# Windows
python scripts\doctor.py --plan
python scripts\doctor.py --fix
python scripts\doctor.py
```

**依赖只有两样：Python ≥3.8 + 一个 Chromium 内核浏览器。** 不需要 node、不需要第三方 Python 包、不需要额外装技能——CDP 控制器 `scripts/browser.py` 是自带的，WebSocket 都自己实现了。

补全流程（**Agent 自己干，别甩给用户**）：

| `--plan` 里的 kind | Agent 该做什么 |
|---|---|
| `auto` | 直接执行 `cmd`，不用问 |
| `install` | 先问用户一句，同意后执行安装命令，装完**必须复检** |
| `manual` | 做不了或不该自动做（代理、登录、换 Python），转告具体步骤 |

完整依赖清单、各平台安装命令见 `references/dependencies.md`。

**Agent 还要自己回答一个问题：我到底有没有浏览器控制能力？** 四个判断（细则见 `references/onboarding.md`）：

1. 有没有能开浏览器的工具（browser / playwright / CDP）？没有 → 只能跑直连部分，必须如实告知。
2. 开出来是真的窗口、用户看得见吗？只拿到 HTML 字符串 → **不算**。
3. 有固定 profile、关掉再开还是登录态吗？每次都是干净临时目录 → **等于没有**。
4. 能拿到 cookie 并落盘复用吗？拿不到 → **对 X / LINUX DO 等于零**。

> 多数客户端（WorkBuddy、Hermes、OpenClaw、ChatGPT 一类）都自带浏览器控制，但两类毛病很常见：**连接失败时静默回退**（报「完成」、窗口却收不到指令，读到的是另一个浏览器的页面），以及 **profile 是临时的**、关掉就没了。所以这里一律用外置浏览器 + 自带的 `scripts/browser.py`，理由只有一个：cookie 得存得住。

缺浏览器时按这张表装（**只有 Chromium 内核支持 CDP**）：

| 浏览器 | macOS | Windows | Linux | 说明 |
|---|---|---|---|---|
| Google Chrome | ✓ | ✓ | ✓ | **首选**，CDP 支持最完整 |
| Microsoft Edge | ✓ | ✓ 自带 | ✓ | Windows 免装，效果等同 Chrome |
| QQ 浏览器 | ✓ | ✓ | — | 国产 Chromium，国内站顺手 |
| Safari | ✓ | — | — | **不能用**，走 WebDriver |
| Firefox | ✓ | ✓ | ✓ | **不推荐**，CDP 协议不兼容 |

装完别只信自检，跑一次端到端确认（启动 → CDP → 执行 JS → 关闭）：

```bash
# macOS / Linux
python3 scripts/browser.py start "https://faxian.smzdm.com/" --session selftest
python3 scripts/browser.py eval  "document.title" --session selftest
python3 scripts/browser.py stop  --session selftest
```
```powershell
# Windows
python scripts\browser.py start "https://faxian.smzdm.com/" --session selftest
python scripts\browser.py eval  "document.title" --session selftest
python scripts\browser.py stop  --session selftest
```

**自检通了、浏览器装好了，再去问用户要什么**（方向 / 频率 / 范围），完整剧本见 `references/onboarding.md`。顺序不能反：先确认能跑，再问需求，最后排班。

## 动手前先问清方向（第一次用 / 需求模糊时）

**不要一上来就全站扫。** 用户说"帮我找找羊毛"，直接甩 20 条链接等于没帮上忙。

用 `AskUserQuestion` 给选项（别开放式提问），问三件事：

1. **方向**：特定商品/型号比价？某品类（如血糖仪、显卡）？日用快消？纯羊毛（券/试用/AI 额度）？
2. **预算/目标价**：有明确目标价？越低越好只看新低？不设限只看大额优惠？
3. **范围**：只国内？含海淘？含 X / AI 额度？

拿到答案先写进 `watchlist.md`，下一轮不再问。

**可以直接开扫的例外**：关注清单里已有配置、用户给了明确商品名/链接、定时巡检任务。

## 数据目录

**不绑定任何宿主。** 首次运行 `scripts/ledger.py init` 创建，位置由 `scripts/_paths.py` 按顺序解析：

| 顺序 | 条件 | 数据落在 |
|---|---|---|
| 1 | 设了 `DEAL_HUNTER_HOME` | 该路径。**想让多个客户端共用一份台账，就设它** |
| 2 | 技能装在 `<宿主>/skills/deal-hunter` | `<宿主>/deal-hunter`（WorkBuddy → `~/.workbuddy/deal-hunter`；Claude Code → `~/.claude/deal-hunter`） |
| 3 | 其它位置（如直接放在项目里） | `~/.deal-hunter`，不往别人的代码仓库里写数据 |

查当前解析结果：`scripts/_paths.py`。**装到哪里由你所在客户端的规范决定，本技能不假设**——只要保持 `<宿主>/skills/deal-hunter` 这个结构，数据自动跟着宿主走。

下面这些文件都放在数据目录下：

| 文件 | 用途 |
|---|---|
| `watchlist.md` | 用户关注清单（品类、关键词、目标价、排除词）。**先读它**，没有就从 `assets/watchlist.example.md` 初始化并问用户要盯什么 |
| `pushed.jsonl` / `pushed-wool.jsonl` | 已推送台账（好价 / 羊毛），记的是**商品键 + 价格**，用来判"同款推过没有、这次是不是更便宜" |
| `scan.jsonl` | **扫描台账：每次扫到的全部候选都记**，包括没推的和剔除原因。用户以后问"上次那个多少钱""为什么没推"全靠它 |
| `raw/日期/` | 原始抓取快照，时间戳命名 |
| `skipped.log` | 被跳过的轮次 |

台账只有三种用法，都走 `scripts/ledger.py`：

```bash
# macOS / Linux
# 1) 判能不能推：同款已推过且不更低价 → 退出码 1（不推）；全新或真降价 → 退出码 0
python3 scripts/ledger.py check --title "<商品标题>" --product "<统一商品名>" --price 499
# 2) 记账：推送的写 pushed，扫到没推的写 scan（带剔除原因）
python3 scripts/ledger.py add  --type 好价 --title "…" --product "…" --price 499 --url "…" --site smzdm
python3 scripts/ledger.py scan --site smzdm --keyword 动态血糖仪 --title "…" --price 499 --orig 1199 --label "365天新低" --status rejected --reason "需凑单2件才优惠" --url "…"
# 3) 用户回问时查台账
python3 scripts/ledger.py query "血糖仪"          # 关键词命中的所有记录 + 历史最低价
python3 scripts/ledger.py history "雅培瞬感3代"    # 单品价格变化史
```
```powershell
# Windows（反斜杠；续行符是反引号，嫌麻烦就写成一行）
python scripts\ledger.py check --title "<商品标题>" --product "<统一商品名>" --price 499
python scripts\ledger.py add  --type 好价 --title "…" --product "…" --price 499 --url "…" --site smzdm
python scripts\ledger.py scan --site smzdm --keyword 动态血糖仪 --title "…" --price 499 --orig 1199 --label "365天新低" --status rejected --reason "需凑单2件才优惠" --url "…"
python scripts\ledger.py query "血糖仪"
python scripts\ledger.py history "雅培瞬感3代"
```

**商品键怎么定**：优先自己判断，同一件商品在不同标题下用同一个 `--product`（如"雅培瞬感3代"，不要一次写"雅培瞬感3代 传感器"、一次写"瞬感三代 动态血糖仪"）。不传 `--product` 时脚本按标题自动归一化（去营销词、中文数字转阿拉伯、品牌中英文合并、型号词区分），能兜底但不完美。**不同型号、不同容量、不同包装数量（单套 vs 2 个装）必须当不同商品**，脚本也是这么判的。

## 三种使用模式

先判断用户要哪种，不明确就按"找好价"处理。

1. **找好价（一次性）**：用户说"帮我找某某的好价/最低价"。→ 对关键词在多个站点搜索，给出带链接的比价结论，直接在对话里回答完整报告。
2. **关注清单巡查**：用户说"扫一轮""看看我关注的有没有好价"。→ 读 `watchlist.md`，逐品类搜索，命中即报。
3. **定时巡检（自动化）**：由定时任务触发。→ 走完整流程，**最终回复 = 推送正文本身**，无内容则回复空字符串。提示词模板见 `references/automation-prompt.md`。

### 定时巡检：开启前必须先提醒用户这几件

定时任务不是"配好就忘"。它依赖电脑开着、网络通着、登录态有效，任何一条断了都会**静默失败**——用户以为还在盯，其实早就停了。所以建任务前，必须把下面三条讲清楚：

1. **电脑不能关机、不能睡眠——一旦休眠，这一轮扫描就不会执行。**
   定时任务依赖本机开着并联网，睡眠/休眠期间浏览器和脚本都跑不起来，任务不会"醒来补跑"，只会直接错过这一轮（醒来后下一轮才恢复）。笔记本**合盖默认必睡**，合盖就等于停扫。
   - macOS（`caffeinate` 是 macOS 独有的命令，Linux/Windows 没有）：接电源、开盖、别点睡眠；长时间守候可挂 `caffeinate -dimsu`。
   - Windows：电源计划"接通电源时进入睡眠"设为**从不**；"关闭盖子时"设为**不采取任何操作**；网卡电源管理取消"允许关闭此设备以节约电源"。
2. **代理软件要保持运行**（Clash / v2rayN 等），否则 X、Slickdeals、DealMoon 全部拉不到；建议设开机自启。
3. **登录态会过期，但 Agent 不碰你的账号密码。** 登录是你在浏览器窗口里自己扫码/输验证码完成的；Agent 只在登录成功后导出 cookie 存到本机（`<数据目录>/cookies/`），下次直接用这个 cookie 免登，**密码全程不经手、不保存**。识别到登录墙就跳过本轮、不推半成品，并在下次成功运行时提醒你重新登录。cookie 也只存在你自己的电脑上，不外传。

**排班建议**：每 2 小时一轮、只跑 08:00–23:00。好价通常几小时就被抢完，过密只是徒增风控风险；夜间没有新爆料。大促日可临时调到 1 小时。

**但不同源更新速度差很多，别用一个频率套所有站**（2026-11-07 实测）：

| 源 | 更新速度 | 合理频率 |
|---|---|---|
| smzdm 全部好价 | 分钟级，几小时被抢光 | **2 小时**，现有设定合理 |
| LINUX DO 福利 | 小时级 | 一天 2–3 次（每次都要开浏览器，成本高） |
| V2EX deals | **天级**（最新一条 49 小时前） | **一天 1 次**，并入晨扫即可 |

拿 2 小时一轮去轮 V2EX 是纯浪费，还白白消耗 API 限流额度；反过来 LINUX DO 也别硬塞进每一轮，浏览器窗口开合成本比脚本高一个量级。

用 `AskUserQuestion` 先问频率/时间窗/范围，确认后再用 `automation_update` 创建，**不要擅自开**。详见 `references/automation-prompt.md`。


## 通道选择（先走便宜的，再升级）

| 目标 | 通道 | 说明 |
|---|---|---|
| **全部好价** `faxian.smzdm.com` | `smzdm_feed.py --channel all`（直连优先） | 主力源。约 20 条/页，默认「最新」排序，可翻页、按品类筛 |
| 精选好价 `www.smzdm.com/jingxuan/` | `--channel jingxuan`（直连；被拦则浏览器） | 只是全部好价的**人工精选子集**，带值/不值票数，用来做质量旁证 |
| 白菜 `faxian.smzdm.com/9kuai9/` | `--channel baicai` | 9.9 包邮，价格太低，默认不推，用户点名才扫 |
| 详情页 `www.smzdm.com/p/<id>/` | 直连优先，**被拦必须转浏览器** | 时效核验只能靠它 |
| 优惠券 `duihuan.smzdm.com/quan/` | 浏览器（多数券要登录） | B 类羊毛来源 |
| smzdm 站内搜索 `search.smzdm.com` | **必须浏览器** | 直连只返回 202 + JS 挑战页（实测） |
| 带 Cloudflare/403 的站点、X、登录后内容 | **自带 `scripts/browser.py`**（零依赖 CDP 控制器） | 详见下节，**不要用内置浏览器控制** |
| **V2EX 优惠信息**（领取类羊毛主力） | `smzdm` 之外的直连源：`v2ex_feed.py`（官方 API） | 话费/会员/红包/AI 额度，直连 200，不用浏览器。**一天扫一次** |
| **爱Q生活网**（银行立减金/话费/红包） | 直连：`iqnew_feed.py` | 一页 25 条、当天十几条，比 V2EX 勤。**GBK 编码**，脚本已处理 |
| LINUX DO 福利（AI 额度主战场） | **只能浏览器**，JSON 接口 403（实测直连和代理都被 Cloudflare 拦） | 见 `references/sites.md` |
| 站点逐一可达性与坑 | 见 `references/sites.md` | 含实测结论与频道地图 |

### 好价频道地图（2026-11-01 实测，别只盯精选）

精选好价**不是全量**。同一时刻取数，精选 72 条里有 44–56 条跟首页/排行榜不重合，商城页和海淘页的条目 100% 不在精选里。只扫精选会漏掉一大半。

| 频道 | 入口 | 特点 | 何时用 |
|---|---|---|---|
| **全部好价** | `faxian.smzdm.com` | 全量流、默认最新、可翻页 `p2/`、可按品类 `h1s0t0f<品类ID>c0p1/` | **每轮主力**，扫 1–2 页 |
| 精选好价 | `www.smzdm.com/jingxuan/` | 人工挑过的子集，有值/不值票数 | 见 `--channel jingxuan`，做质量旁证 |
| 白菜 9.9 | `faxian.smzdm.com/9kuai9/` | 低价小件，量大 | 用户点名要白菜时才扫 |
| 优惠券 | `duihuan.smzdm.com/quan/` | 领券、会员专享券 | B 类羊毛 |
| 排行榜 | `www.smzdm.com/top/` | 热销排行，**不是时效好价** | 查"这东西平时什么价"当参考 |
| 海淘 | `haitao.smzdm.com` | 海淘好价、App 限免（0 元） | 用户要海淘/限免时扫 |
| 商城页 | `www.smzdm.com/mall/<商城>/` | 商城专属券，样本里有过独有条目 | 补漏，抽样扫 |
| 品类页 | `faxian.smzdm.com/h1s0t0f<ID>c0p<页码>/` | 按品类过滤 | 关注清单命中品类时定向扫 |

品类 ID 目录：`scripts/smzdm_feed.py --channels`（电脑数码 163、食品生鲜 95、日用百货 1515、家用电器 27…）。

### 浏览器一律走自带的 `scripts/browser.py`（零依赖 CDP 控制器）

内置浏览器控制（agent-browser / browser-use）在连接失败时**静默回退到自带的 Chromium**：屏幕上那个 Chrome 收不到指令，却回「✓ Done」，读到的是另一个浏览器的页面。而且它起的 Chrome **活不过一次命令调用**，登录态存不住。

本仓库自带一个纯 Python 的 CDP 控制器（自己实现了 WebSocket，不依赖 node、不依赖第三方包、不依赖别的技能），固定用它：

```bash
# macOS / Linux
# 国内站（默认直连，脚本已加 --no-proxy-server）
python3 scripts/browser.py start "https://faxian.smzdm.com/" --session deal-hunter

# 境外站（X / Slickdeals）：显式给代理 + 国内域名绕过
python3 scripts/browser.py start "https://x.com/" --session deal-hunter-x \
  --proxy "http://127.0.0.1:7890" \
  --proxy-bypass "*.smzdm.com;*.manmanbuy.com;*.v2ex.com;*.linux.do;localhost"

python3 scripts/browser.py list  --session deal-hunter          # 取 targetId
python3 scripts/browser.py open  "<URL>" --session deal-hunter   # 开新标签（不抢已有页）
python3 scripts/browser.py eval  "表达式" --session deal-hunter   # 抓结构化数据
python3 scripts/browser.py eval  "({t:document.title,n:document.querySelectorAll('.feed-block').length})"
python3 scripts/browser.py shot  <临时目录>/x.png --session deal-hunter   # 图里才有兑换码时，截图给用户看
python3 scripts/browser.py cookies --session deal-hunter --save <数据目录>/cookies/x.json
python3 scripts/browser.py front <targetId> --session deal-hunter   # 需要用户登录时切前台
python3 scripts/browser.py stop  --session deal-hunter
```
```powershell
# Windows（`<临时目录>` 就是 $env:TEMP）
python scripts\browser.py start "https://faxian.smzdm.com/" --session deal-hunter

python scripts\browser.py start "https://x.com/" --session deal-hunter-x `
  --proxy "http://127.0.0.1:7890" `
  --proxy-bypass "*.smzdm.com;*.manmanbuy.com;*.v2ex.com;*.linux.do;localhost"

python scripts\browser.py list  --session deal-hunter
python scripts\browser.py open  "<URL>" --session deal-hunter
python scripts\browser.py eval  "表达式" --session deal-hunter
python scripts\browser.py eval  "({t:document.title,n:document.querySelectorAll('.feed-block').length})"
python scripts\browser.py shot  "$env:TEMP\x.png" --session deal-hunter
python scripts\browser.py cookies --session deal-hunter --save "<数据目录>\cookies\x.json"
python scripts\browser.py front <targetId> --session deal-hunter
python scripts\browser.py stop  --session deal-hunter
```

- `eval` 里**直接写对象字面量**（`({a:1})`）就能拿到 JSON，不要套 `JSON.stringify`，否则会多一层转义。
- 端口与 profile 由 `--session` 名字经 CRC32 映射到 93xx，同名必得同一端口、同一 profile，国内/境外各用一个 session 互不干扰。
- profile 落在 `<数据目录>/browser-profiles/<session>`，**关掉再开还是登录态**。
- **代理端口会变**：每次以 `env | grep -i proxy` 的实际值为准，别用记下来的旧端口（写错会得到 `ERR_PROXY_CONNECTION_FAILED`）。
- 登录成功后立刻 `cookies --save`，session cookie 关窗就没了。cookie 文件含登录凭据，**只存本机，不要提交到仓库**。
- 浏览器出任何问题（白屏 / 窗口消失 / 验证码 / 代理连不上 / Cloudflare / 登录墙），先查 `references/troubleshooting.md` 的决策树；装不上浏览器查 `references/dependencies.md`。
- 旧环境里如果还装着别的 CDP 脚本（如 `browser-cdp-control` 的 `browser_cdp.sh`），也能用，但**不是必需项**，优先用自带的 `browser.py`。

**国内站先排除代理污染**：本机常有 `HTTP_PROXY` 变量，会让国内站流量走海外节点而被风控。命令行抓国内站一律加 `--noproxy '*'`（脚本已内置）。详见 `cn-platform-collection` 技能第零条铁律。

## 标准流程

1. **准备**：`ledger.py init`；读 `watchlist.md`。定时模式先 `ledger.py jitter`（60–540 秒随机延迟，反风控）。
2. **A 段：好价扫描**
   - **主力：全部好价**（`faxian.smzdm.com`）翻 1–2 页：

     ```bash
     # macOS / Linux
     python3 scripts/smzdm_feed.py --channel all --page 1 --save $(python3 scripts/ledger.py raw-path smzdm all)
     ```
     ```powershell
     # Windows（PowerShell 的 $( ) 子表达式照样能用）
     python scripts\smzdm_feed.py --channel all --page 1 --save $(python scripts\ledger.py raw-path smzdm all)
     ```

     第二轮换 `--page 2`。它在 `www` 被验证码拦时通常仍可用。
   - **补漏**：`--channel jingxuan` 拿值/不值票数做质量旁证；关注清单里的品类再定向扫品类页（`--cat 电脑数码` 之类）。
   - 关注清单：对每个品类的主词必搜，辅词每轮轮换 2–3 个，用浏览器开 `https://search.smzdm.com/?c=home&s=<关键词>&order=time`，每词最多 1 页，页面快照存 `raw/`。
   - 交叉比价（可选）：对候选商品到慢慢买查历史价，印证"历史低价"。
   - **被拦怎么办**：脚本会返回 `{"blocked": true}` 并以退出码 2 结束。这是**明确的失败，不是"本轮没有好价"**。此时用 `scripts/browser.py` 打开同一页面取数；仍拿不到就记 `skipped.log` 跳过本轮，**绝不把空结果当结论推给用户**。
3. **B 段：羊毛与 AI 额度**（用户要求或定时模式开启时）：
   - **先跑两个直连源，不用开浏览器**：

     ```bash
     # macOS / Linux
     python3 scripts/iqnew_feed.py --save $(python3 scripts/ledger.py raw-path iqnew activity)
     python3 scripts/v2ex_feed.py  --save $(python3 scripts/ledger.py raw-path v2ex deals)
     ```
     ```powershell
     # Windows
     python scripts\iqnew_feed.py --save $(python scripts\ledger.py raw-path iqnew activity)
     python scripts\v2ex_feed.py  --save $(python scripts\ledger.py raw-path v2ex deals)
     ```

     - 爱Q生活网：一页 25 条，当天十几条更新，银行立减金/话费/红包。
     - V2EX 优惠信息：一次 10 条但覆盖约 27 天，**一天扫一次就够，不必进 2 小时循环**。
   - 对命中门槛的条目再 `v2ex_feed.py --detail <id>` 看回复里的"已失效/领完了"，`likely_dead=true` 的不推。
   - **再走浏览器**：LINUX DO 福利板块（AI 额度质量最高，必须真浏览器过 Cloudflare）、已登录的 X 首页/关注流 1–2 屏、赚客吧、0818团、smzdm 优惠券频道。见 `references/sites.md`。
   - **只收"领取类"与"AI 免费额度"**（有链接、有兑换码、有限时说明），纯资讯讨论、纯提问帖一律不收。
   - **排序同样走 `assemble.py` + `pick.py`**，不要手工挑：`assemble.py` 会把这两个源标成 `类型: 羊毛`，pick 用羊毛专用的门槛（关注命中 / 有明确金额 ≥5 元 / AI 额度 / 免费领取，纯抽奖和不带价值的直接剔）和 72 小时新鲜度。
   - 条目多于 3 条时，按"能不能立刻领 / 有无额度上限 / 是否限新用户"排，别平铺一堆。
4. **按时效与门槛初筛**：`smzdm_feed.py --detail` 逐条看 `expired` 和 `age_hours`，过期或超过 12 小时的先丢；再按门槛 a/b/c/d 判（见下）。**详情页被拦（返回 blocked）时不得当成已核验**，改用浏览器打开该详情页读正文。
5. **同款去重 + 排序限额**：先 `ledger.py check` 排掉"同款推过且不更便宜"的，再把候选交给 `pick.py`——它做同款合并、打分排序、限 3 条、单品类限 2 条，并给出每条被剔除的原因。
   - **A 段和 B 段都要过这一步，别手工拼 JSON。** 用 `assemble.py` 把 feed 的输出转成 pick 的输入：
     ```bash
     # macOS / Linux
     python3 scripts/assemble.py raw/v2ex-deals.json raw/iqnew-activity.json --watch "血糖仪,话费" \
       | python3 scripts/pick.py --max 3 --max-per-cate 2
     ```
     ```powershell
     # Windows：先对齐管道编码（PS 5.1 默认不是 UTF-8，中文会变成 ???），再走中间文件
     $OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()
     python scripts\assemble.py raw\v2ex-deals.json raw\iqnew-activity.json --watch "血糖仪,话费" | Out-File -Encoding utf8 "$env:TEMP\cand.json"
     python scripts\pick.py "$env:TEMP\cand.json" --max 3 --max-per-cate 2
     ```
   - `assemble.py` 会自动识别来源、打上 `类型`（好价 / 羊毛）、从标题抽 `额度`（红包/立减金这些没有原价）。**标题空值率超过 30% 它会报错退出**，不会吐一个空列表冒充"没货"。
   - 好价和羊毛用两套门槛与新鲜度：好价 12 小时、羊毛 72 小时（`--max-age-wool`）。**羊毛套 12 小时会把当天以外的全砍光**，2026-11-07 实测踩过。
6. **时效核验（逐条，硬门槛）**：`expired=true` 的直接丢；再用浏览器打开商城原链接看库存与实际价。X 帖需看评论区高赞是否说"失效/已修复/结束"。**只推核验过的**。
7. **记账（一定要做，推没推都记）**：
   - 推送的：`ledger.py add --kind … --type … --title … --product … --price … --url … --site …`。
   - 扫到但没推的（不达标、已过期、同款重复）：`ledger.py scan --status rejected|dup --reason "<原因>"`。**不记账等于这轮白扫**，用户以后问"那个 XX 你当时看过吗"就答不上来。
8. **关标签页**：本轮打开的标签页保持到全轮结束，最后一次性关闭，不碰用户原有标签页。

## 推送门槛

**先明确一件事：找好价 ≠ 找错价。**

用户要的是「我想买的那个东西，能不能拿到此刻最好的价」。绝大多数真正有用的推荐都是**正常商品 + 真优惠**——历史最低、大额券叠完、比平时少几百块。错价/bug 价一年遇不上几次，遇上了当然是意外之喜，但**它只是门槛里的一条，不是主线**。任何把"发现错价"当核心卖点的描述都是跑偏的。

判断一句话：**这一单，对这个商品而言，是不是此刻能拿到的最优解？** 是就推，不是就不推，跟它是不是"错价"无关。

**A 节（好价）满足任一条才收：**
- a) **关注清单命中且价格到位**：≤ 清单里的目标价；未设目标价时，低于历史最低价，或比清单记录的常卖价低 15% 以上。
- b) **历史最优**：页面明确标注"历史低价/绝对值/新低"，且省额比例 ≥50% 或单件/单套省额 ≥100 元；或已核对历史价格曲线确认是近半年最低。
- c) **大幅让利**：省额比例 ≥50%（券后价对比常卖价），且不是靠凑单、拉人、开会员才成立。
- d) **错价 / bug 价**：标价与商品明显不符（如少一位数）、原价现价严重脱节，或大量值友标记异常。**罕见，但遇到必须抓**。

**不收：** 凑 3 件以上或复杂叠券才省几十元；纸巾零食日用小额捡漏；券后 1–10 元极限价；仅"低于常卖价"而无新低标注；票数 <20 的新爆料。A 节最多 3 条。

**"最佳"要经得起追问**：报的时候得能说清——比什么价最优（历史最低？全网最低？比常卖价低多少？），凭什么这么说（页面标注 / 历史价格曲线 / 你自己之前记的价）。**说不出比较基准的"便宜"，一律不推。**

**时效硬规则：** 页面出现过期/售罄/缺货/活动结束，或名额已满，一律不推。注意 smzdm 详情页里的"无货或下架"是隐藏的报错模板，每个帖子都有，**不能当过期依据**；真正的过期标记是 `card-bottom-overdue` / "来晚了~优惠已错过"（脚本已处理）。

**验证码陷阱（2026-11-01 踩过）：** 抓太勤时 `www.smzdm.com` 会返回腾讯 TCaptcha 的验证码页，HTTP 仍是 200、只有 1.7KB。此时详情页 `<title>` 为空，旧逻辑会判 `expired=false` 放行——**等于把没核验过的条目当已核验**。现在脚本对这种情况直接抛 `Blocked`（退出码 2），不猜也不放行。遇到就切浏览器，并把这轮的上限降下来。`faxian.smzdm.com` 与 `www` 是分开拦的，一个被拦另一个往往还能用。

**详情页确实打不开时（浏览器也不行），怎么判：**
- 门槛 b（历史最优）与 c（大幅让利）**都依赖详情页数据，拿不到就不许判达标**，只保留 a（关注清单命中——靠你设的目标价和台账里的历史价，不依赖详情页）和 d（错价——靠标价本身异常）。
- 新鲜度用旁证：全部好价默认按最新排序，**出现在第 1 页前 20 条**可视为近几小时内新增；更靠后的不推。
- 推送里必须写明「发布时间未核验，按列表位置判断为新」。**不许把没看到的当成看到了。**

**B 节（羊毛）：** 领取类（免费领、限量领、折扣码、免费试用、抽奖、会员权益）与 AI 免费额度（credits、API 免费额度、试用名额）。最多 3 条，新的才收。

**同款只推一次（硬规则）：**
- 同一件商品（同型号同规格，换店铺、换链接、换标题都算）推过就不再推，**除非这次价格明显更低**（比历史推送最低价再低 1% 且至少低 1 元，避免换券造成的假降价）。
- 判定一律走 `ledger.py check`，不许凭聊天记录或印象判断。
- 更低价再推时，条目里要写清"比上次推的 X 元再降 Y 元"。
- 不同型号、不同容量、不同包装数量（单套 vs 2 个装）**不算同款**，各自可以推一次。

## 内容太多时怎么选（五道闸，顺序不许跳）

什么值得买一页 20 条、翻两页 40 条，一趟扫完常有十几条"看起来便宜"的。**没有排序规则就会变成"先抓到谁推谁"**，这是最差的结果。固定走五道闸：

| 闸 | 判什么 | 怎么执行 |
|---|---|---|
| ① 门槛 | a/b/c/d 四条，见上 | Agent 判定，逐条写依据 |
| ② 新鲜度 | **好价超过 12 小时不推；羊毛放宽到 72 小时** | `smzdm_feed.py --detail` 取 `created` / `age_hours`（列表页没有时间，详情页 meta 才有）。羊毛不是秒杀，会员/话费活动能挂几天，用 12 小时会全砍 |
| ③ 同款 | 同款只留评分最高的一条 | `ledger.py check` + `pick.py` 自动合并 |
| ④ 排序 | 谁更值得推 | `pick.py` 打分 |
| ⑤ 限额 | 一轮最多 3 条、单品类最多 2 条 | `pick.py --max 3 --max-per-cate 2` |

**扫描体量上限**：首页 1 页 + 好价频道 1 页（约 40 条），关注清单每词 1 页，**不深翻**。深翻只会把已经过时的老帖子翻出来，白占时间还容易推出死链。

**排序权重（写死在 `pick.py`，同输入必得同输出）**：

- 关注清单命中 **+100**
- 错价 / bug 价 **+60**
- 价格≤历史最低价（确证最优）**+40**
- 省额：每 10 元 +1（封顶 +30）
- 省额比例：50% 时 +25
- 标注：历史低价 / 绝对值 +15；N 天新低 +10
- 值票：每 10 票 +1（封顶 +12）；值率 ≥80% 再 +5
- 需凑 2 件以上 **−10**
- 每旧 1 小时 **−0.5**

**为什么这么排**：关注清单是你自己的需求，永远第一——这是"想要的东西拿到最佳优惠"最直接的落点。其次是**确证的最优价**（低于历史最低），再是错价（省得多但罕见、且可能砍单）。值率票数只当同分参考，**不做主依据**：新爆料票数天然少，等票数涨起来货也没了。

**实测量级**（2026-11-01 23:00，好价频道首页 20 条）：过门槛 1 条 → 同款合并后 1 条 → 推 1 条。**大部分轮次是 0–1 条，这是正常状态，不是漏扫。**

**用法**：

```bash
# macOS / Linux
# Agent 抓完 + 核验完，把候选整理成 JSON（字段见 pick.py 头部注释），再交给它排序限额
python3 scripts/pick.py candidates.json --watch "动态血糖仪,瞬感,三诺,微泰" --max 3 --max-per-cate 2
```
```powershell
# Windows
python scripts\pick.py candidates.json --watch "动态血糖仪,瞬感,三诺,微泰" --max 3 --max-per-cate 2
```

输出 `选中 / 剔除（带原因）/ 统计` 三块。**剔除理由要照实记进 `scan.jsonl`**，这是"为什么没推"的唯一依据。

**省额口径**：详情页标题里的「【省850元】」是站内自算的（一般对官方价），**不等于真实省了多少**。拿它过门槛可以，报给用户必须标口径；数值明显虚高时，用详情页里的原价/常卖价核对，别直接说"省了 850 元"。

## 用户回问历史结果

用户问"上次那个血糖仪多少钱""你之前是不是看到过 XX""怎么没推那个"，**不要凭记忆答，也不要重扫**，先查台账：

```bash
# macOS / Linux
python3 scripts/ledger.py query "<关键词>"      # 返回命中记录、历史最低价、每条的状态与剔除原因
python3 scripts/ledger.py history "<商品名>"     # 单品价格变化史
```
```powershell
# Windows
python scripts\ledger.py query "<关键词>"
python scripts\ledger.py history "<商品名>"
```

回答时说清楚：什么时候看到的、当时什么价、推了没有、没推的原因（不达标 / 已过期 / 同款重复）。台账里查不到就直说"没扫到过"，不要编。

## 输出格式

**条目字段**
- A 节：商品、现价与省额/降幅、判定依据（a/b/c/d）、是否需凑单或领券、历史低价标注原文、链接。
- B 节及 A 节内的券/试用类：是什么、怎么领、额度/价值、截止时间（未标注写"未标注"）、限制条件、来源链接。

**定时模式的合并投递**
- 两节都有：首行`【好价】`，空一行列条目；一行分隔线`／`；再首行`【羊毛】`，空一行列条目。标记只在首行出现一次。
- 只有一节：只发该节，不加分隔线。
- 都没有：最终回复为空字符串，一个字都不输出。
- `羊毛`字样只用于 B 节标记，A 节全文不得出现。

**对话模式**：结论先行，表格列候选、依据和链接，并交代剔除了什么、为什么。完整口径见 `references/reporting.md`。

**汇报三条硬要求**（详情见 `references/reporting.md`）：
1. 每条结论必须带 **来源站点 + 抓取时间 + 价格口径**（含不含券、要不要凑单、是不是会员价）。
2. 报**实付价**，省额按常卖价算，不用虚的划线价；凑单/领券条件写进括号。
3. 区分三档确定性：**已核验**（打开过原页）/ **仅列表页**（标"未核库存"）/ **传闻**（标"未核验"）。禁止把未核验说成已确认，禁止用"据说/可能/大概率"支撑结论。


## 落盘与超时

- 每个扫描页面都要在 `raw/` 留快照或结构化提取文件；定时模式下无落盘视为未完成，不推送。
- **扫到的候选必须进 `scan.jsonl`**（推没推都记）。落盘和记账都做完，这一轮才算完成。
- 整轮控制在 45 分钟内，超时或中途出错按未完成处理，`ledger.py skip "<原因>"` 后静默结束，**绝不产生半成品推送**。
- 浏览器被占用时：等 2–3 分钟复查，累计 15 分钟仍占用则跳过本轮，不抢占。

## 平台差异（macOS / Linux / Windows）

脚本分两类，跨平台能力不同：

| 部分 | macOS / Linux | Windows |
|---|---|---|
| `ledger.py`、`smzdm_feed.py`、`v2ex_feed.py`、`iqnew_feed.py`、`doctor.py` | ✓ | ✓ 直接用（命令是 `python` 不是 `python3`） |
| `smzdm_feed.py`（抓取） | ✓ | ✓ urllib 已显式清代理，系统代理不影响 |
| 浏览器启动 | `scripts/browser.py`（三平台同一份，纯 Python）；进程用 `start_new_session` 脱离 shell | 同左，改用 `DETACHED_PROCESS` 脱离父进程 |
| 数据目录 | `<数据目录>`，解析规则见 `## 数据目录`（`DEAL_HUNTER_HOME` 可覆盖） | 同左，路径是 `%USERPROFILE%` 下的对应目录 |
| 必踩差异 | 代理变量污染、进程组回收 | Chrome 单实例吞参数、`curl` 是别名、`.bat` 中文乱码 |

**Windows 上十条必看**（完整版 `references/windows.md`）：`python3`→`python`、`curl`→`curl.exe`、bypass 用分号、Chrome 必须独立 `user-data-dir`、杀进程按 PID 不按镜像名、`.ps1` 存 UTF-8 BOM、本地请求加 `-NoProxy`、Node 需 ≥22、中文路径全部加引号、代理端口自己查别照抄。

## 参考文件

- `references/onboarding.md`：**首次使用剧本**（Agent 自检浏览器能力 → 装浏览器 → 问方向 → 定计划）。第一次跑、换机器，先照它走一遍。
- `references/dependencies.md`：**依赖清单与补全手册**。缺什么、按平台怎么装、装完怎么验。
- `references/sites.md`：**每个站点的入口、建议操作、抓什么、坑在哪**。动手前先看对应站点那一节。
- `references/troubleshooting.md`：**浏览器控制的踩坑手册**（白屏、窗口消失、验证码、代理连不上、Cloudflare、登录墙、关不掉）。出问题先查它。
- `references/windows.md`：Windows 上的路径、Chrome 启动、端口、编码、权限差异与解法。
- `references/reporting.md`：**汇报规范**（先问后查、三要素溯源、确定性分档、报告结构、自检清单）。
- `references/automation-prompt.md`：定时任务提示词模板与排班建议。
- `scripts/browser.py`：**自带的跨平台 CDP 控制器**（零依赖）：启动 / 探活 / 开标签 / 执行 JS / 截图 / 导出 cookie / 关闭。
- `scripts/_paths.py`：**数据目录解析**（不绑定宿主；`DEAL_HUNTER_HOME` 可覆盖；直接运行可看当前路径与判定依据）。
- `scripts/doctor.py`：**环境自检 + 依赖补全**（`--plan` 看缺什么，`--fix` 自动补安全项）。
- `scripts/ledger.py`：商品级去重、扫描台账、回查。
- `scripts/assemble.py`：**feed 输出 → pick 输入**的转换层（识别来源、分好价/羊毛、抽额度、字段自检）。
- `scripts/pick.py`：**选品器**——门槛校验、新鲜度、同款合并、打分排序、限额，输出选中与剔除原因。
- `scripts/smzdm_feed.py`：smzdm 列表解析与详情核验（含发布时间、省额）。
- `scripts/v2ex_feed.py`：V2EX 优惠信息（直连 API，含回复失效判定）。
- `scripts/iqnew_feed.py`：爱Q生活网活动线报（直连，银行立减金/话费/红包）。
- `scripts/browser_cdp.ps1`：Windows 专用启动器，**仅旧环境兼容保留**（文件已存为 UTF-8 with BOM，PowerShell 5.1 下中文注释不会乱）；新环境一律用 `browser.py`。


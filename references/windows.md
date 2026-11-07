# Windows 适配：会出什么问题、怎么解决

> **2026-11-07 更新**：浏览器控制已改为自带的 `scripts/browser.py`（纯 Python + 自己实现的 WebSocket），
> **三平台同一份代码**，不再需要单独的 PowerShell 版本。`browser_cdp.ps1` 只为旧环境兼容保留。
> 所以下文的 shell 差异，现在只剩「命令名、路径、编码」三件事。
> Windows 已在 **Windows 11 + Python 3.13.16 + Chrome 156** 实机跑过一遍（直连三源、assemble/pick、
> 台账全子命令、CDP 启停/求值/截图/cookie 导出、`DEAL_HUNTER_HOME` 覆盖都通），仍受限的是**代理与登录态**两项
> （测试机没有代理、没有登录态）。逐项结论见 `references/dependencies.md` 的实测矩阵。

---

## 一、目录与路径

技能装在哪，看你用的客户端，Windows 上通常是：

| 客户端 | 技能目录 | 数据目录（自动） |
|---|---|---|
| WorkBuddy | `%USERPROFILE%\.workbuddy\skills\deal-hunter` | `%USERPROFILE%\.workbuddy\deal-hunter` |
| Claude Code | `%USERPROFILE%\.claude\skills\deal-hunter` | `%USERPROFILE%\.claude\deal-hunter` |
| 其它 / 直接放项目里 | 任意位置 | `%USERPROFILE%\.deal-hunter` |

不确定就跑一下 `python scripts\_paths.py`，它会打印最终路径和判定依据，别猜。

**坑**：
- PowerShell 里 `~` 能用，但 `.bat` 里不能，且 `cd ~` 不会展开。统一用 `$env:USERPROFILE`。
- **路径带中文或空格时必须加引号**。本机 `%USERPROFILE%` 若是中文名（如 `C:\Users\张三`），会连带影响所有路径。
- 不要在 `.bat` / `.cmd` 里写中文路径 —— 控制台代码页不是 UTF-8，会变成乱码导致文件找不到。要写中文，用 `.ps1` 并存成 **UTF-8 with BOM**。

想让多个客户端共用一份台账，显式指定（PowerShell，只在当前会话生效）：

```powershell
$env:DEAL_HUNTER_HOME = "$env:USERPROFILE\.deal-hunter"
```

---

## 二、Python 相关（这部分可直接用）

- Windows 上命令是 **`python`**，不是 `python3`。脚本内部没有硬编码解释器名，直接 `python scripts\smzdm_feed.py` 即可。
- **编码不是"全用 `utf-8`"就完事**，按用途分两种，本仓库的脚本已经统一按这个写：
  - **读外部输入**（用户给的候选 JSON、别的工具写过的台账、PowerShell 重定向出来的文件）→ `encoding="utf-8-sig"`。
    `utf-8-sig` 对**无 BOM** 的文件等价于 `utf-8`，所以不影响 macOS/Linux；反过来用严格 `utf-8` 读带 BOM 的文件会直接抛
    `JSONDecodeError: Unexpected UTF-8 BOM: line 1 column 1 (char 0)`。
  - **写自有数据**（台账、cookie、日志、端口记录）→ `encoding="utf-8"` + `newline="\n"`。
    不写 `newline="\n"` 时文本模式会把 `\n` 翻成 `\r\n`，台账尾部多一个 `\r`，被 Linux/WSL 或用户自己的脚本按行处理时会把 `\r` 带进去，`git diff` 也会显示整文件变更。
  - 自己加脚本时照这两条来；**不要**为了省事去 `chcp 65001` 或设 `PYTHONUTF8=1`（那是让用户配环境，不是修代码）。
- **控制台编码已在代码里处理**：所有脚本启动时调 `_compat.fix_stdio()`，把 stdout/stderr 切到 UTF-8 容错。
  以前 Windows 上 `print` 中文或 `✓ ×` 会抛 `UnicodeEncodeError` 直接崩在最后一行，现在不会了。
  想要正常显示中文，仍然建议 `chcp 65001` 或直接用 Windows Terminal。
- `scripts/smzdm_feed.py` 用 `urllib` 并显式清空代理（`ProxyHandler({})`），Windows 系统代理也不会污染国内站抓取。
- 定时任务里的随机延迟：`python scripts\ledger.py jitter`（60–540 秒），跨平台一致。

---

## 三、Chrome 的启动（最容易翻车的一块）

### 1. Chrome 路径

```powershell
# 常见位置，二选一
"C:\Program Files\Google\Chrome\Application\chrome.exe"
"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
```

先确认存在，再写脚本，别硬编码死：

```powershell
$chrome = @(
  "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
  "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
  "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
```

### 2. 必须用独立 user-data-dir

**Windows 上 Chrome 是单实例的**：如果用户已经开着日常 Chrome，你再启动一个带 `--remote-debugging-port` 的实例，参数会被**静默忽略** —— 表现为"命令执行成功，但 9222 连不上"。

必须给一个**全新的、独立的**目录：

```powershell
# 与 scripts/_paths.py 解析出来的 profile 根目录保持一致
$profile = "$env:USERPROFILE\.deal-hunter\browser-profiles\deal-hunter"
New-Item -ItemType Directory -Force -Path $profile | Out-Null
```

> 用 `scripts\browser.py start` 时会自动按 `--session` 建好 profile，不用手写这一段；这里是手工启动时的参考。

**这个坑现在会提前报出来**：`browser.py start` 会先看 profile 里有没有 `lockfile`
（macOS/Linux 是 `SingletonLock`），有且端口不通就直接返回

```json
{"error": "该 profile 已被另一个浏览器窗口占用（检测到 lockfile），请换 --session 或先关掉那个窗口……"}
```

不再让你干等 15 秒、最后只拿到一句"调试端口没响应"。看到这条就换 `--session`，或关掉那个窗口。

### 3. 启动命令

```powershell
Start-Process -FilePath $chrome -ArgumentList @(
  "--remote-debugging-port=9315",
  "--user-data-dir=$profile",
  "--no-first-run",
  "--no-default-browser-check",
  "--proxy-server=http://127.0.0.1:7890",          # 仅境外站需要，国内站不要加
  "--proxy-bypass-list=*.smzdm.com;*.manmanbuy.com;*.zuanke8.com;*.0818tuan.com;*.v2ex.com;<local>",
  "https://www.smzdm.com/"
)
```

要点：

- `Start-Process` 启动的进程**不挂在你这个 shell 下**，天然满足"活过单次调用"，不需要 double-fork。
- `--proxy-bypass-list` 用**分号**分隔，不是逗号。`<local>` 表示本地地址直连。
- Chrome 111+ 若用 WebSocket 连 CDP 报 403，加 `--remote-allow-origins=*`。
- 参数里**不要**加 `--headless` —— 要用户登录就必须看得见窗口。

### 4. 探活

```powershell
try {
  $r = Invoke-RestMethod -Uri "http://127.0.0.1:9315/json/version" -TimeoutSec 5
  if ($r.Browser) { "✓ CDP 就绪: $($r.Browser)" }
} catch { "✗ 未就绪，查端口或看 Chrome 是否真的起来了" }
```

**坑**：Windows 系统代理会拦截 `127.0.0.1` 的请求，导致拿不到 JSON。给 `Invoke-RestMethod` 加 `-NoProxy`，或先 `$env:NO_PROXY="127.0.0.1,localhost"`。

### 5. 关闭：只能按端口杀

```powershell
# 查占用端口的 PID
$pids = (Get-NetTCPConnection -LocalPort 9315 -State Listen -ErrorAction SilentlyContinue).OwningProcess
$pids | ForEach-Object { Stop-Process -Id $_ -Force }
```

**绝对不要** `taskkill /IM chrome.exe /F` —— 会把用户正在用的 Chrome 连同所有标签页一起强杀。

**坑**：`Get-NetTCPConnection` 在部分精简版系统上不可用，退化用：

```powershell
netstat -ano | Select-String ":9315\s.*LISTENING"
```

---

## 四、代理（Windows 上差异最大）

| 项 | 说明 |
|---|---|
| 端口 | Clash 常见 7890，v2rayN 常见 10808/10809，**每家不同，必须自己确认**，不要照抄 |
| 系统代理 | Chrome 默认跟随系统代理；但命令行启动的 Chrome 不一定继承，**显式给 `--proxy-server` 最稳** |
| 环境变量 | `$env:HTTP_PROXY` 可能不存在，也可能是 `http://127.0.0.1:7890` |
| 国内站 | 必须直连。要么不加 `--proxy-server`，要么把国内域名写进 bypass |

确认代理通不通：

```powershell
curl.exe -x http://127.0.0.1:7890 -o NUL -w "%{http_code}" https://x.com/
```

（PowerShell 里 `curl` 是 `Invoke-WebRequest` 的别名，要写 `curl.exe`。）

---

## 五、Node（**不需要**）

- 本技能的 CDP 控制器是纯 Python（`scripts/browser.py`，WebSocket 自己实现），**不用 Node、不用 `cdp.js`、不用 `websocket-client`**。
- 只有你在参考旧资料（`browser-cdp-control` 那套 `cdp.js`）时才需要 Node ≥ 22，因为它依赖 Node 内置的 `WebSocket`；本技能不依赖。
- 如果某个客户端自带 Node，不用管它，跑脚本时也不会调用。

---

## 六、编码与换行

| 问题 | 解决 |
|---|---|
| 控制台中文乱码 | `chcp 65001` 或换 Windows Terminal |
| `.ps1` 里中文变乱码 | 存成 **UTF-8 with BOM**（VS Code 右下角切编码） |
| `.bat` 里中文路径失效 | 不要在 .bat 写中文，改用 .ps1 或 Python |
| git 提交后全体文件显示改动 | `git config core.autocrlf true`（Windows 侧） |
| 脚本输出存文件后中文乱 | `Out-File -Encoding utf8` |

### 管道传中文会变成 `???`（PowerShell 5.1 必看）

`README` 和 `SKILL.md` 里 `feed → assemble → pick` 那条链，在 **PowerShell 5.1** 下会坏：
它的 `[Console]::OutputEncoding` 默认不是 UTF-8，而本仓库的脚本统一输出 UTF-8（`fix_stdio()`），
PowerShell 读原生程序 stdout 时按本地代码页（cp936）解码 —— 中文直接变 `?` 或乱码。
本机如果装的是 **pwsh 7**（`$OutputEncoding` / `Console::OutputEncoding` 默认就是 UTF-8）测不出这个问题，
**PS 5.1 用户会直接踩**。

二选一：

```powershell
# 方案一：先对齐编码（只在当前会话生效，开新窗口要重来）
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()
python scripts\smzdm_feed.py --channel all --page 1 --save $env:TEMP\smzdm.json
python scripts\assemble.py $env:TEMP\smzdm.json --watch "血糖仪" | python scripts\pick.py
```

```powershell
# 方案二（推荐，不依赖 shell 设置）：命令行里不出现管道，全程用文件接力
python scripts\smzdm_feed.py --channel all --page 1 --save $env:TEMP\smzdm.json
python scripts\assemble.py $env:TEMP\smzdm.json --watch "血糖仪" --save $env:TEMP\cand.json
python scripts\pick.py $env:TEMP\cand.json
```

- `assemble.py --save` 直接写 UTF-8 + LF 的文件，**字节不过 PowerShell 的手**，所以跟控制台编码无关。
- **不要用裸 `>`**：PS 5.1 的 `>` 写出来的是 **UTF-16LE**，下游按 UTF-8 读会看到一堆 `\x00`。
  非要用重定向就写 `| Out-File -Encoding utf8 <路径>`（PS 5.1 下产生 UTF-8 **with BOM**，
  `pick.py` / `assemble.py` 用 `utf-8-sig` 正好能吃）。
- 编码机制记一句就够：`$OutputEncoding` 管 **PowerShell 喂给原生程序的 stdin**，
  `[Console]::OutputEncoding` 管 **原生程序 stdout 被 PowerShell 读回来**，两个是两回事。

---

## 七、权限与安全软件

- **UAC**：无需管理员权限即可启动 Chrome 并开调试端口（端口 > 1024）。
- **防火墙弹窗**：首次监听本地端口可能弹窗，选"允许专用网络"即可；不开公网。
- **杀毒/EDR**：部分企业管控软件会拦截"带远程调试端口的浏览器"，表现为 Chrome 启动即退出。看 `chrome_debug.log` 或临时换 `chrome.exe --remote-debugging-port=0`（随机端口）验证。
- **企业策略**：`--remote-debugging-port` 可能被组策略禁用，这种情况只能改用普通浏览器 + 人工，无解。

---

## 八、定时巡检

- 用客户端自带的定时任务机制就跨平台一致，直接用。
- 若改用 **Windows 计划任务**，注意：
  - "只在用户登录时运行"才看得到浏览器窗口（登录类任务必须这样）。
  - 起始目录要显式设置，否则相对路径找不到脚本。
  - 用 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<绝对路径>.ps1"`。

---

## 九、Windows 专属避坑清单（速查）

1. `python3` → **`python`**
2. `curl` → **`curl.exe`**（否则走 PowerShell 别名）
3. 分号分隔 bypass，**不是逗号**
4. Chrome 已有实例 → 必须**独立 user-data-dir**，否则调试参数被忽略；`browser.py start` 遇到 `lockfile` 会直接报错，不会干等
5. 杀进程按 **PID/端口**，绝不按镜像名
6. `.ps1` 存 **UTF-8 BOM**，`.bat` 不写中文
7. `127.0.0.1` 的请求要 **`-NoProxy`**
8. Node **≥ 22**，否则 `WebSocket is not defined`
9. 中文用户名路径**全部加引号**
10. 代理端口**自己查**，别照抄本文档的 7890

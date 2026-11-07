#!/usr/bin/env python3
"""跨平台 CDP 浏览器启动器 —— 零第三方依赖，只用标准库。

为什么要有这个文件：本技能所有浏览器操作原本依赖 `browser-cdp-control` 技能，
那是别人机器上不一定有的东西。别人 clone 下来，Windows 还有自带的 .ps1 可用，
macOS/Linux 直接抓瞎。这个脚本把这件事收回来，只依赖「系统里装了一个
Chromium 内核浏览器」，其余全部自带。

设计原则
  · 零依赖：只用 Python 标准库，WebSocket 自己实现（约 100 行），不装 websocket-client。
  · 行为确定：直接发 CDP 指令，中间没有会自动回退的封装层。
  · 不抢用户的浏览器：每个 --session 一个独立 profile + 独立端口，跟日常浏览器互不干扰。
  · 登录态能存住：profile 落在磁盘上，关掉再开还是登录状态。

命令
  browser.py find                              # 看看本机有哪些可用浏览器
  browser.py start [URL] [--session 名字]       # 起一个带调试端口的窗口
  browser.py status [--session 名字]            # 探活
  browser.py list                              # 列出页面 target
  browser.py open URL                          # 开新标签（不抢已有页）
  browser.py eval TARGET_ID "JS 表达式"         # 在页面里执行 JS，返回结果
  browser.py cookies [--session 名字] [--save 路径]   # 导出当前 profile 全部 cookie
  browser.py shot 保存路径 [--target id] [--full]     # 截图（走 CDP，最小化也能拍）
  browser.py stop [--session 名字]              # 关掉本脚本起的实例
  browser.py front TARGET_ID                   # 把标签切到前台（需要用户登录时用）

端口与 profile
  --session 名字经 CRC32 映射到 9300–9399，同名必得同端口、同 profile，可复现：
      <数据目录>/browser-profiles/<session>        （数据目录解析见 _paths.py）

平台差异（都已在代码里处理）
  macOS/Linux  用 start_new_session 脱离父进程，否则 shell 一结束浏览器就被回收
  Windows      用 DETACHED_PROCESS + CREATE_NEW_PROCESS_GROUP，同理
  三平台都会显式清掉 HTTP(S)_PROXY 环境变量（浏览器继承 shell 代理会让国内站从海外
  机房 IP 出去，触发风控），要代理就显式 --proxy
"""
import argparse, base64, binascii, json, os, platform, re, shutil, socket, struct
import subprocess, sys, time, urllib.error, urllib.parse, urllib.request

HOME = os.path.expanduser("~")
try:
    from _paths import profile_root as _profile_root
    PROFILE_ROOT = _profile_root()
except Exception:                       # 单独拷走这个文件也能用
    PROFILE_ROOT = os.path.join(HOME, ".deal-hunter", "browser-profiles")
try:
    from _compat import read_stdin       # stdin 的编码处理（Windows 管道传中文 JS）
except Exception:
    def read_stdin():                    # 同目录文件被拷走时的退路
        try:
            return sys.stdin.buffer.read().decode("utf-8-sig", "replace")
        except (AttributeError, ValueError):
            return sys.stdin.read()
IS_WIN = platform.system() == "Windows"


# ---------------------------------------------------------------- 控制台编码
def _fix_stdio():
    """Windows 控制台默认 cp936，print 中文/符号会抛 UnicodeEncodeError 直接崩掉。"""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


# ---------------------------------------------------------------- 浏览器发现
_MAC_ROOTS = ["/Applications", os.path.join(HOME, "Applications")]
_MAC = [
    ("Chrome", "Google Chrome.app/Contents/MacOS/Google Chrome"),
    ("Edge", "Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ("QQ浏览器", "QQBrowser.app/Contents/MacOS/QQBrowser"),
    ("Brave", "Brave Browser.app/Contents/MacOS/Brave Browser"),
    ("Chromium", "Chromium.app/Contents/MacOS/Chromium"),
    ("360极速浏览器", "360Chrome.app/Contents/MacOS/360Chrome"),
]
_WIN = [
    ("Chrome", r"Google\Chrome\Application\chrome.exe"),
    ("Edge", r"Microsoft\Edge\Application\msedge.exe"),
    ("QQ浏览器", r"Tencent\QQBrowser\QQBrowser.exe"),
    ("360极速浏览器", r"360Chrome\Chrome\Application\360chrome.exe"),
    ("Brave", r"BraveSoftware\Brave-Browser\Application\brave.exe"),
]
_WIN_ROOTS = [os.environ.get("ProgramFiles", r"C:\Program Files"),
              os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
              os.environ.get("LOCALAPPDATA", "")]
_LINUX_CMDS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
               "microsoft-edge", "brave-browser"]


def find_browsers():
    out, seen = [], set()
    if platform.system() == "Darwin":
        for name, rel in _MAC:
            for root in _MAC_ROOTS:
                p = os.path.join(root, rel)
                if os.path.exists(p) and p not in seen:
                    seen.add(p)
                    out.append((name, p))
    elif IS_WIN:
        for name, rel in _WIN:
            for root in _WIN_ROOTS:
                if not root:
                    continue
                p = os.path.join(root, rel)
                if os.path.exists(p) and p not in seen:
                    seen.add(p)
                    out.append((name, p))
    else:
        for cmd in _LINUX_CMDS:
            p = shutil.which(cmd)
            if p and p not in seen:
                seen.add(p)
                out.append(("Chromium" if "chrom" in cmd else cmd.split("-")[0].title(), p))
    return out


def pick_browser(explicit=None):
    if explicit:
        if not os.path.exists(explicit):
            raise SystemExit(f"指定的浏览器不存在：{explicit}")
        return explicit
    bs = find_browsers()
    if not bs:
        raise SystemExit(
            "没找到任何 Chromium 内核浏览器。装一个再来：\n"
            "  macOS        brew install --cask google-chrome    （或装腾讯 QQ 浏览器）\n"
            "  Windows      winget install Google.Chrome        （或直接用系统自带的 Edge）\n"
            "  Debian/Ubuntu  sudo apt install -y chromium\n"
            "  Fedora       sudo dnf install -y chromium\n"
            "注意：Safari 走 WebDriver、Firefox 的 CDP 协议不兼容，都不能用于本技能。")
    # 优先 Chrome / Edge，它们的 CDP 最稳
    for pref in ("Chrome", "Edge"):
        for n, p in bs:
            if n == pref:
                return p
    return bs[0][1]


# ------------------------------------------------------------- 端口与 profile
def session_port(name):
    """CRC32 而不是 hash()：Python 的 hash 有随机化，重启进程就变。"""
    return 9300 + (binascii.crc32(name.encode("utf-8")) & 0xFFFFFFFF) % 100


def session_profile(name):
    return os.path.join(PROFILE_ROOT, name)


def _port_file(session):
    """记住这个 session 实际用的端口。

    默认端口被别的程序占着时会自动换一个，换完不记下来，后面的 status/eval/stop 就找不到人了。
    放在 profile 旁边（不放进 profile 里，免得被 Chrome 当成自己的东西清掉）。
    """
    return os.path.join(PROFILE_ROOT, f"{session}.port")


def remember_port(session, port):
    try:
        os.makedirs(PROFILE_ROOT, exist_ok=True)
        with open(_port_file(session), "w", encoding="utf-8", newline="\n") as f:
            f.write(str(port))
    except OSError:
        pass


def forget_port(session):
    try:
        os.remove(_port_file(session))
    except OSError:
        pass


def _bindable(port):
    """端口能不能 bind。故意不设 SO_REUSEADDR：Windows 上那会让"已被监听"也 bind 成功。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def pick_free_port(preferred):
    """在 9300–9399 里找一个真空闲的端口；全占满再扩到 9400–9499。

    原来是"CRC32 定死在 93xx，被占就启动失败"。Windows 上这段区间并不安全（调试工具、
    内网软件都可能占），而 Chrome 发现端口被占会静默换端口或直接退出，最后只剩一句
    "浏览器起来了但调试端口没响应"，用户完全看不出真因。
    """
    order, seen = [], set()
    for p in [preferred] + list(range(9300, 9400)) + list(range(9400, 9500)):
        if p not in seen:
            seen.add(p)
            order.append(p)
    for p in order:
        if _bindable(p):
            return p
    raise SystemExit("9300–9499 全被占用，找不到可用的调试端口。用 --port 显式指定一个空闲端口。")


def resolve_port(session, explicit=None):
    """实际该连哪个端口：命令行 > 上次记住的（还活着）> 默认 CRC32 端口。"""
    if explicit:
        return explicit
    try:
        with open(_port_file(session), encoding="utf-8") as f:
            p = int(f.read().strip())
        if p and alive(p):
            return p
    except (OSError, ValueError):
        pass
    return session_port(session)


# ------------------------------------------------------------------ HTTP 侧
def _get_json(url, timeout=3, method="GET"):
    try:
        req = urllib.request.Request(url, method=method,
                                     headers={"Host": urllib.parse.urlparse(url).netloc})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # localhost 不能走代理
        with opener.open(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "ignore"))
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return None


def alive(port):
    return _get_json(f"http://127.0.0.1:{port}/json/version") is not None


def list_targets(port):
    return _get_json(f"http://127.0.0.1:{port}/json/list") or []


def version(port):
    return _get_json(f"http://127.0.0.1:{port}/json/version") or {}


# ------------------------------------------------------- WebSocket（最小实现）
class WS:
    """够 CDP 用的最小 WebSocket 客户端：握手 + 发送 masked 文本帧 + 收完整文本帧。

    只实现 CDP 需要的部分：不分片发送、不压缩扩展、收到 ping 回 pong。
    """

    def __init__(self, ws_url, timeout=25):
        u = urllib.parse.urlparse(ws_url)
        host, port = u.hostname, u.port or 80
        path = u.path or "/"
        if u.query:
            path += "?" + u.query
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\n"
               f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        # 读到 \r\n\r\n 为止
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket 握手被对端关闭")
            buf += chunk
        head = buf.split(b"\r\n\r\n")[0].decode("latin-1")
        if " 101 " not in head.split("\r\n")[0]:
            raise ConnectionError(f"WebSocket 握手失败：{head.splitlines()[0] if head else '(空响应)'}")
        self._rest = buf.split(b"\r\n\r\n", 1)[1]

    def _read_exact(self, n):
        data = b""
        if self._rest:
            data, self._rest = self._rest[:n], self._rest[n:]
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("WebSocket 连接已断开")
            data += chunk
        return data

    def send_text(self, text):
        payload = text.encode("utf-8")
        n = len(payload)
        head = b"\x81"                     # FIN + opcode=1(text)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(head + mask + masked)

    def recv_text(self):
        chunks = []
        while True:
            b1, b2 = self._read_exact(2)
            opcode = b1 & 0x0F
            fin = b1 & 0x80
            masked = b2 & 0x80
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else b""
            data = self._read_exact(ln) if ln else b""
            if masked and data:
                data = bytes(x ^ mask[i % 4] for i, x in enumerate(data))
            if opcode == 0x9:                       # ping → pong
                self.sock.sendall(b"\x8a" + bytes([0x80]) + os.urandom(4))
                continue
            if opcode == 0x8:                       # close
                raise ConnectionError("对端关闭了 WebSocket")
            if opcode in (0x1, 0x0):                # text / continuation
                chunks.append(data)
                if fin:
                    return b"".join(chunks).decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def cdp(ws_url, method, params=None, timeout=25):
    ws = WS(ws_url, timeout=timeout)
    try:
        ws.send_text(json.dumps({"id": 1, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(ws.recv_text())
            if msg.get("id") == 1:
                if "error" in msg:
                    raise RuntimeError(f"{method} 失败：{msg['error']}")
                return msg.get("result", {})
        raise TimeoutError(f"{method} 超时（{timeout}s）")
    finally:
        ws.close()


# ------------------------------------------------------------------ 启动实例
def _clean_env_without_proxy():
    env = os.environ.copy()
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost"
    return env


def _profile_lock(profile):
    """同 profile 是否已被另一个窗口占用：Windows 放 lockfile，macOS/Linux 是 SingletonLock。

    用 lexists：SingletonLock 是符号链接，进程被强杀后会留下悬空链接，exists 会判不存在。
    """
    for name in ("lockfile", "SingletonLock"):
        if os.path.lexists(os.path.join(profile, name)):
            return name
    return ""


def launch(url=None, session="collect", port=None, exe=None, proxy=None, bypass=None, headless=False):
    profile = session_profile(session)
    os.makedirs(profile, exist_ok=True)
    if port:
        if alive(port):
            remember_port(session, port)
            return {"port": port, "profile": profile, "already": True, "exe": None}
    else:
        # 已经在跑就直接复用（先看上次记住的，再看默认端口）
        for p in dict.fromkeys((resolve_port(session), session_port(session))):
            if alive(p):
                remember_port(session, p)
                return {"port": p, "profile": profile, "already": True, "exe": None}
        port = pick_free_port(session_port(session))
    remember_port(session, port)

    lock = _profile_lock(profile)
    if lock:
        # Windows 上 Chrome 单实例：同一个 --user-data-dir 已有窗口时，--remote-debugging-port
        # 会被静默忽略（命令成功、端口连不上）。提前说清楚，别让人等 15 秒猜。
        for _ in range(5):          # 也可能是刚启动、端口还没就绪，给 1.5 秒
            time.sleep(0.3)
            if alive(port):
                return {"port": port, "profile": profile, "already": True, "exe": None}
        return {"error": f"该 profile 已被另一个浏览器窗口占用（检测到 {lock}），"
                         f"请换 --session 或先关掉那个窗口；"
                         f"确认没有其它窗口时，删掉 {os.path.join(profile, lock)} 后重试"}

    exe = pick_browser(exe)
    args = [
        exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile}",
        "--no-first-run", "--no-default-browser-check",
        "--no-sandbox", "--disable-gpu",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
    ]
    if proxy:
        args.append(f"--proxy-server={proxy}")
        args.append("--proxy-bypass-list=" + (bypass or "127.0.0.1;localhost"))
    else:
        args.append("--no-proxy-server")     # 国内站必须直连，别继承系统代理
    if headless:
        args.append("--headless=new")
    args.append(url or "about:blank")

    kw = {}
    if IS_WIN:
        kw["creationflags"] = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True                  # 脱离 shell，避免被回收
    subprocess.Popen(args, env=_clean_env_without_proxy(),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)

    for _ in range(50):          # 最多等 15 秒
        time.sleep(0.3)
        if alive(port):
            return {"port": port, "profile": profile, "already": False, "exe": exe}
    raise SystemExit(
        f"浏览器起来了但调试端口 {port} 没响应。常见原因：\n"
        f"  · 该 profile 已被另一个窗口占用（换 --session 试）\n"
        f"  · 浏览器版本太老不支持 CDP\n"
        f"  · 安全软件拦截了本地端口")


def pid_on_port(port):
    try:
        if IS_WIN:
            r = subprocess.run(["netstat", "-ano"], capture_output=True, timeout=15)
            # 不能用 `f":{port}" in line` 子串匹配：:9334 会命中 :93340；
            # 也不能假设 PID 一定在行尾。按列精确匹配，并要求本地地址以 :port 结尾。
            pat = re.compile(rf"^\s*TCP\s+\S+:{port}\s+\S+\s+LISTENING\s+(\d+)\s*$", re.I)
            for line in (r.stdout or b"").decode("ascii", "replace").splitlines():
                m = pat.match(line)
                if m:
                    return int(m.group(1))
        else:
            out = subprocess.run(["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"],
                                 capture_output=True, text=True, timeout=10).stdout
            pids = [int(x) for x in out.split() if x.strip().isdigit()]
            return pids[0] if pids else None
    except Exception:
        return None
    return None


# 认得出来的 Chromium 内核浏览器映像名（小写）
_BROWSER_IMAGES = ("chrome.exe", "msedge.exe", "qqbrowser.exe", "brave.exe",
                   "360chrome.exe", "360se.exe", "chromium.exe")


def _win_image_name(pid):
    """tasklist 查映像名（小写）。查不到返回空串。"""
    try:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                           capture_output=True, timeout=15)
        txt = (r.stdout or b"").decode("gbk", "replace").strip()
        m = re.match(r'^"([^"]+)"', txt)
        return m.group(1).lower() if m else ""
    except Exception:
        return ""


def _win_cmdline(pid):
    """取进程命令行，用来确认这确实是本 session 起的浏览器。拿不到返回空串。"""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
            capture_output=True, timeout=20)
        return (r.stdout or b"").decode("utf-8", "replace").strip()
    except Exception:
        return ""


def _win_own_browser(pid, profile):
    """Windows 上杀进程前的校验：是不是本技能起的浏览器。返回 (ok, 原因)。"""
    img = _win_image_name(pid)
    if not img:
        return False, "查不到进程映像名"
    if img not in _BROWSER_IMAGES:
        return False, f"占用端口的是 {img}，不是浏览器"
    cmd = _win_cmdline(pid)
    # 拿不到命令行时只凭映像名放行——不 map 到"拒绝"，否则没装 PowerShell 的机器永远关不掉
    if cmd and profile and os.path.normcase(profile) not in os.path.normcase(cmd):
        return False, "命令行里没有本次的 --user-data-dir，不像本技能起的实例"
    return True, ""


def stop(session="collect", port=None):
    port = port or resolve_port(session)
    pid = pid_on_port(port)
    if not pid:
        forget_port(session)
        return {"port": port, "stopped": False, "reason": "端口上没有监听进程"}
    if IS_WIN:
        ok, why = _win_own_browser(pid, session_profile(session))
        if not ok:
            # 杀错了就是杀掉用户正在用的程序，宁可关不掉也不能乱杀
            return {"port": port, "pid": pid, "stopped": False,
                    "reason": f"该端口进程不像本技能启动的浏览器（{why}），已拒绝强杀"}
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=15)
        else:
            os.kill(pid, 15)
        for _ in range(20):
            if not alive(port):
                break
            time.sleep(0.25)
        if not alive(port):
            forget_port(session)
        return {"port": port, "pid": pid, "stopped": not alive(port)}
    except Exception as e:
        return {"port": port, "pid": pid, "stopped": False, "reason": str(e)}


# ------------------------------------------------------------------ 页面操作
def pick_target(port, target_id=None, prefer_url=None):
    # 先判活：list_targets 在端口不通时返回 []，不先判活就会把"没在监听"说成
    # "端口通但没有任何页面"，用户照着去 open，然后失败第二次。
    if not alive(port):
        raise SystemExit(f"端口 {port} 没在监听，先 start")
    ts = [t for t in list_targets(port) if t.get("type") == "page"]
    if target_id:
        for t in ts:
            if t.get("id") == target_id:
                return t
        raise SystemExit(f"找不到 target：{target_id}")
    if prefer_url:
        for t in ts:
            if prefer_url in (t.get("url") or ""):
                return t
    if not ts:
        raise SystemExit("端口通，但没有任何 page target。先 open 一个 URL。")
    return ts[0]


def do_eval(port, target_id, js, timeout=25):
    t = pick_target(port, target_id)
    res = cdp(t["webSocketDebuggerUrl"], "Runtime.evaluate", {
        "expression": js, "returnByValue": True, "awaitPromise": True, "userGesture": True,
    }, timeout=timeout)
    if res.get("exceptionDetails"):
        d = res["exceptionDetails"]
        raise SystemExit("JS 执行出错：" + json.dumps(d.get("exception") or d, ensure_ascii=False)[:400])
    r = res.get("result", {})
    return r.get("value") if "value" in r else r


def do_open(port, url):
    """Chrome 111+ 的 /json/new 只接受 PUT，GET 会 405。"""
    r = _get_json(f"http://127.0.0.1:{port}/json/new?{urllib.parse.quote(url, safe='')}", method="PUT")
    if not r:
        raise SystemExit("开新标签失败（旧版 Chrome 用 GET，新版要 PUT；也可能是端口不对）")
    return r


def do_shot(port, target_id, path, full=False):
    """截图走 CDP，跟窗口是否最小化无关（系统截图在最小化时会拿到空白）。"""
    t = pick_target(port, target_id)
    params = {"format": "png"}
    if full:
        params["captureBeyondViewport"] = True
    res = cdp(t["webSocketDebuggerUrl"], "Page.captureScreenshot", params)
    data = res.get("data")
    if not data:
        raise SystemExit("截图失败：CDP 没返回图像数据")
    path = os.path.abspath(os.path.expanduser(path))
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "wb") as f:
        f.write(base64.b64decode(data))
    return {"saved": path, "bytes": os.path.getsize(path)}


def _protect_file(path):
    """尽量把文件收紧成"只有本人可读写"，并**如实**返回权限状态。

    Windows 上 `os.chmod(path, 0o600)` 只能翻只读位，管不住其它用户读——写一句
    "只存本机"而实际什么都没做，就是安全承诺和真实行为不符。所以 Windows 走 icacls；
    icacls 也不行就明说"没收紧"。
    """
    if IS_WIN:
        user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
        if user:
            try:
                r = subprocess.run(["icacls", path, "/inheritance:r",
                                    "/grant:r", f"{user}:(R,W)"],
                                   capture_output=True, timeout=15)
                if r.returncode == 0:
                    return ("含登录凭据，已用 icacls 收紧为仅当前用户可读写，"
                            "不要提交到仓库、不要放同步盘")
            except Exception:
                pass
        return ("含登录凭据，本机明文保存（当前系统未能收紧文件权限，"
                "请自行确认该文件不会被同步/上传）")
    try:
        os.chmod(path, 0o600)
        return "含登录凭据，只存本机，不要提交到仓库"
    except OSError:
        return ("含登录凭据，本机明文保存（未能设置 0600 权限，"
                "请自行确认该文件不会被同步/上传）")


def do_cookies(port):
    v = version(port)
    ws_url = v.get("webSocketDebuggerUrl")
    if not ws_url:
        raise SystemExit("拿不到 browser 级 WebSocket 地址，无法导出 cookie")
    res = cdp(ws_url, "Storage.getCookies", {})
    return res.get("cookies", [])


# ---------------------------------------------------------------------- CLI
def main():
    _fix_stdio()
    ap = argparse.ArgumentParser(description="跨平台 CDP 浏览器启动器（零依赖）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("find", help="列出本机可用的 Chromium 内核浏览器")

    p = sub.add_parser("start", help="启动带调试端口的浏览器")
    p.add_argument("url", nargs="?")
    p.add_argument("--session", default="collect")
    p.add_argument("--port", type=int)
    p.add_argument("--exe", help="指定浏览器可执行文件")
    p.add_argument("--proxy", help="如 http://127.0.0.1:7890，只给境外站用")
    p.add_argument("--proxy-bypass", help="分号分隔的直连域名，如 *.smzdm.com;localhost")
    p.add_argument("--headless", action="store_true")

    for name in ("status", "stop", "cookies"):
        q = sub.add_parser(name)
        q.add_argument("--session", default="collect")
        q.add_argument("--port", type=int)
        if name == "cookies":
            q.add_argument("--save")

    q = sub.add_parser("list", help="列出页面 target")
    q.add_argument("--session", default="collect")
    q.add_argument("--port", type=int)

    q = sub.add_parser("open", help="开新标签")
    q.add_argument("url")
    q.add_argument("--session", default="collect")
    q.add_argument("--port", type=int)

    q = sub.add_parser("eval", help="在页面执行 JS")
    q.add_argument("js", nargs="?", help="JS 表达式；不传则从 stdin 读")
    q.add_argument("--target", help="页面 target id，默认用第一个 page")
    q.add_argument("--session", default="collect")
    q.add_argument("--port", type=int)
    q.add_argument("--timeout", type=float, default=25)

    q = sub.add_parser("front", help="把标签切到前台（要用户登录时用）")
    q.add_argument("target_id")
    q.add_argument("--session", default="collect")
    q.add_argument("--port", type=int)

    q = sub.add_parser("shot", help="页面截图（走 CDP，窗口最小化也能拍）")
    q.add_argument("path")
    q.add_argument("--target", help="页面 target id，默认用第一个 page")
    q.add_argument("--full", action="store_true", help="整页长图，不只是可视区域")
    q.add_argument("--session", default="collect")
    q.add_argument("--port", type=int)

    a = ap.parse_args()
    if not a.cmd:
        ap.print_help()
        return

    if a.cmd == "find":
        bs = find_browsers()
        if not bs:
            print("没有可用的 Chromium 内核浏览器。装法见 README「装哪个浏览器」。")
            sys.exit(1)
        for n, p in bs:
            print(f"{n:<14} {p}")
        print(f"\n默认使用：{pick_browser()}")
        return

    port = resolve_port(getattr(a, "session", "collect"), getattr(a, "port", None))

    if a.cmd == "start":
        r = launch(a.url, a.session, a.port, a.exe, a.proxy, a.proxy_bypass, a.headless)
        print(json.dumps(r, ensure_ascii=False, indent=1))
        if r.get("error"):
            sys.exit(1)
        if not r["already"]:
            print(f"# 下次复用同一 session 即可（端口 {r['port']}，profile {r['profile']}）", file=sys.stderr)
        return

    if a.cmd == "status":
        if alive(port):
            v = version(port)
            ts = [t for t in list_targets(port) if t.get("type") == "page"]
            print(json.dumps({"alive": True, "port": port,
                              "browser": v.get("Browser"), "pages": len(ts)}, ensure_ascii=False))
        else:
            print(json.dumps({"alive": False, "port": port}, ensure_ascii=False))
            sys.exit(1)
        return

    if a.cmd == "stop":
        print(json.dumps(stop(a.session, a.port), ensure_ascii=False))
        return

    if a.cmd == "list":
        if not alive(port):
            raise SystemExit(f"端口 {port} 没在监听，先 start")
        for t in list_targets(port):
            if t.get("type") != "page":
                continue
            print(json.dumps({"id": t.get("id"), "title": t.get("title"), "url": t.get("url")},
                             ensure_ascii=False))
        return

    if a.cmd == "open":
        if not alive(port):
            raise SystemExit(f"端口 {port} 没在监听，先 start")
        r = do_open(port, a.url)
        print(json.dumps({"id": r.get("id"), "url": r.get("url")}, ensure_ascii=False))
        return

    if a.cmd == "eval":
        js = a.js if a.js is not None else read_stdin()
        if not js.strip():
            raise SystemExit("没给 JS。用法：browser.py eval \"document.title\" [--target ID]")
        print(json.dumps(do_eval(port, a.target, js, a.timeout), ensure_ascii=False))
        return

    if a.cmd == "cookies":
        cs = do_cookies(port)
        simple = [{"name": c.get("name"), "domain": c.get("domain"), "expires": c.get("expires"),
                   "value_len": len(c.get("value") or "")} for c in cs]
        if a.save:
            d = os.path.dirname(os.path.abspath(a.save))
            if d:
                os.makedirs(d, exist_ok=True)
            with open(a.save, "w", encoding="utf-8", newline="\n") as f:
                json.dump(cs, f, ensure_ascii=False, indent=1)
            note = _protect_file(a.save)
            print(json.dumps({"saved": a.save, "count": len(cs), "note": note}, ensure_ascii=False))
        else:
            print(json.dumps({"count": len(cs), "cookies": simple}, ensure_ascii=False, indent=1))
        return

    if a.cmd == "front":
        t = pick_target(port, a.target_id)
        cdp(t["webSocketDebuggerUrl"], "Page.bringToFront", {})
        print(json.dumps({"ok": True, "url": t.get("url")}, ensure_ascii=False))
        return

    if a.cmd == "shot":
        print(json.dumps(do_shot(port, a.target, a.path, a.full), ensure_ascii=False))
        return
        return


if __name__ == "__main__":
    main()

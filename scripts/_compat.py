#!/usr/bin/env python3
"""跨平台兼容小工具。所有脚本共用，避免各写一份。

为什么需要：
1. **Windows 控制台默认 cp936**。脚本里 print 中文、✓、× 这类字符会抛
   UnicodeEncodeError 直接崩掉，而且崩在最后一行输出上，前面的抓取全白干。
2. **stdin 编码**。管道传入 JSON 时 Windows 按 cp936 解，遇到 UTF-8 字节就乱码。
3. 这两个问题只在 Windows 上出现，macOS/Linux 测不出来，所以必须显式处理。

用法：
    from _compat import fix_stdio, read_stdin
    fix_stdio()                 # 放在 main() 第一行
    text = read_stdin()         # 代替 sys.stdin.read()
"""
import locale
import sys


def fix_stdio():
    """把 stdout/stderr 切到 UTF-8 并容错，避免在 cp936 控制台崩掉。"""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            # Python < 3.7 或已被重定向成不可配置对象，忽略即可
            pass


def _norm_enc(e):
    return (e or "").lower().replace("-", "").replace("_", "")


def _encodings():
    """候选编码，按可信度排序。

    **不能用 `sys.getdefaultencoding()` 当本地编码兜底**：它在 Python 3 里恒等于 "utf-8"，
    等于什么都没加。真正的本地代码页要问 `locale.getpreferredencoding(False)`
    （中文 Windows 是 cp936）。Windows 上再补 gbk / gb18030 兜底。
    """
    cand = ["utf-8-sig", "utf-8",
            locale.getpreferredencoding(False), sys.getfilesystemencoding()]
    if sys.platform == "win32":
        cand += ["gbk", "gb18030"]
    out = []
    for e in cand:
        if e and _norm_enc(e) not in {_norm_enc(x) for x in out}:
            out.append(e)
    return out


def read_stdin() -> str:
    """读标准输入，按 UTF-8 → 本地代码页 → Windows GBK 的顺序试。

    管道里传中文时 Windows 常常给 GBK 字节（PowerShell 5.1 的 $OutputEncoding 默认不是
    UTF-8，其它老工具也一样），只试 UTF-8 会静默变成一串 �。
    """
    try:
        data = sys.stdin.buffer.read()
    except (AttributeError, ValueError):
        return sys.stdin.read()
    if not data:
        return ""
    for enc in _encodings():
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    # 全都解不开 = 这不是文本（二进制，或被 shell 的编码彻底搞坏）。
    # 不装作读到了文本：显式告警，但仍返回可处理的结果（不改变各脚本的退出码契约）。
    sys.stderr.write(
        "# 警告：标准输入的字节既不是 UTF-8 也不是本地代码页，已按替换字符处理。\n"
        "# PowerShell 5.1 请先执行：$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()\n"
        "# 或改用文件传参（--save / 中间文件）。\n")
    return data.decode("utf-8", "replace")

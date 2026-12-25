"""贾维斯的工具层：每个工具 = 给模型看的 JSON Schema + 一个真干活的 Python 函数。

约定：工具函数第一个参数是 ToolContext，其余参数由模型给出的 JSON 直接传入；
返回值是 dict，最终序列化为 JSON 交给模型。异常一律在 execute() 里兜住，转成 {"ok": false}。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import PROJECT_ROOT, home, load_config
from .weather import WeatherError, cached_weather


@dataclass
class ToolContext:
    # confirm(kind, detail) -> bool。为 None 时一律视为拒绝（非交互、未授权的默认安全姿态）。
    confirm: Callable[[str, str], bool] | None = None

    def ask(self, kind: str, detail: str) -> bool:
        try:
            return bool(self.confirm(kind, detail)) if self.confirm else False
        except Exception:  # noqa: BLE001
            return False


def _clip(s: str, n: int = 3000) -> str:
    s = s or ""
    return s if len(s) <= n else s[:n] + f"…（已截断，共 {len(s)} 字）"


def _run(cmd: list[str], timeout: float = 20, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **kw)


def _osascript(script: str) -> subprocess.CompletedProcess:
    return _run(["osascript", "-e", script], timeout=15)


# ---------------------------------------------------------------- 时间

def get_time(ctx: ToolContext) -> dict:
    now = dt.datetime.now().astimezone()
    wd = "一二三四五六日"[now.weekday()]
    return {
        "ok": True,
        "human": f"{now:%Y年%m月%d日} 星期{wd} {now:%H:%M:%S}",
        "iso": now.isoformat(timespec="seconds"),
        "timestamp": int(now.timestamp()),
    }


# ---------------------------------------------------------------- 应用 / 网址

APP_DIRS = [
    "/Applications",
    "/Applications/Utilities",
    "/System/Applications",
    "/System/Applications/Utilities",
    os.path.expanduser("~/Applications"),
    os.path.expanduser("~/Applications/Utilities"),
]

APP_ALIASES = {
    "微信": ["WeChat"],
    "访达": ["Finder"],
    "文件管理器": ["Finder"],
    "终端": ["Terminal"],
    "命令行": ["Terminal"],
    "备忘录": ["Notes"],
    "笔记": ["Notes"],
    "日历": ["Calendar"],
    "计算器": ["Calculator"],
    "浏览器": ["Safari", "Google Chrome", "Microsoft Edge", "Arc", "Firefox"],
    "音乐": ["Music"],
    "邮件": ["Mail"],
    "设置": ["System Settings"],
    "系统设置": ["System Settings"],
    "系统偏好设置": ["System Settings"],
    "提醒事项": ["Reminders"],
    "地图": ["Maps"],
    "活动监视器": ["Activity Monitor"],
    "预览": ["Preview"],
    "文本编辑": ["TextEdit"],
    "信息": ["Messages"],
    "消息": ["Messages"],
    "照片": ["Photos"],
    "相机": ["Photo Booth"],
    "截图": ["Screenshot"],
    "时钟": ["Clock"],
    "播客": ["Podcasts"],
    "图书": ["Books"],
    "天气": ["Weather"],
    "商店": ["App Store"],
}


def installed_apps() -> dict[str, str]:
    """返回 {应用名: 完整路径}，只扫描常见应用目录。"""
    found: dict[str, str] = {}
    for d in APP_DIRS:
        p = Path(d)
        if not p.is_dir():
            continue
        try:
            for entry in p.iterdir():
                if entry.suffix == ".app" and entry.is_dir():
                    found.setdefault(entry.stem, str(entry))
        except OSError:
            continue
    return found


def resolve_app(query: str) -> tuple[str, str] | None:
    apps = installed_apps()
    q = (query or "").strip().removesuffix(".app").strip()
    if not q:
        return None
    if q in apps:
        return q, apps[q]
    lower = {k.lower(): k for k in apps}
    if q.lower() in lower:
        name = lower[q.lower()]
        return name, apps[name]
    for alias in APP_ALIASES.get(q, APP_ALIASES.get(q.lower(), [])):
        if alias in apps:
            return alias, apps[alias]
        if alias.lower() in lower:
            name = lower[alias.lower()]
            return name, apps[name]
    if len(q) >= 2:
        for name, path in apps.items():
            if q.lower() in name.lower() or name.lower() in q.lower():
                return name, path
    return None


def open_app(ctx: ToolContext, app: str) -> dict:
    hit = resolve_app(str(app))
    if not hit:
        names = sorted(installed_apps())
        return {
            "ok": False,
            "error": f"找不到应用「{app}」",
            "hint": "可以换更常见的名字，或直接说 App 的英文名。已安装示例：" + "、".join(names[:25]),
        }
    name, path = hit
    try:
        cp = _run(["open", "-a", path], timeout=20)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"打开 {name} 超时"}
    if cp.returncode != 0:
        return {"ok": False, "error": f"打开 {name} 失败：{(cp.stderr or '').strip()[:200]}"}
    return {"ok": True, "opened": name}


def open_url(ctx: ToolContext, url: str) -> dict:
    u = str(url).strip()
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"ok": False, "error": "只支持 http:// 或 https:// 开头的完整网址"}
    try:
        cp = _run(["open", u], timeout=15)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "打开网址超时"}
    if cp.returncode != 0:
        return {"ok": False, "error": (cp.stderr or "").strip()[:200] or "打开网址失败"}
    return {"ok": True, "opened": u}


# ---------------------------------------------------------------- 音量

def get_volume(ctx: ToolContext) -> dict:
    cp = _osascript("output volume of (get volume settings)")
    if cp.returncode != 0:
        return {"ok": False, "error": (cp.stderr or "").strip()[:200]}
    try:
        return {"ok": True, "volume": int(cp.stdout.strip())}
    except ValueError:
        return {"ok": False, "error": f"读到的音量不是数字：{cp.stdout!r}"}


def set_volume(ctx: ToolContext, percent: int) -> dict:
    try:
        p = int(percent)
    except (TypeError, ValueError):
        return {"ok": False, "error": "percent 必须是 0 到 100 的整数"}
    if not 0 <= p <= 100:
        return {"ok": False, "error": "percent 必须在 0 到 100 之间"}
    cp = _osascript(f"set volume output volume {p}")
    if cp.returncode != 0:
        return {"ok": False, "error": (cp.stderr or "").strip()[:200]}
    check = get_volume(ctx)
    return {"ok": True, "volume": check.get("volume", p)}


def mute(ctx: ToolContext, muted: bool) -> dict:
    flag = "true" if muted else "false"
    cp = _osascript(f"set volume output muted {flag}")
    if cp.returncode != 0:
        return {"ok": False, "error": (cp.stderr or "").strip()[:200]}
    cp2 = _osascript("output muted of (get volume settings)")
    return {"ok": True, "muted": cp2.stdout.strip() == "true"}


# ---------------------------------------------------------------- 截图

def screenshot(ctx: ToolContext, path: str = "") -> dict:
    cfg = load_config()
    if path:
        target = Path(str(path)).expanduser()
        if not target.is_absolute():
            target = Path(str(cfg.get("screenshot_dir") or "~")).expanduser() / target
    else:
        now = dt.datetime.now()
        target = Path(str(cfg.get("screenshot_dir") or "~/Desktop")).expanduser() / (
            f"贾维斯截图-{now:%Y%m%d-%H%M%S}.png"
        )
    if target.suffix.lower() not in (".png", ".jpg", ".jpeg", ".pdf", ".tiff"):
        return {"ok": False, "error": "截图文件后缀只支持 .png / .jpg / .pdf / .tiff"}
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        cp = _run(["screencapture", "-x", str(target)], timeout=20)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "截图超时"}
    if cp.returncode != 0 or not target.exists():
        return {
            "ok": False,
            "error": "截图失败：" + ((cp.stderr or "").strip()[:200] or "screencapture 没生成文件"),
            "hint": "可能需要在 系统设置 > 隐私与安全性 > 屏幕录制 里给终端/OpenCode 授权",
        }
    size = target.stat().st_size
    if size < 1000:
        return {"ok": False, "error": f"截图文件异常（只有 {size} 字节），可能没有屏幕录制权限"}
    return {"ok": True, "path": str(target), "bytes": size}


# ---------------------------------------------------------------- 天气

def weather(ctx: ToolContext, city: str = "") -> dict:
    target = " ".join(str(city or "").split()).strip()
    if not target:
        target = " ".join(str(load_config().get("weather_city") or "").split()).strip()
    try:
        w = cached_weather(target)
    except WeatherError as exc:
        return {"ok": False, "error": f"查不到「{target or '当前位置'}」的天气：{exc}"}
    summary = (
        f"{w['city']}：{w['desc']}，气温 {w['temp']}°C（体感 {w['feels']}°C），"
        f"湿度 {w['humidity']}%，风速 {w['wind']} km/h"
    )
    if not target:
        summary = f"当前位置定位为 {w['region'] or w['city']}；{summary}"
    fc = w.get("forecast") or []
    if fc:
        days = "；".join(f"{d.get('date', '')} {d.get('desc', '')} {d.get('min')}~{d.get('max')}°C" for d in fc[:3])
        summary += f"。未来三天：{days}"
    return {"ok": True, "city": w["city"], "region": w["region"], "summary": summary,
            "forecast": fc, "source": "wttr.in"}


# ---------------------------------------------------------------- 记忆 / 笔记

def _memory_path() -> Path:
    return home() / "memory.jsonl"


def _notes_path() -> Path:
    return home() / "notes.jsonl"


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    items: list[dict] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    except OSError:
        return []
    return items


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6]}"


def remember(ctx: ToolContext, text: str) -> dict:
    t = " ".join(str(text or "").split()).strip()
    if not t:
        return {"ok": False, "error": "要记的内容不能为空"}
    item = {"id": _new_id("m"), "ts": dt.datetime.now().isoformat(timespec="seconds"), "text": _clip(t, 500)}
    _append_jsonl(_memory_path(), item)
    return {"ok": True, "id": item["id"], "saved": item["text"]}


def add_note(ctx: ToolContext, text: str) -> dict:
    t = str(text or "").strip()
    if not t:
        return {"ok": False, "error": "笔记内容不能为空"}
    item = {"id": _new_id("n"), "ts": dt.datetime.now().isoformat(timespec="seconds"), "text": _clip(t, 4000)}
    _append_jsonl(_notes_path(), item)
    return {"ok": True, "id": item["id"], "saved": _clip(t, 120)}


def search_notes(ctx: ToolContext, query: str = "") -> dict:
    q = str(query or "").strip().lower()
    rows = [dict(x, kind="笔记") for x in _read_jsonl(_notes_path())]
    rows += [dict(x, kind="记忆") for x in _read_jsonl(_memory_path())]
    if q:
        rows = [r for r in rows if q in str(r.get("text", "")).lower() or any(q in str(v).lower() for v in r.values() if isinstance(v, str))]
    rows = sorted(rows, key=lambda r: r.get("ts", ""), reverse=True)[:8]
    out = [{"id": r.get("id"), "kind": r.get("kind"), "ts": r.get("ts"), "text": r.get("text")} for r in rows]
    return {"ok": True, "count": len(out), "results": out}


def forget(ctx: ToolContext, entry_id: str) -> dict:
    eid = str(entry_id or "").strip()
    if not eid:
        return {"ok": False, "error": "缺少要删除的条目 id"}
    removed = 0
    for path in (_memory_path(), _notes_path()):
        rows = _read_jsonl(path)
        keep = [r for r in rows if r.get("id") != eid]
        removed += len(rows) - len(keep)
        if len(keep) != len(rows):
            tmp = path.with_suffix(".jsonl.tmp")
            tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in keep), encoding="utf-8")
            os.replace(tmp, path)
    if not removed:
        return {"ok": False, "error": f"找不到 id 为 {eid} 的记忆或笔记"}
    return {"ok": True, "removed": eid}


def recent_facts(limit: int = 25) -> list[dict]:
    return _read_jsonl(_memory_path())[-limit:]


# ---------------------------------------------------------------- 定时提醒

def set_timer(ctx: ToolContext, seconds: int, label: str = "时间到了") -> dict:
    try:
        secs = int(seconds)
    except (TypeError, ValueError):
        return {"ok": False, "error": "seconds 必须是整数"}
    if not 1 <= secs <= 86400:
        return {"ok": False, "error": "seconds 必须在 1 到 86400（24 小时）之间"}
    lab = " ".join(str(label or "").split()).strip()[:200] or "时间到了"
    env = os.environ.copy()
    env.setdefault("PYTHONPATH", str(PROJECT_ROOT))
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "jarvis.timer", "--seconds", str(secs), "--label", lab],
            cwd=str(PROJECT_ROOT),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        return {"ok": False, "error": f"启动定时器失败：{exc}"}
    fire_at = dt.datetime.now() + dt.timedelta(seconds=secs)
    return {
        "ok": True,
        "seconds": secs,
        "label": lab,
        "fire_at": fire_at.strftime("%H:%M:%S"),
        "pid": proc.pid,
        "note": "到点会响铃并弹系统通知，即使关掉贾维斯也会触发",
    }


# ---------------------------------------------------------------- 终端命令（需确认 + 黑名单）

BLOCKED_PATTERNS: list[tuple[str, str]] = [
    (r"\bsudo\b", "sudo 提权"),
    (r"\b(shutdown|reboot|halt|poweroff)\b", "关机/重启"),
    (r"\bmkfs(\.\w+)?\b", "格式化文件系统"),
    (r"\bdiskutil\s+(erase\w*|partition\w*|zero\w*|secureErase\w*|reformat\w*)", "抹掉磁盘"),
    (r"\bdd\b[^\n]*\bof=/dev/", "直接写裸设备"),
    (r">\s*/dev/(disk|rdisk|sd|nvme)", "写裸设备"),
    (r"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(sh|bash|zsh|python3?|perl|ruby)\b", "下载后直接执行脚本"),
    (r":\(\)\s*\{", "fork 炸弹"),
    (r"\b(chown|chmod)\s+-R\b[^\n]*\s+/(\s|$)", "递归修改根目录权限"),
    (r"\bcsrutil\b", "改系统完整性保护"),
    (r"\bnvram\b", "改启动参数"),
    (r"\blaunchctl\s+(unload|remove|bootout|disable)\b", "卸载系统服务"),
    (r"\b(killall|pkill)\b|\bkill\s+-9\b", "批量或强杀进程"),
    (r"\brm\s+(-[a-zA-Z]+\s+)*-[a-zA-Z]*[rR][a-zA-Z]*f?\s+(/|~|\$HOME|\*)(\s|$)", "递归删除根目录/家目录/通配符"),
    (r"\brm\s+-[rf]{1,2}\s+\*", "通配符删除"),
    (r"\bdefaults\s+delete\b", "删除系统偏好"),
    (r"\bsecurity\s+(delete|dump)\b", "操作钥匙串"),
    (r"\bfind\s+/\s+[^\n]*-delete\b", "全盘查找并删除"),
    (r"\bhistory\s+-c\b", "清空命令历史"),
]


def blocked_reason(command: str) -> str | None:
    for pattern, why in BLOCKED_PATTERNS:
        if re.search(pattern, command):
            return why
    return None


def run_shell(ctx: ToolContext, command: str, reason: str = "") -> dict:
    cmd = str(command or "").strip()
    if not cmd:
        return {"ok": False, "error": "命令不能为空"}
    if len(cmd) > 2000:
        return {"ok": False, "error": "命令太长（超过 2000 字符），请拆成几步"}
    why = blocked_reason(cmd)
    if why:
        return {"ok": False, "blocked": True, "error": f"命令被安全规则拦截（{why}），不能执行"}
    detail = cmd + (f"\n    原因：{reason}" if reason else "")
    if not ctx.ask("执行终端命令", detail):
        return {"ok": False, "denied": True, "error": "用户没有同意执行这条命令；不要重试，直接说明并给出替代方案"}
    cfg = load_config()
    try:
        cp = subprocess.run(
            cmd,
            shell=True,
            executable="/bin/zsh",
            capture_output=True,
            text=True,
            timeout=float(cfg.get("shell_timeout") or 30),
            cwd=str(Path.home()),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"命令超过 {cfg.get('shell_timeout') or 30} 秒，已终止"}
    except OSError as exc:
        return {"ok": False, "error": f"命令启动失败：{exc}"}
    return {
        "ok": cp.returncode == 0,
        "exit_code": cp.returncode,
        "stdout": _clip(cp.stdout, 3000),
        "stderr": _clip(cp.stderr, 1500),
        "cwd": "~",
    }


# ---------------------------------------------------------------- 快捷指令（需确认）

def run_shortcut(ctx: ToolContext, name: str) -> dict:
    n = str(name or "").strip()
    if not n:
        return {"ok": False, "error": "快捷指令名称不能为空"}
    if not shutil.which("shortcuts"):
        return {"ok": False, "error": "这台机器上没有 shortcuts 命令"}
    try:
        listed = _run(["shortcuts", "list"], timeout=20)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "读取快捷指令列表超时"}
    names = [x.strip() for x in (listed.stdout or "").splitlines() if x.strip()]
    if n not in names:
        return {"ok": False, "error": f"找不到快捷指令「{n}」", "hint": "可用快捷指令：" + ("、".join(names[:30]) if names else "（空）")}
    if not ctx.ask("运行快捷指令", n):
        return {"ok": False, "denied": True, "error": "用户没有同意运行这个快捷指令"}
    try:
        cp = _run(["shortcuts", "run", n], timeout=90)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "快捷指令运行超过 90 秒，已放弃等待"}
    return {"ok": cp.returncode == 0, "exit_code": cp.returncode, "stdout": _clip(cp.stdout, 1500), "stderr": _clip(cp.stderr, 1000)}


# ---------------------------------------------------------------- 注册表

TOOL_SPECS: list[dict] = [
    {
        "name": "get_time",
        "fn": get_time,
        "description": "获取当前日期、星期和精确到秒的时间。",
    },
    {
        "name": "open_app",
        "fn": open_app,
        "description": "在 Mac 上打开一个应用。支持中文常用名（微信、终端、备忘录、浏览器、计算器、设置等）或英文 App 名。",
        "parameters": {"app": {"type": "string", "description": "应用名称，例如 微信、终端、计算器、Safari"}},
        "required": ["app"],
    },
    {
        "name": "open_url",
        "fn": open_url,
        "description": "用默认浏览器打开一个 http/https 网址。",
        "parameters": {"url": {"type": "string", "description": "完整网址，以 http:// 或 https:// 开头"}},
        "required": ["url"],
    },
    {
        "name": "get_volume",
        "fn": get_volume,
        "description": "读取当前系统输出音量（0-100）。",
    },
    {
        "name": "set_volume",
        "fn": set_volume,
        "description": "设置系统输出音量（0-100 的整数）。",
        "parameters": {"percent": {"type": "integer", "description": "音量百分比，0 到 100"}},
        "required": ["percent"],
    },
    {
        "name": "mute",
        "fn": mute,
        "description": "静音或取消静音系统输出。",
        "parameters": {"muted": {"type": "boolean", "description": "true 为静音，false 为取消静音"}},
        "required": ["muted"],
    },
    {
        "name": "screenshot",
        "fn": screenshot,
        "description": "截取整个屏幕并存成图片文件。不传 path 时保存到桌面（~/Desktop/贾维斯截图-时间.png）。",
        "parameters": {"path": {"type": "string", "description": "可选，保存路径（支持 ~、绝对路径或文件名）；留空用默认桌面路径"}},
        "required": [],
    },
    {
        "name": "weather",
        "fn": weather,
        "description": "查询城市当前天气（一句话摘要）。",
        "parameters": {"city": {"type": "string", "description": "城市名，中文或英文/拼音；留空则按网络出口位置"}},
        "required": [],
    },
    {
        "name": "remember",
        "fn": remember,
        "description": "长期记住一条关于用户的事实或偏好（以后每次对话都会带上，最多注入最近 25 条）。适合“记住我……”。",
        "parameters": {"text": {"type": "string", "description": "要长期记住的事实，一句话"}},
        "required": ["text"],
    },
    {
        "name": "add_note",
        "fn": add_note,
        "description": "把用户要求记下的内容存成一条笔记（不会自动注入对话，需要时用 search_notes 查）。",
        "parameters": {"text": {"type": "string", "description": "笔记内容"}},
        "required": ["text"],
    },
    {
        "name": "search_notes",
        "fn": search_notes,
        "description": "按关键词搜索已保存的笔记和长期记忆；query 留空返回最近的条目。",
        "parameters": {"query": {"type": "string", "description": "关键词，留空列出最近 8 条"}},
        "required": [],
    },
    {
        "name": "forget",
        "fn": forget,
        "description": "按 id 删除一条长期记忆或笔记。",
        "parameters": {"entry_id": {"type": "string", "description": "search_notes 返回的条目 id，例如 m-1a2b3c 或 n-4d5e6f"}},
        "required": ["entry_id"],
    },
    {
        "name": "set_timer",
        "fn": set_timer,
        "description": "设定时提醒：N 秒后响铃、语音播报并弹系统通知（独立后台进程，关掉贾维斯也会触发）。",
        "parameters": {
            "seconds": {"type": "integer", "description": "多少秒后提醒，1 到 86400"},
            "label": {"type": "string", "description": "提醒内容，例如 关火、开会、站起来活动一下"},
        },
        "required": ["seconds", "label"],
    },
    {
        "name": "run_shell",
        "fn": run_shell,
        "description": "在用户主目录（~）下执行一条终端命令（zsh，30 秒超时）。会先请用户确认；危险命令会被安全规则直接拦截。适合查文件、查进程、系统信息等。",
        "parameters": {
            "command": {"type": "string", "description": "完整 shell 命令"},
            "reason": {"type": "string", "description": "一句话说明为什么要执行这条命令，会展示给用户看"},
        },
        "required": ["command"],
    },
    {
        "name": "run_shortcut",
        "fn": run_shortcut,
        "description": "运行一个 macOS「快捷指令」（shortcuts run）。会先请用户确认。适用于用户自己配好的自动化（智能家居、批量处理等）。",
        "parameters": {"name": {"type": "string", "description": "快捷指令的准确名称"}},
        "required": ["name"],
    },
]

TOOL_FUNCS = {spec["name"]: spec["fn"] for spec in TOOL_SPECS}


def tool_schemas() -> list[dict]:
    out = []
    for spec in TOOL_SPECS:
        params = spec.get("parameters") or {}
        out.append(
            {
                "type": "function",
                "function": {
                    "name": spec["name"],
                    "description": spec["description"],
                    "parameters": {
                        "type": "object",
                        "properties": params,
                        "required": list(spec.get("required") or []),
                    },
                },
            }
        )
    return out


def execute(name: str, args: dict | None, ctx: ToolContext | None = None) -> str:
    fn = TOOL_FUNCS.get(name)
    if fn is None:
        return json.dumps({"ok": False, "error": f"未知工具 {name}"}, ensure_ascii=False)
    if not isinstance(args, dict):
        args = {}
    try:
        result = fn(ctx or ToolContext(), **args)
    except TypeError as exc:
        result = {"ok": False, "error": f"参数不对：{exc}"}
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "error": f"工具执行出错：{type(exc).__name__}: {exc}"}
    return _clip(json.dumps(result, ensure_ascii=False, default=str), 6000)

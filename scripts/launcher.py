#!/usr/bin/env python3
"""贾维斯本地快捷启动台的后端动作。

由 `Jarvis 启动台.app` 调用，也可以直接在终端用：

    python3 scripts/launcher.py start [--no-open]   # 没启动就后台启动（局域网 HTTPS），再打开 HUD
    python3 scripts/launcher.py stop                # 停止启动台拉起的服务
    python3 scripts/launcher.py restart             # 先停再启动
    python3 scripts/launcher.py status              # 看运行状态
    python3 scripts/launcher.py ipad-url [--copy]   # 打印（或复制）iPad 链接，含口令
    python3 scripts/launcher.py log-path            # 打印运行日志路径

运行数据仍放在 JARVIS_HOME（默认 ~/.jarvis）：PID 在 run/web.pid，日志在 logs/web.log。
同一端口上已有服务在跑（比如终端里手动起的 `jarvis web`）时不重复启动，直接复用。
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PORT = int(os.environ.get("JARVIS_PORT") or 7777)
START_TIMEOUT = 25.0


class LauncherError(RuntimeError):
    pass


def home() -> Path:
    return Path(os.environ.get("JARVIS_HOME") or (Path.home() / ".jarvis")).expanduser()


def run_dir() -> Path:
    return home() / "run"


def pid_file() -> Path:
    return run_dir() / "web.pid"


def log_file() -> Path:
    return home() / "logs" / "web.log"


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def is_healthy(port: int, timeout: float = 1.5) -> bool:
    try:
        with _opener().open(f"http://127.0.0.1:{port}/api/state", timeout=timeout) as resp:
            if resp.status != 200:
                return False
            return bool(json.loads(resp.read().decode("utf-8")).get("ok"))
    except Exception:  # noqa: BLE001
        return False


def _port_open(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.8)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _read_pid() -> dict | None:
    path = pid_file()
    if not path.exists():
        return None
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        return {"pid": int(info["pid"]), "port": int(info.get("port") or DEFAULT_PORT)}
    except Exception:  # noqa: BLE001
        return None


def _pid_alive(pid: int) -> bool:
    """确认 PID 还活着且确实是 jarvis web，避免 PID 被系统复用时误杀别的进程。"""
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
    except Exception:  # noqa: BLE001
        return False
    return bool(out) and "jarvis" in out and "web" in out


def _tail(path: Path, start: int = 0, limit: int = 800) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(start)
            text = fh.read().decode("utf-8", errors="replace").strip()
    except OSError:
        return ""
    return text[-limit:]


def _child_env() -> dict:
    env = os.environ.copy()
    parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for extra in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"):
        if extra not in parts:
            parts.append(extra)
    env["PATH"] = os.pathsep.join(parts)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def _spawn(lan: bool, port: int) -> subprocess.Popen:
    cmd = [sys.executable, str(ROOT / "bin" / "jarvis"), "web", "--port", str(port), "--no-open"]
    if lan:
        cmd.append("--lan")
    log_path = log_file()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    out = open(log_path, "ab")
    try:
        with open(os.devnull, "rb") as devnull:
            proc = subprocess.Popen(
                cmd, cwd=str(ROOT), stdin=devnull, stdout=out, stderr=subprocess.STDOUT,
                start_new_session=True, env=_child_env(), close_fds=True,
            )
    finally:
        out.close()
    return proc


def _wait_healthy(proc: subprocess.Popen, log_offset: int, port: int) -> bool:
    deadline = time.time() + START_TIMEOUT
    while time.time() < deadline:
        if is_healthy(port):
            return True
        if proc.poll() is not None:
            return False
        time.sleep(0.3)
    return is_healthy(port)


def cmd_start(port: int, open_browser: bool) -> str:
    if is_healthy(port):
        url = f"http://127.0.0.1:{port}/"
        if open_browser:
            _open(url)
        return f"贾维斯已在运行，直接打开：{url}"
    if _port_open(port):
        raise LauncherError(f"端口 {port} 被其他程序占用，无法启动贾维斯。可以设置 JARVIS_PORT 换端口。")
    log_path = log_file()
    log_offset = log_path.stat().st_size if log_path.exists() else 0

    # 优先带局域网 HTTPS 启动；没有 Wi-Fi/网线时退回只监听本机
    proc = _spawn(lan=True, port=port)
    ready = _wait_healthy(proc, log_offset, port)
    note = ""
    if not ready and proc.poll() is not None:
        new_log = _tail(log_path, log_offset)
        if "没有检测到局域网 IPv4" in new_log:
            proc = _spawn(lan=False, port=port)
            ready = _wait_healthy(proc, log_offset, port)
            note = "（没检测到局域网，仅本机可用）"
    if not ready:
        detail = _tail(log_path, log_offset, 400) or "服务没有在限定时间内就绪"
        raise LauncherError(f"启动失败：{detail}")
    pid_file().parent.mkdir(parents=True, exist_ok=True)
    pid_file().write_text(
        json.dumps({"pid": proc.pid, "port": port, "started": int(time.time())}, ensure_ascii=False),
        encoding="utf-8",
    )
    url = f"http://127.0.0.1:{port}/"
    if open_browser:
        _open(url)
    where = f"已打开：{url}" if open_browser else f"已就绪：{url}"
    return f"贾维斯已启动{note}，{where}\n局域网地址见 ipad-url，日志：{log_path}"


def _open(url: str) -> None:
    try:
        subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        webbrowser.open(url)


def cmd_stop() -> str:
    info = _read_pid()
    if not info:
        if is_healthy(DEFAULT_PORT):
            raise LauncherError("这个贾维斯不是启动台拉起的（可能在终端里手动运行），请到那个终端按 Ctrl-C 停止。")
        return "贾维斯当前没有运行。"
    pid, port = info["pid"], info["port"]
    if not _pid_alive(pid):
        pid_file().unlink(missing_ok=True)
        return "服务已经不在运行（已清理过期的 PID 记录）。"
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as exc:
        raise LauncherError(f"停止失败：{exc}") from exc
    deadline = time.time() + 6
    while time.time() < deadline:
        if not _pid_alive(pid):
            break
        time.sleep(0.2)
    if _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    pid_file().unlink(missing_ok=True)
    return "贾维斯已停止。"


def cmd_restart(port: int, open_browser: bool) -> str:
    try:
        first = cmd_stop()
    except LauncherError as exc:
        # 手动起的服务启动台停不了，直接报错而不是重复拉起
        raise LauncherError(str(exc)) from exc
    time.sleep(0.4)
    return first + "\n" + cmd_start(port, open_browser)


def cmd_status(port: int) -> str:
    info = _read_pid()
    running = is_healthy(port)
    lines = [f"服务：{'运行中' if running else '未运行'}（http://127.0.0.1:{port}/）"]
    if info and _pid_alive(info["pid"]):
        lines.append(f"PID：{info['pid']}（启动台拉起）")
    elif running:
        lines.append("PID：不是启动台拉起的（手动运行中）")
    url = ipad_url()
    if url:
        lines.append(f"iPad 链接：{url}")
    lines.append(f"日志：{log_file()}")
    return "\n".join(lines)


def ipad_url() -> str:
    path = home() / "lan.json"
    if not path.exists():
        return ""
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return ""
    url = str(info.get("url") or "")
    if not url and info.get("lan_ip") and info.get("port") and info.get("token"):
        url = f"https://{info['lan_ip']}:{info['port']}/?k={info['token']}"
    return url


def cmd_ipad_url(copy: bool) -> str:
    url = ipad_url()
    if not url:
        raise LauncherError("还没有局域网地址：先启动一次服务（启动台会带 --lan 启动并生成链接）。")
    if copy:
        try:
            subprocess.run(["pbcopy"], input=url.encode("utf-8"), check=True, timeout=5)
        except Exception as exc:  # noqa: BLE001
            raise LauncherError(f"复制到剪贴板失败：{exc}") from exc
    return url


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="贾维斯本地快捷启动台")
    parser.add_argument("action", choices=["start", "stop", "restart", "status", "ipad-url", "log-path"])
    parser.add_argument("--no-open", action="store_true", help="启动后不自动打开浏览器")
    parser.add_argument("--copy", action="store_true", help="ipad-url 时顺便复制到剪贴板")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args(argv)
    try:
        if args.action == "start":
            out = cmd_start(args.port, open_browser=not args.no_open)
        elif args.action == "stop":
            out = cmd_stop()
        elif args.action == "restart":
            out = cmd_restart(args.port, open_browser=not args.no_open)
        elif args.action == "status":
            out = cmd_status(args.port)
        elif args.action == "ipad-url":
            out = cmd_ipad_url(copy=args.copy)
        else:
            out = str(log_file())
    except LauncherError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""贾维斯 Web 中枢：把语音识别、对话代理和工具层暴露给科幻 HUD 前端。

默认只监听 127.0.0.1、不要求口令；`--lan` 时额外在当前局域网 IP 上开 HTTPS，
所有 /api/* 都要求启动时随机生成的访问口令，且本机仍用 HTTP 回环访问。
不返回任何 API Key。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, llm, tools, voice
from .agent import Agent
from .config import PROJECT_ROOT, home, load_config, save_config_updates, resolve_provider

WEB_DIR = PROJECT_ROOT / "web"
MAX_JSON_BODY = 1 * 1024 * 1024
MAX_AUDIO_BODY = 25 * 1024 * 1024

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "media-src 'self' blob: data:; connect-src 'self'; font-src 'self'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)


def _short_host(url: str) -> str:
    try:
        return urllib.parse.urlparse(url).hostname or url
    except Exception:  # noqa: BLE001
        return url


# ------------------------------------------------------------------ 系统遥测

def _run_text(cmd: list[str], timeout: float = 8) -> str:
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return cp.stdout or ""
    except Exception:  # noqa: BLE001
        return ""


def collect_telemetry() -> dict:
    cores = os.cpu_count() or 1
    ps_out = _run_text(["ps", "-A", "-o", "%cpu="], timeout=8)
    vals: list[float] = []
    for tok in ps_out.split():
        try:
            vals.append(float(tok))
        except ValueError:
            continue
    cpu = round(min(100.0, sum(vals) / cores), 1)

    total = 0
    try:
        total = int(_run_text(["sysctl", "-n", "hw.memsize"]).strip() or 0)
    except ValueError:
        total = 0
    mem_used = 0
    vm = _run_text(["vm_stat"])
    page = 4096
    m = re.search(r"page size of (\d+) bytes", vm)
    if m:
        page = int(m.group(1))
    stats: dict[str, int] = {}
    for line in vm.splitlines():
        mm = re.match(r"(.+?):\s+(\d+)\.?$", line.strip())
        if mm:
            stats[mm.group(1).strip()] = int(mm.group(2))
    if total:
        reclaim = (stats.get("Pages free", 0) + stats.get("Pages inactive", 0) + stats.get("Pages speculative", 0)) * page
        mem_used = max(0, total - reclaim)
    mem_pct = round(mem_used / total * 100, 1) if total else 0.0

    try:
        du = shutil.disk_usage("/")
        disk = {"total_gb": round(du.total / 1e9, 1), "free_gb": round(du.free / 1e9, 1), "used_pct": round(du.used / du.total * 100, 1)}
    except OSError:
        disk = {"total_gb": 0, "free_gb": 0, "used_pct": 0}

    batt = _run_text(["pmset", "-g", "batt"])
    bm = re.search(r"(\d+)%", batt)
    battery = {
        "present": bool(bm),
        "percent": int(bm.group(1)) if bm else None,
        "charging": ("AC Power" in batt) or ("charging" in batt) or ("charged" in batt),
        "text": (f"{bm.group(1)}%" + (" · 充电中" if ("AC Power" in batt or "charging" in batt) else "")) if bm else "交流供电",
    }

    uptime_sec = 0
    kb = _run_text(["sysctl", "-n", "kern.boottime"])
    km = re.search(r"sec\s*=\s*(\d+)", kb)
    if km:
        uptime_sec = max(0, int(time.time()) - int(km.group(1)))
    days, rem = divmod(uptime_sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    uptime = f"{days}天 {hours:02d}:{minutes:02d}" if days else f"{hours:02d}:{minutes:02d}"

    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        load = [0, 0, 0]

    return {
        "ok": True,
        "ts": time.time(),
        "cpu": {"percent": cpu, "cores": cores},
        "mem": {"percent": mem_pct, "used_gb": round(mem_used / 1e9, 2), "total_gb": round(total / 1e9, 2)},
        "disk": disk,
        "battery": battery,
        "uptime": uptime,
        "host": _run_text(["scutil", "--get", "ComputerName"]).strip() or socket.gethostname().split(".")[0],
        "load": load,
    }


# ------------------------------------------------------------------ 天气
# 实现放在 jarvis/weather.py，工具层（tools.weather）与 HUD 共用同一份解析。

from .weather import WeatherError, cached_weather as collect_weather  # noqa: E402


# ------------------------------------------------------------------ 中枢

class Hub:
    def __init__(self):
        self.cfg = load_config()
        self.ask_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.allow_shell = False
        self.agent: Agent | None = None
        self.agent_error: str | None = None
        self.traces: list[dict] = []
        self.say_proc: subprocess.Popen | None = None
        self._telemetry_cache: tuple[float, dict] | None = None

    # ---- 确认策略：网页里只有显式打开「终端授权」才允许执行命令/快捷指令
    def _confirm(self, kind: str, detail: str) -> bool:
        if kind in ("执行终端命令", "运行快捷指令"):
            return bool(self.allow_shell)
        return False

    def _on_tool(self, trace: dict) -> None:
        self.traces.append(trace)

    def get_agent(self) -> Agent | None:
        with self.state_lock:
            if self.agent is None:
                try:
                    ctx = tools.ToolContext(confirm=self._confirm)
                    self.agent = Agent(cfg=self.cfg, ctx=ctx, history=True, verbose=False, on_tool=self._on_tool)
                    self.agent_error = None
                except Exception as exc:  # noqa: BLE001
                    self.agent_error = str(exc)
                    return None
            return self.agent

    def ask(self, text: str, speak: bool = False) -> dict:
        text = (text or "").strip()
        if not text:
            return {"ok": False, "error": "说点什么吧，内容不能为空。"}
        if len(text) > 4000:
            return {"ok": False, "error": "一次说得太长了（超过 4000 字），请精简一下。"}
        with self.ask_lock:
            agent = self.get_agent()
            if agent is None:
                return {"ok": False, "error": f"模型未就绪：{self.agent_error}"}
            self.traces = []
            t0 = time.time()
            try:
                answer = agent.ask(text)
            except llm.LLMError as exc:
                return {"ok": False, "error": f"模型调用失败：{exc}"}
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": f"处理失败：{type(exc).__name__}: {exc}"}
            elapsed = round(time.time() - t0, 2)
            traces = list(self.traces)
        result: dict = {"ok": True, "text": text, "answer": answer, "traces": traces, "elapsed": elapsed}
        if speak:
            result["speech"] = self.speak(answer)
        return result

    def ask_audio(self, data: bytes, suffix: str, speak: bool = False) -> dict:
        if not data:
            return {"ok": False, "error": "没有收到录音数据。"}
        if len(data) > MAX_AUDIO_BODY:
            return {"ok": False, "error": "录音太长了，请控制在 20 秒以内。"}
        with tempfile.TemporaryDirectory(prefix="jarvis-web-") as td:
            path = Path(td) / f"voice-{int(time.time())}{suffix}"
            path.write_bytes(data)
            try:
                text = voice.transcribe(path, self.cfg)
            except voice.VoiceError as exc:
                return {"ok": False, "error": f"语音识别失败：{exc}"}
        text = (text or "").strip()
        if not text or text.strip("。 ") in ("谢谢", "谢谢观看", "嗯", "啊"):
            return {"ok": False, "error": "没听清，再说一次？", "text": ""}
        result = self.ask(text, speak=speak)
        result["heard"] = text
        return result

    def speak(self, text: str, play: bool = True) -> dict:
        """合成并朗读。play=True 在本机播放（CLI/旧调用）；play=False 只返回 mp3（base64），
        由发起请求的浏览器在它自己的设备上播放（iPad 说话就在 iPad 出声）。"""
        clean = voice.clean_for_speech(text)[:1500]
        if not clean:
            return {"ok": False, "error": "没有可朗读的内容"}
        tts_voice = str(self.cfg.get("tts_voice") or voice.DEFAULT_EDGE_VOICE)
        engine_cfg = str(self.cfg.get("tts_engine") or "auto")
        say_voice = str(self.cfg.get("voice") or "Tingting")
        audio_path = None
        seconds = 0.0
        used = "say"
        used_voice = say_voice
        if engine_cfg != "say" and tts_voice in voice.EDGE_VOICES and tts_voice != "say":
            try:
                audio_path, secs = voice.synthesize_edge(clean, self.cfg)
                seconds = round(min(180.0, max(1.0, secs)), 1)
                used = "edge"
                used_voice = tts_voice
            except (voice.VoiceError, OSError):
                audio_path = None  # 回退 say
        if play:
            if audio_path is not None:
                afplay = shutil.which("afplay") or "/usr/bin/afplay"
                cmd = [afplay, str(audio_path)]
            else:
                cmd = ["say", "-v", say_voice, "-r", str(int(self.cfg.get("voice_rate") or 200)), clean]
                seconds = round(min(75.0, 0.5 + len(clean) * 0.24), 1)
            with self.state_lock:
                if self.say_proc is not None and self.say_proc.poll() is None:
                    try:
                        self.say_proc.terminate()
                    except OSError:
                        pass
                try:
                    self.say_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError as exc:
                    return {"ok": False, "error": f"启动朗读失败：{exc}"}
            return {"ok": True, "seconds": seconds, "engine": used, "voice": used_voice}
        if audio_path is not None:
            data = audio_path.read_bytes()
        else:
            try:
                data, seconds, mime = voice.synthesize_say(clean, self.cfg)
            except (voice.VoiceError, OSError) as exc:
                return {"ok": False, "error": f"朗读失败：{exc}"}
            return {
                "ok": True, "seconds": seconds, "engine": "say", "voice": say_voice,
                "audio_b64": base64.b64encode(data).decode("ascii"),
                "mime": "audio/mpeg", "bytes": len(data),
            }
        return {
            "ok": True, "seconds": seconds, "engine": "edge", "voice": used_voice,
            "audio_b64": base64.b64encode(data).decode("ascii"),
            "mime": "audio/mpeg", "bytes": len(data),
        }

    def set_tts_voice(self, name: str) -> dict:
        """切换并保存朗读音色（写 ~/.jarvis/config.json 的 tts_voice）。"""
        name = str(name or "").strip()
        if name not in voice.EDGE_VOICES:
            return {"ok": False, "error": "不支持的朗读音色"}
        try:
            save_config_updates({"tts_voice": name})
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"保存音色失败：{exc}"}
        self.cfg["tts_voice"] = name
        return {"ok": True, "tts_voice": name, "label": voice.EDGE_VOICES[name]}

    def telemetry(self) -> dict:
        now = time.time()
        if self._telemetry_cache is None or now - self._telemetry_cache[0] > 1.5:
            self._telemetry_cache = (now, collect_telemetry())
        return self._telemetry_cache[1]

    def set_weather_city(self, city: str) -> dict:
        """先验证城市可查，再写入 ~/.jarvis/config.json；空字符串表示恢复自动定位。"""
        cleaned = " ".join(str(city or "").split()).strip()[:40]
        try:
            data = collect_weather(cleaned, refresh=True)
        except WeatherError as exc:
            return {"ok": False, "error": f"查不到「{cleaned or '当前位置'}」的天气，城市未修改：{exc}"}
        try:
            save_config_updates({"weather_city": cleaned})
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"天气已查到，但保存设置失败：{exc}"}
        self.cfg["weather_city"] = cleaned
        out = dict(data)
        out["city_query"] = cleaned
        return out

    def weather(self, refresh: bool = False, city: str = "") -> dict:
        city = city.strip() or str(self.cfg.get("weather_city") or "")
        try:
            return collect_weather(city, refresh=refresh)
        except WeatherError as exc:
            return {"ok": False, "error": f"天气获取失败：{exc}"}

    def state(self) -> dict:
        model, host = "未配置", ""
        try:
            base, _key, model, _src = resolve_provider(self.cfg)
            host = _short_host(base)
        except Exception:  # noqa: BLE001
            pass
        facts = [{"id": f.get("id"), "ts": f.get("ts"), "text": f.get("text")} for f in tools.recent_facts(limit=40)][::-1]
        notes = [{"id": n.get("id"), "ts": n.get("ts"), "text": n.get("text")}
                 for n in tools._read_jsonl(tools._notes_path())[-24:]][::-1]  # noqa: SLF001
        timers = []
        tpath = home() / "timers.log"
        if tpath.exists():
            for line in tpath.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]:
                try:
                    timers.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            timers.reverse()
        history: list[dict] = []
        hpath = home() / "history.json"
        if hpath.exists():
            try:
                raw = json.loads(hpath.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    history = [m for m in raw if isinstance(m, dict) and m.get("role") in ("user", "assistant")][-16:]
            except Exception:  # noqa: BLE001
                history = []
        return {
            "ok": True,
            "version": __version__,
            "assistant": str(self.cfg.get("assistant_name") or "贾维斯"),
            "user_title": str(self.cfg.get("user_title") or "先生"),
            "voice": str(self.cfg.get("voice") or "Tingting"),
            "tts_voice": str(self.cfg.get("tts_voice") or voice.DEFAULT_EDGE_VOICE),
            "tts_engine": "edge" if voice.edge_tts_bin(self.cfg) else "say",
            "tts_voices": [{"id": k, "label": v} for k, v in voice.EDGE_VOICES.items()],
            "model": model,
            "provider_host": host,
            "weather_city": str(self.cfg.get("weather_city") or ""),
            "tools": [{"name": s["name"], "description": s["description"]} for s in tools.TOOL_SPECS],
            "facts": facts,
            "notes": notes,
            "timers": timers,
            "history": history,
            "allow_shell": self.allow_shell,
        }


# ------------------------------------------------------------------ 局域网 / HTTPS

LAN_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
LAN_TOKEN_LEN = 8


def gen_lan_token(length: int = LAN_TOKEN_LEN) -> str:
    return "".join(secrets.choice(LAN_ALPHABET) for _ in range(length))


def _clean_lan_token(raw: str) -> str:
    """自定义口令只允许 URL 安全的字符（字母数字、-、_），长度 4–64；不合法返回空串。"""
    token = str(raw or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", token):
        return ""
    return token


def _lan_info_path() -> Path:
    return home() / "lan.json"


def _write_private_json(path: Path, info: dict) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(info, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def resolve_lan_token(explicit: str = "", rotate: bool = False) -> str:
    """返回固定的局域网访问口令。

    优先级：显式 --lan-token > （除非 --new-lan-token）已保存的 ~/.jarvis/lan.json > 新生成。
    结果写回 lan.json（权限 0600），所以重启后口令不变；换口令用 --new-lan-token。
    """
    path = _lan_info_path()
    info: dict = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                info = loaded
        except Exception:  # noqa: BLE001
            info = {}
    saved = "" if rotate else _clean_lan_token(str(info.get("token") or ""))
    if explicit:
        cleaned = _clean_lan_token(explicit)
        if not cleaned:
            raise ValueError("--lan-token 只能包含字母、数字、- 和 _，长度 4–64")
        token = cleaned
    elif saved:
        token = saved
    else:
        token = gen_lan_token()
    if info.get("token") != token:
        info["token"] = token
        if info.get("lan_ip") and info.get("port"):
            info["url"] = f"https://{info['lan_ip']}:{info['port']}/?k={token}"
        _write_private_json(path, info)
    return token


def save_lan_info(lan_ip: str, port: int, token: str) -> Path:
    path = _lan_info_path()
    info = {"lan_ip": lan_ip, "port": port, "token": token, "url": f"https://{lan_ip}:{port}/?k={token}"}
    _write_private_json(path, info)
    return path


def detect_lan_ip() -> str:
    """返回本机默认出口网卡的 IPv4 地址（UDP connect 不发包）。检测不到返回空串。"""
    for target in ("10.255.255.255", "192.168.1.1", "8.8.8.8"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect((target, 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                ipaddress.ip_address(ip)
                return ip
        except (OSError, ValueError):
            pass
        finally:
            sock.close()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254."):
                return ip
    except OSError:
        pass
    return ""


def _openssl() -> str:
    exe = shutil.which("openssl") or "/usr/bin/openssl"
    if not Path(exe).exists():
        raise RuntimeError("找不到 openssl，无法为局域网模式生成 HTTPS 证书")
    return exe


def _run_openssl(args: list[str]) -> None:
    cp = subprocess.run([_openssl(), *args], capture_output=True, text=True, timeout=40)
    if cp.returncode != 0:
        raise RuntimeError((cp.stderr or cp.stdout or "openssl 执行失败").strip()[:400])


def ensure_tls_certs(lan_ip: str) -> dict:
    """准备本地 CA（长期保留）和带 SAN 的服务器证书（每次启动重签，397 天）。

    文件在 {JARVIS_HOME}/tls/：jarvis-ca.key(0600)、jarvis-ca.crt（给 iPad 安装信任）、
    server.key(0600)、server.crt。iPad 只需信任 jarvis-ca.crt 一次。
    """
    ipaddress.ip_address(lan_ip)
    tls = home() / "tls"
    tls.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(tls, 0o700)
    except OSError:
        pass
    ca_key = tls / "jarvis-ca.key"
    ca_crt = tls / "jarvis-ca.crt"
    if not (ca_key.exists() and ca_crt.exists()):
        _run_openssl(["genrsa", "-out", str(ca_key), "2048"])
        _run_openssl([
            "req", "-x509", "-new", "-nodes", "-key", str(ca_key), "-sha256", "-days", "3650",
            "-out", str(ca_crt), "-subj", "/CN=Jarvis Local CA/O=Jarvis",
        ])
    try:
        os.chmod(ca_key, 0o600)
    except OSError:
        pass

    server_key = tls / "server.key"
    server_crt = tls / "server.crt"
    csr = tls / "server.csr"
    ext = tls / "server.ext"
    _run_openssl(["genrsa", "-out", str(server_key), "2048"])
    try:
        os.chmod(server_key, 0o600)
    except OSError:
        pass
    _run_openssl(["req", "-new", "-key", str(server_key), "-out", str(csr), "-subj", "/CN=Jarvis HUD/O=Jarvis"])
    host = socket.gethostname().split(".")[0] or "jarvis"
    ips = sorted({lan_ip, "127.0.0.1"})
    dns = sorted({"localhost", "jarvis.local", f"{host}.local"})
    san = [f"IP:{ip}" for ip in ips] + [f"DNS:{name}" for name in dns]
    ext.write_text(
        "basicConstraints=CA:FALSE\n"
        "keyUsage=digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\n"
        f"subjectAltName={','.join(san)}\n",
        encoding="utf-8",
    )
    # 必须显式传 -CAserial：macOS 自带 LibreSSL 在没传时会把序列号文件算成
    # “CA 路径第一个点之前的部分 + .srl”（如 /Users/alice.bob/… 变成 /Users/alice.srl），
    # 目录带点且上级不可写时直接失败。
    _run_openssl([
        "x509", "-req", "-in", str(csr), "-CA", str(ca_crt), "-CAkey", str(ca_key),
        "-CAserial", str(tls / "jarvis-ca.srl"), "-CAcreateserial",
        "-out", str(server_crt), "-days", "397", "-sha256", "-extfile", str(ext),
    ])
    for tmp in (csr, ext):
        try:
            tmp.unlink()
        except OSError:
            pass
    return {"ca_crt": ca_crt, "server_crt": server_crt, "server_key": server_key}


def _tls_context(certs: dict) -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=str(certs["server_crt"]), keyfile=str(certs["server_key"]))
    return ctx


def build_mobileconfig(ca_crt: Path) -> bytes:
    """把本地 CA 证书包成 iOS 配置描述文件（.mobileconfig）。

    iPad 打开 .mobileconfig 时系统会直接提示“已下载描述文件”，不需要在 Safari 里点
    “访问此网站”绕过证书警告；装好并完全信任后再访问 HTTPS 页面。
    """
    pem = ca_crt.read_text(encoding="ascii")
    der_b64 = "".join(
        line.strip() for line in pem.splitlines() if line.strip() and not line.startswith("-----")
    )
    digest = hashlib.sha256(der_b64.encode("ascii")).hexdigest()[:16]
    ca_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, "jarvis-local-ca:" + digest)).upper()
    profile_uuid = str(uuid.uuid5(uuid.NAMESPACE_URL, "jarvis-local-profile:" + digest)).upper()
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>PayloadContent</key>
  <array>
    <dict>
      <key>PayloadCertificateFileName</key><string>jarvis-ca.crt</string>
      <key>PayloadContent</key><data>{der_b64}</data>
      <key>PayloadDescription</key><string>Jarvis Local CA（仅用于本机贾维斯的局域网 HTTPS）</string>
      <key>PayloadDisplayName</key><string>Jarvis Local CA</string>
      <key>PayloadIdentifier</key><string>local.jarvis.ca.{digest}</string>
      <key>PayloadType</key><string>com.apple.security.root</string>
      <key>PayloadUUID</key><string>{ca_uuid}</string>
      <key>PayloadVersion</key><integer>1</integer>
    </dict>
  </array>
  <key>PayloadDescription</key><string>安装贾维斯局域网 HTTPS 的本地根证书</string>
  <key>PayloadDisplayName</key><string>Jarvis Local CA</string>
  <key>PayloadIdentifier</key><string>local.jarvis.profile.{digest}</string>
  <key>PayloadOrganization</key><string>Jarvis</string>
  <key>PayloadRemovalDisallowed</key><false/>
  <key>PayloadType</key><string>Configuration</string>
  <key>PayloadUUID</key><string>{profile_uuid}</string>
  <key>PayloadVersion</key><integer>1</integer>
</dict>
</plist>
"""
    return xml.encode("utf-8")


ONBOARD_HTML = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>J.A.R.V.I.S. · 安装本地证书</title>
<style>
  body{margin:0;background:#050b16;color:#d8ecff;font:16px/1.65 -apple-system,"PingFang SC",sans-serif}
  main{max-width:620px;margin:0 auto;padding:34px 22px 60px}
  h1{font-size:22px;letter-spacing:.08em;color:#8fe3ff;margin:0 0 6px}
  .sub{color:#6f8aa8;font-size:12px;letter-spacing:.2em;margin-bottom:26px}
  a.btn{display:block;text-align:center;text-decoration:none;font-weight:600;font-size:18px;color:#04121e;
    background:linear-gradient(180deg,#9fe9ff,#46c8ff);border-radius:14px;padding:16px 12px;margin:18px 0;
    box-shadow:0 0 30px rgba(70,200,255,.35)}
  a.alt{display:block;text-align:center;color:#8fb6d8;font-size:14px;margin:10px 0 26px}
  ol{padding-left:22px;margin:0} li{margin:9px 0}
  b{color:#ffe0a0}
  .box{border:1px solid rgba(120,190,255,.22);background:rgba(12,30,52,.55);border-radius:14px;padding:18px 20px;margin-top:14px}
  .note{color:#8fa9c4;font-size:13px;margin-top:22px}
</style></head><body><main>
  <h1>J.A.R.V.I.S. · 安装本地证书</h1>
  <div class="sub">LOCAL CA SETUP · 只需一次</div>
  <a class="btn" href="/jarvis-ca.mobileconfig">① 下载描述文件</a>
  <a class="alt" href="/jarvis-ca.crt">或者下载原始证书 jarvis-ca.crt</a>
  <div class="box">
    <ol>
      <li>点上面的按钮，Safari 提示“此网站正尝试下载一个配置描述文件”时点 <b>允许</b>。</li>
      <li>打开 iPad <b>设置 → 通用 → VPN 与设备管理</b>（部分系统叫“描述文件”），找到 <b>Jarvis Local CA</b> 并 <b>安装</b>（会提示未签名，继续安装即可）。</li>
      <li>再打开 <b>设置 → 通用 → 关于本机 → 证书信任设置</b>，打开 <b>Jarvis Local CA</b> 的开关。</li>
      <li>回到 Mac 终端打印的 <b>https://…:7777/?k=…</b> 地址打开贾维斯（不要用这个页面的地址）。</li>
    </ol>
  </div>
  <p class="note">这个页面只走普通 HTTP、只提供上面两个证书下载链接和说明，不提供任何对话、记忆或控制接口。证书只应装在你自己信任的设备上。</p>
</main></body></html>
"""


class LanOnboardingHandler(BaseHTTPRequestHandler):
    """局域网普通 HTTP 引导页：只服务安装证书所需的两三个路径，不暴露 API、不带口令。"""

    server_version = "JarvisSetup"
    sys_version = ""
    ca_cert: Path = None  # type: ignore[assignment]
    ca_profile: Path = None  # type: ignore[assignment]

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        sys.stderr.write(f"  [lan-setup] {fmt % args}\n")

    def _send(self, code: int, ctype: str, data: bytes, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        try:
            path = urllib.parse.urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._send(200, "text/html; charset=utf-8", ONBOARD_HTML.encode("utf-8"))
            elif path == "/jarvis-ca.mobileconfig":
                self._send(200, "application/x-apple-aspen-config", self.ca_profile.read_bytes(), {
                    "Content-Disposition": 'attachment; filename="jarvis-ca.mobileconfig"',
                })
            elif path == "/jarvis-ca.crt":
                self._send(200, "application/x-x509-ca-cert", self.ca_cert.read_bytes(), {
                    "Content-Disposition": 'attachment; filename="jarvis-ca.crt"',
                })
            else:
                self._send(404, "text/plain; charset=utf-8", b"not found\n")
        except (BrokenPipeError, ConnectionError):
            pass

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        self._send(405, "text/plain; charset=utf-8", b"method not allowed\n")


class _QuietOnboardingServer(ThreadingHTTPServer):
    """iPad 下载完描述文件会立刻断开连接，别把这种正常断连打成异常堆栈。"""

    def handle_error(self, request, client_address) -> None:  # type: ignore[override]
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)


def make_onboarding_server(lan_ip: str, port: int, ca_cert: Path, ca_profile: Path) -> ThreadingHTTPServer:
    ipaddress.ip_address(lan_ip)
    ThreadingHTTPServer.allow_reuse_address = True
    handler = type("OnboardHandler", (LanOnboardingHandler,), {
        "ca_cert": ca_cert, "ca_profile": ca_profile,
    })
    srv = _QuietOnboardingServer((lan_ip, port), handler)
    srv.daemon_threads = True
    return srv


# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    hub: Hub = None  # type: ignore[assignment]
    auth_token: str | None = None
    ca_cert: Path | None = None
    server_version = "JarvisHub/" + __version__
    sys_version = ""

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        msg = re.sub(r"([?&]k=)[^&\s]+", r"\1***", fmt % args)
        if "/api/telemetry" in msg or "/api/state" in msg:
            return
        sys.stderr.write(f"  [web] {msg}\n")

    # ---- 响应工具 ----
    def _headers(self, code: int, ctype: str, length: int, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _json(self, obj: dict, code: int = 200) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._headers(code, "application/json; charset=utf-8", len(data))
        self.wfile.write(data)

    def _static(self, name: str) -> None:
        if name in ("", "/"):
            name = "index.html"
        name = name.lstrip("/")
        WEB_DIR_RESOLVED = WEB_DIR.resolve()
        target = (WEB_DIR_RESOLVED / name).resolve()
        if WEB_DIR_RESOLVED not in target.parents or not target.is_file():
            self._json({"ok": False, "error": "not found"}, 404)
            return
        data = target.read_bytes()
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if target.suffix == ".webmanifest":
            ctype = "application/manifest+json"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml", "application/manifest+json"):
            ctype += "; charset=utf-8"
        extra = {"Content-Security-Policy": CSP}
        self._headers(200, ctype, len(data), extra)
        self.wfile.write(data)

    def _body(self, limit: int) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self._json({"ok": False, "error": "bad content-length"}, 400)
            return None
        if length < 0 or length > limit:
            self._json({"ok": False, "error": "请求体过大"}, 413)
            return None
        return self.rfile.read(length) if length else b""

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        return origin in (f"http://{host}", f"https://{host}")

    def _authorized(self, parsed: urllib.parse.ParseResult) -> bool:
        """局域网 HTTPS 实例要求访问口令；本机回环实例 auth_token 为 None，不校验。"""
        if not self.auth_token:
            return True
        supplied = self.headers.get("X-Jarvis-Token") or (
            urllib.parse.parse_qs(parsed.query).get("k") or [""]
        )[0]
        return hmac.compare_digest(supplied.encode("utf-8"), self.auth_token.encode("utf-8"))

    def _deny_unauthorized(self) -> None:
        self._json({
            "ok": False, "auth_required": True,
            "error": "需要访问口令：请用启动终端里带 ?k= 的局域网链接打开本页。",
        }, 401)

    def handle(self) -> None:
        try:
            super().handle()
        except (ssl.SSLError, OSError, ConnectionError):
            pass  # 证书不受信任、扫描器或手机切后台断开连接时不打印堆栈

    # ---- GET ----
    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path == "/jarvis-ca.crt":
                if not self.ca_cert or not Path(self.ca_cert).is_file():
                    self._json({"ok": False, "error": "not found"}, 404)
                    return
                data = Path(self.ca_cert).read_bytes()
                self._headers(200, "application/x-x509-ca-cert", len(data), {
                    "Content-Disposition": 'attachment; filename="jarvis-ca.crt"',
                })
                self.wfile.write(data)
                return
            if path.startswith("/api/") and not self._authorized(parsed):
                self._deny_unauthorized()
                return
            if path == "/api/state":
                self._json(self.hub.state())
            elif path == "/api/telemetry":
                self._json(self.hub.telemetry())
            elif path == "/api/weather":
                qs = urllib.parse.parse_qs(parsed.query)
                self._json(self.hub.weather(
                    refresh=qs.get("refresh", ["0"])[0] == "1",
                    city=qs.get("city", [""])[0],
                ))
            elif path == "/favicon.ico":
                self._static("favicon.svg")
            else:
                self._static(path)
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001
            self._json({"ok": False, "error": f"服务器内部错误：{type(exc).__name__}: {exc}"}, 500)

    # ---- POST ----
    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if not self._authorized(parsed):
                self._deny_unauthorized()
                return
            if not self._origin_ok():
                self._json({"ok": False, "error": "只接受同源请求"}, 403)
                return
            if path == "/api/ask":
                raw = self._body(MAX_JSON_BODY)
                if raw is None:
                    return
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:  # noqa: BLE001
                    self._json({"ok": False, "error": "请求不是合法 JSON"}, 400)
                    return
                text = str(payload.get("text") or "")
                speak = bool(payload.get("speak"))
                self._json(self.hub.ask(text, speak=speak))
            elif path == "/api/voice":
                raw = self._body(MAX_AUDIO_BODY)
                if raw is None:
                    return
                ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                suffix = {
                    "audio/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".mp4",
                    "audio/x-m4a": ".m4a", "audio/mpeg": ".mp3", "audio/wav": ".wav",
                    "audio/x-wav": ".wav", "audio/aac": ".aac",
                }.get(ctype, ".webm")
                qs = urllib.parse.parse_qs(parsed.query)
                speak = qs.get("speak", ["0"])[0] == "1"
                self._json(self.hub.ask_audio(raw, suffix, speak=speak))
            elif path == "/api/speak":
                raw = self._body(MAX_JSON_BODY)
                if raw is None:
                    return
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:  # noqa: BLE001
                    self._json({"ok": False, "error": "请求不是合法 JSON"}, 400)
                    return
                # device="client"：不在 Mac 上发声，返回 mp3 字节由发起请求的设备（如 iPad）播放
                play = str(payload.get("device") or "") != "client"
                self._json(self.hub.speak(str(payload.get("text") or ""), play=play))
            elif path == "/api/settings":
                raw = self._body(MAX_JSON_BODY)
                if raw is None:
                    return
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:  # noqa: BLE001
                    self._json({"ok": False, "error": "请求不是合法 JSON"}, 400)
                    return
                result: dict = {}
                if "weather_city" in payload:
                    w = self.hub.set_weather_city(str(payload.get("weather_city") or ""))
                    if not w.get("ok"):
                        self._json({"ok": False, "error": w.get("error") or "城市不可用"}, 400)
                        return
                    result["weather_city"] = w.get("city_query", "")
                    result["weather"] = w
                if "tts_voice" in payload:
                    v = self.hub.set_tts_voice(str(payload.get("tts_voice") or ""))
                    if not v.get("ok"):
                        self._json({"ok": False, "error": v.get("error") or "音色不可用"}, 400)
                        return
                    result["tts_voice"] = v["tts_voice"]
                    result["tts_label"] = v.get("label", "")
                if "allow_shell" in payload:
                    self.hub.allow_shell = bool(payload["allow_shell"])
                result.update({"ok": True, "allow_shell": self.hub.allow_shell})
                self._json(result)
            elif path == "/api/reset":
                raw = self._body(MAX_JSON_BODY)
                if raw is None:
                    return
                with self.hub.ask_lock:
                    agent = self.hub.get_agent()
                    if agent is not None:
                        agent.reset_history()
                self._json({"ok": True})
            else:
                self._json({"ok": False, "error": "not found"}, 404)
        except BrokenPipeError:
            pass
        except Exception as exc:  # noqa: BLE001
            try:
                self._json({"ok": False, "error": f"服务器内部错误：{type(exc).__name__}: {exc}"}, 500)
            except Exception:  # noqa: BLE001
                pass


class TLSThreadingHTTPServer(ThreadingHTTPServer):
    """在已 accept 的连接上做 TLS 握手；握手放到处理线程里，避免一个坏连接卡住 accept。"""

    daemon_threads = True

    def __init__(self, addr, handler, ctx: ssl.SSLContext):
        self.tls_ctx = ctx
        super().__init__(addr, handler)

    def get_request(self):  # type: ignore[override]
        sock, addr = self.socket.accept()
        return self.tls_ctx.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), addr


def _bound_handler(hub: Hub, *, token: str | None = None, ca_cert: Path | None = None):
    return type("BoundHandler", (Handler,), {"hub": hub, "auth_token": token, "ca_cert": ca_cert})


def make_server(port: int = 7777, hub: Hub | None = None, *,
                token: str | None = None, ca_cert: Path | None = None) -> ThreadingHTTPServer:
    """只绑定 127.0.0.1 的 HTTP 实例；传入 token 可模拟需要口令的局域网实例（测试用）。"""
    hub = hub or Hub()
    ThreadingHTTPServer.allow_reuse_address = True
    srv = ThreadingHTTPServer(("127.0.0.1", port), _bound_handler(hub, token=token, ca_cert=ca_cert))
    srv.daemon_threads = True
    return srv


def make_lan_server(lan_ip: str, port: int, hub: Hub, token: str, ca_cert: Path,
                    tls_ctx: ssl.SSLContext) -> TLSThreadingHTTPServer:
    """只绑定一个局域网 IP 的 HTTPS 实例，所有 /api/* 都要求访问口令。"""
    ipaddress.ip_address(lan_ip)
    if not token:
        raise ValueError("局域网实例必须设置访问口令")
    ThreadingHTTPServer.allow_reuse_address = True
    return TLSThreadingHTTPServer((lan_ip, port), _bound_handler(hub, token=token, ca_cert=ca_cert), tls_ctx)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jarvis-web", description="启动贾维斯本地科幻 HUD 中枢")
    ap.add_argument("--port", type=int, default=7777, help="监听端口（默认 7777；--lan 时局域网 HTTPS 也用这个端口）")
    ap.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    ap.add_argument("--lan", action="store_true",
                    help="允许 iPad/手机在同一局域网访问：额外绑定本机局域网 IP 的 HTTPS，并要求访问口令")
    ap.add_argument("--lan-token", default="",
                    help="自定义局域网访问口令（字母/数字/-/_，4–64 位；会保存下来，之后重启沿用）")
    ap.add_argument("--new-lan-token", action="store_true", help="重新随机生成局域网访问口令（旧口令立即失效）")
    ap.add_argument("--lan-http-port", type=int, default=0,
                    help="局域网证书安装页的 HTTP 端口（默认 = --port + 1，例如 7778）")
    args = ap.parse_args(argv)

    hub = Hub()
    lan_ip = detect_lan_ip() if args.lan else ""
    if args.lan and not lan_ip:
        print("没有检测到局域网 IPv4 地址：请确认已连接 Wi-Fi 或网线后再用 --lan。", file=sys.stderr)
        return 1
    if args.lan_token and args.new_lan_token:
        print("--lan-token 和 --new-lan-token 只能二选一。", file=sys.stderr)
        return 1
    token = ""
    certs: dict | None = None
    lan_ctx: ssl.SSLContext | None = None
    if args.lan:
        try:
            token = resolve_lan_token(args.lan_token, rotate=args.new_lan_token)
            certs = ensure_tls_certs(lan_ip)
            lan_ctx = _tls_context(certs)
            profile = certs["ca_crt"].with_name("jarvis-ca.mobileconfig")
            profile.write_bytes(build_mobileconfig(certs["ca_crt"]))
            try:
                os.chmod(profile, 0o644)
            except OSError:
                pass
            certs["ca_profile"] = profile
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        except Exception as exc:  # noqa: BLE001
            print(f"准备 HTTPS 证书失败：{exc}", file=sys.stderr)
            return 1

    ca_cert = certs["ca_crt"] if certs else None
    try:
        srv = make_server(args.port, hub, ca_cert=ca_cert)
    except OSError as exc:
        print(f"端口 {args.port} 无法监听：{exc}\n可以换一个端口：jarvis web --port 7788", file=sys.stderr)
        return 1
    lan_srv: TLSThreadingHTTPServer | None = None
    if args.lan and lan_ctx is not None and ca_cert is not None:
        try:
            lan_srv = make_lan_server(lan_ip, args.port, hub, token, ca_cert, lan_ctx)
        except OSError as exc:
            srv.server_close()
            print(f"局域网地址 {lan_ip}:{args.port} 无法监听：{exc}\n可以换一个端口：jarvis web --lan --port 7788", file=sys.stderr)
            return 1

    setup_srv: ThreadingHTTPServer | None = None
    setup_port = 0
    setup_error = ""
    if lan_srv is not None and certs is not None:
        wanted = args.lan_http_port or (args.port + 1 if args.port < 65535 else 0)
        if wanted:
            try:
                setup_srv = make_onboarding_server(lan_ip, wanted, certs["ca_crt"], certs["ca_profile"])
                setup_port = wanted
            except OSError as exc:
                setup_error = str(exc)
                setup_srv = None

    url = f"http://127.0.0.1:{args.port}/"
    print("=" * 60)
    print("  J.A.R.V.I.S. // 神经中枢已上线")
    print(f"  本机打开：{url}")
    if lan_srv is not None:
        # 记到状态文件里，方便终端窗口关掉后仍能查找（仅本用户可读）
        lan_url = f"https://{lan_ip}:{args.port}/?k={token}"
        try:
            save_lan_info(lan_ip, args.port, token)
        except OSError:
            pass
        print("  iPad / 手机首次使用，按顺序两步：")
        if setup_srv is not None:
            print(f"    ① 装证书：http://{lan_ip}:{setup_port}/  （普通 HTTP 安装页，不会出现“访问此网站”）")
        else:
            hint = f"（引导页端口 {args.port + 1} 被占用：{setup_error}）" if setup_error else ""
            print(f"    ① 装证书 https://{lan_ip}:{args.port}/jarvis-ca.crt 或 AirDrop {certs['ca_profile']} {hint}")
        print("       打开后点“下载描述文件”→ 设置 → 已下载描述文件 → 安装 →")
        print("       设置 → 通用 → 关于本机 → 证书信任设置 → 开启 Jarvis Local CA 完全信任。")
        print(f"    ② 再打开：{lan_url}")
        print(f"    访问口令：{token}（固定口令，保存在 ~/.jarvis/lan.json；换口令用 --new-lan-token）")
        print(f"  局域网只绑定 {lan_ip}：HTTPS {args.port}" + (f" + 装证书页 HTTP {setup_port}" if setup_srv else "") + "；Ctrl-C 停止")
    else:
        print("  只监听本机回环地址（要让 iPad 访问请加 --lan）；Ctrl-C 停止")
    print("=" * 60, flush=True)
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    if lan_srv is not None:
        threading.Thread(target=lan_srv.serve_forever, daemon=True, name="jarvis-lan").start()
    if setup_srv is not None:
        threading.Thread(target=setup_srv.serve_forever, daemon=True, name="jarvis-setup").start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n中枢下线。")
    finally:
        if lan_srv is not None:
            lan_srv.shutdown()
            lan_srv.server_close()
        if setup_srv is not None:
            setup_srv.shutdown()
            setup_srv.server_close()
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

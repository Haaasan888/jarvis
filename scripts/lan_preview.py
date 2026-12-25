#!/usr/bin/env python3
"""验证局域网 HTTPS + 口令 + iPad 同款麦克风链路（Chromium 假麦克风）。

先启动：./bin/jarvis web --lan --port 7777 --no-open
用法：
    JARVIS_VOICE_WAV=/path/voice.wav python3 scripts/lan_preview.py
可选：JARVIS_HOME（默认读取 ~/.jarvis/lan.json）、JARVIS_SHOT_DIR。
脚本会：
  1. 不带口令访问局域网地址 → 页面提示需要访问口令，/api/state 返回 401；
  2. 用带 ?k= 的链接打开 → 地址栏去掉 k、口令存进 localStorage、页面拿到 15 个工具；
  3. 确认是安全上下文（isSecureContext=true，mediaDevices 可用）；
  4. 用假麦克风播放一段语音 → /api/voice 带口令上传 → whisper 识别 → 模型回答。
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
from pathlib import Path

from playwright.sync_api import sync_playwright

HOME = Path(os.environ.get("JARVIS_HOME", "~/.jarvis")).expanduser()
INFO = json.loads((HOME / "lan.json").read_text(encoding="utf-8"))
BASE = f"https://{INFO['lan_ip']}:{INFO['port']}"
TOKEN = INFO["token"]
OUT = Path(os.environ.get("JARVIS_SHOT_DIR", Path(__file__).resolve().parent.parent / "previews"))
WAV = os.environ.get("JARVIS_VOICE_WAV", "")
SHOT = OUT / "06-hud-lan-ipad.png"
OUT.mkdir(parents=True, exist_ok=True)


def wait_js(page, expression: str, timeout: float = 60000, interval: float = 0.25):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = page.evaluate(f"() => ({expression})")
        if last:
            return last
        time.sleep(interval)
    raise TimeoutError(f"等待超时：{expression}，最后值={last!r}")


def launch_args() -> list[str]:
    args = ["--ignore-certificate-errors"]
    if WAV and Path(WAV).is_file():
        args += [
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={WAV}",
        ]
    return args


def main() -> int:
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=launch_args())

        # 1) 没有口令的新设备
        ctx0 = browser.new_context(ignore_https_errors=True, viewport={"width": 1180, "height": 820})
        page0 = ctx0.new_page()
        page0.goto(BASE + "/", wait_until="domcontentloaded")
        wait_js(page0, "document.querySelector('#boot').classList.contains('done')", 15000)
        wait_js(page0, "document.querySelectorAll('.msg.error').length > 0", 10000)
        no_token = page0.evaluate("""async () => {
            const r = await fetch('/api/state');
            return {
                http: r.status,
                body: await r.json(),
                sys: document.querySelector('.msg.error .bubble')?.textContent,
                tools: document.querySelectorAll('.tool-chip').length,
            };
        }""")
        print("no token:", no_token)
        ctx0.close()

        # 2) 带 ?k= 的链接（等价于 iPad 第一次打开终端给出的地址）
        ctx = browser.new_context(
            ignore_https_errors=True, viewport={"width": 1180, "height": 820},
            permissions=["microphone"],
        )
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.goto(f"{BASE}/?k={urllib.parse.quote(TOKEN)}", wait_until="domcontentloaded")
        page.wait_for_selector("#boot.done", timeout=15000)
        wait_js(page, "document.querySelectorAll('.tool-chip').length >= 15", 10000)
        wait_js(page, "document.querySelector('#env-weather').textContent !== '定位中…' && document.querySelector('#env-weather').textContent !== '获取中…'", 20000)
        first = page.evaluate("""() => ({
            href: location.href,
            storedToken: (localStorage.getItem('jarvis.token') || '').length,
            secure: window.isSecureContext,
            mediaDevices: !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia),
            tools: document.querySelectorAll('.tool-chip').length,
            weather: document.querySelector('#env-weather').textContent,
            state: document.body.dataset.state,
        })""")
        print("with link:", first)
        time.sleep(1.5)
        page.screenshot(path=str(SHOT))

        # 3) 麦克风语音（假麦克风 + 局域网 HTTPS + 口令头）
        if WAV and Path(WAV).is_file():
            before = page.evaluate("document.querySelectorAll('.msg.user').length")
            page.click("#mic-btn")
            wait_js(page, "document.body.dataset.state === 'listening'", 8000)
            print("listening:", page.evaluate("document.querySelector('#state-text').textContent"))
            wait_js(
                page,
                f"document.querySelectorAll('.msg.user').length > {before} && "
                "document.querySelectorAll('.msg.bot .bubble').length > 0 && "
                "!document.querySelector('#send-btn').disabled",
                90000,
            )
            time.sleep(1.2)
            print("voice answer:", page.evaluate("""() => ({
                state: document.body.dataset.state,
                user: Array.from(document.querySelectorAll('.msg.user .bubble')).pop()?.textContent,
                bot: Array.from(document.querySelectorAll('.msg.bot .bubble')).pop()?.textContent,
                trace: Array.from(document.querySelectorAll('#trace .trace-chip')).map(e => e.textContent),
            })"""))
            page.screenshot(path=str(OUT / "07-hud-lan-voice.png"))
        else:
            print("跳过语音：未提供 JARVIS_VOICE_WAV")
        browser.close()
    print("errors:", errors or "none")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

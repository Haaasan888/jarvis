#!/usr/bin/env python3
"""用 Chromium 假麦克风播放一段真实合成语音，验证 HUD 的 麦克风→whisper→模型→回答 全链路。

用法：
    say -v Tingting -o voice.aiff "贾维斯，现在几点了？"
    ffmpeg -y -i voice.aiff -af "apad=pad_dur=2.6" -ar 16000 -ac 1 voice.wav
    JARVIS_VOICE_WAV=/path/voice.wav python3 scripts/voice_preview.py
需要先启动 ./bin/jarvis web，并保证 ~/.jarvis/models 下有 whisper 模型。
"""
from __future__ import annotations

import os
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

URL = os.environ.get("JARVIS_URL", "http://127.0.0.1:7777/")
OUT = Path(os.environ.get("JARVIS_SHOT_DIR", Path(__file__).resolve().parent.parent / "previews"))
WAV = os.environ.get("JARVIS_VOICE_WAV", "")
if not WAV or not Path(WAV).is_file():
    print("请用 JARVIS_VOICE_WAV 指定一段 16k 单声道 wav（末尾留 2 秒以上静音）", file=sys.stderr)
    sys.exit(2)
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


def reset_history() -> None:
    req = urllib.request.Request(
        URL.rstrip("/") + "/api/reset", data=b"{}",
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception as exc:  # noqa: BLE001
        print("警告：清空历史失败：", exc, file=sys.stderr)


def main() -> int:
    reset_history()
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                f"--use-file-for-fake-audio-capture={WAV}",
            ],
        )
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, permissions=["microphone"])
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.goto(URL, wait_until="domcontentloaded")
        page.wait_for_selector("#boot.done", timeout=15000)
        before = page.evaluate("document.querySelectorAll('.msg.user').length")
        page.click("#mic-btn")
        wait_js(page, "document.body.dataset.state === 'listening'", 8000)
        time.sleep(1.2)
        page.screenshot(path=str(OUT / "04-hud-listening.png"))
        print("listening:", page.evaluate("""() => ({
            state: document.body.dataset.state,
            micClass: document.querySelector('#mic-btn').className,
            stateText: document.querySelector('#state-text').textContent,
        })"""))
        # 说完停顿后自动停止 → 识别 → 模型 → 回答
        wait_js(
            page,
            f"document.querySelectorAll('.msg.user').length > {before} && document.querySelectorAll('.msg.bot .bubble').length > 0 && document.querySelector('.msg.bot .bubble').textContent.length > 0 && !document.querySelector('#send-btn').disabled",
            75000,
        )
        time.sleep(1.5)
        page.screenshot(path=str(OUT / "05-hud-voice-answer.png"))
        print("voice answer:", page.evaluate("""() => ({
            state: document.body.dataset.state,
            user: Array.from(document.querySelectorAll('.msg.user .bubble')).pop()?.textContent,
            bot: Array.from(document.querySelectorAll('.msg.bot .bubble')).pop()?.textContent,
            trace: Array.from(document.querySelectorAll('#trace .trace-chip')).map(e => e.textContent),
            lat: document.querySelector('#core-lat').textContent,
        })"""))
        browser.close()
    print("errors:", errors or "none")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

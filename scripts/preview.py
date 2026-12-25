#!/usr/bin/env python3
"""用真实 Chromium 打开本地贾维斯 HUD，跑一段交互并保存截图。

用法：先启动 ./bin/jarvis web（默认 7777），再运行：
    python3 scripts/preview.py
可选环境变量：JARVIS_URL、JARVIS_SHOT_DIR。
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
OUT.mkdir(parents=True, exist_ok=True)


def wait_js(page, expression: str, timeout: float = 30000, interval: float = 0.25):
    """轮询页面表达式。CSP 不含 unsafe-eval，Playwright 的 wait_for_function 会被拦，所以用 evaluate 轮询。"""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = page.evaluate(f"() => ({expression})")
        if last:
            return last
        time.sleep(interval)
    raise TimeoutError(f"等待超时：{expression}，最后值={last!r}")


def reset_history() -> None:
    """通过 HTTP 清空运行中中枢的对话历史（含内存里的 Agent），让截图可重复。"""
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
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=1)
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.goto(URL, wait_until="domcontentloaded")
        page.wait_for_selector("#boot.done", timeout=15000)
        wait_js(page, "document.querySelector('#cpu-val').textContent !== '—'", 10000)
        time.sleep(1.2)
        page.screenshot(path=str(OUT / "01-hud-idle.png"))
        print("idle:", page.evaluate("""() => ({
            state: document.body.dataset.state,
            model: document.querySelector('#model-chip').textContent,
            tools: document.querySelectorAll('.tool-chip').length,
            facts: document.querySelectorAll('#fact-list li').length,
            weather: document.querySelector('#env-weather').textContent,
            cpu: document.querySelector('#cpu-val').textContent,
            clock: document.querySelector('#clock-time').textContent,
        })"""))

        # 真实提问：模型 + 本机工具链
        page.fill("#cmd", "现在几点了？再告诉我今天适合穿什么。")
        page.press("#cmd", "Enter")
        wait_js(page, "document.querySelectorAll('.msg.bot').length >= 1 && !!document.querySelector('.msg.bot .bubble') && document.querySelector('.msg.bot .bubble').textContent.length > 0 && !document.querySelector('#send-btn').disabled", 60000)
        time.sleep(1.8)
        page.screenshot(path=str(OUT / "02-hud-answer.png"))
        print("answer:", page.evaluate("""() => ({
            state: document.body.dataset.state,
            bot: Array.from(document.querySelectorAll('.msg.bot .bubble')).pop()?.textContent,
            trace: Array.from(document.querySelectorAll('#trace .trace-chip')).map(e => e.textContent),
            lat: document.querySelector('#core-lat').textContent,
            activeTools: Array.from(document.querySelectorAll('.tool-chip.active')).map(e => e.dataset.tool),
        })"""))

        # 打开终端授权开关（仅前端确认，不真正执行命令）
        page.click("#toggle-shell")
        wait_js(page, "document.querySelector('#toggle-shell').getAttribute('aria-pressed') === 'true'", 5000)
        print("allow_shell:", page.evaluate("document.querySelector('#toggle-shell').getAttribute('aria-pressed')"))
        page.click("#toggle-shell")
        wait_js(page, "document.querySelector('#toggle-shell').getAttribute('aria-pressed') === 'false'", 5000)
        time.sleep(3.9)  # 等提示气泡消失，再拍窄屏

        # 窄屏（手机）响应式截图
        page.set_viewport_size({"width": 430, "height": 932})
        time.sleep(1.0)
        page.screenshot(path=str(OUT / "03-hud-mobile.png"))

        # 浅层性能：帧时间与资源数量（仅参考）
        page.set_viewport_size({"width": 1600, "height": 1000})
        time.sleep(0.6)
        print("resources:", page.evaluate("performance.getEntriesByType('resource').length"))
        browser.close()
    print("errors:", errors or "none")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

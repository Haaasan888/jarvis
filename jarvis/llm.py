"""OpenAI 兼容的 /chat/completions 客户端（只用标准库，支持工具调用）。"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request

from . import __version__


class LLMError(RuntimeError):
    pass


def chat(
    base_url: str,
    api_key: str,
    model: str,
    messages: list[dict],
    tools: list[dict] | None = None,
    timeout: float = 90,
    temperature: float = 0.3,
    retries: int = 1,
) -> dict:
    """调用模型，返回 choices[0].message。失败抛出带可读原因的 LLMError。"""
    body: dict = {"model": model, "messages": messages, "temperature": temperature}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "User-Agent": f"jarvis/{__version__}",
    }
    last: LLMError | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(base_url + "/chat/completions", data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            choices = payload.get("choices") or []
            if not choices:
                raise LLMError(f"模型返回空 choices：{str(payload)[:300]}")
            return choices[0]["message"]
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")[:500]
            last = LLMError(f"模型接口 HTTP {exc.code}：{text}")
            if exc.code < 500 and exc.code != 429:
                break
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as exc:
            last = LLMError(f"模型接口连接失败：{exc}")
        except json.JSONDecodeError as exc:
            last = LLMError(f"模型接口返回了非 JSON：{exc}")
            break
        if attempt < retries:
            time.sleep(1.5)
    raise last or LLMError("模型调用失败")

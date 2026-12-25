"""配置与路径。运行期数据（记忆、笔记、历史、模型）都在 ~/.jarvis，可用 JARVIS_HOME 覆盖。"""
from __future__ import annotations

import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OPENCODE_CONFIG = Path(
    os.environ.get("OPENCODE_CONFIG", "~/.config/opencode/opencode.json")
).expanduser()

DEFAULTS = {
    "assistant_name": "贾维斯",
    "user_title": "先生",
    "voice": "Tingting",
    "voice_rate": 200,
    "tts_engine": "auto",  # auto: 优先 edge-tts 神经音色，不可用时回退 macOS say；say: 强制用系统音色
    "tts_voice": "zh-CN-YunyangNeural",
    "tts_rate": "+4%",
    "tts_pitch": "-2Hz",
    "whisper_bin": "whisper-cli",
    "whisper_model": "~/.jarvis/models/ggml-large-v3-turbo-q5_0.bin",
    "whisper_lang": "zh",
    "whisper_prompt": "以下是普通话的句子，请用简体中文回答。",
    "whisper_threads": 4,
    "audio_device": "auto",
    "max_steps": 8,
    "request_timeout": 90,
    "shell_timeout": 30,
    "max_history": 20,
    "screenshot_dir": "~/Desktop",
}


def home() -> Path:
    p = Path(os.environ.get("JARVIS_HOME", "~/.jarvis")).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    path = home() / "config.json"
    if path.exists():
        try:
            cfg.update(json.loads(path.read_text(encoding="utf-8")))
        except Exception as exc:  # noqa: BLE001
            raise SystemExit(f"配置文件 {path} 不是合法 JSON：{exc}")
    return cfg


def save_config_updates(updates: dict) -> dict:
    """把少量用户偏好（如 weather_city）合并写入 ~/.jarvis/config.json，不覆盖其它键。"""
    path = home() / "config.json"
    current: dict = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"现有配置文件 {path} 不是合法 JSON，未改动：{exc}") from exc
        if not isinstance(loaded, dict):
            raise RuntimeError(f"现有配置文件 {path} 顶层不是对象，未改动")
        current = loaded
    current.update(updates)
    tmp = path.with_name(f".config.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)
    return current


def resolve_provider(cfg: dict) -> tuple[str, str, str, str]:
    """返回 (base_url, api_key, model, 来源说明)。

    优先级：环境变量 JARVIS_* > ~/.jarvis/config.json > OpenCode 配置里的默认模型。
    复用 OpenCode 已有配置，是为了不让用户为同一个模型再填一遍密钥。
    """
    base = os.environ.get("JARVIS_BASE_URL") or cfg.get("base_url")
    key = os.environ.get("JARVIS_API_KEY") or cfg.get("api_key")
    model = os.environ.get("JARVIS_MODEL") or cfg.get("model")
    source = "环境变量 / ~/.jarvis/config.json"
    if not (base and key and model):
        if not OPENCODE_CONFIG.exists():
            raise RuntimeError(
                "找不到模型配置：请设置 JARVIS_BASE_URL / JARVIS_API_KEY / JARVIS_MODEL，"
                f"或提供 OpenCode 配置 {OPENCODE_CONFIG}"
            )
        oc = json.loads(OPENCODE_CONFIG.read_text(encoding="utf-8"))
        pid, _, mid = (oc.get("model") or "").partition("/")
        prov = (oc.get("provider") or {}).get(pid)
        if not prov:
            raise RuntimeError(f"{OPENCODE_CONFIG} 里找不到默认模型提供方 {pid!r}")
        opts = prov.get("options") or {}
        base = base or opts.get("baseURL")
        key = key or opts.get("apiKey")
        model = model or mid
        source = f"{OPENCODE_CONFIG}（提供方 {pid}）"
    if not (base and key and model):
        raise RuntimeError("模型配置不完整：需要 base_url、api_key、model 三项")
    return str(base).rstrip("/"), str(key), str(model), source

"""天气查询（wttr.in）：HUD 与工具层共用，避免两处口径不一致。"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import TypedDict


class WeatherError(RuntimeError):
    """查不到城市或网络失败。"""


class Weather(TypedDict):
    ok: bool
    city: str
    region: str
    temp: int
    feels: int
    humidity: int
    wind: str
    desc: str
    updated: str
    forecast: list[dict]


_ZH = [
    ("patchy rain nearby", "附近有零星小雨"), ("patchy light drizzle", "零星毛毛雨"),
    ("light drizzle", "毛毛雨"), ("light freezing rain", "冻毛毛雨"), ("freezing rain", "冻雨"),
    ("moderate or heavy rain shower", "中到大雨"), ("torrential rain shower", "暴雨"),
    ("light rain shower", "小阵雨"), ("moderate or heavy rain", "中到大雨"), ("light rain", "小雨"),
    ("moderate rain", "中雨"), ("heavy rain", "大雨"), ("rain", "雨"),
    ("moderate or heavy snow showers", "中到大雪"), ("light snow showers", "小阵雪"),
    ("moderate or heavy snow", "中到大雪"), ("light snow", "小雪"), ("heavy snow", "大雪"), ("snow", "雪"),
    ("thundery outbreaks possible", "可能有雷暴"), ("thundery outbreaks in nearby", "附近有雷暴"),
    ("patchy sleet nearby", "附近有雨夹雪"), ("sleet", "雨夹雪"), ("blizzard", "暴风雪"),
    ("patchy light rain with thunder", "局部雷阵雨"), ("moderate or heavy rain with thunder", "雷阵雨"),
    ("smoky haze", "烟霾"), ("haze", "霾"), ("mist", "薄雾"), ("fog", "雾"), ("freezing fog", "冻雾"),
    ("overcast", "阴"), ("partly cloudy", "局部多云"), ("cloudy", "多云"),
    ("sunny", "晴"), ("clear", "晴朗"),
]


def zh_desc(desc: str) -> str:
    """wttr 的 lang_zh 经常仍返回英文，这里按关键词兜底翻译。"""
    d = (desc or "").strip().lower()
    for en, zh in _ZH:
        if en in d:
            return zh
    return desc or "—"


_CACHE: dict[str, tuple[float, Weather]] = {}
_CACHE_LOCK = threading.Lock()
CACHE_TTL = 600.0


def cached_weather(city: str = "", refresh: bool = False, ttl: float = CACHE_TTL) -> Weather:
    """同进程内共享缓存：HUD 与工具读到的是同一次定位结果，避免 wttr 出口节点漂移。"""
    key = (city or "").strip()
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and not refresh and time.time() - hit[0] < ttl:
            return hit[1]
        data = fetch_weather(key)
        _CACHE[key] = (time.time(), data)
        return data


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def fetch_weather(city: str = "", timeout: float = 12) -> Weather:
    q = urllib.parse.quote((city or "").strip())
    url = f"https://wttr.in/{q}?format=j1&lang=zh"
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        if exc.code >= 400:
            raise WeatherError(f"未找到这个城市（wttr.in 返回 HTTP {exc.code}）") from exc
        raise WeatherError(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise WeatherError(str(exc)) from exc
    cur = (data.get("current_condition") or [{}])[0]

    def pick(key: str) -> str:
        arr = cur.get(key) or []
        return str((arr[0] or {}).get("value", "")) if arr else ""

    def val(block: dict, key: str) -> str:
        arr = block.get(key) or [{}]
        return str((arr[0] or {}).get("value", "") or "")

    area = (data.get("nearest_area") or [{}])[0]
    area_name = val(area, "areaName")
    country = val(area, "country")
    try:
        temp = int(float(cur.get("temp_C") or 0))
        feels = int(float(cur.get("FeelsLikeC") or 0))
        humidity = int(float(cur.get("humidity") or 0))
    except (TypeError, ValueError) as exc:
        raise WeatherError("天气数据格式异常") from exc
    forecast: list[dict] = []
    for day in data.get("weather") or []:
        try:
            hours = day.get("hourly") or []
            noon = hours[4] if len(hours) > 4 else (hours[0] if hours else {})
            raw = noon.get("lang_zh") or noon.get("weatherDesc") or [{}]
            fdesc = zh_desc(str((raw[0] or {}).get("value", "")))
            forecast.append({
                "date": str(day.get("date") or "")[5:],
                "min": int(float(day.get("mintempC") or 0)),
                "max": int(float(day.get("maxtempC") or 0)),
                "desc": fdesc,
            })
        except (TypeError, ValueError, IndexError):
            continue
    return {
        "ok": True,
        "city": city or area_name or "当前位置",
        "region": " · ".join(x for x in (area_name, country) if x),
        "temp": temp,
        "feels": feels,
        "humidity": humidity,
        "wind": str(cur.get("windspeedKmph") or ""),
        "desc": zh_desc(pick("lang_zh") or pick("weatherDesc")),
        "updated": time.strftime("%H:%M"),
        "forecast": forecast[:3],
    }

"""耳朵和嘴巴：ffmpeg 录音、whisper.cpp 识别、macOS say 说话。"""
from __future__ import annotations

import hashlib
import os
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .config import PROJECT_ROOT, home, load_config


class VoiceError(RuntimeError):
    pass


def _find(binary: str, extra: tuple[str, ...] = ()) -> str:
    p = shutil.which(binary)
    if p:
        return p
    for e in extra:
        if Path(e).exists():
            return e
    raise VoiceError(f"找不到可执行文件 {binary}（macOS 可用 brew install 安装）")


def ffmpeg_bin() -> str:
    return _find("ffmpeg", ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg"))


def whisper_bin(cfg: dict) -> str:
    return _find(cfg.get("whisper_bin") or "whisper-cli", ("/opt/homebrew/bin/whisper-cli", "/usr/local/bin/whisper-cli"))


def list_input_devices() -> tuple[list[tuple[int, str, bool]], str | None]:
    """返回 ([(ffmpeg 音频设备序号, 名称, 是否默认输入)], 默认输入名称)。"""
    try:
        out = subprocess.run(
            [ffmpeg_bin(), "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
            capture_output=True, text=True, timeout=15,
        ).stderr
    except Exception:  # noqa: BLE001
        return [], None
    names: dict[int, str] = {}
    in_audio = False
    for line in out.splitlines():
        if "AVFoundation audio devices" in line:
            in_audio = True
            continue
        if "AVFoundation video devices" in line:
            in_audio = False
            continue
        m = re.search(r"\[(\d+)\]\s+(.*?)\s+\[uid:", line)
        if in_audio and m:
            names[int(m.group(1))] = m.group(2).strip()
    default_name = None
    try:
        sp = subprocess.run(["system_profiler", "SPAudioDataType"], capture_output=True, text=True, timeout=25).stdout
        cur = None
        for line in sp.splitlines():
            if line.startswith("        ") and not line.startswith("          ") and line.strip().endswith(":"):
                cur = line.strip()[:-1]
            elif "Default Input Device: Yes" in line:
                default_name = cur
    except Exception:  # noqa: BLE001
        pass
    devices = [(i, n, n == default_name) for i, n in sorted(names.items())]
    return devices, default_name


def audio_device_arg(cfg: dict) -> str:
    dev = str(cfg.get("audio_device") or "auto")
    if dev and dev != "auto":
        return dev if dev.startswith(":") else f":{dev}"
    devices, default_name = list_input_devices()
    for i, name, is_default in devices:
        if is_default:
            return f":{i}"
    return f":{devices[0][0]}" if devices else ":0"


def record(out_path: str | Path, cfg: dict | None = None, max_seconds: float = 20.0,
           start_timeout: float = 10.0, silence_db: int = -35, silence_sec: float = 1.2) -> dict:
    """录一段话，说到停顿自动停。返回 {path, speech, reason, seconds, bytes}。"""
    cfg = cfg or load_config()
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin(), "-hide_banner", "-nostdin", "-f", "avfoundation",
        "-i", audio_device_arg(cfg),
        "-ar", "16000", "-ac", "1",
        "-af", f"silencedetect=noise={silence_db}dB:d={silence_sec}",
        "-y", str(out),
    ]
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, text=True, bufsize=1,
        )
    except OSError as exc:
        raise VoiceError(f"启动录音失败：{exc}") from exc

    lines: queue.Queue = queue.Queue()

    def _reader(stream):
        try:
            for ln in stream:
                lines.put(ln)
        finally:
            lines.put(None)

    threading.Thread(target=_reader, args=(proc.stderr,), daemon=True).start()
    started = time.time()
    speech_seen = False
    speech_at = 0.0
    reason = "max_seconds"
    try:
        while True:
            elapsed = time.time() - started
            if elapsed > max_seconds:
                reason = "max_seconds"
                break
            if not speech_seen and elapsed > start_timeout:
                reason = "no_speech"
                break
            try:
                line = lines.get(timeout=0.1)
            except queue.Empty:
                continue
            if line is None:
                reason = "ffmpeg_exit"
                break
            if "silence_end:" in line and not speech_seen:
                speech_seen = True
                speech_at = time.time()
            elif "silence_start:" in line and speech_seen and time.time() - speech_at >= 0.25:
                reason = "silence"
                break
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.stderr is not None:
            try:
                proc.stderr.close()
            except Exception:  # noqa: BLE001
                pass
    size = out.stat().st_size if out.exists() else 0
    if size == 0:
        raise VoiceError("录音文件是空的：可能麦克风没有权限或被别的程序占用了")
    return {
        "path": str(out),
        "speech": speech_seen,
        "reason": reason,
        "seconds": round(time.time() - started, 2),
        "bytes": size,
    }


def transcribe(path: str | Path, cfg: dict | None = None) -> str:
    """把任意音频/视频文件转成文字。"""
    cfg = cfg or load_config()
    src = Path(str(path)).expanduser()
    if not src.exists():
        raise VoiceError(f"音频文件不存在：{src}")
    model = Path(str(cfg.get("whisper_model") or "")).expanduser()
    if not model.exists():
        raise VoiceError(
            f"找不到语音模型 {model}；下载命令：curl -L -o {model} "
            f"https://hf-mirror.com/ggerganov/whisper.cpp/resolve/main/{model.name}"
        )
    wbin = whisper_bin(cfg)
    with tempfile.TemporaryDirectory(prefix="jarvis-stt-") as td:
        wav = str(Path(td) / "in.wav")
        cp = subprocess.run(
            [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
             "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", wav],
            capture_output=True, text=True, timeout=120,
        )
        if cp.returncode != 0:
            raise VoiceError(f"音频解码失败：{(cp.stderr or '').strip()[:300]}")
        base = str(Path(td) / "out")
        cmd = [
            wbin, "-m", str(model), "-f", wav,
            "-l", str(cfg.get("whisper_lang") or "zh"),
            "-otxt", "-of", base, "-nt", "-np",
            "-t", str(int(cfg.get("whisper_threads") or 4)),
        ]
        prompt = str(cfg.get("whisper_prompt") or "").strip()
        if prompt:
            cmd += ["--prompt", prompt]
        try:
            cp = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired as exc:
            raise VoiceError("whisper 识别超时（300 秒）") from exc
        if cp.returncode != 0:
            raise VoiceError(f"whisper 识别失败（退出码 {cp.returncode}）：{(cp.stderr or cp.stdout)[-400:]}")
        txt = Path(base + ".txt")
        text = txt.read_text(encoding="utf-8") if txt.exists() else ""
    text = re.sub(r"\[[^\]]*\]", "", text)  # 去掉 [音乐] 之类的标记
    text = re.sub(r"\s+", " ", text).strip()
    return text


def clean_for_speech(text: str) -> str:
    t = text or ""
    t = re.sub(r"```[\s\S]*?```", " （代码略） ", t)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = re.sub(r"https?://\S+", "链接", t)
    t = re.sub(r"[*_#>]+", "", t)
    t = re.sub(r"^\s*[-•]\s*", "", t, flags=re.M)
    t = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]", "", t)  # emoji 不朗读
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


# edge-tts 神经音色：比 macOS 自带的 Tingting 自然得多，带语气和停顿。
# 需要联网（微软语音服务）；不可用时自动回退到本机 say。
EDGE_VOICES = {
    "zh-CN-YunyangNeural": "云扬 · 沉稳男声（默认，像管家）",
    "zh-CN-YunxiNeural": "云希 · 清朗男声（年轻、有朝气）",
    "zh-CN-YunjianNeural": "云健 · 浑厚男声（有力、故事感）",
    "zh-CN-XiaoxiaoNeural": "晓晓 · 温暖女声（自然、耐听）",
    "zh-CN-XiaoyiNeural": "晓伊 · 灵动女声（轻快、活泼）",
    "say": "系统音色（Tingting / say，离线可用）",
}
DEFAULT_EDGE_VOICE = "zh-CN-YunyangNeural"


def edge_tts_bin(cfg: dict | None = None) -> str | None:
    """找 edge-tts 可执行文件：环境变量/配置 > PATH > 项目 .venv > ~/.jarvis/venv。"""
    cfg = cfg or {}
    explicit = os.environ.get("JARVIS_EDGE_TTS") or str(cfg.get("edge_tts_bin") or "")
    if explicit:
        p = Path(explicit).expanduser()
        if p.exists():
            return str(p)
    found = shutil.which("edge-tts")
    if found:
        return found
    for p in (
        PROJECT_ROOT / ".venv" / "bin" / "edge-tts",
        home() / "venv" / "bin" / "edge-tts",
        Path("/opt/homebrew/bin/edge-tts"),
        Path("/usr/local/bin/edge-tts"),
    ):
        if p.exists():
            return str(p)
    return None


def synthesize_say(text: str, cfg: dict | None = None) -> tuple[bytes, float, str]:
    """用系统 say 合成到临时文件再转 mp3，返回 (mp3 字节, 秒数, mime)，供浏览器在设备端播放。"""
    cfg = cfg or load_config()
    clean = clean_for_speech(text)[:1500]
    if not clean:
        raise VoiceError("没有可朗读的内容")
    voice_name = str(cfg.get("voice") or "Tingting")
    rate = str(int(cfg.get("voice_rate") or 200))
    ffmpeg = ffmpeg_bin()
    with tempfile.TemporaryDirectory(prefix="jarvis-say-") as td:
        aiff = Path(td) / "out.aiff"
        mp3 = Path(td) / "out.mp3"
        attempts = [["say", "-v", voice_name, "-r", rate, "-o", str(aiff), clean],
                    ["say", "-r", rate, "-o", str(aiff), clean]]
        last = None
        ok = False
        for cmd in attempts:
            last = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
            if last.returncode == 0 and aiff.exists() and aiff.stat().st_size > 200:
                ok = True
                break
        if not ok:
            raise VoiceError(f"say 合成失败：{((last.stderr if last else '') or '').strip()[:200]}")
        conv = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(aiff),
             "-codec:a", "libmp3lame", "-q:a", "4", str(mp3)],
            capture_output=True, text=True, timeout=60,
        )
        if conv.returncode != 0 or not mp3.exists() or mp3.stat().st_size < 200:
            raise VoiceError(f"say 音频转码失败：{(conv.stderr or '').strip()[:200]}")
        data = mp3.read_bytes()
        secs = _ffprobe_duration(mp3) or min(75.0, 0.5 + len(clean) * 0.24)
    return data, round(secs, 1), "audio/mpeg"


def _ffprobe_duration(path: Path) -> float | None:
    ffprobe = shutil.which("ffprobe") or "/opt/homebrew/bin/ffprobe"
    if not Path(ffprobe).exists():
        return None
    try:
        cp = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=10,
        )
        return float(cp.stdout.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def synthesize_edge(text: str, cfg: dict | None = None) -> tuple[Path, float]:
    """用 edge-tts 合成语音并缓存到 ~/.jarvis/tts-cache，返回 (音频文件, 秒数)。"""
    cfg = cfg or load_config()
    binary = edge_tts_bin(cfg)
    if not binary:
        raise VoiceError("没有安装 edge-tts（可运行 .venv/bin/pip install edge-tts，或继续用系统 say）")
    name = str(cfg.get("tts_voice") or DEFAULT_EDGE_VOICE)
    if name not in EDGE_VOICES or name == "say":
        raise VoiceError(f"不是 edge-tts 音色：{name}")
    rate = str(cfg.get("tts_rate") or "+4%")
    pitch = str(cfg.get("tts_pitch") or "+0Hz")
    clean = clean_for_speech(text)[:1500]
    if not clean:
        raise VoiceError("没有可朗读的内容")
    cache = home() / "tts-cache"
    cache.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{name}|{rate}|{pitch}|{clean}".encode("utf-8")).hexdigest()[:24]
    out = cache / f"{key}.mp3"
    if not (out.exists() and out.stat().st_size > 1000):
        tmp = cache / f".{key}.{os.getpid()}.tmp.mp3"
        cmd = [binary, "--voice", name, f"--rate={rate}", f"--pitch={pitch}",
               "--text", clean, "--write-media", str(tmp)]
        try:
            cp = subprocess.run(cmd, capture_output=True, text=True, timeout=35)
        except subprocess.TimeoutExpired as exc:
            tmp.unlink(missing_ok=True)
            raise VoiceError("edge-tts 合成超时（可能网络不通）") from exc
        if cp.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 500:
            tmp.unlink(missing_ok=True)
            detail = ((cp.stderr or cp.stdout or "").strip()[-200:]) or f"退出码 {cp.returncode}"
            raise VoiceError(f"edge-tts 合成失败：{detail}")
        os.replace(tmp, out)
        # 只保留最近 80 条缓存
        files = sorted(cache.glob("*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[80:]:
            old.unlink(missing_ok=True)
    secs = _ffprobe_duration(out)
    if not secs or secs <= 0:
        secs = round(min(75.0, 0.5 + len(clean) * 0.24), 1)
    return out, round(secs, 1)


def speak(text: str, cfg: dict | None = None, out: str | None = None) -> str | None:
    """用 macOS say 朗读；out 给了就只生成音频文件不播放。"""
    cfg = cfg or load_config()
    clean = clean_for_speech(text)
    if not clean:
        return None
    voice = str(cfg.get("voice") or "Tingting")
    rate = str(int(cfg.get("voice_rate") or 200))
    base = ["say", "-r", rate]
    if out:
        base += ["-o", str(out)]
    attempts = [base + ["-v", voice, clean], base + [clean]]  # 指定音色失败就退回系统默认音色
    last = None
    for cmd in attempts:
        cp = subprocess.run(cmd, capture_output=True, text=True)
        if cp.returncode == 0:
            return out
        last = cp
    raise VoiceError(f"say 朗读失败：{((last.stderr if last else '') or '').strip()[:200]}")

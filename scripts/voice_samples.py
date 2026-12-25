#!/usr/bin/env python3
"""生成朗读音色试听样音到 previews/voice-samples/。

用法：python3 scripts/voice_samples.py
每个神经音色用 edge-tts 合成 mp3；系统音色用 say 合成后再转 mp3（尽量保持同句对照）。
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jarvis import voice  # noqa: E402
from jarvis.config import load_config  # noqa: E402

SENTENCE = "晚上好，现在外面零下三度，还飘着一点霾。出门记得把口罩戴上，路上慢点。"
OUT = ROOT / "previews" / "voice-samples"


def main() -> int:
    cfg = dict(load_config())
    avoid = os.environ.get("JARVIS_HOME")
    # 样音生成不需要写真实 ~/.jarvis，放到临时目录
    os.environ["JARVIS_HOME"] = tempfile.mkdtemp(prefix="jarvis-voice-samples-")
    OUT.mkdir(parents=True, exist_ok=True)
    for name, label in voice.EDGE_VOICES.items():
        slug = name.replace("zh-CN-", "").lower()
        if name == "say":
            aiff = Path(os.environ["JARVIS_HOME"]) / "say.aiff"
            voice.speak(SENTENCE, cfg, out=str(aiff))
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(aiff),
                            "-codec:a", "libmp3lame", "-q:a", "4", str(OUT / f"{slug}.mp3")], check=True)
            print(f"{slug}.mp3  {label}")
            continue
        vcfg = {**cfg, "tts_voice": name}
        path, secs = voice.synthesize_edge(SENTENCE, vcfg)
        (OUT / f"{slug}.mp3").write_bytes(path.read_bytes())
        print(f"{slug}.mp3  {secs:.1f}s  {label}")
    if avoid is None:
        os.environ.pop("JARVIS_HOME", None)
    else:
        os.environ["JARVIS_HOME"] = avoid
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

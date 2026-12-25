"""后台定时提醒：到点写日志、说话、弹系统通知。由 tools.set_timer 以独立进程启动。"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time

from .config import home, load_config


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jarvis-timer")
    ap.add_argument("--seconds", type=float, required=True)
    ap.add_argument("--label", required=True)
    args = ap.parse_args(argv)

    time.sleep(max(0.0, args.seconds))
    cfg = load_config()
    now = dt.datetime.now().astimezone()
    entry = {"ts": now.isoformat(timespec="seconds"), "label": args.label, "seconds": args.seconds}
    with (home() / "timers.log").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    if os.environ.get("JARVIS_TIMER_SILENT"):
        return 0

    message = f"定时提醒：{args.label}"
    title = str(cfg.get("assistant_name") or "贾维斯")
    try:
        subprocess.run(
            ["say", "-v", str(cfg.get("voice") or "Tingting"), "-r", str(int(cfg.get("voice_rate") or 200)),
             f"先生，{message}"],
            timeout=90, capture_output=True,
        )
    except Exception:  # noqa: BLE001
        pass
    try:
        script = "on run argv\n display notification (item 1 of argv) with title (item 2 of argv)\nend run"
        subprocess.run(["osascript", "-e", script, message, title], timeout=15, capture_output=True)
    except Exception:  # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

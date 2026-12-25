#!/usr/bin/env python3
"""生成 macOS 本地快捷启动台 App：`Jarvis 启动台.app`。

用法（改了图标或 AppleScript 后重跑即可，幂等）：
    python3 scripts/make_launcher.py
默认安装到 ~/Applications/Jarvis 启动台.app，也可以 `--out /Applications` 装到系统应用目录，
或 `--out .` 放进项目目录（已 gitignore）。启动台的动作都在 scripts/launcher.py 里。
"""
from __future__ import annotations

import argparse
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "Jarvis 启动台.app"
PYTHON = "/usr/bin/python3"
ICON_SRC = ROOT / "web" / "icon-512.png"

APPLESCRIPT = """on run
	set pyPath to "__PYTHON__"
	set launcherPath to "__LAUNCHER__"
	set projectDir to "__PROJECT__"
	set choices to {"▶ 打开 HUD（没启动就先在后台启动）", "⟳ 重启服务（局域网 HTTPS）", "■ 停止服务", "⌘ 复制 iPad 链接（含口令）", "🩺 运行体检 doctor", "📜 查看运行日志", "取消"}
	set picked to choose from list choices with title "Jarvis 启动台" with prompt "想让贾维斯做什么？" default items {item 1 of choices} OK button name "执行" cancel button name "取消"
	if picked is false then return
	set act to item 1 of picked
	if act is "取消" then return
	set shellBase to quoted form of pyPath & " " & quoted form of launcherPath
	try
		if act starts with "▶" then
			do shell script shellBase & " start"
		else if act starts with "⟳" then
			do shell script shellBase & " restart"
		else if act starts with "■" then
			set msg to do shell script shellBase & " stop"
			display dialog msg buttons {"好"} default button 1 with title "Jarvis 启动台"
		else if act starts with "⌘" then
			set theURL to do shell script shellBase & " ipad-url --copy"
			display dialog "已复制 iPad / iPhone 链接到剪贴板：" & return & theURL buttons {"好"} default button 1 with title "Jarvis 启动台"
		else if act starts with "🩺" then
			tell application "Terminal"
				activate
				do script "cd " & quoted form of projectDir & " && ./bin/jarvis doctor --deep"
			end tell
		else if act starts with "📜" then
			set logPath to do shell script shellBase & " log-path"
			tell application "Terminal"
				activate
				do script "tail -n 80 -f " & quoted form of logPath
			end tell
		end if
	on error errMsg number errNum
		display dialog "没成功：" & return & errMsg buttons {"好"} default button 1 with title "Jarvis 启动台" with icon caution
	end try
end run
"""


def _run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise SystemExit(f"命令失败：{' '.join(cmd)}\n{res.stderr.strip() or res.stdout.strip()}")


def build_icns(dest: Path) -> bool:
    if not ICON_SRC.exists():
        return False
    with tempfile.TemporaryDirectory(prefix="jarvis-iconset-") as td:
        iconset = Path(td) / "Jarvis.iconset"
        iconset.mkdir()
        sizes = [(16, "icon_16x16.png"), (32, "icon_16x16@2x.png"), (32, "icon_32x32.png"),
                 (64, "icon_32x32@2x.png"), (128, "icon_128x128.png"), (256, "icon_128x128@2x.png"),
                 (256, "icon_256x256.png"), (512, "icon_256x256@2x.png"), (512, "icon_512x512.png"),
                 (1024, "icon_512x512@2x.png")]
        for px, name in sizes:
            _run(["sips", "-z", str(px), str(px), str(ICON_SRC), "--out", str(iconset / name)])
        _run(["iconutil", "-c", "icns", str(iconset), "-o", str(dest)])
    return dest.exists()


def make_app(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    app = out_dir / APP_NAME
    if app.exists():
        shutil.rmtree(app)
    script = (APPLESCRIPT
              .replace("__PYTHON__", PYTHON)
              .replace("__LAUNCHER__", str(ROOT / "scripts" / "launcher.py"))
              .replace("__PROJECT__", str(ROOT)))
    with tempfile.TemporaryDirectory(prefix="jarvis-applescript-") as td:
        src = Path(td) / "launcher.applescript"
        src.write_text(script, encoding="utf-8")
        _run(["/usr/bin/osacompile", "-o", str(app), str(src)])
    icns = app / "Contents" / "Resources" / "applet.icns"
    if build_icns(icns):
        plist_path = app / "Contents" / "Info.plist"
        with open(plist_path, "rb") as fh:
            plist = plistlib.load(fh)
        plist["CFBundleIconFile"] = "applet"
        plist["CFBundleDisplayName"] = "Jarvis 启动台"
        plist["CFBundleName"] = "Jarvis 启动台"
        plist["CFBundleShortVersionString"] = "1.0"
        plist["CFBundleGetInfoString"] = "贾维斯本地快捷启动台"
        with open(plist_path, "wb") as fh:
            plistlib.dump(plist, fh)
    # 改了图标和 Info.plist 后重新做一次 ad-hoc 签名，并刷新 Finder 图标缓存
    subprocess.run(["/usr/bin/codesign", "--force", "--deep", "-s", "-", str(app)],
                   capture_output=True, text=True)
    subprocess.run(["/usr/bin/touch", str(app)], capture_output=True, text=True)
    return app


def main() -> int:
    ap = argparse.ArgumentParser(description="生成 Jarvis 启动台 App")
    ap.add_argument("--out", default=str(Path.home() / "Applications"), help="安装目录（默认 ~/Applications）")
    args = ap.parse_args()
    app = make_app(Path(args.out).expanduser())
    ver = subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)],
                         capture_output=True, text=True)
    print(f"已生成：{app}")
    print(f"签名校验：{'通过' if ver.returncode == 0 else '未通过 ' + ver.stderr.strip()[:200]}")
    print(f"后端动作：{ROOT / 'scripts' / 'launcher.py'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

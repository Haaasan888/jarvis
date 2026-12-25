"""命令行入口：jarvis ask / chat / listen / say / transcribe / doctor / memory / tools / reset。"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import __version__, llm, tools, voice
from .agent import Agent, build_system_prompt, now_human
from .config import OPENCODE_CONFIG, home, load_config, resolve_provider

HALLUCINATIONS = {
    "谢谢观看", "谢谢大家", "谢谢收看", "请不吝点赞 订阅 转发 打赏支持明镜与点点栏目",
    "字幕由Amara.org社区提供", "字幕由amara.org社区提供", "谢谢", "。", ".", "嗯",
}


def _confirm_factory(auto_yes: bool):
    def confirm(kind: str, detail: str) -> bool:
        if auto_yes:
            print(f"  [--yes 自动同意] {kind}：{detail}", file=sys.stderr, flush=True)
            return True
        if not sys.stdin.isatty():
            print(
                f"  ✋ 需要确认，但当前不是交互终端，已拒绝：{kind}：{detail}（如确需自动同意请加 --yes）",
                file=sys.stderr, flush=True,
            )
            return False
        print(f"\n  ⚠ 贾维斯请求{kind}：\n    {detail}", file=sys.stderr)
        try:
            ans = input("  允许吗？[y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            return False
        return ans in ("y", "yes", "是", "好", "可以")

    return confirm


def _make_agent(args, history: bool = True, verbose: bool = True) -> Agent:
    cfg = load_config()
    ctx = tools.ToolContext(confirm=_confirm_factory(bool(getattr(args, "yes", False))))
    return Agent(cfg=cfg, ctx=ctx, history=history, verbose=verbose)


def _speak_or_warn(text: str, cfg: dict) -> None:
    try:
        voice.speak(text, cfg)
    except Exception as exc:  # noqa: BLE001
        print(f"（语音播报失败：{exc}）", file=sys.stderr)


# ------------------------------------------------------------------ ask

def cmd_ask(args) -> int:
    text = " ".join(args.text).strip()
    if not text:
        print("用法：jarvis ask \"你的问题\"", file=sys.stderr)
        return 2
    try:
        agent = _make_agent(args, history=not args.no_history)
        if args.fresh:
            agent.reset_history()
        answer = agent.ask(text)
    except llm.LLMError as exc:
        print(f"模型调用失败：{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\n（已取消）", file=sys.stderr)
        return 130
    print(answer)
    if args.speak:
        _speak_or_warn(answer, agent.cfg)
    return 0


# ------------------------------------------------------------------ chat

def cmd_chat(args) -> int:
    try:
        agent = _make_agent(args, history=not args.no_history)
    except Exception as exc:  # noqa: BLE001
        print(f"启动失败：{exc}", file=sys.stderr)
        return 2
    if args.fresh:
        agent.reset_history()
    print(f"{agent.cfg['assistant_name']} 文字对话已就绪（/new 重开对话，/memory 看长期记忆，/quit 退出）")
    while True:
        try:
            user = input("你 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user:
            continue
        if user in ("/quit", "/exit", "/q", "quit", "exit"):
            break
        if user == "/new":
            agent.reset_history()
            print("已开启新对话。")
            continue
        if user == "/memory":
            facts = [f.get("text", "") for f in tools.recent_facts()]
            print("长期记忆：" + ("；".join(facts) if facts else "（空）"))
            continue
        try:
            answer = agent.ask(user)
        except llm.LLMError as exc:
            print(f"模型调用失败：{exc}", file=sys.stderr)
            continue
        except KeyboardInterrupt:
            print("\n（已取消这一轮）", file=sys.stderr)
            continue
        except Exception as exc:  # noqa: BLE001
            print(f"出错：{exc}", file=sys.stderr)
            continue
        print(f"{agent.cfg['assistant_name']} > {answer}")
        if args.speak:
            _speak_or_warn(answer, agent.cfg)
    return 0


# ------------------------------------------------------------------ listen

def cmd_listen(args) -> int:
    cfg = load_config()
    try:
        agent = _make_agent(args, history=not args.no_history)
    except Exception as exc:  # noqa: BLE001
        print(f"启动失败：{exc}", file=sys.stderr)
        return 2
    if args.fresh:
        agent.reset_history()
    speak_on = not args.silent
    rounds = 0
    tmpdir: Path | None = None
    try:
        while True:
            rounds += 1
            if args.file:
                audio: str | Path = args.file
                print(f"识别音频：{audio}", file=sys.stderr, flush=True)
                text = voice.transcribe(audio, cfg)
            else:
                if tmpdir is None:
                    tmpdir = Path(tempfile.mkdtemp(prefix="jarvis-rec-"))
                audio = tmpdir / f"input-{rounds}.wav"
                print("🎤 正在聆听…（说完停顿约 1 秒自动结束；Ctrl-C 退出）", file=sys.stderr, flush=True)
                rec = voice.record(
                    audio, cfg,
                    max_seconds=float(args.seconds or 20),
                    start_timeout=float(args.start_timeout or 10),
                )
                if not rec["speech"]:
                    print(f"（没听到说话：{rec['reason']}，{rec['seconds']} 秒）", file=sys.stderr, flush=True)
                    if args.once:
                        return 1
                    continue
                print(f"（录到 {rec['seconds']} 秒，正在识别…）", file=sys.stderr, flush=True)
                text = voice.transcribe(audio, cfg)
            text = (text or "").strip().strip("。 ")
            if not text or text in HALLUCINATIONS:
                print("（没听清）", file=sys.stderr, flush=True)
                if args.file or args.once:
                    return 1
                continue
            print(f"你 > {text}", flush=True)
            try:
                answer = agent.ask(text)
            except llm.LLMError as exc:
                print(f"模型调用失败：{exc}", file=sys.stderr)
                if args.file or args.once:
                    return 2
                continue
            print(f"{agent.cfg['assistant_name']} > {answer}", flush=True)
            if speak_on:
                _speak_or_warn(answer, cfg)
            if args.file or args.once or (args.max_rounds and rounds >= args.max_rounds):
                break
    except voice.VoiceError as exc:
        print(f"语音出错：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n（已停止）", file=sys.stderr)
        return 130
    finally:
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return 0


# ------------------------------------------------------------------ say / transcribe

def cmd_say(args) -> int:
    cfg = load_config()
    text = " ".join(args.text).strip()
    try:
        out = voice.speak(text, cfg, out=args.output)
    except voice.VoiceError as exc:
        print(f"语音合成失败：{exc}", file=sys.stderr)
        return 1
    if args.output:
        print(out)
    return 0


def cmd_transcribe(args) -> int:
    cfg = load_config()
    try:
        text = voice.transcribe(args.file, cfg)
    except voice.VoiceError as exc:
        print(f"识别失败：{exc}", file=sys.stderr)
        return 1
    print(text)
    return 0 if text else 1


# ------------------------------------------------------------------ doctor

def cmd_doctor(args) -> int:
    cfg = load_config()
    problems = 0
    print("== 贾维斯体检 ==")

    try:
        base, key, model, src = resolve_provider(cfg)
        print(f"[✓] 模型配置：{model} @ {base}（来源：{src}）")
        t0 = time.time()
        msg = llm.chat(base, key, model, [{"role": "user", "content": "只回复两个字：在线"}], timeout=30)
        print(f"[✓] 模型连通：回复「{(msg.get('content') or '').strip()[:20]}」，耗时 {time.time() - t0:.1f}s")
    except Exception as exc:  # noqa: BLE001
        problems += 1
        print(f"[✗] 模型：{exc}")

    try:
        print(f"[✓] ffmpeg：{voice.ffmpeg_bin()}")
    except Exception as exc:  # noqa: BLE001
        problems += 1
        print(f"[✗] ffmpeg：{exc}")

    try:
        wbin = voice.whisper_bin(cfg)
        model_path = Path(str(cfg.get("whisper_model") or "")).expanduser()
        if model_path.exists() and model_path.stat().st_size > 10_000_000:
            print(f"[✓] 语音识别：{wbin}，模型 {model_path.name}（{model_path.stat().st_size / 1e6:.0f} MB）")
        else:
            problems += 1
            print(f"[✗] 语音模型缺失或过小：{model_path}")
    except Exception as exc:  # noqa: BLE001
        problems += 1
        print(f"[✗] 语音识别：{exc}")

    try:
        voice_name = str(cfg.get("voice") or "Tingting")
        listed = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=15).stdout
        say_ok = any(line.split()[0:1] == [voice_name] or line.startswith(voice_name + " ") for line in listed.splitlines())
        if not say_ok:
            problems += 1
            print(f"[✗] 语音合成：找不到系统兜底音色 {voice_name}")
        edge_bin = voice.edge_tts_bin(cfg)
        tts_voice = str(cfg.get("tts_voice") or voice.DEFAULT_EDGE_VOICE)
        if edge_bin and tts_voice in voice.EDGE_VOICES and tts_voice != "say":
            print(f"[✓] 语音合成：edge-tts 神经音色 {tts_voice}（{voice.EDGE_VOICES[tts_voice]}）；离线时回退 say/{voice_name}")
        elif say_ok:
            print(f"[✓] 语音合成：say 可用，音色 {voice_name}（未装 edge-tts，神经音色不可用）")
        else:
            problems += 1
            print(f"[✗] 语音合成：edge-tts 不可用且系统音色 {voice_name} 不存在")
    except Exception as exc:  # noqa: BLE001
        problems += 1
        print(f"[✗] 语音合成：{exc}")

    try:
        devices, default = voice.list_input_devices()
        if devices:
            names = "、".join(f"{i}:{n}{'（默认）' if d else ''}" for i, n, d in devices)
            print(f"[✓] 输入设备：{names}；贾维斯将用 {voice.audio_device_arg(cfg)}")
        else:
            problems += 1
            print("[✗] 没找到音频输入设备")
    except Exception as exc:  # noqa: BLE001
        problems += 1
        print(f"[✗] 输入设备：{exc}")

    if args.deep:
        try:
            with tempfile.TemporaryDirectory(prefix="jarvis-doctor-") as td:
                aiff = str(Path(td) / "t.aiff")
                voice.speak("测试一二三，贾维斯在线。", cfg, out=aiff)
                got = voice.transcribe(aiff, cfg)
                print(f"[✓] 语音闭环：合成→识别 = 「{got}」")
        except Exception as exc:  # noqa: BLE001
            problems += 1
            print(f"[✗] 语音闭环：{exc}")

    print("数据目录：", home())
    print("结论：", "全部通过" if problems == 0 else f"有 {problems} 项需要处理")
    return 0 if problems == 0 else 1


# ------------------------------------------------------------------ tools / memory / reset

def cmd_tools(args) -> int:
    for spec in tools.TOOL_SPECS:
        print(f"{spec['name']:<14} {spec['description']}")
    return 0


def cmd_memory(args) -> int:
    action = args.action
    if action == "list":
        facts = tools.recent_facts(limit=200)
        notes = tools._read_jsonl(tools._notes_path())  # noqa: SLF001
        print(f"长期记忆（{len(facts)} 条，会注入每次对话）：")
        for f in facts:
            print(f"  {f.get('id')}  {f.get('ts', '')[:16]}  {f.get('text')}")
        print(f"笔记（{len(notes)} 条，按需搜索）：")
        for n in notes[-30:]:
            one = " ".join(str(n.get("text", "")).split())
            print(f"  {n.get('id')}  {n.get('ts', '')[:16]}  {one[:80]}")
        return 0
    if action == "search":
        res = json.loads(tools.execute("search_notes", {"query": " ".join(args.query)}))
        for r in res.get("results", []):
            print(f"{r['id']}  [{r['kind']}]  {r['ts'][:16]}  {r['text']}")
        if not res.get("results"):
            print("没有找到。")
        return 0
    if action == "add":
        res = json.loads(tools.execute("remember", {"text": " ".join(args.text)}))
        print(res.get("saved") and f"已记住（{res['id']}）：{res['saved']}" or res.get("error"))
        return 0 if res.get("ok") else 1
    if action == "note":
        res = json.loads(tools.execute("add_note", {"text": " ".join(args.text)}))
        print(res.get("ok") and f"已记笔记（{res['id']}）" or res.get("error"))
        return 0 if res.get("ok") else 1
    if action == "forget":
        res = json.loads(tools.execute("forget", {"entry_id": args.entry_id}))
        print(res.get("ok") and f"已删除 {res['removed']}" or res.get("error"))
        return 0 if res.get("ok") else 1
    return 2


def cmd_reset(args) -> int:
    p = home() / "history.json"
    if p.exists():
        p.unlink()
    print("已清空最近对话历史（长期记忆和笔记保留）。")
    return 0


# ------------------------------------------------------------------ parser

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="jarvis", description="贾维斯：macOS 本地语音/文字私人助理")
    ap.add_argument("--version", action="version", version=f"jarvis {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add_dialog_flags(p, voice_too=False):
        p.add_argument("--yes", action="store_true", help="自动同意终端命令/快捷指令（默认每次询问）")
        p.add_argument("--fresh", action="store_true", help="开始前清空对话历史")
        p.add_argument("--no-history", action="store_true", help="本次不读写对话历史")

    p = sub.add_parser("ask", help="问一句就退出")
    p.add_argument("text", nargs="+")
    p.add_argument("--speak", action="store_true", help="把回答朗读出来")
    add_dialog_flags(p)
    p.set_defaults(func=cmd_ask)

    p = sub.add_parser("chat", help="文字多轮对话")
    p.add_argument("--speak", action="store_true", help="把回答朗读出来")
    add_dialog_flags(p)
    p.set_defaults(func=cmd_chat)

    p = sub.add_parser("listen", help="语音对话：听写→回答→朗读")
    p.add_argument("--file", help="不录音，直接识别这个音频文件（可配合 --once）")
    p.add_argument("--seconds", type=float, default=20, help="每轮最长录音秒数（默认 20）")
    p.add_argument("--start-timeout", type=float, default=10, help="等用户开口的最长秒数（默认 10）")
    p.add_argument("--once", action="store_true", help="只进行一轮就退出")
    p.add_argument("--max-rounds", type=int, default=0, help="最多轮数（默认 0=不限）")
    p.add_argument("--silent", action="store_true", help="不朗读回答，只显示文字")
    add_dialog_flags(p)
    p.set_defaults(func=cmd_listen)

    p = sub.add_parser("say", help="只用嘴巴：文字转语音")
    p.add_argument("text", nargs="+")
    p.add_argument("-o", "--output", help="保存成音频文件（不播放）")
    p.set_defaults(func=cmd_say)

    p = sub.add_parser("transcribe", help="只用耳朵：音频文件转文字")
    p.add_argument("file")
    p.set_defaults(func=cmd_transcribe)

    p = sub.add_parser("doctor", help="检查模型、语音、设备是否就绪")
    p.add_argument("--deep", action="store_true", help="额外跑一遍 合成→识别 闭环")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("tools", help="列出所有工具")
    p.set_defaults(func=cmd_tools)

    p = sub.add_parser("memory", help="管理长期记忆和笔记")
    msub = p.add_subparsers(dest="action", required=True)
    msub.add_parser("list", help="列出全部")
    s = msub.add_parser("search", help="搜索")
    s.add_argument("query", nargs="+")
    s = msub.add_parser("add", help="加一条长期记忆（会注入每次对话）")
    s.add_argument("text", nargs="+")
    s = msub.add_parser("note", help="加一条笔记")
    s.add_argument("text", nargs="+")
    s = msub.add_parser("forget", help="按 id 删除")
    s.add_argument("entry_id")
    p.set_defaults(func=cmd_memory)

    p = sub.add_parser("reset", help="清空最近对话历史（保留记忆和笔记）")
    p.set_defaults(func=cmd_reset)

    p = sub.add_parser("web", help="启动科幻 HUD 网页中枢（默认只监听 127.0.0.1；--lan 开局域网 HTTPS）")
    p.add_argument("--port", type=int, default=7777, help="端口，默认 7777")
    p.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    p.add_argument("--lan", action="store_true", help="允许同一局域网的 iPad/手机用 HTTPS + 固定口令访问")
    p.add_argument("--lan-token", default="", help="自定义局域网口令（4–64 位字母/数字/-/_，保存后重启沿用）")
    p.add_argument("--new-lan-token", action="store_true", help="重新随机生成局域网口令，旧口令立即失效")
    p.add_argument("--lan-http-port", type=int, default=0, help="iPad 安装证书的 HTTP 页端口（默认 = 端口 + 1）")
    p.set_defaults(func=cmd_web)
    return ap


def cmd_web(args) -> int:
    from . import server

    argv = ["--port", str(args.port)]
    if args.no_open:
        argv.append("--no-open")
    if args.lan:
        argv.append("--lan")
    if args.lan_token:
        argv += ["--lan-token", args.lan_token]
    if args.new_lan_token:
        argv.append("--new-lan-token")
    if args.lan_http_port:
        argv += ["--lan-http-port", str(args.lan_http_port)]
    return int(server.main(argv) or 0)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())

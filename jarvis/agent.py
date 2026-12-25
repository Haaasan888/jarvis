"""对话代理：系统提示（人设 + 长期记忆）+ 工具调用循环 + 最近对话持久化。"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

from . import llm, tools
from .config import home, load_config, resolve_provider


def now_human() -> str:
    now = dt.datetime.now().astimezone()
    wd = "一二三四五六日"[now.weekday()]
    return f"{now:%Y年%m月%d日} 星期{wd} {now:%H:%M}"


def build_system_prompt(cfg: dict, facts: list[dict]) -> str:
    name = cfg.get("assistant_name") or "贾维斯"
    title = cfg.get("user_title") or "先生"
    tz = dt.datetime.now().astimezone().tzinfo
    lines = [
        f"你是用户的私人人工智能助理「{name}」，称呼用户为「{title}」。",
        "你的说话风格：像一位见多识广、懂分寸的老朋友兼管家——自然、有温度、有幽默感，但不油腻、不谄媚。",
        "用简体中文回答，先直接回应对方最关心的事，再补关键细节；能一句说清就不展开，对方想聊就多聊几句。",
        "别背台词：不要每次都用同一个开场白，别总以「先生」开头，称呼可以省略、放到句中或换个说法。",
        "别用客服腔、公文腔和“首先、其次、最后”的固定套路；多用口语和短句，偶尔可以带一点轻松的比喻或冷幽默。",
        "回答要有内容：除了结论，顺手给一点有用的判断、提醒或下一步。不要只复述工具返回的字段，要用自己的话把重点和含义说出来。",
        "需要时可以简短分点，但不要每次都列清单；说出口的话少用括号、符号和 Markdown。",
        "你可以调用工具操作这台 Mac：看时间、打开应用/网址、调音量、截图、查天气、记笔记和长期记忆、设定时提醒、运行快捷指令、执行终端命令。需要实时信息或系统操作时必须调用工具，绝不编造工具结果。",
        "终端命令和快捷指令属于敏感操作，会先请用户确认；用户拒绝时不要重试，直接说明并给出替代方案。",
        "长期记忆里没有的事情不要假装记得。查不到或做不到就直说。",
        f"现在是 {now_human()}。",
    ]
    if facts:
        lines.append("【长期记忆】")
        for f in facts:
            text = str(f.get("text", "")).strip()
            if text:
                lines.append("- " + text)
    return "\n".join(lines)


class Agent:
    def __init__(self, cfg: dict | None = None, ctx: tools.ToolContext | None = None,
                 history: bool = True, verbose: bool = True, on_tool=None):
        self.cfg = cfg or load_config()
        self.base, self.key, self.model, self.source = resolve_provider(self.cfg)
        self.ctx = ctx or tools.ToolContext()
        self.verbose = verbose
        self.on_tool = on_tool
        self.last_traces: list[dict] = []
        self.history_enabled = history
        self.history_path: Path = home() / "history.json"
        self.schemas = tools.tool_schemas()
        self.messages: list[dict] = [
            {"role": "system", "content": build_system_prompt(self.cfg, tools.recent_facts())}
        ]
        if history:
            self.messages.extend(self._load_history())

    # ---- 历史 ----
    def _load_history(self) -> list[dict]:
        p = self.history_path
        if not p.exists():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return []
        if not isinstance(data, list):
            return []
        return [
            {"role": m["role"], "content": m["content"]}
            for m in data
            if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
        ]

    def _save_history(self) -> None:
        if not self.history_enabled:
            return
        keep = [
            {"role": m["role"], "content": m["content"]}
            for m in self.messages
            if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"].strip()
        ]
        keep = keep[-(int(self.cfg.get("max_history") or 20) * 2):]
        tmp = self.history_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.history_path)

    def reset_history(self) -> None:
        self.messages = self.messages[:1]
        self._save_history()

    def refresh_persona(self) -> None:
        self.messages[0] = {"role": "system", "content": build_system_prompt(self.cfg, tools.recent_facts())}

    # ---- 一轮对话 ----
    def ask(self, text: str) -> str:
        text = (text or "").strip()
        if not text:
            raise ValueError("输入为空")
        self.last_traces = []
        self.messages.append({"role": "user", "content": text})
        try:
            answer = self._loop()
        except Exception:
            # 这一轮失败就把用户消息撤回，避免历史里留下没有回答的悬空提问
            if self.messages and self.messages[-1].get("role") == "user":
                self.messages.pop()
            raise
        self._save_history()
        return answer

    def _loop(self) -> str:
        max_steps = int(self.cfg.get("max_steps") or 8)
        timeout = float(self.cfg.get("request_timeout") or 90)
        for _step in range(max_steps):
            msg = llm.chat(self.base, self.key, self.model, self.messages, self.schemas, timeout=timeout)
            tool_calls = msg.get("tool_calls") or []
            content = (msg.get("content") or "").strip()
            if not tool_calls:
                self.messages.append({"role": "assistant", "content": content})
                return content
            self.messages.append(
                {"role": "assistant", "content": msg.get("content") or "", "tool_calls": tool_calls}
            )
            for tc in tool_calls:
                fn = tc.get("function") or {}
                name = fn.get("name") or ""
                raw = fn.get("arguments") or "{}"
                try:
                    args = json.loads(raw) if isinstance(raw, str) else raw
                    if not isinstance(args, dict):
                        raise ValueError("参数不是对象")
                except Exception:  # noqa: BLE001
                    args = {}
                    result = json.dumps(
                        {"ok": False, "error": f"工具参数不是合法 JSON 对象：{str(raw)[:200]}"},
                        ensure_ascii=False,
                    )
                else:
                    if self.verbose:
                        print(
                            f"  ⚙ {name} {json.dumps(args, ensure_ascii=False)}",
                            file=sys.stderr,
                            flush=True,
                        )
                    result = tools.execute(name, args, self.ctx)
                ok = False
                try:
                    ok = bool(json.loads(result).get("ok"))
                except Exception:  # noqa: BLE001
                    pass
                trace = {"tool": name, "args": args if isinstance(args, dict) else {}, "ok": ok}
                self.last_traces.append(trace)
                if self.on_tool is not None:
                    try:
                        self.on_tool(trace)
                    except Exception:  # noqa: BLE001
                        pass
                self.messages.append(
                    {"role": "tool", "tool_call_id": tc.get("id") or "", "content": result}
                )
        fallback = "（这一轮工具调用次数到上限了，先停在这里。你可以把问题拆小一点再问我。）"
        self.messages.append({"role": "assistant", "content": fallback})
        return fallback

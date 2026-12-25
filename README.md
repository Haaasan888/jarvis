# 贾维斯（J.A.R.V.I.S.）· macOS 本地私人 AI 助理 + 蓝金科幻 HUD

一个跑在你自己 Mac 上的贾维斯：能听、能说、能记住你、能调用本机工具截屏/调音量/开应用/设提醒，并配有一个蓝金神经光球风格的原创科幻 HUD。

> **写在前面**
>
> 这个项目**纯属好玩**。作者是个刚入门的「AI 小子」，代码基本是 AI 搭子手把手带着写的；里面肯定还有不够成熟、不够优雅的地方，欢迎各位大佬轻喷、多提 issue，也请多多鼓励。如果觉得有点意思，点个 Star 就是最大的支持。
>
> HUD 的蓝金气质参考了 [vizor-community-ui](https://github.com/sjq148632-ai/vizor-community-ui)，特别感谢原作者 VIZOR；具体说明见文末「参考与致谢」。

- **不依赖前端框架、不依赖 CDN、不需要构建**：HUD 是 Python 标准库 HTTP 服务 + 5 个原生 JavaScript 脚本。
- **模型复用 OpenCode 已有配置**：不会把 API Key 写进前端或仓库。
- **语音识别在本机**：ffmpeg 录音 → `whisper-cli` 转写 → 模型思考 → `edge-tts` 神经音色朗读（项目 `.venv` 自带；断网自动回退 `say -v Tingting`）。
- **数据都在 `~/.jarvis/`**：长期记忆、笔记、对话历史、模型；可用 `JARVIS_HOME` 隔离。
- **支持 iPad / 手机在同一局域网用**：`./bin/jarvis web --lan` 会额外开一个带固定口令的 HTTPS 端口，Safari 在 HTTPS 下才允许用平板麦克风。

![HUD 待命界面](previews/01-hud-idle.png)

## 快速开始

环境要求：macOS、Python 3.9+（系统自带即可）、`ffmpeg`；语音识别需要 `whisper-cli` 和模型（放在 `~/.jarvis/models/`，默认 `ggml-large-v3-turbo-q5_0.bin`，约 574MB）。神经音色用 `edge-tts`（需要联网），可选安装到项目内 `.venv`：

```bash
git clone https://github.com/Haaasan888/jarvis.git
cd jarvis

# 可选：神经音色（不装也能用，会回退系统 say）
python3 -m venv .venv && .venv/bin/pip install edge-tts

# 1. 体检：模型、ffmpeg、whisper 模型、Tingting、输入设备，并跑一遍“合成→识别”闭环
./bin/jarvis doctor --deep

# 2. 只在本机用（只监听 127.0.0.1，默认端口 7777，会自动打开浏览器）
./bin/jarvis web

# 3. 电脑本身没有麦克风、想用 iPad 网页说话：开局域网 HTTPS + 固定口令
./bin/jarvis web --lan --no-open

# 换端口 / 不自动开浏览器
./bin/jarvis web --no-open --port 7788
```

模型密钥默认读取 OpenCode 的 `~/.config/opencode/opencode.json`（复用已有 provider），也可以用环境变量 `JARVIS_BASE_URL` / `JARVIS_API_KEY` / `JARVIS_MODEL` 或 `~/.jarvis/config.json` 覆盖。**不要把密钥写进仓库或发给别人。**

浏览器打开 <http://127.0.0.1:7777/>。页面上的操作：

- **底部输入框**：打字下达指令，回车发送。
- **左侧麦克风按钮**：点一下开始说话，停顿约 1.15 秒自动停止并识别；再点一下可提前结束；最长 15 秒。需要在浏览器里允许麦克风（iPad 上必须是 HTTPS 页面才弹权限）。
- **语音播报开关**：默认开；关闭后只显示文字，不朗读。播报时由当前浏览器播放音频（谁发起的对话就在谁的设备上出声）。
- **朗读音色**：左侧环境面板里的下拉框可切 5 种神经音色（默认云扬·沉稳男声，另有云希 / 云健 / 晓晓 / 晓伊）和系统音色；选择会保存到 `~/.jarvis/config.json` 的 `tts_voice`，重启后保持。样音在 `previews/voice-samples/`。
- **终端授权开关**：默认关；开启后本次 `jarvis web` 进程内的 `run_shell` / `run_shortcut` 才允许执行（重启服务即恢复关闭）。
- **天气卡片**：点击输入城市名（如 `上海`、`北京`、`Rizhao`），保存到 `~/.jarvis/config.json` 的 `weather_city`，HUD 和贾维斯的天气工具都用这个城市；留空 = 恢复自动定位。下方「未来三天」显示最高/最低温和概述。
- **清空对话**：清空最近对话历史，长期记忆和笔记保留。
- **右侧 GLOBAL LINK 地球**：按住拖动可旋转（左右转经度、上下调俯仰），松手后有惯性并回到平稳自转。
- **中央光球**：待命时是规则球体；贾维斯说话时明显变形——多瓣起伏、沿摆动轴拉伸、随纬度螺旋扭转并伴随行波呼吸，同时甩出椭圆脉冲；聆听/思考时也有轻微起伏。可按住拖动旋转，双击触发脉冲。

### 用 iPad 打开（电脑没有麦克风时）

1. 在 Mac 上运行 `./bin/jarvis web --lan --no-open`。终端会打印两步地址：
   - ① 装证书 `http://<Mac的局域网IP>:7778/`（普通 HTTP 安装页，不会出现“访问此网站”的警告页）
   - ② 打开 HUD `https://<Mac的局域网IP>:7777/?k=<口令>`
   - 口令默认固定保存到 `~/.jarvis/lan.json`（权限 0600），重启后不变；`--lan-token 你的口令` 可自定义（字母/数字/`-`/`_`，4–64 位）；`--new-lan-token` 重新随机生成。
   - 7778 是证书引导页，默认等于 `--port + 1`，可改 `--lan-http-port`；它只提供下载描述文件/证书和一个说明页，不暴露任何 API、也不带口令。
2. iPad 和 Mac 连同一个 Wi-Fi。**先在 iPad 的 Safari 打开 `http://<IP>:7778/`**，点「下载描述文件」→ 弹“此网站正尝试下载一个配置描述文件”点「允许」→ 打开 **设置 → 通用 → VPN 与设备管理**（部分系统叫“描述文件”）→ 安装 `Jarvis Local CA`（提示未签名，继续安装）→ 再到 **设置 → 通用 → 关于本机 → 证书信任设置** 打开 `Jarvis Local CA` 的完全信任。
   - 不想走这个页面：也可以在 Mac 上 `open -R ~/.jarvis/tls/jarvis-ca.mobileconfig` 后 AirDrop 给 iPad，效果一样。
3. Safari 打开 `https://<IP>:7777/?k=<口令>`（可直接点终端里的链接，或把链接发到 iPad）。首次打开后口令会自动记在浏览器里，地址栏里的 `?k=` 会被去掉；之后收藏 `https://<IP>:7777/` 就能直接用。
4. 点左侧麦克风按钮，Safari 弹权限时选「允许」。iPad 录下的音频（AAC/MP4）会带上口令头通过 HTTPS 传到 Mac，由 `ffmpeg → whisper-cli` 识别、模型回答；**回答的语音由这个浏览器取回并在当前设备（iPad / iPhone / 当前电脑）上播放**，Mac 不再抢着出声。朗读音频由 `/api/speak` 返回（`device:"client"` 时带 `audio_b64`），浏览器用 `Audio` 元素播放，播完自动回到待命。
5. 换 Wi-Fi 或路由器重新分配 IP 后，重新运行 `--lan` 看终端里的新地址；口令不变。若 iPad 打不开，先检查 Mac 防火墙是否允许 Python 接受传入连接。

### 安装到 iPhone / iPad 主屏幕（PWA）

同一个网页已经补成可安装的 Web App（`web/manifest.webmanifest`、`icon-192/512`、`apple-touch-icon`、`apple-mobile-web-app-capable`）：

1. 用 Safari 打开 `https://<IP>:7777/?k=<口令>`，等 HUD 刷出来。
2. 点分享按钮 → **添加到主屏幕** → 名称保持 `Jarvis` → 添加。
3. 从主屏幕图标启动：全屏、没有 Safari 地址栏，像一个独立 App。第一次从主屏幕打开时，如果页面提示输入口令，输入终端里那句口令即可（之后记住）。

> **它和“真正独立 App”的区别**：这只是把网页包成主屏幕图标，运算仍在那台 Mac 上——模型、whisper 转写、工具（音量/截屏/开应用/终端）、记忆和笔记都靠 Mac 提供，所以 Mac 关着或不在同一 Wi-Fi 时打不开。想脱离电脑在户外用，需要把模型和语音改成云端/机内推理，或者用 Tailscale 之类的组网回家连 Mac。当前没有 Service Worker，断网不能离线打开。

**iOS 没声音？** iOS Safari 要求音频先由一次用户手势解锁。页面第一次被触摸/按键时会用一个常驻 `<audio>` 播 0.05 秒静音完成解锁，之后复用同一元素播放回答；若仍被拦截（例如主屏幕 App 冷启动还没点过页面），输入框上方会亮出金色按钮 **「▶ 点这里播放回答」**，点一下就会在本次手势里播放。还听不到就检查 iPad 侧边静音拨片和音量、顶部「语音播报」开关。

> 电脑本身没有麦克风不影响 iPad 方案：录音发生在 iPad，识别在 Mac 本机完成；`doctor` 里的“输入设备”那项只和 `jarvis listen` 有关。

### 本地快捷启动台（macOS App）

双击 `~/Applications/Jarvis 启动台.app`（由 `python3 scripts/make_launcher.py` 生成，带图标、已 ad-hoc 签名，可拖进 Dock）会弹出操作菜单：

- **▶ 打开 HUD**：7777 端口没有服务就在后台以 `--lan` 启动（日志 `~/.jarvis/logs/web.log`，PID `~/.jarvis/run/web.pid`），然后打开浏览器；已在运行就直接打开，不重复启动。
- **⟳ 重启 / ■ 停止服务**：只操作启动台拉起的实例；终端里手动起的请到那个终端 Ctrl-C。
- **⌘ 复制 iPad 链接（含口令）**：从 `~/.jarvis/lan.json` 生成并写进剪贴板。
- **🩺 运行体检 / 📜 查看运行日志**：打开终端窗口执行 `doctor --deep` / `tail -f` 日志。

等价命令行：`python3 scripts/launcher.py start|stop|restart|status|ipad-url [--copy]`。启动台 App 是用 `/usr/bin/python3`（系统自带 3.9）拉起后端的，`edge-tts` 仍用项目里的 `.venv/bin/edge-tts`，互不影响。

### 命令行同样好用

```bash
./bin/jarvis ask "现在几点了？"                 # 只问一句
./bin/jarvis ask "帮我截个屏"                   # 会调用真实截图工具
./bin/jarvis chat                              # 多轮文字对话
./bin/jarvis listen                            # 等说话 → 识别 → 回答 → 朗读
./bin/jarvis listen --file some.wav --once --silent
./bin/jarvis say "你好"                         # 只朗读
./bin/jarvis transcribe some.wav               # 只识别
./bin/jarvis memory list                       # 看记忆和笔记
./bin/jarvis memory add "我每周三晚上七点去健身"
./bin/jarvis memory note "周六上午去图书馆还书"
./bin/jarvis memory search 健身
./bin/jarvis tools                             # 列出 15 个工具
./bin/jarvis reset                             # 清空最近对话历史
```

> `jarvis reset` 只清磁盘上的历史；如果 `jarvis web` 正在运行，请在网页里点「清空对话」或重启它，才能让内存里的对话上下文也一起清空。

## 它现在能做什么

- **对话**：OpenAI 兼容 `/chat/completions`，支持 tool calls，最多 8 步工具循环。
- **15 个真实工具**：`get_time`、`open_app`、`open_url`、`get_volume`、`set_volume`、`mute`、`screenshot`、`weather`、`remember`、`add_note`、`search_notes`、`forget`、`set_timer`、`run_shell`、`run_shortcut`。
- **长期记忆与笔记**：长期记忆每次自动注入系统提示；笔记和记忆可搜索；`forget` 可删除。
- **提醒**：后台进程到点写日志、`say` 播报并发 macOS 通知。
- **说话风格**：系统提示要求像一位见多识广、有幽默感的老朋友兼管家——先回应重点，口语化、不背固定开场白或“首先其次”，工具结果要转述成自己的话并补一句判断/提醒。只是文字层面的约束，最终措辞仍由模型决定。
- **朗读**：优先 `edge-tts` 神经音色（带自然语气和停顿，需要联网；合成结果缓存到 `~/.jarvis/tts-cache/`，时长用 `ffprobe` 实测），无网络/未安装时自动回退离线 `say`（先合成 mp3 再交给浏览器）。HUD 在浏览器里播放；CLI（`jarvis say` / `listen`）仍在本机扬声器播放。
- **主屏幕 App（PWA）**：`manifest.webmanifest` + iOS 图标与 meta，iPad/iPhone「添加到主屏幕」后全屏运行；从主屏幕首次打开会提示输入一次访问口令。
- **HUD 原创设计**（参考 vizor 的蓝金 HUD 气质，视觉元素全部自己实现）：
  - 中央 **粒子神经球**：桌面端约 560 个粒子、两两近邻连线、核心光核、旋转刻度环与三条 3D 陀螺仪轨道；状态切换会改变配色、能量、旋转速度与**形态**（待命青蓝规则球 / 聆听高亮青 / 分析橙金 / 播报白青且大幅变形 / 故障红）。
  - 左侧 **SYSTEM NODE**：真实 CPU、内存、磁盘、负载、电源遥测与 48 点迷你折线；**LOCAL ENVIRONMENT** 显示主机、运行时长、当前天气、体感/湿度/风、未来三天、朗读音色；**TOOL MATRIX** 列出 15 个工具，调用时对应工具会发光，失败变红。
  - **天气**：HUD 与 `weather` 工具共用 `jarvis/weather.py` 的进程内缓存、保存城市和三天预报（wttr.in）。
  - 右侧 **时钟**、**GLOBAL LINK 线框地球**（14 个城市节点、链路和流动数据包，可拖动旋转并带俯仰惯性）、**MEMORY CRYSTALS** 记忆/笔记/提醒列表。
  - 对话区支持安全富文本（粗体、行内代码、有序/无序列表），不解析模型返回的 HTML；工具调用会显示为金色 `✓ get_time · 时间` 轨迹芯片；刷新页面会恢复最近 8 条历史。
  - 开机自检逐行打印，`Esc` 或点击可跳过；支持 `prefers-reduced-motion`、窄屏响应式布局。

![回答与工具轨迹](previews/02-hud-answer.png)

## 怎么从零做出自己的贾维斯：五层路线

这是这套东西真正可复用的部分，不依赖具体某个模型或某个 UI。

1. **先定边界和安全，而不是先选模型。** 明确它能碰哪些真实能力（音量、截图、shell）、哪些必须确认、密钥放在哪里。这里模型密钥只从 `~/.config/opencode/opencode.json` 或环境变量读取；网页只监听 `127.0.0.1`；shell 有黑名单（`sudo`、`rm -rf /`、`curl | sh`、`killall/pkill`、`defaults delete` 等）。
2. **做一个最小但真实的 agent 内核。** 输入 → 系统提示（人设 + 当前时间 + 最近记忆）→ 模型 → 若返回 tool_calls 就执行真实函数并把结果回填 → 再问模型，直到给最终回答或到达步数上限。对话历史和工具轨迹在这一层解决。
3. **给它真的耳朵和嘴。** `ffmpeg` 打开默认输入设备录音，用静音检测自动收尾；`whisper-cli` 加简体中文提示词转写；`say -v Tingting` 朗读。用 `doctor --deep` 做“合成→识别”闭环，先证明链路通，再谈体验。
4. **把“记住你”做成数据，而不是聊天记录。** 长期事实写 `memory.jsonl` 并注入每次对话；笔记写 `notes.jsonl` 按需搜索；提醒交给独立后台进程，关掉对话也不会丢。测试时用 `JARVIS_HOME` 临时目录隔离，不污染真实数据。
5. **最后再做界面，并且让界面只调用已有能力。** Web 层提供 `/api/ask`、`/api/voice`、`/api/speak`、`/api/telemetry`、`/api/weather`、`/api/state`、`/api/settings`、`/api/reset`；前端只负责状态机、可视化和把麦克风 blob 发给后端。先跑真实浏览器截图和交互，再补视觉细节。

### 为什么选这个栈

- **Python 标准库为主**：macOS 上 `python3` 直接能跑，少一层 Node 运行时；HTTP 服务用 `ThreadingHTTPServer` 足够本地单人使用。
- **语音用 `whisper-cpp` + 本地模型**：不把录音发到云上；模型 `ggml-large-v3-turbo-q5_0.bin` 约 574MB。朗读默认 `edge-tts`（需要联网），断网回退本机 `say`。
- **UI 零依赖**：不引入 Three.js / React / 构建链，离线可用（模型调用、天气和神经音色除外），没有 CDN 失败面；粒子球用 Canvas 2D + 加色混合自绘。
- **尽量复用本机已有能力**：模型配置复用 OpenCode，神经音色用 `edge-tts`（装在项目 `.venv`，不污染全局），离线回退 `say`，通知用 `osascript`，打开应用用 `open`。

## 架构

```text
浏览器 HUD（本机 http://127.0.0.1:7777/  或  iPad https://<局域网IP>:7777/?k=<口令>）
  ├─ 输入文字 / MediaRecorder 录音 / 语音播报开关 / 终端授权开关 / 清空对话 / 点击设置天气城市
  └─ /api/*（局域网实例必须带 X-Jarvis-Token 口令头）
        jarvis/server.py
          ├─ 本机 HTTP 实例：只绑定 127.0.0.1，免口令
          ├─ 局域网 HTTPS 实例（--lan）：只绑定本机局域网 IP，openssl 自签本地 CA + SAN，/api/* 校验固定口令
          ├─ 证书安装页（--lan，默认端口+1 的普通 HTTP）：只给 .mobileconfig / .crt 和说明页，iPad 免“访问此网站”
          ├─ CSP，同源校验，JSON ≤1MB，音频 ≤25MB
          ├─ Hub：单问锁、确认策略、遥测/天气缓存、当前对话 Agent
          ├─ jarvis/agent.py：系统提示 + tool-call 循环 + 历史持久化 + 轨迹回调
          ├─ jarvis/tools.py：15 个工具 + 确认/黑名单
          ├─ jarvis/voice.py：录音、转写、朗读、默认输入设备解析
          ├─ jarvis/weather.py：wttr.in 解析 + 进程内共享缓存（HUD 和工具同一份数据）
          ├─ jarvis/llm.py：OpenAI 兼容客户端 + 超时/重试
          ├─ jarvis/timer.py：后台提醒进程
          └─ jarvis/config.py：默认值、~/.jarvis、provider 解析
```

| 文件 | 作用 |
|---|---|
| `bin/jarvis` | 启动器，入口 `jarvis.cli:main` |
| `jarvis/config.py` | 默认配置、`home()`、`resolve_provider()`；优先级：环境变量 / `~/.jarvis/config.json` > OpenCode 配置 |
| `jarvis/llm.py` | 标准库实现 `/chat/completions`，处理超时、HTTP 错误、重试 |
| `jarvis/tools.py` | 工具实现、JSON Schema、`ToolContext`、`execute()`、黑名单 |
| `jarvis/agent.py` | `Agent.ask()`、系统提示、历史、最近对话、工具轨迹 |
| `jarvis/voice.py` | `list_input_devices`、`record`、`transcribe`、`clean_for_speech`、`synthesize_edge`、`speak`（say） |
| `jarvis/weather.py` | wttr.in 查询、三天预报、中文天气描述映射、10 分钟共享缓存 |
| `jarvis/timer.py` | 提醒后台进程 |
| `jarvis/cli.py` | ask / chat / listen / say / transcribe / doctor / tools / memory / reset / web |
| `jarvis/server.py` | HUD 静态文件 + JSON API + 遥测 + 局域网 HTTPS/口令/证书 |
| `web/index.html` `web/style.css` `web/manifest.webmanifest` `web/icon-*.png` `web/apple-touch-icon.png` | HUD 结构、视觉与 PWA 安装信息 / 图标 |
| `web/js/core.js` | 状态、API、对话、工具矩阵、安全富文本 |
| `web/js/hud.js` | 遥测折线、时钟、天气、记忆渲染、开机序列 |
| `web/js/sphere.js` | 粒子神经球（Canvas 2D）、星空背景、脉冲 |
| `web/js/globe.js` | 线框地球、城市节点和链路数据包 |
| `web/js/app.js` | 输入、播报、MediaRecorder 录音/静音检测、事件绑定 |
| `tests/test_jarvis.py` | 48 项单元/集成测试 |
| `scripts/launcher.py` `scripts/make_launcher.py` | 本地启动台后端与 macOS App 生成脚本 |
| `scripts/preview.py` `scripts/voice_preview.py` `scripts/lan_preview.py` `scripts/voice_samples.py` | Playwright 截图 / 语音链路 / 局域网链路 / 音色样音脚本 |

## 验证情况

- **Python 测试**：`python3 -m unittest discover -s tests` → **48 项全部通过**（约 10 秒）。覆盖 agent 工具循环、工具安全黑名单、真实音量读写、定时器、真实 shell、Web API/同源校验/静态文件、天气共享缓存、固定口令持久化/轮换、局域网实例 401/403/200、CA 下载、天气城市保存、TLS 证书、音频设备端返回、PWA manifest/图标/meta 等。
- **JS 语法**：`for f in web/js/*.js; do node --check "$f"; done` 全部通过。
- **真实浏览器**：用 Chromium（Playwright）验证过 HUD 渲染、文字提问、工具轨迹、天气、音色切换、地球拖动、语音链路、iOS 自动播放被拦截时的「▶ 点这里播放回答」兜底按钮，以及局域网 HTTPS + 口令页面；`scripts/preview.py` 可复现 `previews/` 里的截图。
- **未验证 / 只有间接证据**：
  - 没有在真实 iPhone / iPad 上测过锁屏、侧边静音开关、来电打断、主屏幕冷启动、真实物理麦克风与 Safari `MediaRecorder`；Chromium 模拟通过不等于真机通过。
  - 没有在第二台物理设备上验证局域网跨路由连通；证书安装页和 `.mobileconfig` 只验证了格式与接口。
  - 自动定位经 `wttr.in` 解析，依赖出口网络，城市不一定准；推荐手动设置天气城市。
  - 神经音色依赖 `edge-tts`（需联网）；断网或合成失败会回退 `say`，不会单独提示原因。
  - 说话风格靠提示词约束，模型偶尔仍会列长清单或重复句式。
  - 未做 Lighthouse、内存泄漏、长期驻留、并发多用户或弱网压测；这是本机单用户工具，不是服务器产品。

## 安全边界与已知限制

- **默认只监听 `127.0.0.1`，没有登录鉴权**；`--lan` 才会额外绑定一个局域网 IP 的 HTTPS 端口，并且所有 `/api/*`（包括问答、语音、遥测、设置）都要求固定口令。不要做端口转发、反代或暴露到公网。
- **局域网口令是长期有效的**：保存在 `~/.jarvis/lan.json`（0600），第一次用 `?k=` 打开后浏览器会记住；别把带 `?k=` 的链接发给不可信的人。怀疑泄露时运行 `./bin/jarvis web --lan --new-lan-token` 换一个。
- **HTTPS 用的是本地 CA**：iPad 安装并“完全信任”`jarvis-ca.crt` 后，只应信任这台 Mac；`jarvis-ca.key` 留在 `~/.jarvis/tls/`（0600），不要拷贝给别人。Mac 的 IP 变化时服务会自动用新 IP 重签服务器证书（CA 不变，不需要重装）。
- **网页的「终端授权」是会话级全局开关**：开启后，模型在本进程内调用 `run_shell` / `run_shortcut` 不再逐条确认，只靠命令黑名单兜底；服务重启或你关掉开关后恢复默认拒绝。CLI 的 `run_shell` 则是每次询问（非交互终端默认拒绝，`--yes` 自动同意）。不想用 shell 就保持关闭。
- **模型请求会发到配置的第三方端点**：对话内容、工具结果会发过去；完全离线对话不成立。语音识别在本机完成，朗读默认走 `edge-tts`（联网），天气查询会访问 `wttr.in`。
- **黑名单不是沙箱**：正则只能挡明显危险命令（`sudo`、关机重启、`rm -rf /`、`curl | sh`、`killall/pkill`、`defaults delete` 等），不能防所有破坏性命令；操作重要数据前请保持授权关闭。
- **前端密钥安全**：服务端只从配置读密钥，不通过 `/api/state` 或任何接口返回密钥；但本机同用户的其它进程仍可读你的 OpenCode 配置文件，这是本机工具的固有限制。
- **系统权限**：截图、通知、麦克风需要给运行 `jarvis` 的终端/应用相应权限；首次使用若失败，去“系统设置 → 隐私与安全性”里授权。
- **`answer` 是模型输出**：工具执行结果以 JSON 回填，但模型仍可能理解错；涉及删除记忆、执行命令等操作请自己确认。

## 扩展自己的工具（10 分钟）

1. 在 `jarvis/tools.py` 写函数，例如：

```python
def open_folder(ctx: ToolContext, path: str = "~/Downloads") -> dict:
    p = Path(path).expanduser()
    if not p.is_dir():
        return {"ok": False, "error": f"目录不存在：{p}"}
    subprocess.Popen(["open", str(p)])
    return {"ok": True, "opened": str(p)}
```

2. 在 `TOOL_SPECS` 里注册名字、`fn`、JSON Schema 描述。
3. 在 `web/js/core.js` 的 `TOOL_LABELS` 加一个中文标签，工具矩阵会自动出现并响应调用高亮。
4. 在 `tests/test_jarvis.py` 加一条行为测试（成功和失败路径）。
5. 跑 `python3 -m unittest discover -s tests` 和 `scripts/preview.py`，确认真实页面上能触发。

## 目录

```text
jarvis/
├── bin/jarvis
├── jarvis/                  # 后端包
├── web/                     # HUD 页面、样式、5 个 JS 模块、图标与 manifest
├── tests/test_jarvis.py     # 48 项测试
├── scripts/                 # 启动台、截图、语音链路、局域网链路、样音脚本
├── previews/
│   ├── 01-hud-idle.png
│   ├── 02-hud-answer.png
│   ├── 03-hud-mobile.png
│   └── voice-samples/       # 6 个音色同句试听 mp3
├── .gitignore
└── README.md
```

运行数据默认在 `~/.jarvis/`：`models/`、`memory.jsonl`、`notes.jsonl`、`history.json`、`timers.log`、`config.json`（可选）、`lan.json`（口令与局域网地址，0600）、`tls/`（本地 CA、`jarvis-ca.mobileconfig` 与服务器证书）、`tts-cache/`、`logs/`、`run/`。可用 `JARVIS_HOME` 指向别处（测试和截图演示都这样做）。

## 常见问题

- **端口被占用？** 加 `--port`：`./bin/jarvis web --port 7788`；开了 `--lan` 时本机和局域网用同一个端口。
- **iPad 打不开或一直转圈？** 确认 iPad 和 Mac 在同一个 Wi-Fi、Mac 没开 VPN/热点隔离；在 Mac 上 `curl --cacert ~/.jarvis/tls/jarvis-ca.crt https://<IP>:7777/api/state` 看是否 401（说明服务可达）；检查 Mac 防火墙是否允许 Python 接受传入连接；换网络后 IP 变了要看终端新地址。
- **iPad 上“此连接非私人连接 → 访问此网站”点了没反应？** 不要走那个警告页：改打开 `http://<IP>:7778/` 下载 `.mobileconfig` 描述文件并安装、开启完全信任，再打开 `https://<IP>:7777/?k=<口令>`。若 7778 被占用，终端会给出 AirDrop `~/.jarvis/tls/jarvis-ca.mobileconfig` 的替代办法，或 `--lan-http-port 7790` 换端口。
- **想换局域网口令？** 停掉 `jarvis web --lan`，用 `--lan-token 新口令` 重启一次即可（4–64 位字母/数字/`-`/`_`，区分大小写，会写入 `~/.jarvis/lan.json` 并在以后重启沿用）。旧链接/旧口令立即失效；已打开过的设备再刷新会弹框让你输入一次新口令。
- **忘了口令？** 看 `~/.jarvis/lan.json` 里的 `token`（或重启 `--lan` 时终端会打印完整链接）；想换就加 `--new-lan-token`。
- **iPad 点了麦克风没反应？** 必须用 `https://`（不是 `http://`）打开，并在设置里完全信任 `Jarvis Local CA`；Safari 站点设置里把麦克风改为“允许”。
- **页面一直停在开机自检？** 点击页面或按 Esc 跳过；如果仍黑屏，看终端 `[web]` 日志，或先在终端 `curl -s http://127.0.0.1:7777/api/state` 看服务是否活着。
- **朗读声音不好听或想换音色？** 在 HUD 左侧「朗读音色」下拉框直接切换，先试听 `previews/voice-samples/` 里的 6 个同句样音。默认是 `edge-tts` 云扬神经音色；如果听起来像系统音色，说明 edge-tts 没找到或没网：确认 `.venv/bin/edge-tts` 存在，或 `./bin/jarvis doctor` 查看提示。想强制离线音色，把 `~/.jarvis/config.json` 的 `tts_voice` 设为 `"say"`。
- **模型报错或没配置？** `./bin/jarvis doctor --deep` 会指出是模型连通、ffmpeg、whisper 模型、edge-tts/`say` 还是 `say` 的问题；没有配置时默认读取 `~/.config/opencode/opencode.json` 的默认 provider，也可用 `JARVIS_BASE_URL` / `JARVIS_API_KEY` / `JARVIS_MODEL` 或 `~/.jarvis/config.json` 覆盖。
- **天气城市不对？** 点右侧环境面板里的天气行，输入你的城市并确定；它会保存到 `~/.jarvis/config.json` 的 `weather_city`，以后 HUD 和对话都用它；清空即恢复自动定位。
- **提示“需要麦克风权限”？** 在浏览器地址栏的站点权限里允许麦克风；若系统层没授权，给宿主浏览器授权。iPad 上没有麦克风权限时，先确认是 HTTPS 且证书已完全信任。

## 参考与致谢

- **[vizor-community-ui](https://github.com/sjq148632-ai/vizor-community-ui)**（作者 VIZOR）：本项目 HUD 的蓝金配色、神经光球与侧栏布局气质受到它的启发；功能对照也参考了它的特性列表。**没有复制它的代码或美术资源**，全部界面元素为本项目自行实现。感谢原作者做出这么酷的蓝金工作台，也感谢开源社区的分享精神。如果喜欢那种“蓝金科幻驾驶舱”的感觉，请去给原仓库点个 Star。
- **[edge-tts](https://github.com/rany2/edge-tts)**：提供自然的中文神经音色（需联网）。
- **[whisper.cpp](https://github.com/ggml-org/whisper.cpp)**：本地语音转写。
- **[wttr.in](https://github.com/chubin/wttr.in)**：天气与三天预报数据。
- **OpenCode**：模型配置与开发环境，让这套东西能被一个「AI 小子」攒出来。

---

**License**：暂未选择开源许可证；引用、借鉴或转载思路请保留上面的致谢与出处，商用前请先开 issue 联系。

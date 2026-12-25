/* J.A.R.V.I.S. 神经中枢 · 基础层：状态、API、对话渲染、提示 */
(() => {
  'use strict';

  const J = (window.J = window.J || {});
  const $ = (sel, root = document) => root.querySelector(sel);
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  J.$ = $;
  J.clamp = clamp;

  /* 局域网访问口令：首次用 ?k=xxx 的链接打开时记住它，并把 k 从地址栏与历史里去掉。
     口令固定保存在服务端的 ~/.jarvis/lan.json，换口令用 jarvis web --lan --new-lan-token。 */
  const TOKEN_KEY = 'jarvis.token';
  try {
    const u = new URL(window.location.href);
    const k = u.searchParams.get('k');
    if (k) {
      localStorage.setItem(TOKEN_KEY, k);
      u.searchParams.delete('k');
      window.history.replaceState(null, '', u.pathname + u.search + u.hash);
    }
  } catch (e) { /* 忽略：旧浏览器或禁用存储时退回无口令模式 */ }
  J.token = () => {
    try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
  };
  J.setToken = (k) => {
    try { localStorage.setItem(TOKEN_KEY, k); } catch (e) { /* ignore */ }
  };

  J.STATE_TEXT = {
    idle: '待命 · STANDBY',
    listening: '聆听中 · LISTENING',
    thinking: '分析中 · PROCESSING',
    speaking: '播报中 · SPEAKING',
    error: '链路异常 · ERROR',
  };

  J.state = {
    state: 'idle',
    busy: false,
    listening: false,
    speakOn: localStorage.getItem('jarvis.speak') !== '0',
    allowShell: false,
    facts: [],
    notes: [],
    timers: [],
    tools: [],
    weatherCity: '',
    ttsVoice: '',
    weather: null,
    cpuHist: [],
    memHist: [],
    traceTimer: null,
    booted: false,
  };

  J.setState = (name) => {
    J.state.state = name;
    document.body.dataset.state = name;
    const el = $('#state-text');
    if (el) el.textContent = J.STATE_TEXT[name] || name;
  };

  J.fmtClock = (ts) => {
    const d = ts ? new Date(ts < 1e12 ? ts * 1000 : ts) : new Date();
    return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  };

  J.setBusy = (busy) => {
    J.state.busy = busy;
    const send = $('#send-btn');
    const cmd = $('#cmd');
    if (send) { send.disabled = busy; send.textContent = busy ? '处理中' : '发送'; }
    if (cmd) cmd.disabled = busy;
    const mic = $('#mic-btn');
    if (mic) mic.disabled = busy;
  };

  /* ------------------------------------------------------------ 轻提示 */
  let toastTimer = null;
  J.toast = (msg, ms = 3000) => {
    const el = $('#toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), ms);
  };

  /* ------------------------------------------------------------ API */
  J.api = async (path, options = {}) => {
    let res;
    const opts = { ...options };
    const headers = new Headers(options.headers || {});
    const token = J.token();
    if (token) headers.set('X-Jarvis-Token', token);
    opts.headers = headers;
    try {
      res = await fetch(path, opts);
    } catch (e) {
      return { ok: false, error: '无法连接本地中枢，请确认 jarvis web 仍在运行。' };
    }
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!data || typeof data !== 'object') return { ok: false, error: `中枢返回异常（HTTP ${res.status}）` };
    if (!res.ok) data.ok = false;
    return data;
  };

  J.post = (path, body) => J.api(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  });

  /* ------------------------------------------------------------ 对话渲染 */
  J.addMessage = (role, text) => {
    const box = $('#transcript');
    if (!box) return null;
    const row = document.createElement('div');
    row.className = `msg ${role}`;
    const who = document.createElement('span');
    who.className = 'who';
    who.textContent = role === 'user' ? 'YOU' : role === 'bot' ? 'J.A.R.V.I.S.' : role === 'error' ? 'FAULT' : 'SYSTEM';
    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    bubble.textContent = text;
    row.append(who, bubble);
    box.append(row);
    while (box.children.length > 30) box.firstElementChild.remove();
    box.scrollTop = box.scrollHeight;
    return bubble;
  };

  /* 安全富文本：只用 DOM 节点渲染回答里的粗体、行内代码、列表和小标题，不解析模型给的 HTML */
  function appendInline(parent, text) {
    const re = /(\*\*[^*\n]+\*\*|`[^`\n]+`)/g;
    let last = 0;
    let m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
      const tok = m[0];
      if (tok.startsWith('**')) {
        const b = document.createElement('strong');
        b.textContent = tok.slice(2, -2);
        parent.append(b);
      } else {
        const c = document.createElement('code');
        c.textContent = tok.slice(1, -1);
        parent.append(c);
      }
      last = m.index + tok.length;
    }
    if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
  }

  J.renderRich = (bubble, text) => {
    if (!bubble) return;
    const frag = document.createDocumentFragment();
    const lines = String(text || '').replace(/\r/g, '').split('\n');
    let list = null;
    let para = null;
    const closeList = () => { list = null; };
    const closePara = () => { para = null; };
    for (const raw of lines) {
      const line = raw.trim();
      if (!line) { closeList(); closePara(); continue; }
      const bullet = line.match(/^(?:[-*•]|\d+[.)、])\s+(.*)$/);
      if (bullet) {
        closePara();
        const ordered = /^\d/.test(line);
        if (!list || (list.tagName === 'OL') !== ordered) {
          list = document.createElement(ordered ? 'ol' : 'ul');
          frag.append(list);
        }
        const li = document.createElement('li');
        appendInline(li, bullet[1]);
        list.append(li);
        continue;
      }
      closeList();
      const head = line.match(/^#{1,4}\s+(.*)$/);
      if (head) {
        closePara();
        const h = document.createElement('div');
        h.className = 'ans-h';
        appendInline(h, head[1]);
        frag.append(h);
        continue;
      }
      // 普通段落：连续行合并为一个 <p>
      if (para) {
        para.append(document.createElement('br'));
      } else {
        para = document.createElement('p');
        frag.append(para);
      }
      appendInline(para, line);
    }
    bubble.replaceChildren(frag);
  };

  J.typeAnswer = (text, done) => {
    const bubble = J.addMessage('bot', '');
    if (!bubble) { if (done) done(); return; }
    const caret = document.createElement('span');
    caret.className = 'caret';
    const body = document.createTextNode('');
    bubble.append(body, caret);
    const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      J.renderRich(bubble, text);
      if (done) done();
      return;
    }
    let i = 0;
    const step = Math.max(1, Math.ceil(text.length / 110));
    const tick = () => {
      i = Math.min(text.length, i + step);
      body.data = text.slice(0, i);
      const box = $('#transcript');
      if (box) box.scrollTop = box.scrollHeight;
      if (i < text.length) setTimeout(tick, 16);
      else {
        J.renderRich(bubble, text);
        const box2 = $('#transcript');
        if (box2) box2.scrollTop = box2.scrollHeight;
        if (done) done();
      }
    };
    tick();
  };

  J.clearTranscript = () => {
    const box = $('#transcript');
    if (box) box.replaceChildren();
  };

  /* ------------------------------------------------------------ 执行轨迹 */
  J.renderTrace = (traces, toolsMeta) => {
    const box = $('#trace');
    if (!box) return;
    const labels = {};
    (toolsMeta || []).forEach((t) => { labels[t.name] = t.label || t.name; });
    box.replaceChildren();
    if (!traces || !traces.length) {
      const idle = document.createElement('span');
      idle.className = 'trace-chip idle';
      idle.textContent = '未调用本机工具 · 纯对话';
      box.append(idle);
      return;
    }
    traces.forEach((tr) => {
      const zh = TOOL_LABELS[tr.tool] || (toolsMeta || []).find((t) => t.name === tr.tool)?.label || '';
      const chip = document.createElement('span');
      chip.className = `trace-chip${tr.ok ? '' : ' fail'}`;
      chip.textContent = `${tr.ok ? '✓' : '✕'} ${tr.tool}${zh ? ' · ' + zh : ''}`;
      chip.title = JSON.stringify(tr.args || {});
      box.append(chip);
    });
  };

  /* ------------------------------------------------------------ 工具矩阵 */
  const TOOL_LABELS = {
    get_time: '时间', open_app: '打开应用', open_url: '打开网页', get_volume: '读取音量',
    set_volume: '调节音量', mute: '静音切换', screenshot: '屏幕截图', weather: '查询天气',
    remember: '写入记忆', add_note: '新增笔记', search_notes: '检索记忆', forget: '删除记忆',
    set_timer: '设置提醒', run_shell: '终端命令', run_shortcut: '快捷指令',
  };
  J.TOOL_LABELS = TOOL_LABELS;

  J.renderTools = (tools) => {
    const grid = $('#tool-grid');
    if (!grid) return;
    grid.replaceChildren();
    const list = (tools || []).slice().sort((a, b) => {
      const ao = a.name.startsWith('run_') ? 1 : 0;
      const bo = b.name.startsWith('run_') ? 1 : 0;
      return ao - bo;
    });
    list.forEach((t) => {
      const chip = document.createElement('span');
      chip.className = 'tool-chip';
      chip.dataset.tool = t.name;
      chip.title = t.description || t.name;
      const dot = document.createElement('i');
      dot.className = 'tdot';
      const label = document.createElement('span');
      label.textContent = TOOL_LABELS[t.name] || t.name;
      chip.append(dot, label);
      grid.append(chip);
    });
    const count = $('#tool-count');
    if (count) count.textContent = `${list.length} TOOLS`;
  };

  J.pulseTool = (name, ok) => {
    const chips = Array.from(document.querySelectorAll('.tool-chip'));
    let el = chips.find((c) => c.dataset.tool === name);
    if (!el) {
      // 后端清单还没回来时，临时补一个
      const grid = $('#tool-grid');
      if (!grid) return;
      el = document.createElement('span');
      el.className = 'tool-chip';
      el.dataset.tool = name;
      el.innerHTML = '<i class="tdot"></i><span></span>';
      el.lastElementChild.textContent = name;
      grid.append(el);
    }
    el.classList.toggle('fail', ok === false);
    el.classList.add('active');
    setTimeout(() => el.classList.remove('active'), 2600);
  };

  J.setLatency = (value) => {
    const el = $('#core-lat');
    if (el) el.textContent = value;
  };
})();

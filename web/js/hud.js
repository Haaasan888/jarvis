/* J.A.R.V.I.S. 神经中枢 · 面板层：遥测、时钟、天气、记忆晶体、开机序列 */
(() => {
  'use strict';

  const J = window.J;
  const { $ } = J;
  const S = J.state;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const pad2 = (n) => String(n).padStart(2, '0');

  function setText(sel, value) {
    const el = $(sel);
    if (el) el.textContent = value;
  }

  /* ------------------------------------------------------------ 时钟 */
  function tickClock() {
    const d = new Date();
    setText('#clock-time', `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`);
    setText('#clock-date', `${d.getFullYear()}.${pad2(d.getMonth() + 1)}.${pad2(d.getDate())}`);
    const wd = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六'][d.getDay()];
    setText('#clock-wd', wd);
    try {
      const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'LOCAL';
      setText('#clock-tz', tz.split('/').pop().replace(/_/g, ' ').toUpperCase());
    } catch (e) { setText('#clock-tz', 'LOCAL'); }
  }

  /* ------------------------------------------------------------ 迷你折线 */
  function drawSpark(canvas, hist, stroke) {
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    if (!hist.length) return;
    const n = Math.max(hist.length, 2);
    const x = (i) => (i / Math.max(1, n - 1)) * w;
    const y = (v) => h - 2 - (J.clamp(v, 0, 100) / 100) * (h - 5);
    const grad = ctx.createLinearGradient(0, 0, w, 0);
    grad.addColorStop(0, 'rgba(46,125,255,0.25)');
    grad.addColorStop(1, stroke);
    ctx.beginPath();
    hist.forEach((v, i) => { if (i === 0) ctx.moveTo(x(i), y(v)); else ctx.lineTo(x(i), y(v)); });
    ctx.strokeStyle = grad;
    ctx.lineWidth = 1.4;
    ctx.lineJoin = 'round';
    ctx.stroke();
    ctx.lineTo(x(hist.length - 1), h);
    ctx.lineTo(x(0), h);
    ctx.closePath();
    ctx.fillStyle = 'rgba(70,230,255,0.06)';
    ctx.fill();
    const lx = x(hist.length - 1);
    const ly = y(hist[hist.length - 1]);
    ctx.beginPath();
    ctx.arc(lx, ly, 2, 0, Math.PI * 2);
    ctx.fillStyle = stroke;
    ctx.fill();
  }

  /* ------------------------------------------------------------ 遥测 */
  function renderTelemetry(t) {
    if (!t || !t.ok) return;
    const cpu = t.cpu || {};
    const mem = t.mem || {};
    const disk = t.disk || {};
    S.cores = cpu.cores || 8;
    S.memGb = mem.total_gb || 8.6;
    S.cpuHist.push(cpu.percent || 0);
    S.memHist.push(mem.percent || 0);
    if (S.cpuHist.length > 48) S.cpuHist.shift();
    if (S.memHist.length > 48) S.memHist.shift();

    setText('#cpu-val', `${(cpu.percent || 0).toFixed(1)}%`);
    setText('#cpu-cores', `${cpu.cores || '—'} 核`);
    setText('#load-avg', `LOAD ${(t.load || []).map((x) => Number(x).toFixed(2)).join('/')}`);
    const cpuBar = $('#cpu-bar');
    if (cpuBar) cpuBar.style.width = `${J.clamp(cpu.percent || 0, 0, 100)}%`;

    setText('#mem-val', `${(mem.percent || 0).toFixed(1)}%`);
    setText('#mem-used', `${(mem.used_gb || 0).toFixed(2)} GB 已用`);
    setText('#mem-total', `${(mem.total_gb || 0).toFixed(2)} GB 总量`);
    const memBar = $('#mem-bar');
    if (memBar) memBar.style.width = `${J.clamp(mem.percent || 0, 0, 100)}%`;

    setText('#disk-val', `${(disk.used_pct || 0).toFixed(1)}%`);
    setText('#disk-free', `剩余 ${(disk.free_gb || 0).toFixed(1)} GB / ${(disk.total_gb || 0).toFixed(1)} GB`);
    const diskBar = $('#disk-bar');
    if (diskBar) diskBar.style.width = `${J.clamp(disk.used_pct || 0, 0, 100)}%`;
    setText('#batt-val', (t.battery && t.battery.text) || '—');

    setText('#env-host', t.host || '—');
    setText('#env-uptime', t.uptime || '—');
    setText('#host-name', String(t.host || 'LOCAL').toUpperCase().slice(0, 14));
    drawSpark($('#cpu-spark'), S.cpuHist, '#46e6ff');
    drawSpark($('#mem-spark'), S.memHist, '#ffc964');
  }

  async function pollTelemetry() {
    if (document.hidden) return;
    const t0 = performance.now();
    const data = await J.api('/api/telemetry');
    const rtt = Math.round(performance.now() - t0);
    if (data && data.ok) {
      renderTelemetry(data);
      if (!S.busy && performance.now() > (S.latencyHold || 0)) J.setLatency(`${Math.max(1, rtt)}ms`);
      J.setLink(true);
    } else {
      J.setLink(false);
    }
  }

  J.setLink = (online) => {
    const chip = $('.chip-live');
    const label = $('#link-state');
    if (label) label.textContent = online ? '中枢在线' : '中枢离线';
    if (chip) chip.classList.toggle('offline', !online);
  };

  /* ------------------------------------------------------------ 天气 */
  function renderWeather(w) {
    if (!w || !w.ok) {
      setText('#env-weather', (w && w.error) || '天气暂不可用');
      setText('#env-weather2', '—');
      setText('#env-forecast', '—');
      return;
    }
    S.weather = w;
    setText('#env-weather', `${w.city} · ${w.desc} ${w.temp}°C`);
    setText('#env-weather2', `体感 ${w.feels}°C · 湿度 ${w.humidity}% · 风 ${w.wind} km/h`);
    const fc = Array.isArray(w.forecast) ? w.forecast : [];
    setText('#env-forecast', fc.length
      ? fc.map((d) => `${d.date} ${d.desc} ${d.min}~${d.max}°C`).join(' ｜ ')
      : '—');
  }

  /* 天气城市保存在服务端（~/.jarvis/config.json 的 weather_city），HUD 和工具共用同一口径 */
  async function refreshWeather() {
    setText('#env-weather', S.weatherCity ? '获取中…' : '定位中…');
    setText('#env-weather2', '—');
    setText('#env-forecast', '—');
    const w = await J.api('/api/weather');
    renderWeather(w);
  }

  function bindVoiceSelect() {
    const sel = $('#tts-voice');
    if (!sel) return;
    sel.addEventListener('change', async () => {
      const prev = S.ttsVoice;
      const next = sel.value;
      sel.disabled = true;
      const res = await J.post('/api/settings', { tts_voice: next });
      sel.disabled = false;
      if (!res || !res.ok) {
        sel.value = prev || '';
        J.toast((res && res.error) || '音色切换失败', 3400);
        return;
      }
      S.ttsVoice = res.tts_voice || next;
      J.toast(`朗读音色已切换：${res.tts_label || next}`, 3200);
    });
  }

  function bindWeather() {
    const box = $('#env-weather-box');
    if (!box) return;
    const ask = async () => {
      const current = S.weatherCity || '';
      const input = window.prompt('设置天气城市（例如：日照、上海、Rizhao）。留空 = 自动定位。', current);
      if (input === null) return;
      const city = input.trim();
      setText('#env-weather', '查询中…');
      const res = await J.post('/api/settings', { weather_city: city });
      if (!res || !res.ok) {
        J.toast((res && res.error) || '城市设置失败，请换一个名字再试。', 4600);
        renderWeather(S.weather);
        return;
      }
      S.weatherCity = res.weather_city || '';
      renderWeather(res.weather);
      J.toast(S.weatherCity ? `天气城市已保存：${S.weatherCity}` : '天气已恢复自动定位', 3200);
    };
    box.addEventListener('click', ask);
    box.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); ask(); }
    });
  }

  /* ------------------------------------------------------------ 记忆晶体 */
  function memItem(item, prefix) {
    const li = document.createElement('li');
    const mid = document.createElement('span');
    mid.className = 'mid';
    mid.textContent = `${prefix || ''}${J.fmtClock(item.ts)}`;
    const txt = document.createElement('span');
    txt.textContent = item.text || '';
    li.append(mid, txt);
    return li;
  }

  function emptyItem(text) {
    const li = document.createElement('li');
    li.className = 'empty';
    li.textContent = text;
    return li;
  }

  function renderMemory() {
    const factList = $('#fact-list');
    const noteList = $('#note-list');
    if (factList) {
      factList.replaceChildren();
      if (!S.facts.length) factList.append(emptyItem('还没有长期记忆。对贾维斯说「记住：…」试试。'));
      S.facts.forEach((f) => factList.append(memItem(f)));
    }
    if (noteList) {
      noteList.replaceChildren();
      const items = [];
      S.timers.forEach((t) => {
        const when = t && t.due ? new Date(t.due * 1000) : null;
        const hhmm = when && !isNaN(when) ? `${pad2(when.getHours())}:${pad2(when.getMinutes())}` : '';
        items.push({ ts: (t && t.due) || 0, text: `提醒到点 · ${hhmm}${t && t.message ? ' · ' + t.message : ''}` });
      });
      S.notes.forEach((n) => items.push(n));
      if (!items.length) noteList.append(emptyItem('还没有笔记或提醒。'));
      items.forEach((n) => noteList.append(memItem(n)));
    }
    setText('#fact-count', `${S.facts.length}`);
    setText('#note-count', `${S.notes.length + S.timers.length}`);
    const crystals = S.facts.length + S.notes.length + S.timers.length;
    setText('#core-mem', `${crystals} 枚`);
    S.crystalCount = crystals;
  }

  /* ------------------------------------------------------------ 状态同步 */
  J.applyState = (data) => {
    if (!data || !data.ok) return false;
    S.facts = Array.isArray(data.facts) ? data.facts : [];
    S.notes = Array.isArray(data.notes) ? data.notes : [];
    S.timers = Array.isArray(data.timers) ? data.timers : [];
    S.tools = Array.isArray(data.tools) ? data.tools : [];
    S.allowShell = !!data.allow_shell;
    if (typeof data.weather_city === 'string') S.weatherCity = data.weather_city;
    S.persona = { assistant: data.assistant || '贾维斯', title: data.user_title || '先生', voice: data.voice || 'Tingting' };
    const voiceSel = $('#tts-voice');
    if (voiceSel && Array.isArray(data.tts_voices)) {
      const sig = data.tts_voices.map((v) => v.id).join(',');
      if (voiceSel.dataset.sig !== sig) {
        voiceSel.replaceChildren();
        data.tts_voices.forEach((v) => {
          const opt = document.createElement('option');
          opt.value = v.id;
          opt.textContent = v.label;
          voiceSel.append(opt);
        });
        voiceSel.dataset.sig = sig;
      }
      if (data.tts_voice) {
        voiceSel.value = data.tts_voice;
        S.ttsVoice = data.tts_voice;
      }
    }

    setText('#model-chip', `MODEL · ${data.model || '—'}`);
    setText('#provider-chip', `${String(data.provider_host || 'LOCAL').toUpperCase()} · 127.0.0.1`);
    const shellBtn = $('#toggle-shell');
    if (shellBtn) shellBtn.setAttribute('aria-pressed', S.allowShell ? 'true' : 'false');
    J.renderTools(S.tools);
    renderMemory();
    return true;
  };

  J.refreshState = async () => {
    const data = await J.api('/api/state');
    if (data && data.ok) { J.applyState(data); J.setLink(true); return data; }
    J.setLink(false);
    return data;
  };

  J.restoreHistory = (history) => {
    if (!Array.isArray(history) || !history.length) {
      J.addMessage('sys', '神经链路待命。输入指令，或点击左侧麦克风说话。');
      return;
    }
    history.slice(-8).forEach((m) => {
      const bubble = J.addMessage(m.role === 'user' ? 'user' : 'bot', String(m.content || ''));
      if (bubble && m.role !== 'user') J.renderRich(bubble, String(m.content || ''));
    });
  };

  /* ------------------------------------------------------------ 开机序列 */
  async function bootSequence(info) {
    const overlay = $('#boot');
    const lines = $('#boot-lines');
    if (!overlay || !lines) return;
    const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const text = info || {};
    const seq = [
      `> 初始化神经链路 ............ [OK]`,
      `> 挂载长期记忆晶体 .......... ${(S.facts.length + S.notes.length + S.timers.length)} 枚`,
      `> 校准语音合成器 ............ ${text.voice || 'Tingting'}`,
      `> 接入推理通道 .............. ${text.model || '—'}`,
      `> 同步系统遥测 .............. ${S.cores || 8} 核 / ${S.memGb || 8.6} GB`,
      `> 神经中枢就绪。欢迎回来，${text.title || '先生'}。`,
    ];
    const skip = () => overlay.classList.add('done');
    overlay.addEventListener('click', skip, { once: true });
    if (reduced) {
      lines.textContent = seq.join('\n');
      skip();
      return;
    }
    lines.textContent = '';
    let shown = '';
    for (let i = 0; i < seq.length; i += 1) {
      const line = seq[i];
      for (let k = 4; k <= line.length; k += 4) {
        lines.textContent = `${shown}${line.slice(0, k)}`;
        await sleep(9);
      }
      shown += `${line}\n`;
      lines.textContent = shown;
      await sleep(i === seq.length - 1 ? 220 : 110);
    }
    await sleep(160);
    overlay.classList.add('done');
  }
  J.pollTelemetry = pollTelemetry;
  J.refreshWeather = refreshWeather;
  J.bootSequence = bootSequence;

  J.initHud = () => {
    tickClock();
    setInterval(tickClock, 500);
    bindWeather();
    bindVoiceSelect();
    const speakBtn = $('#toggle-speak');
    if (speakBtn) {
      speakBtn.setAttribute('aria-pressed', S.speakOn ? 'true' : 'false');
      speakBtn.addEventListener('click', () => {
        S.speakOn = !S.speakOn;
        localStorage.setItem('jarvis.speak', S.speakOn ? '1' : '0');
        speakBtn.setAttribute('aria-pressed', S.speakOn ? 'true' : 'false');
        if (!S.speakOn && 'speechSynthesis' in window) window.speechSynthesis.cancel();
        J.toast(S.speakOn ? '语音播报已开启' : '语音播报已静音');
      });
    }
  };
})();

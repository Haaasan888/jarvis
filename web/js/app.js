/* J.A.R.V.I.S. 神经中枢 · 交互层：对话、语音播报、麦克风录音、开机 */
(() => {
  'use strict';

  const J = window.J;
  const { $ } = J;
  const S = J.state;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  let speakTimer = null;
  let speakToken = 0;
  let errorTimer = null;
  let rec = null;

  /* ============================================================ 语音播报：在发起请求的设备上播放
     iOS Safari 要求音频先由一次用户手势解锁，否则稍后异步调用 play() 会被拒绝（NotAllowedError）。
     做法：第一次触摸/按键时用一个常驻 <audio> 元素播一段静音完成解锁，之后一直复用它播放回答；
     如果仍被拦截（比如主屏幕 App 冷启动后没点过页面），就亮出「点这里播放回答」按钮，用户点一下必定能播。 */
  const SILENT_WAV = 'data:audio/wav;base64,UklGRkQDAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YSADAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==';
  const ttsAudio = $('#tts-audio');
  const replayBtn = $('#replay-audio');
  let audioUnlocked = false;
  let currentAudioUrl = null;
  let replayClip = null; // { url, token }

  function unlockAudio() {
    if (audioUnlocked || !ttsAudio || !ttsAudio.paused || S.state === 'speaking') return;
    try {
      ttsAudio.onended = null;
      ttsAudio.onerror = null;
      ttsAudio.src = SILENT_WAV;
      const p = ttsAudio.play();
      if (p && p.then) {
        p.then(() => { audioUnlocked = true; }).catch(() => { /* 下次手势再试 */ });
      } else {
        audioUnlocked = true;
      }
    } catch (err) { /* 忽略，等下次手势 */ }
  }

  function stopAudio() {
    if (ttsAudio) {
      try { ttsAudio.pause(); } catch (err) { /* ignore */ }
    }
    if (currentAudioUrl) {
      try { URL.revokeObjectURL(currentAudioUrl); } catch (err) { /* ignore */ }
      currentAudioUrl = null;
    }
  }

  function hideReplay() {
    replayClip = null;
    if (replayBtn) replayBtn.hidden = true;
  }

  function showReplay(clip) {
    replayClip = clip;
    if (!replayBtn) return;
    replayBtn.hidden = false;
    replayBtn.textContent = '▶ 点这里播放回答';
    J.toast('这台设备拦截了自动播放，点下方按钮收听', 4200);
  }

  function b64ToBlob(b64, mime) {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
    return new Blob([bytes], { type: mime || 'audio/mpeg' });
  }

  function finishClip(token) {
    hideReplay();
    if (token === speakToken && S.state === 'speaking' && !S.busy) J.setState('idle');
  }

  function playClip(clip) {
    if (!ttsAudio) return Promise.reject(new Error('页面缺少音频元素'));
    ttsAudio.onended = () => finishClip(clip.token);
    ttsAudio.onerror = () => finishClip(clip.token);
    ttsAudio.src = clip.url;
    const p = ttsAudio.play();
    return p && p.then ? p : Promise.resolve();
  }

  async function startSpeaking(text) {
    if (!S.speakOn || !text) return;
    const token = ++speakToken;
    clearTimeout(speakTimer);
    hideReplay();
    stopAudio();
    J.setState('speaking');
    if (J.sphere) J.sphere.pulse(0.6);
    const res = await J.post('/api/speak', { text, device: 'client' });
    if (token !== speakToken) return;
    if (!res || !res.ok) {
      if (S.state === 'speaking') J.setState('idle');
      return;
    }
    const finish = () => {
      if (token === speakToken && S.state === 'speaking' && !S.busy) J.setState('idle');
    };
    if (res.audio_b64) {
      if (currentAudioUrl) {
        try { URL.revokeObjectURL(currentAudioUrl); } catch (err) { /* ignore */ }
      }
      const url = URL.createObjectURL(b64ToBlob(res.audio_b64, res.mime));
      currentAudioUrl = url;
      const clip = { url, token };
      try {
        await playClip(clip);
      } catch (err) {
        // 自动播放被拦截：挂出按钮让用户点一下；用户不点时 HUD 仍按音频时长回到待命
        if (token !== speakToken) return;
        showReplay(clip);
        const secs = J.clamp(Number(res.seconds) || 2, 1.2, 28);
        speakTimer = setTimeout(finish, secs * 1000);
      }
      return;
    }
    // 兼容旧服务：没有音频数据时只按秒数回到待命
    const secs = J.clamp(Number(res.seconds) || 2, 1.2, 28);
    speakTimer = setTimeout(finish, secs * 1000);
  }

  function cancelSpeech() {
    speakToken += 1;
    clearTimeout(speakTimer);
    hideReplay();
    stopAudio();
  }

  /* ============================================================ 错误 / 回答收尾 */
  function showError(msg) {
    const text = msg || '出了点问题，请再试一次。';
    J.addMessage('error', text);
    J.setState('error');
    if (J.sphere) J.sphere.pulse(1, [255, 95, 122]);
    clearTimeout(errorTimer);
    errorTimer = setTimeout(() => {
      if (S.state === 'error') J.setState('idle');
    }, 2800);
  }

  async function finishAnswer(res, fromVoice) {
    if (!res || !res.ok) {
      showError((res && res.error) || '中枢没有返回有效结果。');
      J.setBusy(false);
      return;
    }
    if (fromVoice) {
      if (res.heard) J.addMessage('user', res.heard);
      else if (res.text) J.addMessage('user', res.text);
    }
    const traces = Array.isArray(res.traces) ? res.traces : [];
    J.renderTrace(traces, S.tools);
    traces.forEach((tr, i) => {
      setTimeout(() => J.pulseTool(tr.tool, tr.ok), i * 220);
    });
    if (typeof res.elapsed === 'number') {
      J.setLatency(`${res.elapsed.toFixed(2)}s`);
      S.latencyHold = performance.now() + 15000;
    }
    const answer = String(res.answer || '（没有回答内容）');
    await new Promise((resolve) => J.typeAnswer(answer, resolve));
    if (S.state === 'thinking') J.setState('idle');
    J.setBusy(false);
    J.refreshState();
    startSpeaking(answer);
  }

  /* ============================================================ 文字指令 */
  async function submitText(raw) {
    const text = (raw || '').trim();
    if (!text || S.busy || S.listening) return;
    cancelSpeech();
    clearTimeout(errorTimer);
    const input = $('#cmd');
    if (input) input.value = '';
    J.addMessage('user', text);
    J.setBusy(true);
    J.setState('thinking');
    J.setLatency('…');
    S.latencyHold = 0;
    if (J.sphere) J.sphere.pulse(1);
    const res = await J.post('/api/ask', { text, speak: false });
    await finishAnswer(res, false);
  }

  /* ============================================================ 麦克风录音 */
  function setMicUi(mode) {
    const mic = $('#mic-btn');
    if (!mic) return;
    mic.classList.toggle('listening', mode === 'listening');
    mic.classList.toggle('processing', mode === 'processing');
    mic.setAttribute('aria-pressed', mode === 'listening' ? 'true' : 'false');
    mic.setAttribute('aria-label', mode === 'listening' ? '停止录音并发送' : '开始语音输入');
    mic.disabled = mode === 'processing';
  }

  async function startRecording() {
    if (S.busy || S.listening) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !window.MediaRecorder) {
      J.toast('当前浏览器不支持网页录音。可以改用文字输入，或终端运行 jarvis listen。', 4800);
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (err) {
      const name = (err && err.name) || '';
      const hint = name === 'NotAllowedError' ? '浏览器没有麦克风权限，请在系统设置或站点权限里允许。'
        : name === 'NotFoundError' ? '没有找到可用的麦克风。'
          : (err && err.message) || '未知错误';
      J.toast(`未能打开麦克风：${hint} 也可以直接用文字输入。`, 5200);
      return;
    }
    cancelSpeech();
    clearTimeout(errorTimer);
    const mimes = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];
    const mime = mimes.find((m) => window.MediaRecorder.isTypeSupported && window.MediaRecorder.isTypeSupported(m)) || '';
    let recorder;
    try {
      recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
    } catch (err) {
      stream.getTracks().forEach((t) => t.stop());
      J.toast('浏览器无法启动录音器，请改用文字输入。', 4200);
      return;
    }

    let ac = null;
    let analyser = null;
    let buf = null;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (AC) {
        ac = new AC();
        const source = ac.createMediaStreamSource(stream);
        analyser = ac.createAnalyser();
        analyser.fftSize = 1024;
        analyser.smoothingTimeConstant = 0.5;
        source.connect(analyser);
        buf = new Uint8Array(analyser.fftSize);
      }
    } catch (err) { ac = null; analyser = null; }

    const current = {
      recorder, stream, chunks: [], ac, analyser, buf,
      mime: recorder.mimeType || mime || 'audio/webm',
      raf: 0, started: performance.now(), lastVoice: 0, speech: false,
      stopReason: null, stopped: false,
    };
    rec = current;

    recorder.ondataavailable = (e) => { if (e.data && e.data.size) current.chunks.push(e.data); };
    recorder.onstop = () => handleRecorderStop(current);

    const loop = () => {
      if (rec !== current || current.stopped) return;
      const now = performance.now();
      if (analyser && buf) {
        analyser.getByteTimeDomainData(buf);
        let sum = 0;
        for (let i = 0; i < buf.length; i += 1) {
          const v = (buf[i] - 128) / 128;
          sum += v * v;
        }
        const rms = Math.sqrt(sum / buf.length);
        const level = J.clamp(rms * 7, 0, 1);
        if (J.sphere) J.sphere.setMic(level);
        if (rms > 0.04) { current.speech = true; current.lastVoice = now; }
        if (current.speech && now - current.lastVoice > 1150) { stopRecording('silence'); return; }
      }
      if (now - current.started > 15000) { stopRecording('max'); return; }
      current.raf = requestAnimationFrame(loop);
    };
    current.raf = requestAnimationFrame(loop);

    try {
      recorder.start(250);
    } catch (err) {
      current.stopped = true;
      rec = null;
      stream.getTracks().forEach((t) => t.stop());
      J.toast('录音启动失败，请改用文字输入。', 3800);
      return;
    }
    S.listening = true;
    setMicUi('listening');
    J.setState('listening');
    if (J.sphere) J.sphere.pulse(0.5);
    J.toast('正在聆听… 说完停顿约 1 秒会自动识别', 2600);
  }

  function stopRecording(reason) {
    const current = rec;
    if (!current || current.stopped) return;
    current.stopped = true;
    current.stopReason = reason || 'manual';
    cancelAnimationFrame(current.raf);
    S.listening = false;
    try { current.recorder.stop(); } catch (err) { /* ignore */ }
  }

  async function handleRecorderStop(current) {
    if (rec === current) rec = null;
    if (current.ac) { try { await current.ac.close(); } catch (err) { /* ignore */ } }
    current.stream.getTracks().forEach((t) => t.stop());
    if (J.sphere) J.sphere.setMic(0);
    S.listening = false;
    setMicUi('processing');

    const duration = performance.now() - current.started;
    if (current.stopReason === 'max') J.toast('已经录满 15 秒，正在识别…', 2400);
    if (current.chunks.length === 0 || duration < 450) {
      setMicUi('idle');
      J.setState('idle');
      J.toast('录音太短了，没听清，再说一次？', 3000);
      return;
    }
    const type = current.mime.split(';')[0] || 'audio/webm';
    const blob = new Blob(current.chunks, { type });
    J.setBusy(true);
    J.setState('thinking');
    J.setLatency('…');
    S.latencyHold = 0;
    J.toast('识别中…', 2400);
    const res = await J.api('/api/voice?speak=0', {
      method: 'POST',
      headers: { 'Content-Type': type },
      body: blob,
    });
    setMicUi('idle');
    await finishAnswer(res, true);
  }

  async function toggleMic() {
    if (S.listening) { stopRecording('manual'); return; }
    if (S.busy) return;
    await startRecording();
  }

  /* ============================================================ 事件绑定 */
  function bindEvents() {
    const form = $('#console');
    const input = $('#cmd');
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      submitText(input.value);
    });

    $('#mic-btn').addEventListener('click', toggleMic);

    // 第一次触摸/按键就把音频元素解锁（iOS / iPad 必需）
    ['pointerdown', 'touchstart', 'touchend', 'click', 'keydown'].forEach((ev) => {
      document.addEventListener(ev, unlockAudio, { capture: true, passive: true });
    });

    if (replayBtn) {
      replayBtn.addEventListener('click', async () => {
        const clip = replayClip;
        if (!clip) return;
        clearTimeout(speakTimer);
        J.setState('speaking');
        if (J.sphere) J.sphere.pulse(0.6);
        try {
          await playClip(clip);
        } catch (err) {
          replayBtn.hidden = false;
          J.toast('还是没能播放：请检查侧边静音开关和音量，再点一次。', 4200);
        }
      });
    }

    const shellBtn = $('#toggle-shell');
    shellBtn.addEventListener('click', async () => {
      const want = !S.allowShell;
      const res = await J.post('/api/settings', { allow_shell: want });
      if (!res || !res.ok) { J.toast((res && res.error) || '授权开关保存失败', 3600); return; }
      S.allowShell = !!res.allow_shell;
      shellBtn.setAttribute('aria-pressed', S.allowShell ? 'true' : 'false');
      J.toast(S.allowShell
        ? '终端授权已开启：贾维斯可执行终端命令和快捷指令，危险命令仍被拦截。'
        : '终端授权已关闭：涉及 shell 和快捷指令的请求会被拒绝。', 3600);
    });

    const fullBtn = $('#btn-full');
    fullBtn.addEventListener('click', async () => {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
      } catch (err) { J.toast('当前浏览器不允许进入全屏', 2400); }
    });

    const resetBtn = $('#btn-reset');
    resetBtn.addEventListener('click', async () => {
      if (S.busy) { J.toast('正在处理上一条指令，稍后再清空。', 2600); return; }
      const res = await J.post('/api/reset', {});
      if (!res || !res.ok) { J.toast('清空失败，请稍后再试。', 2600); return; }
      J.clearTranscript();
      J.renderTrace([], S.tools);
      J.addMessage('sys', '最近对话历史已清空，长期记忆和笔记保留。');
      J.toast('对话历史已清空');
    });

    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        input.focus();
        input.select();
      } else if (e.key === 'Escape') {
        if (S.listening) stopRecording('manual');
        else input.blur();
      }
    });
  }

  /* ============================================================ 启动 */
  async function init() {
    J.initHud();
    bindEvents();
    J.setBusy(false);

    let state = await J.refreshState();
    if (state && state.auth_required) {
      // 从主屏幕图标打开（没有 ?k=）、换了浏览器或服务端换过口令时，让用户输入一次新口令
      const k = window.prompt('请输入访问口令（jarvis web --lan 启动终端里显示的口令）');
      if (k && k.trim()) {
        J.setToken(k.trim());
        state = await J.refreshState();
      }
    }
    if (state && state.ok) {
      J.restoreHistory(state.history);
    } else if (state && state.auth_required) {
      J.addMessage('error', '需要访问口令：请用启动终端里给出的局域网链接（带 ?k=…）打开本页，或刷新后输入口令。');
    } else {
      J.addMessage('sys', '本地服务暂时离线，正在等待重连…');
    }
    J.pollTelemetry();
    J.refreshWeather();

    await J.bootSequence({
      model: state && state.model,
      voice: state && state.voice,
      title: state && state.user_title,
    });

    const input = $('#cmd');
    if (input) input.focus();

    setInterval(() => J.pollTelemetry(), 2500);
    setInterval(() => {
      if (!document.hidden && !S.busy && !S.listening) J.refreshState();
    }, 20000);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();

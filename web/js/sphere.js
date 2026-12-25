/* J.A.R.V.I.S. 神经中枢 · 粒子神经球 + 星系背景（Canvas 2D，零依赖） */
(() => {
  'use strict';

  const J = window.J;
  const S = J.state;
  const TAU = Math.PI * 2;
  const lerp = (a, b, t) => a + (b - a) * t;
  const reduced = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const PALETTES = {
    idle: { a: [70, 190, 255], b: [255, 201, 100], core: [110, 232, 255], glow: [40, 120, 255] },
    listening: { a: [120, 245, 255], b: [190, 255, 255], core: [210, 252, 255], glow: [60, 170, 255] },
    thinking: { a: [255, 190, 90], b: [255, 130, 60], core: [255, 225, 170], glow: [255, 150, 50] },
    speaking: { a: [165, 238, 255], b: [255, 216, 140], core: [240, 252, 255], glow: [90, 170, 255] },
    error: { a: [255, 110, 130], b: [255, 150, 110], core: [255, 170, 175], glow: [200, 40, 70] },
  };

  const mix = (c1, c2, t) => [lerp(c1[0], c2[0], t), lerp(c1[1], c2[1], t), lerp(c1[2], c2[2], t)];
  const rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;

  /* ============================================================ 背景星空 */
  function initBackground() {
    const canvas = document.getElementById('bg');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let w = 0, h = 0, dpr = 1, stars = [];
    function resize() {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = window.innerWidth; h = window.innerHeight;
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const n = Math.min(190, Math.round((w * h) / 9000));
      stars = Array.from({ length: n }, () => ({
        x: Math.random() * w, y: Math.random() * h,
        r: Math.random() * 1.15 + 0.25, p: Math.random() * TAU,
        s: 0.4 + Math.random() * 1.1, drift: 0.02 + Math.random() * 0.09,
        gold: Math.random() < 0.09, cyan: Math.random() < 0.35,
      }));
    }
    resize();
    window.addEventListener('resize', resize);
    let t = 0;
    function draw() {
      t += 0.016;
      ctx.clearRect(0, 0, w, h);
      for (const s of stars) {
        const tw = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * s.s + s.p));
        const x = (s.x + t * s.drift * 8) % (w + 20) - 10;
        ctx.beginPath();
        ctx.fillStyle = s.gold ? `rgba(255,214,140,${tw * 0.75})` : s.cyan ? `rgba(150,235,255,${tw * 0.7})` : `rgba(210,230,255,${tw * 0.55})`;
        ctx.arc(x, s.y, s.r, 0, TAU);
        ctx.fill();
        if (s.r > 1.05) {
          ctx.strokeStyle = `rgba(170,230,255,${tw * 0.18})`;
          ctx.lineWidth = 0.6;
          ctx.beginPath();
          ctx.moveTo(x - s.r * 4, s.y); ctx.lineTo(x + s.r * 4, s.y);
          ctx.moveTo(x, s.y - s.r * 4); ctx.lineTo(x, s.y + s.r * 4);
          ctx.stroke();
        }
      }
      requestAnimationFrame(draw);
    }
    if (reduced()) { drawFrameStatic(); } else { requestAnimationFrame(draw); }
    function drawFrameStatic() {
      ctx.clearRect(0, 0, w, h);
      for (const s of stars) {
        ctx.beginPath();
        ctx.fillStyle = s.gold ? 'rgba(255,214,140,0.6)' : 'rgba(170,225,255,0.5)';
        ctx.arc(s.x, s.y, s.r, 0, TAU);
        ctx.fill();
      }
    }
  }

  /* ============================================================ 神经球 */
  function initSphere() {
    const canvas = document.getElementById('core');
    const stage = document.getElementById('core-stage');
    if (!canvas || !stage) return;
    const ctx = canvas.getContext('2d');

    const GOLDEN = Math.PI * (3 - Math.sqrt(5));
    let N = 560;
    let pts = [];
    let edges = [];
    function buildPoints() {
      pts = [];
      for (let i = 0; i < N; i += 1) {
        const y = 1 - (i / (N - 1)) * 2;
        const rad = Math.sqrt(Math.max(0, 1 - y * y));
        const th = GOLDEN * i;
        const jitter = 0.86 + Math.random() * 0.2;
        pts.push({
          x: Math.cos(th) * rad * jitter, y: y * jitter, z: Math.sin(th) * rad * jitter,
          th, ph: Math.asin(Math.max(-1, Math.min(1, y))),
          p: Math.random() * TAU, sz: 0.65 + Math.random() * 1.35,
          gold: i % 9 === 0 || Math.random() < 0.05,
          sx: 0, sy: 0, sz2: 0, depth: 0,
        });
      }
      // 每个点的近邻连线（静态索引，旋转时同步变化）
      edges = [];
      for (let i = 0; i < N; i += 1) {
        const near = [];
        for (let j = 0; j < N; j += 1) {
          if (i === j) continue;
          const dx = pts[i].x - pts[j].x, dy = pts[i].y - pts[j].y, dz = pts[i].z - pts[j].z;
          near.push({ j, d: dx * dx + dy * dy + dz * dz });
        }
        near.sort((a, b) => a.d - b.d);
        for (let k = 0; k < 2; k += 1) {
          if (near[k].j > i && near[k].d < 0.085) edges.push([i, near[k].j]);
        }
      }
    }
    buildPoints();

    let w = 0, h = 0, dpr = 1, R = 160, cx = 0, cy = 0;
    function resize() {
      const rect = stage.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = Math.max(1, rect.width); h = Math.max(1, rect.height);
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      cx = w / 2; cy = h / 2;
      R = Math.min(w * 0.31, h * 0.33, 190);
      const wantN = w < 560 ? 380 : 560;
      if (wantN !== N) { N = wantN; buildPoints(); }
    }
    resize();
    if (window.ResizeObserver) new ResizeObserver(resize).observe(stage);
    else window.addEventListener('resize', resize);

    const cur = { a: [70, 190, 255], b: [255, 201, 100], core: [110, 232, 255], glow: [40, 120, 255] };
    let rotY = 0.6, rotX = -0.3, velY = 0, targetTilt = 0;
    let energy = 0.32, mic = 0, time = 0;
    let morph = 0;        // 0 = 规则球体；1 = 说话时的强形变（多瓣、拉伸、扭转、行波）
    let speakAmp = 0.7;   // 说话时形变包络的呼吸幅度
    let speakWaveClock = 0;
    const waves = [];
    let dragging = false, lastX = 0, lastY = 0, moved = 0;
    let last = performance.now();

    function readTarget() {
      const st = S.state;
      const pal = PALETTES[st] || PALETTES.idle;
      let targetEnergy = 0.32;
      if (st === 'listening') targetEnergy = 0.55 + mic * 0.4;
      else if (st === 'thinking') targetEnergy = 0.78;
      else if (st === 'speaking') targetEnergy = 0.8 + 0.2 * Math.sin(time * 9.5) + mic * 0.2;
      else if (st === 'error') targetEnergy = 0.22;
      return { pal, targetEnergy };
    }

    /* 把粒子球从规则球体变形为多瓣、拉伸、扭转、波浪起伏的形态。
       m 控制形变强度（状态决定），amp 是说话时的呼吸包络。 */
    function project() {
      const cosY = Math.cos(rotY), sinY = Math.sin(rotY);
      const cosT = Math.cos(rotX), sinT = Math.sin(rotX);
      const fov = 2.55;
      const m = morph;
      const amp = speakAmp;
      const breathe = 1 + m * amp * 0.07 * Math.sin(time * 4.2);
      const axisA = Math.sin(time * 0.8) * 0.62;
      const axisB = Math.cos(time * 0.8) * 0.62;
      const stretch = 0.45 + 0.55 * Math.sin(time * 3.4);
      for (const p of pts) {
        let x = p.x, y = p.y, z = p.z;
        if (m > 0.002) {
          const th = p.th, ph = p.ph;
          const lobe = Math.sin(3 * th + time * 1.9 + p.p * 0.25) * Math.cos(2 * ph - time * 1.3);
          const wave = Math.sin(ph * 5 - time * 4.6 + p.p * 0.5);
          const ripple = Math.sin(th * 5 + ph * 3 + time * 3.2 + p.p * 0.3);
          const swell = 1 + m * amp * (0.34 * lobe + 0.22 * wave + 0.12 * ripple);
          x *= swell; y *= swell; z *= swell;
          // 沿一根摆动的轴拉长/压扁
          const along = x * axisA + z * axisB;
          const s = m * amp * 0.62 * stretch;
          x += along * axisA * s;
          z += along * axisB * s;
          y *= 1 - m * amp * 0.24 * Math.sin(time * 2.6);
          // 随纬度变化的螺旋扭转
          const tw = m * amp * 0.48 * Math.sin(ph * 2 + time * 2.4);
          const c = Math.cos(tw), sn = Math.sin(tw);
          const rx = x * c - z * sn;
          z = x * sn + z * c; x = rx;
        }
        x *= breathe; y *= breathe; z *= breathe;
        const x1 = x * cosY - z * sinY;
        const z1 = x * sinY + z * cosY;
        const y2 = y * cosT - z1 * sinT;
        const z2 = y * sinT + z1 * cosT;
        const persp = fov / (fov - z2);
        p.sx = cx + x1 * R * persp;
        p.sy = cy + y2 * R * persp;
        p.sz2 = z2;
        p.depth = persp;
      }
    }

    function drawHudRings() {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.globalCompositeOperation = 'lighter';

      // 外层刻度环
      const rr = R * 1.48;
      ctx.strokeStyle = rgba(cur.core, 0.12);
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(0, 0, rr, 0, TAU); ctx.stroke();
      for (let i = 0; i < 120; i += 1) {
        const a = (i / 120) * TAU + time * 0.04;
        const major = i % 10 === 0;
        const r1 = rr + 3;
        const r2 = rr + (major ? 11 : 6);
        ctx.strokeStyle = major ? rgba(cur.b, 0.55) : rgba(cur.a, 0.24);
        ctx.lineWidth = major ? 1.3 : 0.8;
        ctx.beginPath();
        ctx.moveTo(Math.cos(a) * r1, Math.sin(a) * r1);
        ctx.lineTo(Math.cos(a) * r2, Math.sin(a) * r2);
        ctx.stroke();
      }
      // 两段亮弧
      const arcs = [
        { r: rr - 8, from: time * 0.55, len: 0.7, col: cur.b, lw: 1.6 },
        { r: rr - 8, from: time * 0.55 + Math.PI, len: 0.38, col: cur.a, lw: 1.1 },
        { r: rr - 8, from: -time * 0.32, len: 0.24, col: cur.a, lw: 1.1 },
      ];
      for (const arc of arcs) {
        ctx.strokeStyle = rgba(arc.col, 0.62);
        ctx.lineWidth = arc.lw;
        ctx.beginPath(); ctx.arc(0, 0, arc.r, arc.from, arc.from + arc.len); ctx.stroke();
      }

      // 三条 3D 椭圆轨道（陀螺仪）
      const orbits = [
        { rx: R * 1.34, ry: R * 0.34, tilt: -0.42 + Math.sin(time * 0.22) * 0.06, spin: time * 0.42, col: cur.a, alpha: 0.34 },
        { rx: R * 1.18, ry: R * 0.27, tilt: 0.72 + Math.cos(time * 0.18) * 0.07, spin: -time * 0.55, col: cur.b, alpha: 0.36 },
        { rx: R * 1.08, ry: R * 0.5, tilt: 1.45, spin: time * 0.3, col: cur.a, alpha: 0.16 },
      ];
      for (const o of orbits) {
        ctx.save();
        ctx.rotate(o.tilt);
        ctx.strokeStyle = rgba(o.col, o.alpha);
        ctx.lineWidth = 1;
        ctx.beginPath(); ctx.ellipse(0, 0, o.rx, o.ry, 0, 0, TAU); ctx.stroke();
        // 沿轨道的亮点
        for (let k = 0; k < 3; k += 1) {
          const a = o.spin + k * (TAU / 3);
          const px = Math.cos(a) * o.rx, py = Math.sin(a) * o.ry;
          const big = k === 0;
          const gr = ctx.createRadialGradient(px, py, 0, px, py, big ? 16 : 9);
          gr.addColorStop(0, rgba(o.col, 0.95));
          gr.addColorStop(0.25, rgba(o.col, 0.5));
          gr.addColorStop(1, rgba(o.col, 0));
          ctx.fillStyle = gr;
          ctx.beginPath(); ctx.arc(px, py, big ? 16 : 9, 0, TAU); ctx.fill();
          ctx.fillStyle = rgba([255, 255, 255], 0.9);
          ctx.beginPath(); ctx.arc(px, py, big ? 2 : 1.3, 0, TAU); ctx.fill();
        }
        ctx.restore();
      }
      ctx.restore();
    }

    function draw() {
      const now = performance.now();
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      time += dt;

      const { pal, targetEnergy } = readTarget();
      energy = lerp(energy, targetEnergy, 0.08);
      // 形变强度：待命几乎为 0；思考/聆听轻微起伏；播报时强形变并随“说话节奏”呼吸
      const st = S.state;
      const targetMorph = st === 'speaking' ? 0.9 + 0.1 * Math.sin(time * 7.6)
        : st === 'thinking' ? 0.34 + 0.1 * Math.sin(time * 2.3)
          : st === 'listening' ? 0.2 + mic * 0.34
            : st === 'error' ? 0.12 : 0;
      morph = lerp(morph, targetMorph, dt * (st === 'speaking' ? 4.2 : 3));
      speakAmp = 0.62 + 0.38 * Math.abs(Math.sin(time * 6.4)) + mic * 0.2;
      if (st === 'speaking' && !reduced()) {
        speakWaveClock -= dt;
        if (speakWaveClock <= 0) {
          speakWaveClock = 0.26 + Math.random() * 0.16;
          waves.push({
            r: R * 0.3, life: 0.9, power: 0.3 + Math.random() * 0.5,
            color: (Math.random() < 0.4 ? cur.b : cur.a).slice(),
            oval: 0.45 + Math.random() * 0.55, tilt: Math.random() * Math.PI,
          });
          if (waves.length > 7) waves.shift();
        }
      }
      // 颜色平滑过渡
      cur.a = mix(cur.a, pal.a, 0.06);
      cur.b = mix(cur.b, pal.b, 0.06);
      cur.core = mix(cur.core, pal.core, 0.06);
      cur.glow = mix(cur.glow, pal.glow, 0.06);
      S.energy = energy;
      S.sphereEnergy = energy;

      const motion = reduced() ? 0.15 : 1;
      velY *= 0.94;
      const speakingBoost = st === 'speaking' ? 0.2 + 0.16 * Math.sin(time * 2.7) : 0;
      rotY += (0.16 * motion + velY + (st === 'thinking' ? 0.28 : 0) + speakingBoost) * dt;
      const tiltWave = st === 'speaking'
        ? Math.sin(time * 1.7) * 0.17 + Math.sin(time * 3.1) * 0.05
        : Math.sin(time * 0.3) * 0.05;
      rotX = lerp(rotX, -0.3 + targetTilt + tiltWave, 0.06);

      ctx.clearRect(0, 0, w, h);

      // 底部/背景光晕
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      const haloR = R * (2.0 + energy * 0.35 + morph * 0.3);
      const halo = ctx.createRadialGradient(cx, cy, R * 0.1, cx, cy, haloR);
      halo.addColorStop(0, rgba(cur.glow, 0.24 + energy * 0.14));
      halo.addColorStop(0.45, rgba(cur.glow, 0.1));
      halo.addColorStop(1, rgba(cur.glow, 0));
      ctx.fillStyle = halo;
      ctx.fillRect(0, 0, w, h);
      ctx.restore();

      project();

      // 连线
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      ctx.lineWidth = 0.7;
      const eBase = 0.08 + energy * 0.16;
      for (const [i, j] of edges) {
        const a = pts[i], b = pts[j];
        const d = (a.sz2 + b.sz2) * 0.5;
        if (d < -0.35) continue;
        const alpha = eBase * (0.45 + (d + 1) * 0.5);
        ctx.strokeStyle = rgba(a.gold || b.gold ? cur.b : cur.a, alpha);
        ctx.beginPath();
        ctx.moveTo(a.sx, a.sy);
        ctx.lineTo(b.sx, b.sy);
        ctx.stroke();
      }
      ctx.restore();

      // HUD 轨道环
      drawHudRings();

      // 脉冲波
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      for (let i = waves.length - 1; i >= 0; i -= 1) {
        const wv = waves[i];
        wv.r += dt * R * 2.1 * (0.6 + wv.power);
        wv.life -= dt * (0.85 + wv.power * 0.4);
        if (wv.life <= 0) { waves.splice(i, 1); continue; }
        const alpha = Math.max(0, wv.life) * 0.5;
        ctx.strokeStyle = rgba(wv.color, alpha);
        ctx.lineWidth = 1.2 + wv.power * 1.6;
        ctx.save();
        ctx.translate(cx, cy);
        if (wv.oval && wv.oval !== 1) {
          ctx.rotate(wv.tilt || 0);
          ctx.beginPath(); ctx.ellipse(0, 0, wv.r, wv.r * wv.oval, 0, 0, TAU); ctx.stroke();
        } else {
          ctx.beginPath(); ctx.arc(0, 0, wv.r, 0, TAU); ctx.stroke();
        }
        ctx.restore();
      }
      ctx.restore();

      // 粒子（加色混合）
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      for (const p of pts) {
        const d = p.sz2;
        const persp = p.depth;
        const tw = 0.72 + 0.28 * Math.sin(time * 1.7 + p.p);
        const depthA = 0.28 + (d + 1) * 0.36;
        const alpha = Math.min(1, depthA * tw * (0.8 + energy * 0.45));
        const col = p.gold ? cur.b : cur.a;
        const r = p.sz * persp * (0.75 + energy * 0.55);
        if (d > 0.15) {
          const g = ctx.createRadialGradient(p.sx, p.sy, 0, p.sx, p.sy, r * 5.5);
          g.addColorStop(0, rgba(col, alpha * 0.55));
          g.addColorStop(1, rgba(col, 0));
          ctx.fillStyle = g;
          ctx.beginPath(); ctx.arc(p.sx, p.sy, r * 5.5, 0, TAU); ctx.fill();
        }
        ctx.fillStyle = rgba(mix(col, [255, 255, 255], Math.max(0, d) * 0.45), alpha);
        ctx.beginPath(); ctx.arc(p.sx, p.sy, r, 0, TAU); ctx.fill();
      }
      ctx.restore();

      // 核心光核
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      const pulse = 0.86 + 0.14 * Math.sin(time * (S.state === 'thinking' ? 5.5 : 2.1));
      const coreR = R * (0.46 + energy * 0.18) * pulse;
      const cg = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR);
      cg.addColorStop(0, rgba(cur.core, 0.72 + energy * 0.2));
      cg.addColorStop(0.18, rgba(cur.core, 0.34 + energy * 0.18));
      cg.addColorStop(0.5, rgba(cur.glow, 0.2));
      cg.addColorStop(1, rgba(cur.glow, 0));
      ctx.fillStyle = cg;
      ctx.beginPath(); ctx.arc(cx, cy, coreR, 0, TAU); ctx.fill();

      // 内层亮核与十字校准线
      const nr = 9 + energy * 11 + Math.sin(time * 3) * 1.2;
      const ng = ctx.createRadialGradient(cx, cy, 0, cx, cy, nr * 2.6);
      ng.addColorStop(0, 'rgba(255,255,255,0.96)');
      ng.addColorStop(0.28, rgba(cur.core, 0.9));
      ng.addColorStop(1, rgba(cur.glow, 0));
      ctx.fillStyle = ng;
      ctx.beginPath(); ctx.arc(cx, cy, nr * 2.6, 0, TAU); ctx.fill();

      ctx.strokeStyle = rgba(cur.a, 0.3);
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx - R * 0.14, cy); ctx.lineTo(cx - R * 0.045, cy);
      ctx.moveTo(cx + R * 0.045, cy); ctx.lineTo(cx + R * 0.14, cy);
      ctx.moveTo(cx, cy - R * 0.14); ctx.lineTo(cx, cy - R * 0.045);
      ctx.moveTo(cx, cy + R * 0.045); ctx.lineTo(cx, cy + R * 0.14);
      ctx.stroke();
      ctx.restore();

      // 状态小标注（贴近轨道上下）
      ctx.save();
      ctx.font = '9px "SF Mono", Menlo, monospace';
      ctx.fillStyle = rgba(cur.a, 0.55);
      ctx.textAlign = 'center';
      const ang = time * 0.5;
      const labels = ['SYNC', 'LINK', 'CORE', 'ECHO'];
      for (let i = 0; i < 4; i += 1) {
        const a = ang + i * (TAU / 4);
        const lx = cx + Math.cos(a) * R * 1.62;
        const ly = cy + Math.sin(a) * R * 0.55;
        ctx.fillText(labels[i], lx, ly);
      }
      ctx.restore();

      // 同步率数字微抖动
      const sync = document.getElementById('core-sync');
      if (sync) sync.textContent = `${(99.2 + Math.sin(time * 1.3) * 0.6 + energy * 0.8).toFixed(2)}%`;

      requestAnimationFrame(draw);
    }
    requestAnimationFrame(draw);

    /* ---- 交互：拖拽旋转 / 滚轮微调缩放由 CSS 处理不接管页面滚动 ---- */
    canvas.addEventListener('pointerdown', (e) => {
      dragging = true; moved = 0; lastX = e.clientX; lastY = e.clientY;
      canvas.classList.add('dragging');
      try { canvas.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    });
    canvas.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      const dx = e.clientX - lastX, dy = e.clientY - lastY;
      lastX = e.clientX; lastY = e.clientY; moved += Math.abs(dx) + Math.abs(dy);
      rotY += dx * 0.008;
      velY = J.clamp(dx * 0.0009, -0.7, 0.7);
      targetTilt = J.clamp(targetTilt + dy * 0.004, -0.5, 0.55);
    });
    const endDrag = () => { dragging = false; canvas.classList.remove('dragging'); };
    canvas.addEventListener('pointerup', endDrag);
    canvas.addEventListener('pointercancel', endDrag);

    canvas.addEventListener('dblclick', () => {
      targetTilt = 0;
      J.sphere.pulse(0.8);
    });

    J.sphere = {
      pulse(power = 1, colorOverride) {
        const col = colorOverride || (S.state === 'thinking' ? cur.b : cur.core);
        waves.push({ r: R * 0.42, life: 1, power: J.clamp(power, 0.3, 1.6), color: col.slice() });
        if (waves.length > 5) waves.shift();
      },
      setMic(level) { mic = J.clamp(level, 0, 1); },
      palette() { return cur; },
    };
  }

  initBackground();
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initSphere);
  else initSphere();
})();

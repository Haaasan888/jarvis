/* J.A.R.V.I.S. 神经中枢 · 全球链路线框地球（Canvas 2D） */
(() => {
  'use strict';

  const J = window.J;
  const TAU = Math.PI * 2;
  const RAD = Math.PI / 180;
  const lerp = (a, b, t) => a + (b - a) * t;

  const CITIES = [
    { n: '北京', lat: 39.9, lon: 116.4 }, { n: '上海', lat: 31.2, lon: 121.5 },
    { n: '深圳', lat: 22.5, lon: 114.1 }, { n: '东京', lat: 35.7, lon: 139.7 },
    { n: '新加坡', lat: 1.3, lon: 103.8 }, { n: '悉尼', lat: -33.9, lon: 151.2 },
    { n: '迪拜', lat: 25.2, lon: 55.3 }, { n: '孟买', lat: 19.1, lon: 72.9 },
    { n: '莫斯科', lat: 55.8, lon: 37.6 }, { n: '伦敦', lat: 51.5, lon: -0.1 },
    { n: '巴黎', lat: 48.9, lon: 2.3 }, { n: '纽约', lat: 40.7, lon: -74.0 },
    { n: '旧金山', lat: 37.8, lon: -122.4 }, { n: '圣保罗', lat: -23.5, lon: -46.6 },
  ];
  const ROUTES = [
    [0, 1], [0, 3], [1, 4], [2, 4], [5, 4], [0, 7], [6, 9], [3, 12],
    [8, 9], [11, 10], [11, 13], [10, 6], [4, 5], [9, 8], [12, 11], [0, 5],
  ];

  function initGlobe() {
    const canvas = document.getElementById('globe');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    let w = 260, h = 178, dpr = 1, R = 66, cx = 130, cy = 88;

    function resize() {
      const rect = canvas.getBoundingClientRect();
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      w = Math.max(120, rect.width); h = Math.max(120, rect.height || 178);
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      cx = w / 2; cy = h / 2 + 2; R = Math.min(h * 0.36, w * 0.27);
    }
    resize();
    if (window.ResizeObserver) new ResizeObserver(resize).observe(canvas);
    else window.addEventListener('resize', resize);

    const tag = document.getElementById('globe-tag');
    if (tag) tag.textContent = `ORBIT · ${CITIES.length} NODES`;

    // 球面细点，让线框不至于太干净
    const dust = Array.from({ length: 110 }, () => ({
      lat: (Math.random() - 0.5) * 160 * RAD,
      lon: Math.random() * 360 * RAD,
      s: 0.5 + Math.random() * 0.8,
    }));

    let rot = 105 * RAD; // 初始把东亚转到正面
    let tilt = -0.16; // 俯仰视角，可按住上下拖动
    let rotVel = 0.11; // 自转速度（rad/s），拖动后会惯性衰减回这个值
    let dragging = false, lastX = 0, lastY = 0;
    let last = performance.now();
    const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    let t = 0;

    // 先绕纵轴转经度，再绕横轴做俯仰，让上下拖动也能转动地球
    function proj(lat, lon, rotLon, radius, tiltRad = 0) {
      const d = lon - rotLon;
      const cosLat = Math.cos(lat);
      const x = cosLat * Math.sin(d);
      const y = Math.sin(lat);
      const z = cosLat * Math.cos(d);
      const ct = Math.cos(tiltRad), st = Math.sin(tiltRad);
      const yy = y * ct - z * st;
      const zz = y * st + z * ct;
      return { x: cx + x * radius * 1.12, y: cy - yy * radius, z: zz, nx: x, ny: yy };
    }

    function strokeSegments(points, testVisible) {
      // 把可见的连续段连成线，避免把背面连起来
      ctx.beginPath();
      let pen = false;
      for (const p of points) {
        if (testVisible(p)) {
          if (!pen) { ctx.moveTo(p.x, p.y); pen = true; } else ctx.lineTo(p.x, p.y);
        } else { pen = false; }
      }
      ctx.stroke();
    }

    function draw() {
      const now = performance.now();
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      t += dt;
      if (!dragging) {
        rot += dt * rotVel;
        rotVel += (0.11 - rotVel) * Math.min(1, dt * 1.3); // 惯性慢慢回到平稳自转
      } else if (reduced) {
        rotVel = 0;
      }

      ctx.clearRect(0, 0, w, h);

      // 外圈装饰
      ctx.save();
      const energy = (J.state && J.state.energy) || 0.3;
      const glow = ctx.createRadialGradient(cx, cy, R * 0.3, cx, cy, R * 1.55);
      glow.addColorStop(0, `rgba(40,120,255,${0.16 + energy * 0.08})`);
      glow.addColorStop(0.62, 'rgba(40,110,220,0.07)');
      glow.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, w, h);

      ctx.strokeStyle = 'rgba(70,230,255,0.2)';
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(cx, cy, R * 1.34, 0, TAU); ctx.stroke();
      ctx.strokeStyle = 'rgba(255,201,100,0.34)';
      ctx.setLineDash([2, 7]);
      ctx.beginPath(); ctx.arc(cx, cy, R * 1.46, 0, TAU); ctx.stroke();
      ctx.setLineDash([]);
      // 外圈角标
      for (let i = 0; i < 4; i += 1) {
        const a = t * 0.22 + i * (Math.PI / 2);
        const px = cx + Math.cos(a) * R * 1.6;
        const py = cy + Math.sin(a) * R * 1.6;
        if (py < 6 || py > h - 6 || px < 8 || px > w - 8) continue;
        ctx.fillStyle = 'rgba(255,201,100,0.9)';
        ctx.beginPath(); ctx.arc(px, py, 1.8, 0, TAU); ctx.fill();
      }
      ctx.restore();

      // 球体网格
      ctx.save();
      ctx.lineWidth = 0.75;
      ctx.strokeStyle = `rgba(70,180,255,${0.34 + energy * 0.12})`;
      // 纬线
      for (let latDeg = -60; latDeg <= 60; latDeg += 30) {
        const lat = latDeg * RAD;
        const pts = [];
        for (let a = 0; a <= 360; a += 5) pts.push(proj(lat, a * RAD, rot, R, tilt));
        strokeSegments(pts, (p) => p.z > 0.02);
      }
      // 经线（每 20 度）
      for (let lonDeg = 0; lonDeg < 360; lonDeg += 20) {
        const lon = lonDeg * RAD;
        const pts = [];
        for (let a = -88; a <= 88; a += 6) pts.push(proj(a * RAD, lon, rot, R, tilt));
        strokeSegments(pts, (p) => p.z > 0.02);
      }
      // 赤道更亮
      ctx.strokeStyle = 'rgba(255,201,100,0.42)';
      ctx.lineWidth = 0.9;
      const eq = [];
      for (let a = 0; a <= 360; a += 5) eq.push(proj(0, a * RAD, rot, R, tilt));
      strokeSegments(eq, (p) => p.z > 0.02);

      // 球面细点
      ctx.fillStyle = 'rgba(140,225,255,0.5)';
      for (const d of dust) {
        const p = proj(d.lat, d.lon, rot, R, tilt);
        if (p.z > 0.06) {
          ctx.globalAlpha = 0.25 + p.z * 0.55;
          ctx.fillRect(p.x, p.y, d.s, d.s);
        }
      }
      ctx.globalAlpha = 1;
      ctx.restore();

      // 节点
      const nodes = CITIES.map((c, i) => {
        const p = proj(c.lat * RAD, c.lon * RAD, rot, R, tilt);
        return { i, ...p, city: c };
      });

      // 链路弧线
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      ROUTES.forEach((route, ri) => {
        const a = nodes[route[0]], b = nodes[route[1]];
        if (a.z < 0.08 || b.z < 0.08) return;
        const vis = Math.min(a.z, b.z);
        const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
        // 控制点向球外抬升，形成弧
        const dx = mx - cx, dy = my - cy;
        const lift = 0.55 + 0.25 * Math.sin(ri * 1.7);
        const qx = cx + dx * (1 + lift), qy = cy + dy * (1 + lift) - 6;
        ctx.strokeStyle = `rgba(255,201,100,${0.12 + vis * 0.38})`;
        ctx.lineWidth = 0.9;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.quadraticCurveTo(qx, qy, b.x, b.y);
        ctx.stroke();
        // 沿弧飞行的数据包
        const speed = 0.25 + ((ri * 37) % 10) * 0.035;
        const k = (t * speed + ri * 0.31) % 1;
        const bx = (1 - k) * (1 - k) * a.x + 2 * (1 - k) * k * qx + k * k * b.x;
        const by = (1 - k) * (1 - k) * a.y + 2 * (1 - k) * k * qy + k * k * b.y;
        const pg = ctx.createRadialGradient(bx, by, 0, bx, by, 6);
        pg.addColorStop(0, 'rgba(255,244,214,0.95)');
        pg.addColorStop(0.3, 'rgba(255,201,100,0.65)');
        pg.addColorStop(1, 'rgba(255,201,100,0)');
        ctx.fillStyle = pg;
        ctx.beginPath(); ctx.arc(bx, by, 6, 0, TAU); ctx.fill();
      });
      ctx.restore();

      // 城市节点光点（只画正面）
      for (const p of nodes) {
        if (p.z < 0.05) continue;
        const pulse = 0.6 + 0.4 * Math.sin(t * 2.4 + p.i * 1.3);
        const r = 1.4 + p.z * 1.4;
        const g = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, r * 5);
        g.addColorStop(0, `rgba(180,247,255,${0.55 + pulse * 0.35})`);
        g.addColorStop(0.35, 'rgba(70,220,255,0.4)');
        g.addColorStop(1, 'rgba(70,200,255,0)');
        ctx.fillStyle = g;
        ctx.beginPath(); ctx.arc(p.x, p.y, r * 5, 0, TAU); ctx.fill();
        ctx.fillStyle = '#f2feff';
        ctx.beginPath(); ctx.arc(p.x, p.y, r * 0.62, 0, TAU); ctx.fill();
        // 首都/枢纽金环
        if (p.i === 0 || p.i === 1) {
          ctx.strokeStyle = `rgba(255,201,100,${0.35 + pulse * 0.35})`;
          ctx.lineWidth = 0.9;
          ctx.beginPath(); ctx.arc(p.x, p.y, r * (2.6 + pulse), 0, TAU); ctx.stroke();
        }
      }

      // 中心十字准星
      ctx.strokeStyle = 'rgba(70,230,255,0.14)';
      ctx.beginPath();
      ctx.moveTo(cx - 8, cy); ctx.lineTo(cx + 8, cy);
      ctx.moveTo(cx, cy - 8); ctx.lineTo(cx, cy + 8);
      ctx.stroke();

      requestAnimationFrame(draw);
    }
    requestAnimationFrame(draw);

    // 按住拖动旋转地球：左右转经度、上下调俯仰；松开后有惯性，再慢慢回到平稳自转
    canvas.style.touchAction = 'none';
    canvas.addEventListener('pointerdown', (e) => {
      dragging = true;
      lastX = e.clientX; lastY = e.clientY;
      rotVel = 0;
      canvas.classList.add('dragging');
      try { canvas.setPointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    });
    canvas.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      const dx = e.clientX - lastX;
      const dy = e.clientY - lastY;
      lastX = e.clientX; lastY = e.clientY;
      rot += dx * 0.008;
      tilt = Math.max(-1.15, Math.min(1.15, tilt + dy * 0.006));
      rotVel = Math.max(-4, Math.min(4, dx * 0.05));
    });
    const endDrag = (e) => {
      if (!dragging) return;
      dragging = false;
      canvas.classList.remove('dragging');
      try { if (e && e.pointerId != null) canvas.releasePointerCapture(e.pointerId); } catch (err) { /* ignore */ }
    };
    canvas.addEventListener('pointerup', endDrag);
    canvas.addEventListener('pointercancel', endDrag);

    // 悬停时高亮节点
    let hover = false;
    canvas.addEventListener('pointerenter', () => { hover = true; });
    canvas.addEventListener('pointerleave', () => { hover = false; });
    J.globe = { get hover() { return hover; }, get dragging() { return dragging; }, get tilt() { return tilt; }, get rot() { return rot; } };
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initGlobe);
  else initGlobe();
})();

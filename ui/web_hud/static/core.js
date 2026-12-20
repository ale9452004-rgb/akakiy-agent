/* Голографический реактор Акакий // CORE 2.5 (Classic Stark HUD — Holo Cyan, 60 FPS) */
(function () {
  const canvas = document.getElementById("hud-core");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");

  const stateColors = {
    idle: { main: "#00e5ff", hot: "#e0fbff", ice: "#38bdf8", speed: 1.0 },
    listening: { main: "#00f0ff", hot: "#ffffff", ice: "#7dd3fc", speed: 2.1 },
    thinking: { main: "#22d3ee", hot: "#cffafe", ice: "#0ea5e9", speed: 2.8 },
    working: { main: "#38bdf8", hot: "#e0f2fe", ice: "#00e5ff", speed: 3.4 },
    speaking: { main: "#00e5ff", hot: "#ffffff", ice: "#38bdf8", speed: 2.3 },
    success: { main: "#34d399", hot: "#d1fae5", ice: "#00e5ff", speed: 1.3 },
    error: { main: "#fb7185", hot: "#ffe4e6", ice: "#f59e0b", speed: 2.2 },
  };

  let curState = "idle";
  let targetAudio = 0;
  let smoothAudio = 0;
  let t = 0;

  // Устойчивые орбитальные узлы данных вокруг реактора
  const nodes = Array.from({ length: 14 }, (_, i) => ({
    angle: (Math.PI * 2 * i) / 14,
    radiusFactor: 0.78 + (i % 3) * 0.08,
    speed: (i % 2 === 0 ? 1 : -1) * (0.14 + (i % 4) * 0.05),
    size: 1.6 + (i % 3) * 0.9,
  }));

  window.AkakiyCoreHUD = {
    setState(st) {
      if (stateColors[st]) curState = st;
    },
    setAudioLevel(lvl) {
      targetAudio = Math.max(0, Math.min(1, Number(lvl) || 0));
    },
  };

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = canvas.getBoundingClientRect();
    const side = Math.max(260, Math.floor(Math.min(rect.width || 480, rect.height || 480)));
    if (canvas.width !== side * dpr || canvas.height !== side * dpr) {
      canvas.width = side * dpr;
      canvas.height = side * dpr;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return side;
  }

  function drawSegments(cx, cy, r, count, gapRatio, width, color, offset, glow = 0) {
    const step = (Math.PI * 2) / count;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    if (glow > 0) {
      ctx.shadowColor = color;
      ctx.shadowBlur = glow;
    }
    for (let i = 0; i < count; i++) {
      const a0 = offset + i * step;
      const a1 = a0 + step * (1 - gapRatio);
      ctx.beginPath();
      ctx.arc(cx, cy, r, a0, a1);
      ctx.stroke();
    }
    ctx.restore();
  }

  function frame() {
    const size = resize();
    const cx = size / 2;
    const cy = size / 2;
    const R = size * 0.45;
    const pal = stateColors[curState] || stateColors.idle;

    smoothAudio += (targetAudio - smoothAudio) * 0.2;
    const activeVoice = curState === "speaking" || curState === "listening";
    const pulse = Math.sin(t * 2.0) * 0.04 + (activeVoice ? smoothAudio * 0.28 : 0);
    t += 0.013 * pal.speed;

    ctx.clearRect(0, 0, size, size);

    // 1. Глубокий голографический bloom
    const bloom = ctx.createRadialGradient(cx, cy, R * 0.04, cx, cy, R * 1.05);
    bloom.addColorStop(0, "rgba(0, 229, 255, 0.36)");
    bloom.addColorStop(0.28, "rgba(14, 165, 233, 0.16)");
    bloom.addColorStop(0.65, "rgba(0, 229, 255, 0.05)");
    bloom.addColorStop(1, "rgba(3, 7, 14, 0)");
    ctx.fillStyle = bloom;
    ctx.beginPath();
    ctx.arc(cx, cy, R * 1.05, 0, Math.PI * 2);
    ctx.fill();

    // 2. Внешняя прицельная шкала с рисками
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(t * 0.06);
    for (let i = 0; i < 120; i++) {
      const a = (Math.PI * 2 * i) / 120;
      const major = i % 10 === 0;
      const mid = i % 5 === 0;
      const len = major ? 12 : mid ? 7 : 3.5;
      ctx.strokeStyle = major ? "rgba(0, 229, 255, 0.65)" : "rgba(0, 229, 255, 0.2)";
      ctx.lineWidth = major ? 1.5 : 1;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * (R - len), Math.sin(a) * (R - len));
      ctx.lineTo(Math.cos(a) * R, Math.sin(a) * R);
      ctx.stroke();
    }
    ctx.restore();

    // 3. Прицельные оси по 4 направлениям
    ctx.save();
    ctx.strokeStyle = "rgba(0, 229, 255, 0.14)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(cx - R * 1.02, cy);
    ctx.lineTo(cx - R * 0.72, cy);
    ctx.moveTo(cx + R * 0.72, cy);
    ctx.lineTo(cx + R * 1.02, cy);
    ctx.moveTo(cx, cy - R * 1.02);
    ctx.lineTo(cx, cy - R * 0.72);
    ctx.moveTo(cx, cy + R * 0.72);
    ctx.lineTo(cx, cy + R * 1.02);
    ctx.stroke();
    ctx.restore();

    // 4. Вращающиеся сегментные циановые кольца реактора
    drawSegments(cx, cy, R * 0.86, 4, 0.28, 1.4, "rgba(56, 189, 248, 0.35)", t * 0.14);
    drawSegments(cx, cy, R * 0.74, 8, 0.2, 5.0, "rgba(0, 229, 255, 0.78)", -t * 0.42, 10);
    drawSegments(cx, cy, R * 0.66, 24, 0.42, 2.2, "rgba(56, 189, 248, 0.56)", t * 0.65);
    drawSegments(cx, cy, R * 0.58, 3, 0.16, 4.2, pal.main, -t * 0.85, 14);
    drawSegments(cx, cy, R * 0.49, 12, 0.34, 2.4, "rgba(186, 246, 255, 0.72)", t * 0.95);

    // 5. Пунктирная калибровочная дуга и тонкий аудио-отклик вокруг ядра
    const waveR = R * 0.4;
    ctx.save();
    ctx.translate(cx, cy);
    const bars = 64;
    for (let i = 0; i < bars; i++) {
      const a = (Math.PI * 2 * i) / bars;
      const w = Math.abs(Math.sin(i * 0.5 + t * 3.0)) * 0.5 + Math.abs(Math.cos(i * 0.9 - t * 2.2)) * 0.35;
      const amp = activeVoice ? (0.25 + w * (0.5 + smoothAudio * 1.6)) : (0.12 + w * 0.22);
      const len = R * 0.08 * amp;
      ctx.strokeStyle = i % 4 === 0 ? pal.hot : pal.main;
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * (waveR - len * 0.25), Math.sin(a) * (waveR - len * 0.25));
      ctx.lineTo(Math.cos(a) * (waveR + len), Math.sin(a) * (waveR + len));
      ctx.stroke();
    }
    ctx.restore();

    // 6. Центральное сферическое ядро (холодная циановая плазма)
    const coreR = R * (0.27 + pulse * 0.2);
    const coreGrad = ctx.createRadialGradient(cx, cy, coreR * 0.06, cx, cy, coreR * 1.25);
    coreGrad.addColorStop(0, "rgba(240, 253, 255, 0.95)");
    coreGrad.addColorStop(0.32, "rgba(0, 229, 255, 0.68)");
    coreGrad.addColorStop(0.7, "rgba(14, 165, 233, 0.22)");
    coreGrad.addColorStop(1, "rgba(0, 229, 255, 0)");
    ctx.fillStyle = coreGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, coreR * 1.25, 0, Math.PI * 2);
    ctx.fill();

    // Тонкое кольцо и 3D-эллипсы внутри ядра
    ctx.save();
    ctx.translate(cx, cy);
    ctx.strokeStyle = pal.hot;
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(0, 0, coreR * 0.88, 0, Math.PI * 2);
    ctx.stroke();
    for (let k = 0; k < 3; k++) {
      ctx.save();
      ctx.rotate(t * (0.55 + k * 0.24) + (k * Math.PI) / 3);
      ctx.strokeStyle = "rgba(186, 246, 255, 0.58)";
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.ellipse(0, 0, coreR * 0.86, coreR * (0.28 + k * 0.14), 0, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }
    ctx.restore();

    // 7. Плавающие узлы данных
    ctx.save();
    for (const nd of nodes) {
      const a = nd.angle + t * nd.speed;
      const nx = cx + Math.cos(a) * (R * nd.radiusFactor);
      const ny = cy + Math.sin(a) * (R * nd.radiusFactor);
      ctx.fillStyle = pal.hot;
      ctx.shadowColor = pal.main;
      ctx.shadowBlur = 8;
      ctx.beginPath();
      ctx.arc(nx, ny, nd.size, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    requestAnimationFrame(frame);
  }

  requestAnimationFrame(frame);
})();

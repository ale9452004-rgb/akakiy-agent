/* Голографический реактор Акакий // CORE 2.5 (Classic Stark HUD — Holo Cyan, Живые состояния) */
(function () {
  const canvas = document.getElementById("hud-core");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");

  const reducedMotionQuery = window.matchMedia
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : { matches: false };

  const STATES = {
    idle: {
      main: [0, 229, 255],
      hot: [224, 251, 255],
      ice: [56, 189, 248],
      speed: 0.9,
      glow: 0.34,
      wave: 0.16,
      sonar: 0.12,
      synapse: 0.12,
      radar: 0.0,
      alert: 0.0,
      coreScale: 1.0,
      voiceMode: 0.0,
    },
    listening: {
      main: [32, 248, 255],
      hot: [255, 255, 255],
      ice: [125, 211, 252],
      speed: 1.75,
      glow: 0.44,
      wave: 0.85,
      sonar: 1.0,
      synapse: 0.1,
      radar: 0.0,
      alert: 0.0,
      coreScale: 1.06,
      voiceMode: 1.0,
    },
    thinking: {
      main: [34, 211, 238],
      hot: [224, 231, 255],
      ice: [129, 140, 248],
      speed: 2.35,
      glow: 0.46,
      wave: 0.34,
      sonar: 0.15,
      synapse: 1.0,
      radar: 0.25,
      alert: 0.0,
      coreScale: 1.03,
      voiceMode: 0.0,
    },
    working: {
      main: [56, 189, 248],
      hot: [254, 243, 199],
      ice: [245, 158, 11],
      speed: 3.0,
      glow: 0.48,
      wave: 0.48,
      sonar: 0.0,
      synapse: 0.45,
      radar: 1.0,
      alert: 0.0,
      coreScale: 1.05,
      voiceMode: 0.0,
    },
    speaking: {
      main: [0, 240, 255],
      hot: [255, 255, 255],
      ice: [56, 189, 248],
      speed: 2.1,
      glow: 0.56,
      wave: 1.0,
      sonar: 0.48,
      synapse: 0.25,
      radar: 0.0,
      alert: 0.0,
      coreScale: 1.09,
      voiceMode: 1.0,
    },
    success: {
      main: [52, 211, 153],
      hot: [209, 250, 229],
      ice: [0, 229, 255],
      speed: 1.2,
      glow: 0.52,
      wave: 0.26,
      sonar: 0.3,
      synapse: 0.22,
      radar: 0.0,
      alert: 0.0,
      coreScale: 1.07,
      voiceMode: 0.0,
    },
    error: {
      main: [251, 113, 133],
      hot: [255, 228, 230],
      ice: [245, 158, 11],
      speed: 2.4,
      glow: 0.5,
      wave: 0.42,
      sonar: 0.0,
      synapse: 0.0,
      radar: 0.0,
      alert: 1.0,
      coreScale: 0.98,
      voiceMode: 0.0,
    },
  };

  function cloneState(s) {
    return {
      main: s.main.slice(),
      hot: s.hot.slice(),
      ice: s.ice.slice(),
      speed: s.speed,
      glow: s.glow,
      wave: s.wave,
      sonar: s.sonar,
      synapse: s.synapse,
      radar: s.radar,
      alert: s.alert,
      coreScale: s.coreScale,
      voiceMode: s.voiceMode,
    };
  }

  let curState = "idle";
  let blend = cloneState(STATES.idle);
  let targetAudio = 0;
  let smoothAudio = 0;
  let lastAudioAt = 0;
  let t = 0;
  let clock = 0;
  let lastTs = 0;

  // Ударная волна при переходе в success / error
  let shockwaves = [];
  let errorFlash = 0;

  // Орбитальные узлы данных для созвездия и нейронных связей
  const nodes = Array.from({ length: 18 }, (_, i) => ({
    angle: (Math.PI * 2 * i) / 18,
    radiusFactor: 0.62 + (i % 4) * 0.085,
    speed: (i % 2 === 0 ? 1 : -1) * (0.14 + (i % 5) * 0.045),
    size: 1.6 + (i % 3) * 0.85,
    phase: i * 1.37,
  }));

  // Сонарные кольца (для listening / speaking / idle)
  const sonarRings = [0.0, 0.33, 0.66];

  function rgb(arr, alpha) {
    const r = Math.round(arr[0]);
    const g = Math.round(arr[1]);
    const b = Math.round(arr[2]);
    if (alpha === undefined) return `rgb(${r}, ${g}, ${b})`;
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }

  function lerp(a, b, k) {
    return a + (b - a) * k;
  }

  function lerpRgb(out, target, k) {
    out[0] = lerp(out[0], target[0], k);
    out[1] = lerp(out[1], target[1], k);
    out[2] = lerp(out[2], target[2], k);
  }

  function spawnShockwave(color, speed) {
    shockwaves.push({ r: 0.24, alpha: 0.9, color: color.slice(), speed: speed || 0.72 });
  }

  window.AkakiyCoreHUD = {
    setState(st) {
      if (!STATES[st]) return;
      const prev = curState;
      curState = st;
      if (st !== prev) {
        if (st === "success") {
          spawnShockwave(STATES.success.main, 0.85);
          spawnShockwave(STATES.success.hot, 0.56);
        } else if (st === "error") {
          spawnShockwave(STATES.error.main, 0.78);
          errorFlash = 1.0;
        } else if (st === "listening") {
          spawnShockwave(STATES.listening.main, 0.55);
        } else if (st === "speaking") {
          spawnShockwave(STATES.speaking.hot, 0.62);
        }
      }
    },
    setAudioLevel(lvl) {
      const val = Math.max(0, Math.min(1, Number(lvl) || 0));
      targetAudio = val;
      lastAudioAt = performance.now();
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

  function drawSegments(cx, cy, r, count, gapRatio, width, color, offset, glow) {
    const step = (Math.PI * 2) / count;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.lineCap = "butt";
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

  function drawRadarSweep(cx, cy, r, angle, alpha, mainCol, iceCol) {
    if (alpha <= 0.02) return;
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(angle);
    const spread = 0.65;
    for (let i = 0; i < 12; i++) {
      const f = i / 12;
      const a0 = -spread * f;
      const a1 = -spread * ((i + 1) / 12);
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.arc(0, 0, r, a1, a0);
      ctx.closePath();
      ctx.fillStyle = rgb(i % 2 === 0 ? mainCol : iceCol, (1 - f) * 0.14 * alpha);
      ctx.fill();
    }
    ctx.strokeStyle = rgb(iceCol, 0.72 * alpha);
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(r, 0);
    ctx.stroke();
    ctx.restore();
  }

  function frame(ts) {
    if (!lastTs) lastTs = ts;
    const dt = Math.min(0.05, Math.max(0.001, (ts - lastTs) / 1000));
    lastTs = ts;

    const reduce = Boolean(reducedMotionQuery.matches);
    const size = resize();
    const cxBase = size / 2;
    const cyBase = size / 2;
    const R = size * 0.45;
    const target = STATES[curState] || STATES.idle;

    // Плавная интерполяция цвета и параметров хореографии
    const lerpK = 1 - Math.exp(-dt * 5.2);
    lerpRgb(blend.main, target.main, lerpK);
    lerpRgb(blend.hot, target.hot, lerpK);
    lerpRgb(blend.ice, target.ice, lerpK);
    blend.speed = lerp(blend.speed, target.speed, lerpK);
    blend.glow = lerp(blend.glow, target.glow, lerpK);
    blend.wave = lerp(blend.wave, target.wave, lerpK);
    blend.sonar = lerp(blend.sonar, target.sonar, lerpK);
    blend.synapse = lerp(blend.synapse, target.synapse, lerpK);
    blend.radar = lerp(blend.radar, target.radar, lerpK);
    blend.alert = lerp(blend.alert, target.alert, lerpK);
    blend.coreScale = lerp(blend.coreScale, target.coreScale, lerpK);
    blend.voiceMode = lerp(blend.voiceMode, target.voiceMode, lerpK);

    // Авто-затухание аудио-уровня если пакеты перестали приходить
    if (ts - lastAudioAt > 240 && targetAudio > 0.001) {
      targetAudio *= Math.exp(-dt * 7.5);
    }

    // Органичный фоновый ритм речи, если включён speaking, а уровень временно низок
    let effAudioTarget = targetAudio;
    if (curState === "speaking" && effAudioTarget < 0.08 && !reduce) {
      effAudioTarget =
        0.16 +
        Math.abs(Math.sin(clock * 6.8)) * 0.14 +
        Math.abs(Math.sin(clock * 13.1)) * 0.08;
    }

    // Быстрая атака и плавный спад уровня звука
    const audioRate = effAudioTarget > smoothAudio ? 18.0 : 6.5;
    smoothAudio += (effAudioTarget - smoothAudio) * (1 - Math.exp(-dt * audioRate));

    const speedMul = reduce ? 0.25 : blend.speed;
    clock += dt;
    t += dt * 0.85 * speedMul;
    errorFlash = Math.max(0, errorFlash - dt * 1.4);

    // Микро-дрожание ядра при ошибке
    const jitterAmt = reduce ? 0 : blend.alert * (1.2 + errorFlash * 4.5);
    const cx = cxBase + (jitterAmt > 0.05 ? Math.sin(clock * 54) * jitterAmt : 0);
    const cy = cyBase + (jitterAmt > 0.05 ? Math.cos(clock * 41) * jitterAmt * 0.45 : 0);

    const breathe = Math.sin(clock * (curState === "idle" ? 1.55 : 2.8)) * 0.045;
    const pulse = breathe + smoothAudio * 0.24 * blend.voiceMode;

    ctx.clearRect(0, 0, size, size);

    // 1. Глубокий голографический bloom (плавно меняет оттенок под статус)
    const bloom = ctx.createRadialGradient(cx, cy, R * 0.04, cx, cy, R * 1.08);
    bloom.addColorStop(0, rgb(blend.main, Math.min(0.62, blend.glow + smoothAudio * 0.18)));
    bloom.addColorStop(0.28, rgb(blend.ice, blend.glow * 0.48));
    bloom.addColorStop(0.66, rgb(blend.main, blend.glow * 0.16));
    bloom.addColorStop(1, "rgba(3, 7, 14, 0)");
    ctx.fillStyle = bloom;
    ctx.beginPath();
    ctx.arc(cx, cy, R * 1.08, 0, Math.PI * 2);
    ctx.fill();

    // 2. Расширяющиеся сонарные кольца (акцент в listening / speaking / idle)
    if (blend.sonar > 0.02) {
      const sonarSpeed = curState === "listening" ? 0.55 : curState === "speaking" ? 0.72 : 0.18;
      for (let i = 0; i < sonarRings.length; i++) {
        sonarRings[i] = (sonarRings[i] + dt * (reduce ? sonarSpeed * 0.2 : sonarSpeed)) % 1.0;
        const p = sonarRings[i];
        const rr = R * (0.28 + p * 0.72);
        const alpha = (1 - p) * (1 - p) * blend.sonar * (0.42 + smoothAudio * 0.35);
        ctx.save();
        ctx.strokeStyle = rgb(i % 2 === 0 ? blend.main : blend.hot, alpha);
        ctx.lineWidth = curState === "listening" ? 1.8 : 1.3;
        ctx.beginPath();
        ctx.arc(cx, cy, rr, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }
    }

    // 3. Одноразовые ударные волны при смене статуса
    for (let i = shockwaves.length - 1; i >= 0; i--) {
      const sw = shockwaves[i];
      sw.r += dt * (reduce ? sw.speed * 0.4 : sw.speed);
      sw.alpha -= dt * 1.05;
      if (sw.alpha <= 0 || sw.r > 1.15) {
        shockwaves.splice(i, 1);
        continue;
      }
      ctx.save();
      ctx.strokeStyle = rgb(sw.color, sw.alpha * 0.75);
      ctx.lineWidth = 2.6 * sw.alpha + 0.6;
      ctx.shadowColor = rgb(sw.color, sw.alpha);
      ctx.shadowBlur = 12;
      ctx.beginPath();
      ctx.arc(cx, cy, R * sw.r, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }

    // 4. Радарный луч (working + слегка thinking)
    drawRadarSweep(cx, cy, R * 0.92, t * 1.45, blend.radar, blend.main, blend.ice);

    // 5. Внешняя прицельная шкала с рисками
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(t * 0.06);
    for (let i = 0; i < 120; i++) {
      const a = (Math.PI * 2 * i) / 120;
      const major = i % 10 === 0;
      const mid = i % 5 === 0;
      const boost = blend.voiceMode * smoothAudio * Math.abs(Math.sin(i * 0.37 + clock * 4)) * 6;
      const len = (major ? 12 : mid ? 7 : 3.5) + boost;
      const alpha = major ? 0.68 : mid ? 0.32 : 0.18;
      ctx.strokeStyle = rgb(major ? blend.hot : blend.main, alpha);
      ctx.lineWidth = major ? 1.5 : 1;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * (R - len), Math.sin(a) * (R - len));
      ctx.lineTo(Math.cos(a) * R, Math.sin(a) * R);
      ctx.stroke();
    }
    ctx.restore();

    // 6. Прицельные оси по 4 направлениям
    ctx.save();
    ctx.strokeStyle = rgb(blend.main, 0.16 + blend.alert * 0.16);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(cx - R * 1.03, cy);
    ctx.lineTo(cx - R * 0.72, cy);
    ctx.moveTo(cx + R * 0.72, cy);
    ctx.lineTo(cx + R * 1.03, cy);
    ctx.moveTo(cx, cy - R * 1.03);
    ctx.lineTo(cx, cy - R * 0.72);
    ctx.moveTo(cx, cy + R * 0.72);
    ctx.lineTo(cx, cy + R * 1.03);
    ctx.stroke();
    ctx.restore();

    // 7. Вращающиеся сегментные кольца реактора
    const ringGlow = 10 + smoothAudio * 12 * blend.voiceMode;
    drawSegments(cx, cy, R * 0.86, 4, 0.28, 1.5, rgb(blend.ice, 0.38), t * 0.16, 0);
    drawSegments(cx, cy, R * 0.74, 8, 0.22, 4.8, rgb(blend.main, 0.76), -t * 0.42, ringGlow);
    drawSegments(
      cx,
      cy,
      R * 0.66,
      curState === "error" ? 16 : 24,
      curState === "error" ? 0.56 : 0.42,
      2.2,
      rgb(blend.ice, 0.58),
      t * (curState === "working" ? 1.05 : 0.65),
      0
    );
    drawSegments(
      cx,
      cy,
      R * 0.58,
      curState === "thinking" ? 5 : 3,
      curState === "thinking" ? 0.24 : 0.16,
      4.2,
      rgb(blend.main, 0.94),
      -t * 0.9,
      ringGlow + 4
    );
    drawSegments(cx, cy, R * 0.49, 12, 0.34, 2.3, rgb(blend.hot, 0.72), t * 1.0, 0);

    // 8. Предупреждающий пунктирный контур (error)
    if (blend.alert > 0.04) {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(-t * 0.75);
      ctx.setLineDash([8, 8]);
      ctx.strokeStyle = rgb(blend.main, (0.35 + 0.4 * Math.abs(Math.sin(clock * 8))) * blend.alert);
      ctx.lineWidth = 2.0;
      ctx.beginPath();
      ctx.arc(0, 0, R * 0.94, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }

    // 9. Двусторонний живой аудио-эквалайзер (реагирует на реальный RMS голоса / микрофона)
    const waveR = R * 0.4;
    ctx.save();
    ctx.translate(cx, cy);
    const bars = 64;
    const wavePower = blend.wave;
    for (let i = 0; i < bars; i++) {
      const a = (Math.PI * 2 * i) / bars;
      const h1 = Math.sin(i * 0.52 + clock * 4.4);
      const h2 = Math.cos(i * 0.88 - clock * 3.1);
      const h3 = Math.sin(i * 1.65 + clock * 6.2);
      const harmonic = Math.abs(h1) * 0.45 + Math.abs(h2) * 0.35 + Math.abs(h3) * 0.2;

      let amp;
      if (blend.voiceMode > 0.2) {
        amp = 0.2 + harmonic * (0.45 + smoothAudio * 2.2) * blend.voiceMode;
      } else {
        amp = 0.14 + harmonic * (0.28 + wavePower * 0.65);
      }
      const len = R * 0.075 * amp;
      const inner = waveR - len * 0.36;
      const outer = waveR + len;
      const bright = i % 4 === 0 || amp > 1.25;
      ctx.strokeStyle = rgb(bright ? blend.hot : blend.main, bright ? 0.95 : 0.78);
      ctx.lineWidth = blend.voiceMode > 0.4 ? 2.1 : 1.7;
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * inner, Math.sin(a) * inner);
      ctx.lineTo(Math.cos(a) * outer, Math.sin(a) * outer);
      ctx.stroke();
    }
    ctx.restore();

    // 10. Гармонические плазменные волны при разговоре и слушании
    if (blend.voiceMode > 0.08 && !reduce) {
      for (let layer = 0; layer < 2; layer++) {
        ctx.save();
        ctx.translate(cx, cy);
        ctx.beginPath();
        const segs = 90;
        const base = R * (0.31 + layer * 0.055);
        for (let i = 0; i <= segs; i++) {
          const a = (Math.PI * 2 * i) / segs;
          const freq = layer === 0 ? 6 : 9;
          const dir = layer === 0 ? 1 : -1;
          const ripple =
            Math.sin(a * freq + clock * 6.5 * dir) *
            (2.2 + smoothAudio * 14.0) *
            blend.voiceMode;
          const rr = base + ripple;
          const px = Math.cos(a) * rr;
          const py = Math.sin(a) * rr;
          if (i === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        }
        ctx.strokeStyle = rgb(
          layer === 0 ? blend.hot : blend.ice,
          (0.24 + smoothAudio * 0.45) * blend.voiceMode
        );
        ctx.lineWidth = layer === 0 ? 1.6 : 1.1;
        ctx.stroke();
        ctx.restore();
      }
    }

    // 11. Центральное сферическое ядро (реагирует на дыхание и амплитуду речи)
    const coreR = R * (0.265 * blend.coreScale + pulse * 0.16);
    const coreGrad = ctx.createRadialGradient(cx, cy, coreR * 0.05, cx, cy, coreR * 1.28);
    coreGrad.addColorStop(0, rgb(blend.hot, 0.98));
    coreGrad.addColorStop(0.32, rgb(blend.main, 0.72 + smoothAudio * 0.2 * blend.voiceMode));
    coreGrad.addColorStop(0.7, rgb(blend.ice, 0.26));
    coreGrad.addColorStop(1, rgb(blend.main, 0));
    ctx.fillStyle = coreGrad;
    ctx.beginPath();
    ctx.arc(cx, cy, coreR * 1.28, 0, Math.PI * 2);
    ctx.fill();

    // Внутренний контур и гироскопические эллипсы
    ctx.save();
    ctx.translate(cx, cy);
    ctx.strokeStyle = rgb(blend.hot, 0.94);
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(0, 0, coreR * 0.88, 0, Math.PI * 2);
    ctx.stroke();
    const ellipseCount = curState === "thinking" ? 4 : 3;
    for (let k = 0; k < ellipseCount; k++) {
      ctx.save();
      ctx.rotate(t * (0.55 + k * 0.28) + (k * Math.PI) / ellipseCount);
      ctx.strokeStyle = rgb(k % 2 === 0 ? blend.hot : blend.ice, 0.62);
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      ctx.ellipse(
        0,
        0,
        coreR * 0.86,
        coreR * (0.24 + ((k + 1) / ellipseCount) * 0.34),
        0,
        0,
        Math.PI * 2
      );
      ctx.stroke();
      ctx.restore();
    }
    ctx.restore();

    // 12. Орбитальные узлы данных + нейронные синаптические связи (thinking / working)
    const pts = [];
    for (const nd of nodes) {
      const a = nd.angle + t * nd.speed;
      const wobble = Math.sin(clock * 1.7 + nd.phase) * R * 0.018;
      const rad = R * nd.radiusFactor + wobble;
      pts.push({
        x: cx + Math.cos(a) * rad,
        y: cy + Math.sin(a) * rad,
        size: nd.size,
        phase: nd.phase,
      });
    }

    if (blend.synapse > 0.06) {
      const maxDist = R * 0.44;
      ctx.save();
      for (let i = 0; i < pts.length; i++) {
        for (let j = i + 1; j < pts.length; j++) {
          const dx = pts[i].x - pts[j].x;
          const dy = pts[i].y - pts[j].y;
          const dist = Math.hypot(dx, dy);
          if (dist < maxDist) {
            const k = (1 - dist / maxDist) * blend.synapse;
            ctx.strokeStyle = rgb(blend.ice, k * 0.48);
            ctx.lineWidth = 0.9;
            ctx.beginPath();
            ctx.moveTo(pts[i].x, pts[i].y);
            ctx.lineTo(pts[j].x, pts[j].y);
            ctx.stroke();

            // Бегущий импульс по связи в режиме мышления
            if (blend.synapse > 0.45 && (i + j) % 5 === 0 && !reduce) {
              const p = (clock * 1.4 + pts[i].phase) % 1;
              const px = lerp(pts[i].x, pts[j].x, p);
              const py = lerp(pts[i].y, pts[j].y, p);
              ctx.fillStyle = rgb(blend.hot, k * 0.9);
              ctx.beginPath();
              ctx.arc(px, py, 1.5, 0, Math.PI * 2);
              ctx.fill();
            }
          }
        }
      }
      ctx.restore();
    }

    ctx.save();
    for (const p of pts) {
      const flicker = 0.72 + Math.sin(clock * 3.4 + p.phase) * 0.28;
      ctx.fillStyle = rgb(blend.hot, flicker);
      ctx.shadowColor = rgb(blend.main, 0.9);
      ctx.shadowBlur = 9;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.size * (0.9 + blend.synapse * 0.25), 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    requestAnimationFrame(frame);
  }

  requestAnimationFrame(frame);
})();

/* Original HTML5 Canvas renderer for rolling 3D-perspective dotted waves background. */
(function (global) {
  "use strict";

  function hexToRgb(hex, fallback) {
    const clean = String(hex || fallback || "#38ff91").replace("#", "").trim();
    const full = clean.length === 3
      ? clean.split("").map(c => c + c).join("")
      : clean.padEnd(6, "0").slice(0, 6);
    const num = parseInt(full, 16);
    if (!Number.isFinite(num)) return [56, 255, 145];
    return [(num >> 16) & 255, (num >> 8) & 255, num & 255];
  }

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function initDottedWaves(canvasId, userOpts) {
    const canvas = document.getElementById(canvasId || "dotted-waves-bg");
    if (!canvas) return null;
    const ctx = canvas.getContext("2d", { alpha: false });
    if (!ctx) return null;

    const opts = Object.assign(
      {
        background: "#000000",
        backColor: "#d27824",
        frontColor: "#38ff91",
        spacing: 20,
        size: 4.5,
        jump: 2.0,
        speed: 0.45,
        frequency: 0.08,
        turbulence: 0.25,
        drift: 0.31,
        directionDeg: 0,
        arms: 2,
        shrink: 1.0,
        depth: 0.5,
        perspective: 1.2,
        centerX: 0.0,
        centerY: 0.0,
        opacity: 1.0,
        wake: 1.0,
        splash: 1.0,
        rippleSpeed: 10.0,
        interactive: true,
        paused: false,
      },
      userOpts || {}
    );

    const backRgb = hexToRgb(opts.backColor, "#d27824");
    const frontRgb = hexToRgb(opts.frontColor, "#38ff91");

    let width = 1;
    let height = 1;
    let dpr = 1;
    let cols = 0;
    let rows = 0;
    let startX = 0;
    let startY = 0;

    // Interactive pointer ripples & wake impulses
    const ripples = [];
    let lastWakeMs = 0;
    let lastX = -1;
    let lastY = -1;

    function resize() {
      dpr = Math.min(2, window.devicePixelRatio || 1);
      width = Math.max(1, window.innerWidth);
      height = Math.max(1, window.innerHeight);

      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = width + "px";
      canvas.style.height = height + "px";
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const sp = Math.max(8, opts.spacing);
      cols = Math.ceil(width / sp) + 6;
      rows = Math.ceil(height / sp) + 6;
      startX = width * 0.5 - ((cols - 1) * sp) * 0.5;
      startY = height * 0.5 - ((rows - 1) * sp) * 0.5;
    }

    function addRipple(x, y, strength, radiusLimit) {
      if (!opts.interactive) return;
      ripples.push({
        x: x,
        y: y,
        bornMs: performance.now(),
        strength: strength,
        maxLifeSec: radiusLimit,
      });
      if (ripples.length > 14) ripples.shift();
    }

    window.addEventListener("resize", resize, { passive: true });
    if (opts.interactive) {
      document.addEventListener(
        "pointermove",
        function (ev) {
          const now = performance.now();
          if (lastX >= 0) {
            const dist = Math.hypot(ev.clientX - lastX, ev.clientY - lastY);
            if (dist < 10 || now - lastWakeMs < 55) return;
          }
          lastX = ev.clientX;
          lastY = ev.clientY;
          lastWakeMs = now;
          addRipple(ev.clientX, ev.clientY, 0.48 * opts.wake, 1.4);
        },
        { passive: true }
      );
      document.addEventListener(
        "pointerdown",
        function (ev) {
          addRipple(ev.clientX, ev.clientY, 1.05 * opts.splash, 2.2);
        },
        { passive: true }
      );
    }

    let rafId = null;
    const t0 = performance.now();

    function drawFrame(nowMs) {
      rafId = requestAnimationFrame(drawFrame);
      if (document.hidden || opts.paused) return;

      const t = (nowMs - t0) * 0.001;
      const sp = Math.max(8, opts.spacing);
      const cx = width * (0.5 + opts.centerX * 0.5);
      const cy = height * (0.5 + opts.centerY * 0.5);
      const dirRad = (opts.directionDeg * Math.PI) / 180;
      const cosD = Math.cos(dirRad);
      const sinD = Math.sin(dirRad);
      const ripplePxPerSec = opts.rippleSpeed * 34.0;

      // Prune finished interactive ripples
      for (let i = ripples.length - 1; i >= 0; i--) {
        if ((nowMs - ripples[i].bornMs) * 0.001 > ripples[i].maxLifeSec) {
          ripples.splice(i, 1);
        }
      }

      ctx.fillStyle = opts.background;
      ctx.fillRect(0, 0, width, height);

      for (let r = 0; r < rows; r++) {
        const baseY = startY + r * sp;
        const dy = baseY - cy;

        for (let c = 0; c < cols; c++) {
          const baseX = startX + c * sp;
          const dx = baseX - cx;

          // Rings + Arms spiral phase matching Ripple / Rings (Arms=2, Frequency=0.08)
          const radial = Math.hypot(dx, dy);
          const angle = Math.atan2(dy, dx);
          const rotX = dx * cosD + dy * sinD;

          const turb =
            opts.turbulence *
            Math.sin(baseX * 0.019 + t * opts.drift * 2.1) *
            Math.cos(baseY * 0.017 - t * opts.drift * 1.6);

          const phase =
            radial * (opts.frequency * 0.42) -
            t * opts.speed * 3.1 +
            opts.arms * angle * 0.5 +
            Math.sin(angle * opts.arms - t * opts.drift * 1.8) * 1.15 +
            rotX * 0.004 +
            turb * 2.4;

          let wave = Math.sin(phase);

          // Overlay interactive pointer wake & splash ripples
          for (let k = 0; k < ripples.length; k++) {
            const rp = ripples[k];
            const age = (nowMs - rp.bornMs) * 0.001;
            const rd = Math.hypot(baseX - rp.x, baseY - rp.y);
            const ringPos = age * ripplePxPerSec;
            const band = Math.abs(rd - ringPos);
            if (band < 75) {
              const env = (1 - band / 75) * Math.max(0, 1 - age / rp.maxLifeSec);
              wave += Math.cos((band / 75) * Math.PI * 0.5) * env * rp.strength;
            }
          }

          wave = clamp(wave, -1.25, 1.25);
          const h01 = clamp(wave * 0.45 + 0.5, 0, 1);

          // 3D depth & perspective displacement creating curved undulating dot columns
          const zPush = wave * opts.depth;
          const pScale = clamp(opts.perspective / (opts.perspective - zPush * 0.22), 0.72, 1.42);
          const sx = cx + dx * pScale;
          const sy = cy + dy * pScale - wave * opts.jump * 7.5;

          if (sx < -20 || sx > width + 20 || sy < -20 || sy > height + 20) continue;

          // Shrink troughs nearly to zero while swelling crests crisply
          const shrinkCurve = Math.pow(h01, 1.0 + opts.shrink * 0.65);
          const radius = opts.size * (0.04 + 0.98 * shrinkCurve) * (0.85 + 0.22 * pScale);
          if (radius < 0.35) continue;

          // Color By: Position (Back Color #d27824 on left -> Front Color #38ff91 on right)
          const posT = clamp(baseX / width, 0, 1);
          const colT = clamp(posT * 0.88 + h01 * 0.12, 0, 1);
          const cr = Math.round(lerp(backRgb[0], frontRgb[0], colT));
          const cg = Math.round(lerp(backRgb[1], frontRgb[1], colT));
          const cb = Math.round(lerp(backRgb[2], frontRgb[2], colT));
          const alpha = clamp((0.28 + 0.72 * h01) * opts.opacity, 0, 1);

          ctx.fillStyle = `rgba(${cr}, ${cg}, ${cb}, ${alpha.toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(sx, sy, radius, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }

    resize();
    rafId = requestAnimationFrame(drawFrame);

    return {
      destroy: function () {
        if (rafId !== null) cancelAnimationFrame(rafId);
      },
    };
  }

  global.DottedWavesBg = {
    init: initDottedWaves,
  };
})(window);

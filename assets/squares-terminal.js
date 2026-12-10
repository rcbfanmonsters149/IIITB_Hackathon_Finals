/* WebGL CRT Squares Terminal background renderer (with 2D Canvas fallback). */
(function (global) {
  "use strict";

  function hexToRgbNorm(hex) {
    const clean = String(hex || "#d8ff6c").replace("#", "").trim();
    const full = clean.length === 3
      ? clean.split("").map(c => c + c).join("")
      : clean.padEnd(6, "0").slice(0, 6);
    const num = parseInt(full, 16);
    if (!Number.isFinite(num)) return [0.847, 1.0, 0.424];
    return [
      ((num >> 16) & 255) / 255,
      ((num >> 8) & 255) / 255,
      (num & 255) / 255,
    ];
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  const VERT_SRC = [
    "attribute vec2 a_pos;",
    "varying vec2 v_uv;",
    "void main() {",
    "  v_uv = a_pos * 0.5 + 0.5;",
    "  gl_Position = vec4(a_pos, 0.0, 1.0);",
    "}",
  ].join("\n");

  const FRAG_SRC = [
    "precision highp float;",
    "varying vec2 v_uv;",
    "uniform sampler2D u_grid;",
    "uniform vec2 u_dims;",
    "uniform vec3 u_color;",
    "uniform vec3 u_bg;",
    "uniform vec2 u_mouse;",
    "uniform float u_aspect;",
    "uniform float u_cursor_presence;",
    "uniform float u_curvature;",
    "uniform float u_glow;",
    "uniform float u_vignette;",
    "uniform float u_opacity;",
    "uniform float u_cursor_radius;",
    "uniform float u_cursor_intensity;",
    "uniform float u_cursor_enabled;",
    "",
    "vec2 warpUv(vec2 uv) {",
    "  if (u_curvature <= 0.0001) {",
    "    return vec2(uv.x, 1.0 - uv.y);",
    "  }",
    "  vec2 p = uv * 2.0 - 1.0;",
    "  p.y = -p.y;",
    "  float k = u_curvature * 0.044;",
    "  float r2 = dot(p, p);",
    "  float zoom = mix(1.0, 0.74, clamp(u_curvature / 2.85, 0.0, 1.0));",
    "  vec2 warped = p * (zoom + k * r2);",
    "  return warped * 0.5 + 0.5;",
    "}",
    "",
    "float sampleCell(vec2 cellIdx) {",
    "  if (cellIdx.x < 0.0 || cellIdx.x >= u_dims.x || cellIdx.y < 0.0 || cellIdx.y >= u_dims.y) return 0.0;",
    "  vec2 texUv = (cellIdx + 0.5) / u_dims;",
    "  return texture2D(u_grid, texUv).r;",
    "}",
    "",
    "void main() {",
    "  vec2 wuv = warpUv(v_uv);",
    "  if (wuv.x < 0.0 || wuv.x > 1.0 || wuv.y < 0.0 || wuv.y > 1.0) {",
    "    gl_FragColor = vec4(u_bg, 1.0);",
    "    return;",
    "  }",
    "",
    "  vec2 gridPos = wuv * u_dims;",
    "  vec2 cell = floor(gridPos);",
    "  vec2 local = fract(gridPos);",
    "",
    "  // Narrow vertical terminal blocks cleanly spaced horizontally and vertically",
    "  float gx = smoothstep(0.14, 0.24, local.x) * (1.0 - smoothstep(0.76, 0.86, local.x));",
    "  float gy = smoothstep(0.10, 0.20, local.y) * (1.0 - smoothstep(0.80, 0.90, local.y));",
    "  float cellMask = gx * gy;",
    "",
    "  float val = sampleCell(cell);",
    "",
    "  // Neighbor glow bleed matching Glow=2.00",
    "  float nb = (",
    "    sampleCell(cell + vec2(-1.0, 0.0)) +",
    "    sampleCell(cell + vec2(1.0, 0.0)) +",
    "    sampleCell(cell + vec2(0.0, -1.0)) +",
    "    sampleCell(cell + vec2(0.0, 1.0))",
    "  ) * 0.25;",
    "",
    "  float cursorBoost = 0.0;",
    "  if (u_cursor_enabled > 0.5 && u_cursor_presence > 0.005 && u_mouse.x >= 0.0) {",
    "    vec2 diff = wuv - u_mouse;",
    "    diff.x *= u_aspect;",
    "    float d = length(diff);",
    "    float falloff = clamp(1.0 - d / max(0.01, u_cursor_radius), 0.0, 1.0);",
    "    cursorBoost = falloff * falloff * u_cursor_intensity * 0.78 * u_cursor_presence;",
    "  }",
    "",
    "  float active = clamp(val + cursorBoost, 0.0, 1.65);",
    "  // Faint structural phosphor slot even when off, rich color + bright hot core when on",
    "  float blockLit = max(0.015, active) * cellMask;",
    "  float bloomHalo = (nb * 0.42 + active * 0.28 + cursorBoost * 0.35) * (u_glow * 0.16);",
    "",
    "  vec3 hotColor = mix(u_color, vec3(0.98, 1.0, 0.92), clamp((active - 0.65) * 0.85, 0.0, 0.72));",
    "  vec3 col = u_bg;",
    "  col += hotColor * blockLit * u_opacity;",
    "  col += u_color * bloomHalo * u_opacity;",
    "",
    "  vec2 vig = v_uv * 2.0 - 1.0;",
    "  float vigMask = clamp(1.0 - u_vignette * 1.1 * dot(vig, vig), 0.25, 1.0);",
    "  col = mix(u_bg, col, vigMask);",
    "",
    "  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);",
    "}",
  ].join("\n");

  function compileShader(gl, type, src) {
    const sh = gl.createShader(type);
    if (!sh) return null;
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  function createSimulation(opts) {
    const cols = opts.columns;
    const rows = opts.rows;
    const total = cols * rows;
    const values = new Float32Array(total);
    const texBytes = new Uint8Array(total);
    const rowParams = [];

    for (let r = 0; r < rows; r++) {
      const alt = opts.alternateRows ? (r % 2 === 0 ? 1 : -1) : 1;
      const bias = opts.rowBias * (r % 2 === 0 ? 1 : -1);
      rowParams.push({
        dir: alt,
        offset: Math.random() * cols,
        speedScale: Math.max(0.25, 1.0 + bias + (Math.random() - 0.5) * 0.35),
        phaseSeed: Math.random() * 100.0,
        dashPeriod: 9 + Math.floor(Math.random() * 14),
        dashLen: 3 + Math.floor(Math.random() * 8),
        sparklePhase: Math.random() * Math.PI * 2,
      });
    }

    let timeSec = 0;
    const headWidth = Math.max(0.05, opts.dashHead);
    const tailLen = Math.max(0.2, opts.dashTail * 6.5);

    function step(dtSec) {
      if (opts.paused) return;
      timeSec += dtSec;
      const baseColsPerSec = opts.speed * 0.42;

      for (let r = 0; r < rows; r++) {
        const rp = rowParams[r];
        rp.offset += rp.dir * baseColsPerSec * rp.speedScale * dtSec;
        const rowOff = r * cols;
        const period = rp.dashPeriod;

        for (let c = 0; c < cols; c++) {
          // Periodic horizontal dash train along each row
          const shifted = ((c - rp.offset) % period + period) % period;
          const headDist = shifted / period; // 0..1 within period
          let dashVal = 0.0;

          if (headDist < headWidth) {
            // Crisp bright leading head
            dashVal = 0.85 + 0.30 * (1.0 - headDist / headWidth);
          } else {
            const tailPos = (shifted - headWidth * period);
            if (tailPos < tailLen) {
              dashVal = Math.max(0.0, 0.82 * Math.pow(1.0 - tailPos / tailLen, 1.25));
            }
          }

          // Smooth procedural wave + sparse terminal cutouts controlled by Fill Threshold & Row Floor
          const n1 = Math.sin(c * 0.41 + rp.phaseSeed + timeSec * 1.4);
          const n2 = Math.cos(c * 0.17 - rp.phaseSeed * 1.7 + timeSec * 0.65);
          const rawNoise = (n1 * 0.5 + n2 * 0.5) * 0.5 + 0.5; // 0..1

          let cellVal = 0.0;
          if (rawNoise >= opts.fillThreshold) {
            const bandMix = opts.rowFloor * (0.42 + 0.48 * rawNoise);
            cellVal = Math.max(bandMix, dashVal);
            // Random crisp terminal bit toggles
            const twinkle = Math.sin(c * 12.9898 + r * 78.233 + Math.floor(timeSec * 11.0) * 1.73);
            if (twinkle > 0.92) {
              cellVal = 0.0; // sharp blank gap bit
            } else if (twinkle < -0.90) {
              cellVal = Math.min(1.0, cellVal + 0.35);
            }
          }

          const idx = rowOff + c;
          values[idx] = lerp(values[idx], cellVal, 0.38);
          texBytes[idx] = Math.max(0, Math.min(255, Math.round(values[idx] * 255)));
        }
      }
    }

    return { values, texBytes, step };
  }

  function initWebGL(canvas, opts, sim) {
    const gl = canvas.getContext("webgl", { alpha: false, antialias: false }) ||
      canvas.getContext("experimental-webgl", { alpha: false, antialias: false });
    if (!gl) return null;

    const vs = compileShader(gl, gl.VERTEX_SHADER, VERT_SRC);
    const fs = compileShader(gl, gl.FRAGMENT_SHADER, FRAG_SRC);
    if (!vs || !fs) return null;

    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;

    const quadBuf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, quadBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);

    const tex = gl.createTexture();
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE, opts.columns, opts.rows, 0, gl.LUMINANCE, gl.UNSIGNED_BYTE, sim.texBytes);

    gl.useProgram(prog);
    const aPos = gl.getAttribLocation(prog, "a_pos");
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);

    const locs = {
      grid: gl.getUniformLocation(prog, "u_grid"),
      dims: gl.getUniformLocation(prog, "u_dims"),
      color: gl.getUniformLocation(prog, "u_color"),
      bg: gl.getUniformLocation(prog, "u_bg"),
      mouse: gl.getUniformLocation(prog, "u_mouse"),
      aspect: gl.getUniformLocation(prog, "u_aspect"),
      cursorPresence: gl.getUniformLocation(prog, "u_cursor_presence"),
      curvature: gl.getUniformLocation(prog, "u_curvature"),
      glow: gl.getUniformLocation(prog, "u_glow"),
      vignette: gl.getUniformLocation(prog, "u_vignette"),
      opacity: gl.getUniformLocation(prog, "u_opacity"),
      cursorRadius: gl.getUniformLocation(prog, "u_cursor_radius"),
      cursorIntensity: gl.getUniformLocation(prog, "u_cursor_intensity"),
      cursorEnabled: gl.getUniformLocation(prog, "u_cursor_enabled"),
    };

    const bgRgb = hexToRgbNorm(opts.bgColor);
    let targetRgb = hexToRgbNorm(opts.accentColor);
    let curRgb = targetRgb.slice();

    function resize() {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      const w = Math.max(1, window.innerWidth);
      const h = Math.max(1, window.innerHeight);
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
      canvas.style.width = w + "px";
      canvas.style.height = h + "px";
      gl.viewport(0, 0, canvas.width, canvas.height);
    }

    function render(pointer) {
      curRgb[0] = lerp(curRgb[0], targetRgb[0], 0.12);
      curRgb[1] = lerp(curRgb[1], targetRgb[1], 0.12);
      curRgb[2] = lerp(curRgb[2], targetRgb[2], 0.12);

      gl.useProgram(prog);
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, opts.columns, opts.rows, gl.LUMINANCE, gl.UNSIGNED_BYTE, sim.texBytes);

      const aspect = Math.max(0.1, (canvas.width || 1) / Math.max(1, canvas.height || 1));
      gl.uniform1i(locs.grid, 0);
      gl.uniform2f(locs.dims, opts.columns, opts.rows);
      gl.uniform3f(locs.color, curRgb[0], curRgb[1], curRgb[2]);
      gl.uniform3f(locs.bg, bgRgb[0], bgRgb[1], bgRgb[2]);
      gl.uniform2f(locs.mouse, pointer.smoothU, pointer.smoothV);
      gl.uniform1f(locs.aspect, aspect);
      gl.uniform1f(locs.cursorPresence, pointer.presence);
      gl.uniform1f(locs.curvature, opts.curvature);
      gl.uniform1f(locs.glow, opts.glow);
      gl.uniform1f(locs.vignette, opts.vignette);
      gl.uniform1f(locs.opacity, opts.opacity);
      gl.uniform1f(locs.cursorRadius, opts.cursorRadius);
      gl.uniform1f(locs.cursorIntensity, opts.cursorIntensity);
      gl.uniform1f(locs.cursorEnabled, opts.cursorInteraction ? 1.0 : 0.0);

      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }

    return {
      resize,
      render,
      setAccent: function (hex) {
        targetRgb = hexToRgbNorm(hex);
      },
    };
  }

  function initFallback2D(canvas, opts, sim) {
    const ctx = canvas.getContext("2d", { alpha: false });
    if (!ctx) return null;
    let width = 1;
    let height = 1;
    let targetRgb = hexToRgbNorm(opts.accentColor);
    let curRgb = targetRgb.slice();

    function resize() {
      width = Math.max(1, window.innerWidth);
      height = Math.max(1, window.innerHeight);
      canvas.width = width;
      canvas.height = height;
    }

    function render(pointer) {
      curRgb[0] = lerp(curRgb[0], targetRgb[0], 0.12);
      curRgb[1] = lerp(curRgb[1], targetRgb[1], 0.12);
      curRgb[2] = lerp(curRgb[2], targetRgb[2], 0.12);

      ctx.fillStyle = opts.bgColor;
      ctx.fillRect(0, 0, width, height);

      const cw = width / opts.columns;
      const ch = height / opts.rows;
      const cr = Math.round(curRgb[0] * 255);
      const cg = Math.round(curRgb[1] * 255);
      const cb = Math.round(curRgb[2] * 255);
      const aspect = width / Math.max(1, height);

      for (let r = 0; r < opts.rows; r++) {
        const y = r * ch;
        const ny = (r + 0.5) / opts.rows;
        const rowOff = r * opts.columns;
        for (let c = 0; c < opts.columns; c++) {
          let v = sim.values[rowOff + c];
          if (opts.cursorInteraction && pointer.presence > 0.005 && pointer.smoothU >= 0) {
            const dx = ((c + 0.5) / opts.columns - pointer.smoothU) * aspect;
            const dy = ny - pointer.smoothV;
            const dist = Math.sqrt(dx * dx + dy * dy);
            const falloff = Math.max(0, 1 - dist / Math.max(0.01, opts.cursorRadius));
            v = Math.min(1.4, v + falloff * falloff * opts.cursorIntensity * 0.78 * pointer.presence);
          }
          if (v < 0.05) continue;
          ctx.fillStyle = `rgba(${cr}, ${cg}, ${cb}, ${Math.min(1, v * opts.opacity).toFixed(2)})`;
          ctx.fillRect(c * cw, y, Math.max(1, cw * 0.65), Math.max(1, ch * 0.7));
        }
      }
    }

    return {
      resize,
      render,
      setAccent: function (hex) {
        targetRgb = hexToRgbNorm(hex);
      },
    };
  }

  function initSquaresTerminal(canvasId, userOpts) {
    const canvas = document.getElementById(canvasId || "squares-bg");
    if (!canvas) return null;

    const opts = Object.assign(
      {
        columns: 230,
        rows: 78,
        speed: 28,
        rowBias: -0.10,
        fillThreshold: 0.19,
        dashHead: 0.220,
        dashTail: 1.13,
        rowFloor: 0.74,
        curvature: 0.0,
        glow: 2.00,
        vignette: 0.10,
        opacity: 1.00,
        cursorRadius: 0.26,
        cursorIntensity: 1.50,
        accentColor: "#d8ff6c",
        bgColor: "#0a0a0a",
        alternateRows: true,
        cursorInteraction: true,
        paused: false,
        fps: 30,
      },
      userOpts || {}
    );

    const sim = createSimulation(opts);
    const glRenderer = initWebGL(canvas, opts, sim);
    const backend = glRenderer ? "webgl" : "2d";
    const renderer = glRenderer || initFallback2D(canvas, opts, sim);
    if (!renderer) return null;

    const pointer = {
      u: -10.0,
      v: -10.0,
      smoothU: -10.0,
      smoothV: -10.0,
      targetPresence: 0.0,
      presence: 0.0,
    };
    let rafId = null;
    let lastMs = 0;
    const minIntervalMs = 1000 / Math.max(10, opts.fps);

    function stepPointer() {
      if (pointer.targetPresence > 0.5 && pointer.u >= 0.0) {
        if (pointer.smoothU < 0.0) {
          pointer.smoothU = pointer.u;
          pointer.smoothV = pointer.v;
        } else {
          pointer.smoothU = lerp(pointer.smoothU, pointer.u, 0.28);
          pointer.smoothV = lerp(pointer.smoothV, pointer.v, 0.28);
        }
      }
      pointer.presence = lerp(pointer.presence, pointer.targetPresence, 0.16);
    }

    renderer.resize();
    sim.step(0.05);
    renderer.render(pointer);

    function loop(ts) {
      rafId = requestAnimationFrame(loop);
      if (document.hidden || opts.paused) return;
      if (lastMs && ts - lastMs < minIntervalMs) return;
      const dt = lastMs ? Math.min(0.1, (ts - lastMs) / 1000) : 1 / 30;
      lastMs = ts;
      stepPointer();
      sim.step(dt);
      renderer.render(pointer);
    }

    function updatePointerFromEvent(ev) {
      const w = Math.max(1, window.innerWidth);
      const h = Math.max(1, window.innerHeight);
      pointer.u = Math.max(0, Math.min(1, ev.clientX / w));
      pointer.v = Math.max(0, Math.min(1, ev.clientY / h));
      pointer.targetPresence = 1.0;
    }

    function clearPointer() {
      pointer.targetPresence = 0.0;
    }

    window.addEventListener("resize", renderer.resize, { passive: true });
    document.addEventListener("pointermove", updatePointerFromEvent, { passive: true });
    document.addEventListener("mousemove", updatePointerFromEvent, { passive: true });
    document.addEventListener("mouseleave", clearPointer, { passive: true });

    rafId = requestAnimationFrame(loop);

    return {
      setAccent: renderer.setAccent,
      getState: function () {
        return {
          backend: backend,
          curvature: opts.curvature,
          columns: opts.columns,
          rows: opts.rows,
          cursorInteraction: opts.cursorInteraction,
          cursorRadius: opts.cursorRadius,
          cursorIntensity: opts.cursorIntensity,
          pointerU: pointer.smoothU,
          pointerV: pointer.smoothV,
          cursorPresence: pointer.presence,
        };
      },
      destroy: function () {
        if (rafId !== null) cancelAnimationFrame(rafId);
      },
    };
  }

  global.SquaresTerminalBg = {
    init: initSquaresTerminal,
  };
})(window);

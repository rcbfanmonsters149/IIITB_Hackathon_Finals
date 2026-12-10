/**
 * Stipple Gradient — Slow-folding gradient dithered into fine blue-noise stipple.
 * Implements all React Bits Pro props:
 *   colors, backgroundColor, drift, speed, warp, scale, layers, spread, angle,
 *   levels, pixelSize, seed, interactive, stir, tide, intro, paused, quality,
 *   plus controller methods { replay, tide, setPaused, destroy }.
 */
(function () {
  "use strict";

  var DEFAULTS = {
    canvasId: "stipple-gradient-bg",
    colors: ["#69ff52", "#e1ff00"],
    backgroundColor: "#0a0a0a",
    drift: 32,
    speed: 1.0,
    warp: 0.75,
    scale: 1.0,
    layers: 10,
    spread: 1.5,
    angle: 0,
    levels: 4,
    pixelSize: 1.0,
    seed: 0,
    interactive: true,
    stir: 1.0,
    tide: 1.0,
    intro: false,
    paused: false,
    quality: 1.0
  };

  function hexToRgbNorm(hex) {
    var clean = String(hex || "#0a0a0a").replace("#", "").trim();
    if (clean.length === 3) {
      clean = clean[0] + clean[0] + clean[1] + clean[1] + clean[2] + clean[2];
    }
    var n = parseInt(clean, 16);
    if (Number.isNaN(n)) return [0.04, 0.04, 0.04];
    return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
  }

  /**
   * Generate a tileable 64x64 blue-noise texture (Ulichney void-and-cluster)
   * in a few milliseconds on CPU so dithering has true organic blue-noise stipple
   * rather than repeating diagonal Bayer/IGN lines.
   */
  function buildBlueNoiseBytes(size, seed) {
    var n = size * size;
    var rngState = (1337 + Math.floor((seed || 0) * 997)) | 0;
    function rand() {
      rngState = (rngState * 1664525 + 1013904223) | 0;
      return ((rngState >>> 0) / 4294967296);
    }

    var sigma = 1.5;
    var kRad = 4;
    var kSize = kRad * 2 + 1;
    var kernel = new Float32Array(kSize * kSize);
    for (var ky = -kRad; ky <= kRad; ky++) {
      for (var kx = -kRad; kx <= kRad; kx++) {
        kernel[(ky + kRad) * kSize + (kx + kRad)] = Math.exp(-(kx * kx + ky * ky) / (2 * sigma * sigma));
      }
    }

    var mask = new Uint8Array(n);
    var energy = new Float32Array(n);

    function splat(idx, sign) {
      var cx = idx % size;
      var cy = (idx / size) | 0;
      for (var dy = -kRad; dy <= kRad; dy++) {
        var yy = (cy + dy + size) % size;
        var rowOff = yy * size;
        var kRow = (dy + kRad) * kSize;
        for (var dx = -kRad; dx <= kRad; dx++) {
          var xx = (cx + dx + size) % size;
          energy[rowOff + xx] += sign * kernel[kRow + (dx + kRad)];
        }
      }
    }

    var initCount = Math.floor(n * 0.1);
    for (var c = 0; c < initCount; c++) {
      var pick = Math.floor(rand() * n);
      while (mask[pick]) {
        pick = (pick + 1) % n;
      }
      mask[pick] = 1;
      splat(pick, 1);
    }

    // Relax initial binary pattern to remove clumps
    for (var it = 0; it < 220; it++) {
      var maxE = -1e9, maxI = 0;
      var minE = 1e9, minI = 0;
      for (var i = 0; i < n; i++) {
        if (mask[i]) {
          if (energy[i] > maxE) { maxE = energy[i]; maxI = i; }
        } else {
          if (energy[i] < minE) { minE = energy[i]; minI = i; }
        }
      }
      mask[maxI] = 0;
      splat(maxI, -1);
      mask[minI] = 1;
      splat(minI, 1);
    }

    // Phase 1 & 2 ranking into blue-noise dither thresholds [0..255]
    var ranks = new Uint16Array(n);
    var workMask = new Uint8Array(mask);
    var workEnergy = new Float32Array(energy);

    function splatWork(idx, sign) {
      var cx = idx % size;
      var cy = (idx / size) | 0;
      for (var dy = -kRad; dy <= kRad; dy++) {
        var yy = (cy + dy + size) % size;
        var rowOff = yy * size;
        var kRow = (dy + kRad) * kSize;
        for (var dx = -kRad; dx <= kRad; dx++) {
          var xx = (cx + dx + size) % size;
          workEnergy[rowOff + xx] += sign * kernel[kRow + (dx + kRad)];
        }
      }
    }

    for (var r = initCount - 1; r >= 0; r--) {
      var bestE = -1e9, bestI = 0;
      for (var j = 0; j < n; j++) {
        if (workMask[j] && workEnergy[j] > bestE) {
          bestE = workEnergy[j];
          bestI = j;
        }
      }
      workMask[bestI] = 0;
      splatWork(bestI, -1);
      ranks[bestI] = r;
    }

    workMask.set(mask);
    workEnergy.set(energy);
    for (var r2 = initCount; r2 < n; r2++) {
      var lowE = 1e9, lowI = 0;
      for (var k = 0; k < n; k++) {
        if (!workMask[k] && workEnergy[k] < lowE) {
          lowE = workEnergy[k];
          lowI = k;
        }
      }
      workMask[lowI] = 1;
      splatWork(lowI, 1);
      ranks[lowI] = r2;
    }

    var out = new Uint8Array(n);
    var scaleByte = 255 / (n - 1);
    for (var p = 0; p < n; p++) {
      out[p] = Math.min(255, Math.max(0, Math.round(ranks[p] * scaleByte)));
    }
    return out;
  }

  var VERT_SRC = [
    "attribute vec2 aPos;",
    "void main() {",
    "  gl_Position = vec4(aPos, 0.0, 1.0);",
    "}"
  ].join("\n");

  var FRAG_SRC = [
    "precision highp float;",
    "uniform vec2 uResolution;",
    "uniform float uTime;",
    "uniform float uFlowTime;",
    "uniform vec3 uBgColor;",
    "uniform vec3 uTopLeft;",
    "uniform vec3 uBottomRight;",
    "uniform float uDriftDeg;",
    "uniform float uSpeed;",
    "uniform float uWarp;",
    "uniform float uScale;",
    "uniform float uLayers;",
    "uniform float uSpread;",
    "uniform float uAngle;",
    "uniform float uLevels;",
    "uniform float uDotSize;",
    "uniform float uSeed;",
    "uniform float uInteractive;",
    "uniform float uStir;",
    "uniform float uTide;",
    "uniform float uIntroProg;",
    "uniform float uQuality;",
    "uniform vec2 uMouse;",
    "uniform vec2 uMouseVel;",
    "uniform float uMouseActive;",
    "uniform vec4 uTide0;",
    "uniform vec4 uTide1;",
    "uniform vec4 uTide2;",
    "uniform sampler2D uBlueNoise;",
    "",
    "vec3 rotateHue(vec3 col, float angleRad) {",
    "  const vec3 k = vec3(0.57735);",
    "  float c = cos(angleRad);",
    "  float s = sin(angleRad);",
    "  return col * c + cross(k, col) * s + k * dot(k, col) * (1.0 - c);",
    "}",
    "",
    "float sampleBlueNoise(vec2 cell) {",
    "  return texture2D(uBlueNoise, (cell + 0.5) / 64.0).r;",
    "}",
    "",
    "vec2 applyFoldField(vec2 p, float t) {",
    "  vec2 q = p / max(uScale, 0.15);",
    "  float seedOff = uSeed * 2.371;",
    "  float totWarp = max(uWarp, 0.0);",
    "  // 10 stacked folds, each turned against the last, starting from gentle curtain waves",
    "  // so overlapping displacement creates deep silk shrinkles & flowing wrinkles",
    "  for (int i = 0; i < 16; i++) {",
    "    if (float(i) >= uLayers) break;",
    "    float fi = float(i);",
    "    float ang = 0.22 + fi * 0.68 + seedOff * 0.7 + t * 0.04 * (mod(fi, 2.0) * 2.0 - 1.0);",
    "    float ca = cos(ang);",
    "    float sa = sin(ang);",
    "    vec2 dir = vec2(ca, sa);",
    "    vec2 perp = vec2(-sa, ca);",
    "    float freq = 2.1 + fi * 0.34;",
    "    float decay = 1.0 / (1.0 + fi * 0.16);",
    "    float phase = dot(q, dir) * freq + t * (0.34 + fi * 0.045) + fi * 1.13 + seedOff;",
    "    float crossP = dot(q, perp) * (freq * 0.58) - t * 0.22;",
    "    float wave = sin(phase + 0.75 * sin(crossP));",
    "    float comp = sin(phase * 1.45 - 0.5 * cos(crossP));",
    "    q += (perp * wave * 0.34 - dir * comp * 0.16) * (totWarp * decay);",
    "  }",
    "  return q * max(uScale, 0.15);",
    "}",
    "",
    "void evalTide(vec4 td, vec2 st, float spread, inout vec2 wuv, inout float tideHueShift, inout float tideBoost) {",
    "  if (td.w <= 0.001) return;",
    "  vec2 delta = st - td.xy;",
    "  float d = length(delta);",
    "  float radius = td.z * 0.85;",
    "  float ring = exp(-pow((d - radius) * 4.8, 2.0)) * td.w;",
    "  vec2 pushDir = d > 1e-4 ? delta / d : vec2(0.0);",
    "  wuv -= pushDir * (0.14 * ring * uTide);",
    "  tideHueShift += ring * 1.15 * uTide;",
    "  tideBoost += ring * 0.35 * uTide;",
    "}",
    "",
    "void main() {",
    "  float px = max(uDotSize, 1.0);",
    "  vec2 cellCoord = floor(gl_FragCoord.xy / px);",
    "  // Quality controls effective fold-field spatial granularity while stipple stays dot-sized",
    "  vec2 fieldCell = uQuality < 0.99 ? floor(cellCoord * uQuality) / max(uQuality, 0.25) : cellCoord;",
    "  vec2 uv = (fieldCell * px + 0.5 * px) / uResolution;",
    "  // Top-left (0,0), bottom-right (1,1), isotropic aspect around center",
    "  vec2 st = vec2(uv.x, 1.0 - uv.y);",
    "  float aspect = uResolution.x / max(uResolution.y, 1.0);",
    "  vec2 pIso = vec2((st.x - 0.5) * aspect, st.y - 0.5);",
    "",
    "  // Global angle rotation (0 deg normal, 180 deg flips deep corner to top-right)",
    "  float gAng = radians(uAngle);",
    "  float gCa = cos(gAng);",
    "  float gSa = sin(gAng);",
    "  vec2 pRot = mat2(gCa, -gSa, gSa, gCa) * pIso;",
    "  vec2 pField = pRot * 1.15;",
    "",
    "  // Interactive pointer stir: cursor drag pulls/bends local silk wrinkles & speeds flow",
    "  float tFlow = uFlowTime;",
    "  float cursorWrinkle = 0.0;",
    "  if (uInteractive > 0.5 && uMouseActive > 0.005 && uStir > 0.001) {",
    "    vec2 mIso = mat2(gCa, -gSa, gSa, gCa) * vec2((uMouse.x - 0.5) * aspect, uMouse.y - 0.5) * 1.15;",
    "    vec2 toCursor = pField - mIso;",
    "    float md2 = dot(toCursor, toCursor);",
    "    float mInf = exp(-md2 * 2.6) * uMouseActive * uStir;",
    "    float velMag = length(uMouseVel);",
    "    vec2 swirl = vec2(-toCursor.y, toCursor.x);",
    "    vec2 mVelIso = mat2(gCa, -gSa, gSa, gCa) * vec2(uMouseVel.x * aspect, uMouseVel.y);",
    "    // Drag folds smoothly with cursor velocity + create soft pinch ripple",
    "    pField -= mVelIso * (3.2 * mInf);",
    "    pField += swirl * (0.45 * mInf * (0.45 + min(velMag * 18.0, 2.2)));",
    "    pField -= toCursor * (0.24 * mInf);",
    "    cursorWrinkle = sin(sqrt(md2) * 14.0 - tFlow * 2.0) * mInf * 0.35;",
    "  }",
    "",
    "  vec2 pWarped = applyFoldField(pField, tFlow);",
    "  vec2 foldDisp = pWarped - pField;",
    "",
    "  // Rotate/un-aspect into [0..1] 4-corner space while letting warp push corners deeply into the canvas",
    "  vec2 rotUV = vec2(pRot.x / aspect + 0.5, pRot.y + 0.5);",
    "  float spreadBias = mix(0.85, 1.35, clamp((uSpread - 0.5) / 1.5, 0.0, 1.0));",
    "  vec2 baseUV = (rotUV - 0.5) / max(spreadBias * 0.85, 0.4) + 0.5;",
    "  vec2 wuv = clamp(baseUV + vec2(foldDisp.x * 0.46, foldDisp.y * 0.54), 0.0, 1.0);",
    "",
    "  // Silk fold ridges and deep shrinkle/wrinkle creases",
    "  float foldWave = sin(foldDisp.x * 4.8 - foldDisp.y * 3.6 + pField.x * 2.2) + cursorWrinkle;",
    "  float creaseVal = smoothstep(0.05, 0.92, 0.5 - 0.5 * foldWave);",
    "  float wrinkleShadow = creaseVal * clamp(uWarp, 0.0, 1.2) * 0.62;",
    "  float ridgeLift = (1.0 - creaseVal) * clamp(uWarp, 0.0, 1.2) * 0.24;",
    "",
    "  // Click-triggered color tides",
    "  float tideHueShift = 0.0;",
    "  float tideBoost = 0.0;",
    "  if (uInteractive > 0.5 && uTide > 0.001) {",
    "    evalTide(uTide0, st, uSpread, wuv, tideHueShift, tideBoost);",
    "    evalTide(uTide1, st, uSpread, wuv, tideHueShift, tideBoost);",
    "    evalTide(uTide2, st, uSpread, wuv, tideHueShift, tideBoost);",
    "    wuv = clamp(wuv, 0.0, 1.0);",
    "  }",
    "",
    "  // Drift hue breathing (in degrees of hue) between top-left & bottom-right colours",
    "  float breath = sin(uTime * uSpeed * 0.55);",
    "  float driftRad = radians(uDriftDeg) * 0.5 * breath;",
    "  vec3 cTL = clamp(rotateHue(uTopLeft, -driftRad + tideHueShift), 0.0, 1.0);",
    "  vec3 cBR = clamp(rotateHue(uBottomRight, driftRad + tideHueShift * 0.85), 0.0, 1.0);",
    "",
    "  // Top-right highlight and deep corner derived from top-left & bottom-right",
    "  vec3 midPair = mix(cTL, cBR, 0.45);",
    "  vec3 cTR = clamp(mix(midPair, vec3(0.76, 1.0, 0.72), 0.34), 0.0, 1.0);",
    "  vec3 cDeep = mix(cTL, cBR, 0.35) * 0.14;",
    "  // Bottom-left corner truly melts into backgroundColor (#0A0A0A) while top-left stays vivid cTL",
    "  vec3 cBL = uBgColor;",
    "",
    "  // Four-corner bilinear interpolation pushed by the 10 folded layers",
    "  vec3 topBand = mix(cTL, cTR, smoothstep(0.0, 1.0, wuv.x));",
    "  vec3 botBand = mix(cBL, cBR, smoothstep(0.12, 0.96, wuv.x));",
    "  vec3 col = mix(topBand, botBand, smoothstep(0.0, 1.0, wuv.y));",
    "",
    "  // Bottom-left fade ((1 - x) * y keeps top-left vivid #69ff52 while melting bottom-left into #0A0A0A)",
    "  float blAnchor = smoothstep(0.24, 0.78, (1.0 - wuv.x) * pow(max(wuv.y, 0.0), 0.72));",
    "  col = mix(col, mix(uBgColor, cDeep, 0.18), clamp(blAnchor * 0.96, 0.0, 0.98));",
    "  float leftWrinkleWeight = (0.35 + 0.65 * smoothstep(0.08, 0.72, st.y)) * (0.55 + 0.45 * (1.0 - wuv.x));",
    "  col = mix(col, mix(uBgColor, cDeep, 0.38), clamp(wrinkleShadow * leftWrinkleWeight, 0.0, 0.82));",
    "  col = mix(col, cTR, clamp(ridgeLift + tideBoost * 0.28, 0.0, 0.42));",
    "  col = mix(uBgColor, clamp(col, 0.0, 1.0), clamp(uIntroProg, 0.0, 1.0));",
    "",
    "  // True 64x64 tileable blue-noise stipple across Levels per channel",
    "  float bn = sampleBlueNoise(cellCoord);",
    "  float q = max(uLevels - 1.0, 1.0);",
    "  vec3 stippled = clamp(floor(col * q + bn) / q, 0.0, 1.0);",
    "",
    "  gl_FragColor = vec4(stippled, 1.0);",
    "}"
  ].join("\n");

  function compileShader(gl, type, src) {
    var sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      gl.deleteShader(sh);
      return null;
    }
    return sh;
  }

  function createProgram(gl, vsSrc, fsSrc) {
    var vs = compileShader(gl, gl.VERTEX_SHADER, vsSrc);
    var fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    if (!vs || !fs) return null;
    var prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      gl.deleteProgram(prog);
      return null;
    }
    return prog;
  }

  function initFallback2D(canvas, opts) {
    var ctx = canvas.getContext("2d");
    if (!ctx) return { replay: function () {}, tide: function () {}, setPaused: function () {}, destroy: function () {} };
    function draw() {
      var w = (canvas.width = window.innerWidth);
      var h = (canvas.height = window.innerHeight);
      var grad = ctx.createLinearGradient(0, 0, w, h);
      grad.addColorStop(0, opts.colors[0]);
      grad.addColorStop(1, opts.colors[1]);
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, h);
    }
    draw();
    window.addEventListener("resize", draw);
    return {
      replay: draw,
      tide: function () {},
      setPaused: function () {},
      destroy: function () { window.removeEventListener("resize", draw); }
    };
  }

  function initStippleGradient(customOpts) {
    var opts = Object.assign({}, DEFAULTS, customOpts || {});
    if (customOpts && customOpts.topLeftColor && !customOpts.colors) {
      opts.colors = [customOpts.topLeftColor, customOpts.bottomRightColor || DEFAULTS.colors[1]];
    }
    if (customOpts && customOpts.bgColor && !customOpts.backgroundColor) {
      opts.backgroundColor = customOpts.bgColor;
    }

    var canvas = document.getElementById(opts.canvasId);
    if (!canvas) return null;

    var gl =
      canvas.getContext("webgl", { alpha: false, antialias: false, powerPreference: "high-performance" }) ||
      canvas.getContext("experimental-webgl", { alpha: false, antialias: false });

    if (!gl) return initFallback2D(canvas, opts);

    var prog = createProgram(gl, VERT_SRC, FRAG_SRC);
    if (!prog) return initFallback2D(canvas, opts);

    // Upload 64x64 blue-noise texture to texture unit 0
    var bnBytes = buildBlueNoiseBytes(64, opts.seed);
    var bnTex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, bnTex);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE, 64, 64, 0, gl.LUMINANCE, gl.UNSIGNED_BYTE, bnBytes);

    var buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(
      gl.ARRAY_BUFFER,
      new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
      gl.STATIC_DRAW
    );

    gl.useProgram(prog);
    var aPos = gl.getAttribLocation(prog, "aPos");
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0);

    var u = {
      resolution: gl.getUniformLocation(prog, "uResolution"),
      time: gl.getUniformLocation(prog, "uTime"),
      flowTime: gl.getUniformLocation(prog, "uFlowTime"),
      bgColor: gl.getUniformLocation(prog, "uBgColor"),
      topLeft: gl.getUniformLocation(prog, "uTopLeft"),
      bottomRight: gl.getUniformLocation(prog, "uBottomRight"),
      driftDeg: gl.getUniformLocation(prog, "uDriftDeg"),
      speed: gl.getUniformLocation(prog, "uSpeed"),
      warp: gl.getUniformLocation(prog, "uWarp"),
      scale: gl.getUniformLocation(prog, "uScale"),
      layers: gl.getUniformLocation(prog, "uLayers"),
      spread: gl.getUniformLocation(prog, "uSpread"),
      angle: gl.getUniformLocation(prog, "uAngle"),
      levels: gl.getUniformLocation(prog, "uLevels"),
      dotSize: gl.getUniformLocation(prog, "uDotSize"),
      seed: gl.getUniformLocation(prog, "uSeed"),
      interactive: gl.getUniformLocation(prog, "uInteractive"),
      stir: gl.getUniformLocation(prog, "uStir"),
      tide: gl.getUniformLocation(prog, "uTide"),
      introProg: gl.getUniformLocation(prog, "uIntroProg"),
      quality: gl.getUniformLocation(prog, "uQuality"),
      mouse: gl.getUniformLocation(prog, "uMouse"),
      mouseVel: gl.getUniformLocation(prog, "uMouseVel"),
      mouseActive: gl.getUniformLocation(prog, "uMouseActive"),
      tide0: gl.getUniformLocation(prog, "uTide0"),
      tide1: gl.getUniformLocation(prog, "uTide1"),
      tide2: gl.getUniformLocation(prog, "uTide2"),
      blueNoise: gl.getUniformLocation(prog, "uBlueNoise")
    };

    var bg = hexToRgbNorm(opts.backgroundColor);
    var tl = hexToRgbNorm(opts.colors[0]);
    var br = hexToRgbNorm(opts.colors[1]);

    gl.uniform1i(u.blueNoise, 0);
    gl.uniform3f(u.bgColor, bg[0], bg[1], bg[2]);
    gl.uniform3f(u.topLeft, tl[0], tl[1], tl[2]);
    gl.uniform3f(u.bottomRight, br[0], br[1], br[2]);
    gl.uniform1f(u.driftDeg, opts.drift);
    gl.uniform1f(u.speed, opts.speed);
    gl.uniform1f(u.warp, opts.warp);
    gl.uniform1f(u.scale, opts.scale);
    gl.uniform1f(u.layers, Math.min(Math.max(opts.layers, 1), 16));
    gl.uniform1f(u.spread, opts.spread);
    gl.uniform1f(u.angle, opts.angle);
    gl.uniform1f(u.levels, opts.levels);
    gl.uniform1f(u.seed, opts.seed);
    gl.uniform1f(u.interactive, opts.interactive ? 1.0 : 0.0);
    gl.uniform1f(u.stir, opts.stir);
    gl.uniform1f(u.tide, opts.tide);
    gl.uniform1f(u.quality, Math.min(Math.max(opts.quality, 0.25), 1.0));

    var dpr = 1;
    var width = 1;
    var height = 1;
    function resize() {
      dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      width = Math.max(1, Math.floor(window.innerWidth * dpr));
      height = Math.max(1, Math.floor(window.innerHeight * dpr));
      canvas.width = width;
      canvas.height = height;
      gl.viewport(0, 0, width, height);
      gl.uniform1f(u.dotSize, Math.max(1.0, opts.pixelSize * dpr));
    }

    var targetMouse = [0.5, 0.5];
    var currMouse = [0.5, 0.5];
    var smoothVel = [0.0, 0.0];
    var targetActive = 0;
    var currActive = 0;
    var stirBoost = 0;

    // Ring buffer of 3 click tides: { x, y, startSec, active }
    var tides = [
      { x: 0.5, y: 0.5, age: 0, strength: 0 },
      { x: 0.5, y: 0.5, age: 0, strength: 0 },
      { x: 0.5, y: 0.5, age: 0, strength: 0 }
    ];
    var nextTideIdx = 0;

    function triggerTide(nx, ny) {
      if (!opts.interactive || opts.tide <= 0) return;
      tides[nextTideIdx] = {
        x: Math.min(Math.max(nx, 0), 1),
        y: Math.min(Math.max(ny, 0), 1),
        age: 0.001,
        strength: 1.0
      };
      nextTideIdx = (nextTideIdx + 1) % tides.length;
    }

    function onPointerMove(e) {
      if (!opts.interactive) return;
      var nx = e.clientX / (window.innerWidth || 1);
      var ny = e.clientY / (window.innerHeight || 1);
      var dx = nx - targetMouse[0];
      var dy = ny - targetMouse[1];
      smoothVel[0] = smoothVel[0] * 0.72 + dx * 0.28;
      smoothVel[1] = smoothVel[1] * 0.72 + dy * 0.28;
      stirBoost = Math.min(3.5, stirBoost + Math.hypot(dx, dy) * 28.0 * opts.stir);
      targetMouse[0] = nx;
      targetMouse[1] = ny;
      targetActive = 1.0;
    }

    function onPointerDown(e) {
      if (!opts.interactive) return;
      triggerTide(
        e.clientX / (window.innerWidth || 1),
        e.clientY / (window.innerHeight || 1)
      );
    }

    function onPointerLeave() {
      targetActive = 0.0;
    }

    resize();
    window.addEventListener("resize", resize);
    if (opts.interactive) {
      document.addEventListener("pointermove", onPointerMove, { passive: true });
      document.addEventListener("pointerdown", onPointerDown, { passive: true });
      document.addEventListener("pointerleave", onPointerLeave, { passive: true });
    }

    var isPaused = !!opts.paused;
    var introProgress = opts.intro ? 0.0 : 1.0;
    var animTime = 0.0;
    var flowTime = 0.0;
    var lastNow = performance.now();
    var rafId = 0;

    function render(now) {
      var dt = Math.min(0.05, Math.max(0.001, (now - lastNow) * 0.001));
      lastNow = now;

      if (!isPaused) {
        animTime += dt;
        flowTime += dt * (opts.speed + stirBoost);
        stirBoost *= Math.exp(-dt * 2.6);
        if (introProgress < 1.0) {
          introProgress = Math.min(1.0, introProgress + dt * 0.9);
        }
        for (var i = 0; i < tides.length; i++) {
          if (tides[i].strength > 0.001) {
            tides[i].age += dt * 1.15;
            tides[i].strength *= Math.exp(-dt * 1.45);
            if (tides[i].strength < 0.002) tides[i].strength = 0;
          }
        }
      }

      currMouse[0] += (targetMouse[0] - currMouse[0]) * 0.12;
      currMouse[1] += (targetMouse[1] - currMouse[1]) * 0.12;
      smoothVel[0] *= 0.92;
      smoothVel[1] *= 0.92;
      currActive += (targetActive - currActive) * 0.1;

      gl.uniform2f(u.resolution, width, height);
      gl.uniform1f(u.time, animTime);
      gl.uniform1f(u.flowTime, flowTime);
      gl.uniform1f(u.introProg, introProgress);
      gl.uniform2f(u.mouse, currMouse[0], currMouse[1]);
      gl.uniform2f(u.mouseVel, smoothVel[0], smoothVel[1]);
      gl.uniform1f(u.mouseActive, currActive);
      gl.uniform4f(u.tide0, tides[0].x, tides[0].y, tides[0].age, tides[0].strength);
      gl.uniform4f(u.tide1, tides[1].x, tides[1].y, tides[1].age, tides[1].strength);
      gl.uniform4f(u.tide2, tides[2].x, tides[2].y, tides[2].age, tides[2].strength);
      gl.drawArrays(gl.TRIANGLES, 0, 6);

      rafId = requestAnimationFrame(render);
    }

    rafId = requestAnimationFrame(render);

    return {
      replay: function () {
        introProgress = 0.0;
      },
      tide: function (nx, ny) {
        triggerTide(nx == null ? 0.5 : nx, ny == null ? 0.5 : ny);
      },
      setPaused: function (val) {
        isPaused = !!val;
      },
      destroy: function () {
        cancelAnimationFrame(rafId);
        window.removeEventListener("resize", resize);
        document.removeEventListener("pointermove", onPointerMove);
        document.removeEventListener("pointerdown", onPointerDown);
        document.removeEventListener("pointerleave", onPointerLeave);
      }
    };
  }

  window.initStippleGradient = initStippleGradient;
})();

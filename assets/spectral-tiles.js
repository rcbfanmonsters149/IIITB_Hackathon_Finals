/**
 * Spectral Tiles — Frosted 3D glass tiles lit from below by drifting light.
 * Configured to match the Graphite preset:
 *   Glass: #9ca4b8, Glow: #98999c, Background: #0A0A0A
 *   Lights: 4, Intensity: 1.65, Light Size: 1.35, Edge Glow: 0.65, Rim: 0.85
 *   Frost: 0.69, Grain: 0.49, Fog: 0.51
 *   Angle: 45 deg, Tilt: 50 deg, Perspective: 24 deg, Zoom: 0.95
 *   Gap: 0.060, Thickness: 0.120, Radius: 0.070, Bevel: 0.025, Density: 0.94
 *   Scatter: 0.90, Height Variance: 0.08, Speed: 1.00
 *   Lift: 1.00, Lean: 1.00, Interactive: true, Ripple: false, Intro: false
 */
(function () {
  "use strict";

  var DEFAULTS = {
    canvasId: "spectral-tiles-bg",
    bgColor: "#0a0a0a",
    glassColor: "#9ca4b8",
    glowColor: "#98999c",
    lights: 4,
    intensity: 1.65,
    lightSize: 1.35,
    edgeGlow: 0.65,
    rim: 0.85,
    frost: 0.69,
    grain: 0.49,
    fog: 0.51,
    angle: 45,
    tilt: 50,
    perspective: 24,
    zoom: 0.95,
    gap: 0.06,
    thickness: 0.12,
    radius: 0.07,
    bevel: 0.025,
    density: 0.94,
    scatter: 0.9,
    heightVariance: 0.08,
    speed: 1.0,
    lift: 1.0,
    lean: 1.0,
    interactive: true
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
    "uniform vec3 uBgColor;",
    "uniform vec3 uGlassColor;",
    "uniform vec3 uGlowColor;",
    "uniform float uIntensity;",
    "uniform float uLightSize;",
    "uniform float uEdgeGlow;",
    "uniform float uRim;",
    "uniform float uFrost;",
    "uniform float uGrain;",
    "uniform float uFog;",
    "uniform float uAngle;",
    "uniform float uTilt;",
    "uniform float uPerspective;",
    "uniform float uZoom;",
    "uniform float uGap;",
    "uniform float uThickness;",
    "uniform float uRadius;",
    "uniform float uBevel;",
    "uniform float uDensity;",
    "uniform float uScatter;",
    "uniform float uHeightVar;",
    "uniform float uSpeed;",
    "uniform float uLift;",
    "uniform float uLean;",
    "uniform float uInteractive;",
    "uniform vec2 uHoverPos;",
    "uniform float uHoverActive;",
    "",
    "float hash21(vec2 p) {",
    "  p = fract(p * vec2(123.34, 456.21));",
    "  p += dot(p, p + 45.32);",
    "  return fract(p.x * p.y);",
    "}",
    "",
    "float sdRoundedTile(vec3 p, float halfS, float h, float r, float b) {",
    "  vec2 q2 = abs(p.xy) - vec2(halfS - r);",
    "  float d2 = length(max(q2, 0.0)) + min(max(q2.x, q2.y), 0.0) - r;",
    "  float zMid = 0.5 * h;",
    "  vec2 w = vec2(d2 + b, abs(p.z - zMid) - max(zMid - b, 0.002));",
    "  return length(max(w, 0.0)) + min(max(w.x, w.y), 0.0) - b;",
    "}",
    "",
    "vec2 tileParams(vec2 cell) {",
    "  float hPresent = hash21(cell + vec2(3.1, 7.7));",
    "  if (hPresent > uDensity) return vec2(-1.0, 0.0);",
    "  float hv = (hash21(cell + vec2(19.3, 5.9)) - 0.5) * uHeightVar;",
    "  float liftAmt = 0.0;",
    "  if (uInteractive > 0.5 && uHoverActive > 0.01) {",
    "    vec2 cCenter = cell + 0.5;",
    "    float d = length(cCenter - uHoverPos);",
    "    liftAmt = uLift * 0.075 * uHoverActive * exp(-d * d * 0.85);",
    "  }",
    "  return vec2(max(0.03, uThickness + hv + liftAmt), hv);",
    "}",
    "",
    "vec3 calcTileNormal(vec3 pLocal, float halfS, float h, float r, float b) {",
    "  vec2 e = vec2(0.0025, 0.0);",
    "  return normalize(vec3(",
    "    sdRoundedTile(pLocal + e.xyy, halfS, h, r, b) - sdRoundedTile(pLocal - e.xyy, halfS, h, r, b),",
    "    sdRoundedTile(pLocal + e.yxy, halfS, h, r, b) - sdRoundedTile(pLocal - e.yxy, halfS, h, r, b),",
    "    sdRoundedTile(pLocal + e.yyx, halfS, h, r, b) - sdRoundedTile(pLocal - e.yyx, halfS, h, r, b)",
    "  ));",
    "}",
    "",
    "vec3 getLightPos(int idx, float t) {",
    "  float s = t * uSpeed;",
    "  if (idx == 0) return vec3(sin(s * 0.37) * 2.4 + 0.5, cos(s * 0.29) * 2.2 - 0.4, -0.32);",
    "  if (idx == 1) return vec3(cos(s * 0.31 + 1.8) * 2.7 - 0.6, sin(s * 0.41 + 0.7) * 2.4 + 0.5, -0.36);",
    "  if (idx == 2) return vec3(sin(s * 0.23 + 3.4) * 3.0 + 1.1, cos(s * 0.35 + 2.1) * 2.5 - 0.9, -0.34);",
    "  return vec3(cos(s * 0.27 + 4.9) * 2.6 - 1.2, sin(s * 0.19 + 4.2) * 2.7 + 1.0, -0.38);",
    "}",
    "",
    "void main() {",
    "  vec2 fragNorm = gl_FragCoord.xy / uResolution;",
    "  vec2 uv = (gl_FragCoord.xy - 0.5 * uResolution) / min(uResolution.x, uResolution.y);",
    "",
    "  float az = radians(uAngle + 180.0);",
    "  float el = radians(uTilt);",
    "  float fov = radians(uPerspective);",
    "  float camDist = 9.5 / max(uZoom, 0.25);",
    "",
    "  vec3 camOffset = vec3(sin(el) * cos(az), sin(el) * sin(az), cos(el)) * camDist;",
    "  vec3 ro = camOffset;",
    "  vec3 forward = normalize(-camOffset);",
    "  vec3 right = normalize(cross(forward, vec3(0.0, 0.0, 1.0)));",
    "  vec3 up = normalize(cross(right, forward));",
    "  float tanHalf = tan(0.5 * fov);",
    "  vec3 rd = normalize(uv.x * tanHalf * right + uv.y * tanHalf * up + forward);",
    "",
    "  float maxH = uThickness + uHeightVar * 0.5 + uLift * 0.09 + 0.02;",
    "  vec3 col = uBgColor;",
    "  if (rd.z >= -0.001) {",
    "    gl_FragColor = vec4(col, 1.0);",
    "    return;",
    "  }",
    "",
    "  float tStart = max(0.0, (maxH - ro.z) / rd.z);",
    "  float tEnd = max(tStart, -ro.z / rd.z);",
    "  float halfS = 0.5 - 0.5 * uGap;",
    "",
    "  vec2 pXY = ro.xy + rd.xy * tStart;",
    "  vec2 cell = floor(pXY);",
    "  vec2 stepDir = sign(rd.xy);",
    "  vec2 invDir = vec2(",
    "    abs(rd.x) > 1e-5 ? 1.0 / abs(rd.x) : 1e6,",
    "    abs(rd.y) > 1e-5 ? 1.0 / abs(rd.y) : 1e6",
    "  );",
    "  vec2 nextBound = vec2(",
    "    (rd.x >= 0.0 ? (cell.x + 1.0 - pXY.x) : (pXY.x - cell.x)) * invDir.x,",
    "    (rd.y >= 0.0 ? (cell.y + 1.0 - pXY.y) : (pXY.y - cell.y)) * invDir.y",
    "  );",
    "",
    "  bool hit = false;",
    "  float tHit = tEnd;",
    "  vec2 hitCell = cell;",
    "  float hitH = uThickness;",
    "  float tCurr = tStart;",
    "",
    "  for (int c = 0; c < 24; c++) {",
    "    float tNextCell = tStart + min(nextBound.x, nextBound.y);",
    "    float tSegEnd = min(tNextCell, tEnd);",
    "    vec2 tp = tileParams(cell);",
    "    if (tp.x > 0.0) {",
    "      float t = tCurr;",
    "      for (int s = 0; s < 16; s++) {",
    "        vec3 pos = ro + rd * t;",
    "        vec3 pLocal = vec3(pos.xy - (cell + 0.5), pos.z);",
    "        float d = sdRoundedTile(pLocal, halfS, tp.x, uRadius, uBevel);",
    "        if (d < 0.0014) {",
    "          hit = true;",
    "          tHit = t;",
    "          hitCell = cell;",
    "          hitH = tp.x;",
    "          break;",
    "        }",
    "        t += max(d * 0.85, 0.003);",
    "        if (t > tSegEnd + 0.004) break;",
    "      }",
    "    }",
    "    if (hit || tNextCell >= tEnd) break;",
    "    tCurr = tNextCell;",
    "    if (nextBound.x < nextBound.y) {",
    "      nextBound.x += invDir.x;",
    "      cell.x += stepDir.x;",
    "    } else {",
    "      nextBound.y += invDir.y;",
    "      cell.y += stepDir.y;",
    "    }",
    "  }",
    "",
    "  if (hit) {",
    "    vec3 hitPos = ro + rd * tHit;",
    "    vec3 pLocal = vec3(hitPos.xy - (hitCell + 0.5), hitPos.z);",
    "    vec3 n = calcTileNormal(pLocal, halfS, hitH, uRadius, uBevel);",
    "",
    "    if (uInteractive > 0.5 && uHoverActive > 0.01) {",
    "      vec2 cCenter = hitCell + 0.5;",
    "      vec2 toHover = uHoverPos - cCenter;",
    "      float dHover = length(toHover);",
    "      float leanAmt = uLean * 0.16 * uHoverActive * exp(-dHover * dHover * 0.85);",
    "      if (dHover > 0.001) {",
    "        n = normalize(n + vec3(normalize(toHover) * leanAmt, 0.0));",
    "      }",
    "    }",
    "",
    "    vec3 viewDir = -rd;",
    "    float fresnel = pow(1.0 - max(dot(n, viewDir), 0.0), 2.6);",
    "    float topMask = smoothstep(0.68, 0.98, n.z);",
    "    float edgeMask = 1.0 - topMask;",
    "",
    "    vec3 underGlow = vec3(0.0);",
    "    vec3 specAccum = vec3(0.0);",
    "    float sigma2 = max(0.4, uLightSize * uLightSize * (1.35 + uFrost * 1.15));",
    "    for (int i = 0; i < 4; i++) {",
    "      vec3 lp = getLightPos(i, uTime);",
    "      vec2 dXY = hitPos.xy - lp.xy;",
    "      float dist2 = dot(dXY, dXY);",
    "      float atten = exp(-dist2 / sigma2);",
    "      vec3 lDir = normalize(vec3(lp.xy - hitPos.xy, 0.95));",
    "      float ndl = max(dot(n, lDir), 0.0);",
    "      float wrap = max(0.0, (dot(n, lDir) + uScatter) / (1.0 + uScatter));",
    "      vec3 halfV = normalize(lDir + viewDir);",
    "      float spec = pow(max(dot(n, halfV), 0.0), mix(36.0, 10.0, uFrost));",
    "      underGlow += atten * (0.55 + 0.55 * wrap);",
    "      specAccum += atten * spec * (0.45 + 0.55 * ndl);",
    "    }",
    "",
    "    underGlow *= uIntensity * 0.42;",
    "    vec3 baseGlass = uGlassColor * (0.14 + 0.44 * uFrost);",
    "    vec3 frostBody = mix(baseGlass, uGlowColor * 1.18, clamp(underGlow * 0.72, 0.0, 1.0));",
    "    frostBody += specAccum * uGlowColor * 0.42;",
    "",
    "    // Bevel & extruded side wall sheen",
    "    vec3 keyDir = normalize(vec3(0.55, -0.55, 0.65));",
    "    float wallDiff = max(dot(n, keyDir), 0.0);",
    "    vec3 sideTint = uGlassColor * (0.18 + 0.52 * wallDiff) + uGlowColor * (underGlow * 0.38);",
    "    vec3 tileCol = mix(sideTint, frostBody, topMask);",
    "",
    "    // Edge glow & crisp rim reflection",
    "    float rimTerm = (0.35 + 0.65 * fresnel) * edgeMask;",
    "    tileCol += uGlowColor * rimTerm * (uRim * 0.72 + uEdgeGlow * 0.48 * clamp(underGlow, 0.25, 1.35));",
    "    tileCol += uGlassColor * fresnel * topMask * uRim * 0.28;",
    "",
    "    // Frosted micro-grain",
    "    float gNoise = (hash21(hitPos.xy * 195.0 + fract(uTime * 0.02)) - 0.5) * 0.075 * uGrain;",
    "    tileCol += gNoise;",
    "",
    "    // Distance + upper-left atmospheric fog into #0A0A0A",
    "    float camDistFromRo = length(hitPos - ro);",
    "    float distFog = smoothstep(8.2, 16.5, camDistFromRo);",
    "    float cornerFog = smoothstep(0.08, 0.92, (1.0 - fragNorm.x) * 0.62 + fragNorm.y * 0.58);",
    "    float fogFactor = clamp((distFog * 0.72 + cornerFog * 0.55) * uFog * 1.35, 0.0, 0.97);",
    "    col = mix(clamp(tileCol, 0.0, 1.0), uBgColor, fogFactor);",
    "  }",
    "",
    "  gl_FragColor = vec4(col, 1.0);",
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

  function computeHoverWorldXY(ndcX, ndcY, opts) {
    var az = ((opts.angle + 180) * Math.PI) / 180;
    var el = (opts.tilt * Math.PI) / 180;
    var fov = (opts.perspective * Math.PI) / 180;
    var camDist = 9.5 / Math.max(opts.zoom, 0.25);

    var ro = [
      Math.sin(el) * Math.cos(az) * camDist,
      Math.sin(el) * Math.sin(az) * camDist,
      Math.cos(el) * camDist
    ];
    var fLen = Math.hypot(ro[0], ro[1], ro[2]) || 1;
    var fwd = [-ro[0] / fLen, -ro[1] / fLen, -ro[2] / fLen];

    // cross(fwd, [0,0,1])
    var rx = fwd[1], ry = -fwd[0], rz = 0;
    var rLen = Math.hypot(rx, ry, rz) || 1;
    rx /= rLen; ry /= rLen;

    // cross(right, fwd)
    var ux = ry * fwd[2] - rz * fwd[1];
    var uy = rz * fwd[0] - rx * fwd[2];
    var uz = rx * fwd[1] - ry * fwd[0];

    var tanHalf = Math.tan(0.5 * fov);
    var dx = ndcX * tanHalf * rx + ndcY * tanHalf * ux + fwd[0];
    var dy = ndcX * tanHalf * ry + ndcY * tanHalf * uy + fwd[1];
    var dz = ndcX * tanHalf * rz + ndcY * tanHalf * uz + fwd[2];
    if (dz >= -1e-4) return [0, 0];
    var t = (opts.thickness - ro[2]) / dz;
    return [ro[0] + dx * t, ro[1] + dy * t];
  }

  function initFallback2D(canvas, opts) {
    var ctx = canvas.getContext("2d");
    if (!ctx) return function () {};
    var rafId = 0;
    var start = performance.now();

    function draw() {
      var w = (canvas.width = window.innerWidth);
      var h = (canvas.height = window.innerHeight);
      var t = (performance.now() - start) * 0.001 * opts.speed;
      ctx.fillStyle = opts.bgColor;
      ctx.fillRect(0, 0, w, h);

      ctx.save();
      ctx.translate(w * 0.58, h * 0.52);
      ctx.rotate((opts.angle * Math.PI) / 180);
      ctx.scale(1, Math.cos((opts.tilt * Math.PI) / 180) * 1.15);

      var step = 150 * opts.zoom;
      var size = step * (1 - opts.gap);
      for (var gx = -5; gx <= 5; gx++) {
        for (var gy = -5; gy <= 5; gy++) {
          var hash = Math.abs(Math.sin(gx * 12.9898 + gy * 78.233) * 43758.5453) % 1;
          if (hash > opts.density) continue;
          var x = gx * step;
          var y = gy * step;
          var glow = 0.25 + 0.55 * (0.5 + 0.5 * Math.sin(t + gx * 0.7 + gy * 0.5));
          ctx.fillStyle = "rgba(156, 164, 184, " + (0.12 + glow * 0.35).toFixed(3) + ")";
          ctx.strokeStyle = "rgba(220, 226, 238, " + (0.25 + glow * 0.45).toFixed(3) + ")";
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.roundRect(x - size / 2, y - size / 2, size, size, 12);
          ctx.fill();
          ctx.stroke();
        }
      }
      ctx.restore();
      rafId = requestAnimationFrame(draw);
    }

    draw();
    return function () {
      cancelAnimationFrame(rafId);
    };
  }

  function initSpectralTiles(customOpts) {
    var opts = Object.assign({}, DEFAULTS, customOpts || {});
    var canvas = document.getElementById(opts.canvasId);
    if (!canvas) return null;

    var gl =
      canvas.getContext("webgl", { alpha: false, antialias: false, powerPreference: "high-performance" }) ||
      canvas.getContext("experimental-webgl", { alpha: false, antialias: false });

    if (!gl) {
      return initFallback2D(canvas, opts);
    }

    var prog = createProgram(gl, VERT_SRC, FRAG_SRC);
    if (!prog) {
      return initFallback2D(canvas, opts);
    }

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
      bgColor: gl.getUniformLocation(prog, "uBgColor"),
      glassColor: gl.getUniformLocation(prog, "uGlassColor"),
      glowColor: gl.getUniformLocation(prog, "uGlowColor"),
      intensity: gl.getUniformLocation(prog, "uIntensity"),
      lightSize: gl.getUniformLocation(prog, "uLightSize"),
      edgeGlow: gl.getUniformLocation(prog, "uEdgeGlow"),
      rim: gl.getUniformLocation(prog, "uRim"),
      frost: gl.getUniformLocation(prog, "uFrost"),
      grain: gl.getUniformLocation(prog, "uGrain"),
      fog: gl.getUniformLocation(prog, "uFog"),
      angle: gl.getUniformLocation(prog, "uAngle"),
      tilt: gl.getUniformLocation(prog, "uTilt"),
      perspective: gl.getUniformLocation(prog, "uPerspective"),
      zoom: gl.getUniformLocation(prog, "uZoom"),
      gap: gl.getUniformLocation(prog, "uGap"),
      thickness: gl.getUniformLocation(prog, "uThickness"),
      radius: gl.getUniformLocation(prog, "uRadius"),
      bevel: gl.getUniformLocation(prog, "uBevel"),
      density: gl.getUniformLocation(prog, "uDensity"),
      scatter: gl.getUniformLocation(prog, "uScatter"),
      heightVar: gl.getUniformLocation(prog, "uHeightVar"),
      speed: gl.getUniformLocation(prog, "uSpeed"),
      lift: gl.getUniformLocation(prog, "uLift"),
      lean: gl.getUniformLocation(prog, "uLean"),
      interactive: gl.getUniformLocation(prog, "uInteractive"),
      hoverPos: gl.getUniformLocation(prog, "uHoverPos"),
      hoverActive: gl.getUniformLocation(prog, "uHoverActive")
    };

    var bg = hexToRgbNorm(opts.bgColor);
    var glass = hexToRgbNorm(opts.glassColor);
    var glow = hexToRgbNorm(opts.glowColor);

    gl.uniform3f(u.bgColor, bg[0], bg[1], bg[2]);
    gl.uniform3f(u.glassColor, glass[0], glass[1], glass[2]);
    gl.uniform3f(u.glowColor, glow[0], glow[1], glow[2]);
    gl.uniform1f(u.intensity, opts.intensity);
    gl.uniform1f(u.lightSize, opts.lightSize);
    gl.uniform1f(u.edgeGlow, opts.edgeGlow);
    gl.uniform1f(u.rim, opts.rim);
    gl.uniform1f(u.frost, opts.frost);
    gl.uniform1f(u.grain, opts.grain);
    gl.uniform1f(u.fog, opts.fog);
    gl.uniform1f(u.angle, opts.angle);
    gl.uniform1f(u.tilt, opts.tilt);
    gl.uniform1f(u.perspective, opts.perspective);
    gl.uniform1f(u.zoom, opts.zoom);
    gl.uniform1f(u.gap, opts.gap);
    gl.uniform1f(u.thickness, opts.thickness);
    gl.uniform1f(u.radius, opts.radius);
    gl.uniform1f(u.bevel, opts.bevel);
    gl.uniform1f(u.density, opts.density);
    gl.uniform1f(u.scatter, opts.scatter);
    gl.uniform1f(u.heightVar, opts.heightVariance);
    gl.uniform1f(u.speed, opts.speed);
    gl.uniform1f(u.lift, opts.lift);
    gl.uniform1f(u.lean, opts.lean);
    gl.uniform1f(u.interactive, opts.interactive ? 1.0 : 0.0);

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
    }

    var targetWorld = [0, 0];
    var currentWorld = [0, 0];
    var targetActive = 0;
    var currentActive = 0;

    function onPointerMove(e) {
      if (!opts.interactive) return;
      var w = window.innerWidth || 1;
      var h = window.innerHeight || 1;
      var minDim = Math.min(w, h);
      var ndcX = (e.clientX - 0.5 * w) / minDim;
      var ndcY = (0.5 * h - e.clientY) / minDim;
      targetWorld = computeHoverWorldXY(ndcX, ndcY, opts);
      targetActive = 1.0;
    }

    function onPointerLeave() {
      targetActive = 0.0;
    }

    resize();
    window.addEventListener("resize", resize);
    if (opts.interactive) {
      document.addEventListener("pointermove", onPointerMove, { passive: true });
      document.addEventListener("pointerleave", onPointerLeave, { passive: true });
    }

    var startTime = performance.now();
    var rafId = 0;

    function render(now) {
      currentWorld[0] += (targetWorld[0] - currentWorld[0]) * 0.12;
      currentWorld[1] += (targetWorld[1] - currentWorld[1]) * 0.12;
      currentActive += (targetActive - currentActive) * 0.1;

      gl.uniform2f(u.resolution, width, height);
      gl.uniform1f(u.time, (now - startTime) * 0.001);
      gl.uniform2f(u.hoverPos, currentWorld[0], currentWorld[1]);
      gl.uniform1f(u.hoverActive, currentActive);
      gl.drawArrays(gl.TRIANGLES, 0, 6);

      rafId = requestAnimationFrame(render);
    }

    rafId = requestAnimationFrame(render);

    return function destroy() {
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", resize);
      document.removeEventListener("pointermove", onPointerMove);
      document.removeEventListener("pointerleave", onPointerLeave);
    };
  }

  window.initSpectralTiles = initSpectralTiles;
})();

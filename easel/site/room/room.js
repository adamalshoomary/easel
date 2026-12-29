// The room. Its light was worked out once and saved as pictures: the sky's light, and the sun's light with no window in the way.
// This file hangs the window and its leaves in front of the sun, lays the painting on the canvas, and puts the words on the wall.
const GEO = {
  wide: { eye: [-.35, 1.22, 5.3], right: [.9996, 0, .028291], up: [.000267, .999956, -.009426], ahead: [.028289, -.00943, -.999555], tan: [.574925, .346302] },
  tall: { eye: [.6, 1.5, 5.3], right: [1, 0, 0], up: [0, 1, 0], ahead: [0, 0, -1], tan: [.427159, .434812] },
};
const CV = { o: [.584431, 1.353653, .214496], x: [.935897, 0, .352274], y: [.026396, .997189, -.070126], n: [-.351284, .07493, .933266], w: 1.957, h: .977 };
const SUN = { d: [-.660987, .470318, .58472], o: [-3.437134, 3.645653, 3.040541], x: [-.662574, 0, -.748997], y: [.352266, .882497, -.31162] };
// The painting in its own units: 3600 by 1800, 13 weeks across and 5 units down.
const P = { w: 3600, h: 1800, x: 260, s: 3080 / 13 }; P.y = (P.h - P.s * 5) / 2;
const PENCIL = "#232227", FACE = '"easel sans", "Helvetica Neue", Helvetica, Arial, sans-serif';
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), ease = (t) => t * t * (3 - 2 * t), span = (t, a, b) => clamp((t - a) / (b - a));
const quiet = matchMedia("(prefers-reduced-motion: reduce)"), root = document.documentElement, view = document.getElementById("room"), $ = (id) => document.getElementById(id), ask = new URLSearchParams(location.search);

const VERT = `#version 300 es
in vec2 p; uniform vec2 uHalf; out vec2 vT; out vec2 vS; void main(){ vT = p * uHalf; vS = p; gl_Position = vec4(p, 0., 1.); }`;
const FRAG = `#version 300 es
precision highp float; in vec2 vT, vS; out vec4 o;
uniform sampler2D tSky, tSun, tMask, tPaint, tRelief, tLeaf, tWords, tLabel;
uniform vec2 uTan, uPush, uWordAt, uWordSize, uRes; uniform vec3 uEye, uRight, uUp, uAhead, cO, cX, cY, cN, sD, sO, sX, sY; uniform vec2 cS;
uniform float uTime, uSun, uSky, uWords, uPencil, uLift, uPress, uSway; uniform vec4 uCell[17]; uniform float uVert[66]; uniform int uHot;
float h21(vec2 q){ q = fract(q * vec2(123.34, 456.21)); q += dot(q, q + 45.32); return fract(q.x * q.y); }
float vn(vec2 q){ vec2 i = floor(q), f = fract(q); f = f * f * (3. - 2. * f); return mix(mix(h21(i), h21(i + vec2(1, 0)), f.x), mix(h21(i + vec2(0, 1)), h21(i + 1.), f.x), f.y); }
float S(float x, float s){ return smoothstep(-s, s, x); }
float bar(float x, float c, float w, float s){ return S(x - c + w, s) - S(x - c - w, s); }
// how much sun gets through the window to a point in the room
float window(vec3 q){ vec3 r = q - sO; vec2 u = vec2(dot(r, sX), dot(r, sY)) + uPush; float s = .0082 * max(1., -dot(r, sD)) + .004;
  float a = bar(u.x, .15, 1.75, s) * bar(u.y, .25, 1.5, s); a *= 1. - bar(u.x, -.4333, .0275, s); a *= 1. - bar(u.x, .7333, .0275, s); a *= 1. - bar(u.y, -.29, .0225, s); a *= 1. - bar(u.y, .79, .0225, s);
  vec2 l = u / vec2(6., 5.) + .5; float t = uTime * uSway, g = sin(t * .31) * .6 + sin(t * .73 + 1.) * .4;
  for (int i = 0; i < 3; i++) { float f = float(i); vec2 w = vec2(sin(t * (.52 + f * .13) + f * 2.1 + l.y * 5.), cos(t * (.43 + f * .11) + f * 1.3 + l.x * 6.)) * (.0045 + .0035 * g) + vec2(.0022, .0014) * sin(t * (1.7 + f * .4) + l.x * 22.); vec3 k = texture(tLeaf, vec2(l.x + w.x, l.y + w.y)).rgb; a *= 1. - .94 * clamp((i == 0 ? k.r : i == 1 ? k.g : k.b) * 1.25, 0., 1.); }
  return a; }
vec3 aces(vec3 x){ return clamp((x * (2.51 * x + .03)) / (x * (2.43 * x + .59) + .14), 0., 1.); }
float done(int i){ return uCell[i >> 2][i & 3]; }
void main(){
  vec2 uv = vT / uTan * .5 + .5; vec3 mask = texture(tMask, uv).rgb, ray = normalize(uAhead + uRight * vT.x + uUp * vT.y);
  vec3 sky = pow(texture(tSky, uv).rgb, vec3(2.2)), sun = pow(texture(tSun, uv).rgb, vec3(2.2)) * 2.;
  float tw = (-1.15 - uEye.z) / ray.z, tf = -uEye.y / ray.y, tc = dot(cO - uEye, cN) / dot(ray, cN); vec3 q = uEye + ray * (mask.g > .5 ? tf : mask.r > .5 ? tw : tc);
  float relief = 1.; vec3 body = vec3(1.);
  vec3 c = uEye + ray * tc - cO; vec2 k = vec2(dot(c, cX), dot(c, cY)) / cS + .5;
  if (mask.b > .002 && k.x > -.01 && k.x < 1.01 && k.y > -.01 && k.y < 1.01) {
    vec2 px = vec2(k.x, 1. - k.y) * vec2(${P.w}., ${P.h}.), g = (px - vec2(${P.x}., ${P.y.toFixed(2)})) / ${P.s.toFixed(4)}; ivec2 id = ivec2(floor(g)); vec3 bare = pow(vec3(.925, .906, .863), vec3(2.2)); vec4 t = texture(tRelief, k); vec3 paint = pow(texture(tPaint, k).rgb, vec3(2.2)); float shown = 0.; bool inside = g.x > 0. && g.y > 0. && g.x < 13. && g.y < 5.;
    int n = id.y * 13 + id.x; vec2 f = fract(g); float len = 1.; if (id.y == 3 && id.x > 8) { n = 65; f.x = (g.x - 9.) / 4.; len = 4.; }
    float soft = fwidth(g.x) * 2. + .01;
    if (inside && !(id.y == 4 && id.x > 8)) { float a = done(n), v = uVert[n]; vec2 b = v > .5 ? f.yx : f; float rows = n == 65 ? 2. : 4., band = floor(b.y * rows), along = mod(band, 2.) < .5 ? b.x : 1. - b.x, rag = (vn(vec2(b.y * 46., float(n) * 7.)) - .5) * .30 / len + (vn(vec2(b.y * 13., float(n) * 3. + 5.)) - .5) * .16 / len, at = a * (rows + .35) - band; shown = a >= 1. ? 1. : a <= 0. ? 0. : smoothstep(-soft / len, soft / len, at - along - rag * step(.001, at)); }
    // weave of the linen, and pencil lines that are drawn from the left
    float drawn = smoothstep(0., .02, uPencil * 1.1 - k.x); vec3 line = mix(bare, paint, drawn); vec3 ground = mix(line, bare, smoothstep(0., .12, t.g));
    vec3 col = mix(ground, paint, shown * t.g); float wet = shown * t.g;
    vec2 e = 1.2 / vec2(textureSize(tRelief, 0)); float dx = texture(tRelief, k + vec2(e.x, 0.)).r - texture(tRelief, k - vec2(e.x, 0.)).r, dy = texture(tRelief, k + vec2(0., e.y)).r - texture(tRelief, k - vec2(0., e.y)).r; relief = 1. + clamp((dx * .8 - dy * .7) * .55, -.22, .22) * wet;
    if (n == uHot && inside) col = mix(col, col * 1.10 + .035, uLift);
    if (n == 65) col *= 1. - .16 * uPress;
    vec2 lp = (px - vec2(${(P.x + 9 * P.s).toFixed(1)}, ${(P.y + 3 * P.s).toFixed(1)})) / vec2(${(4 * P.s).toFixed(1)}, ${(2 * P.s).toFixed(1)}); if (lp.x > 0. && lp.y > 0. && lp.x < 1. && lp.y < .5) { vec4 w = texture(tLabel, vec2(lp.x, 1. - lp.y * .5), -.8); col = mix(col, pow(w.rgb / max(w.a, .001), vec3(2.2)), w.a * smoothstep(.9, 1., done(65)) ); } if (lp.x > 0. && lp.y >= .5 && lp.x < 1. && lp.y < 1.) { vec4 w = texture(tLabel, vec2(lp.x, 1. - lp.y * .5), -.8); col = mix(col, pow(w.rgb / max(w.a, .001), vec3(2.2)), w.a * uPencil * .92); }
    vec2 cp = (px - vec2(${P.x}., ${(P.y + 5 * P.s + 26).toFixed(1)})) / vec2(${(4 * P.s).toFixed(1)}, ${(2 * P.s).toFixed(1)}); if (cp.x > 0. && cp.y > 0. && cp.x < 1. && cp.y < .5) { vec4 w = texture(tLabel, vec2(cp.x, .5 - cp.y * .5), -.8); col = mix(col, pow(w.rgb / max(w.a, .001), vec3(2.2)), w.a * uLift * .92); }
    body = mix(vec3(1.), col, mask.b); }
  { vec3 w = uEye + ray * tw; vec2 u = (w.xy - uWordAt) / uWordSize + .5, e2 = step(vec2(0.), u) * step(u, vec2(1.)); body *= mix(1., .026, texture(tWords, clamp(u, 0., 1.)).a * uWords * mask.r * e2.x * e2.y); }
  float open = window(q); vec3 l = (sky * uSky + sun * open * uSun * relief) * body;
  l *= mix(.84, 1., smoothstep(1.3, .2, length(vS * vec2(.525, .5)) * 1.6)); l = aces(l * .845); float y = dot(l, vec3(.2126, .7152, .0722)); l = mix(vec3(y), l, .98); l *= mix(vec3(.97, .99, 1.03), vec3(1.01, 1., .985), smoothstep(0., .7, y));
  l = pow(max(l, 0.), vec3(1. / 2.2)); l += (h21(gl_FragCoord.xy + fract(uTime * .37) * 97.) - .5) * .014; o = vec4(l, 1.);
}`;

const pic = (src) => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = new URL(src, import.meta.url).href; });
const mulberry = (a) => () => { a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };

async function open() {
  const gl = view.getContext("webgl2", { alpha: false, antialias: false, powerPreference: "high-performance", preserveDrawingBuffer: ask.has("still") || ask.has("at") }); if (!gl) throw new Error("no WebGL 2");
  const load = {}, big = (k) => load[k] ??= Promise.all(["sky", "sun", "mask"].map((n) => pic(`${n}-${k}.webp`))); big(innerWidth / innerHeight < 1.17 ? "tall" : "wide").catch(() => {});
  const [paint, relief, leaf] = await Promise.all([pic("paint.webp"), pic("relief.webp"), pic("leaves.webp"), document.fonts.load('500 40px "easel sans"').catch(() => {})]);
  const make = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; }, prog = gl.createProgram();
  gl.attachShader(prog, make(gl.VERTEX_SHADER, VERT)); gl.attachShader(prog, make(gl.FRAGMENT_SHADER, FRAG)); gl.linkProgram(prog); if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog) || [...gl.getAttachedShaders(prog)].map((s) => gl.getShaderInfoLog(s)).join()); gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW); const pl = gl.getAttribLocation(prog, "p"); gl.enableVertexAttribArray(pl); gl.vertexAttribPointer(pl, 2, gl.FLOAT, false, 0, 0);
  const at = {}, u = (n) => at[n] ??= gl.getUniformLocation(prog, n), f1 = (n, v) => gl.uniform1f(u(n), v), f2 = (n, v) => gl.uniform2f(u(n), ...v), f3 = (n, v) => gl.uniform3f(u(n), ...v);
  const any = gl.getExtension("EXT_texture_filter_anisotropic"), units = ["tSky", "tSun", "tMask", "tPaint", "tRelief", "tLeaf", "tWords", "tLabel"], tex = {}; units.forEach((n, i) => { tex[n] = gl.createTexture(); gl.uniform1i(u(n), i); });
  const put = (n, src, mip = true) => { gl.activeTexture(gl.TEXTURE0 + units.indexOf(n)); gl.bindTexture(gl.TEXTURE_2D, tex[n]); gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, n === "tWords" || n === "tLabel"); gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mip ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR); if (mip) { gl.generateMipmap(gl.TEXTURE_2D); if (any) gl.texParameterf(gl.TEXTURE_2D, any.TEXTURE_MAX_ANISOTROPY_EXT, 8); } };
  put("tPaint", paint); put("tRelief", relief); put("tLeaf", leaf, false);
  f3("cO", CV.o); f3("cX", CV.x); f3("cY", CV.y); f3("cN", CV.n); f2("cS", [CV.w, CV.h]); f3("sD", SUN.d); f3("sO", SUN.o); f3("sX", SUN.x); f3("sY", SUN.y);
  // which way each square is brushed: the same dice the painting was made with
  const vert = new Float32Array(66); for (let j = 0; j < 5; j++) for (let i = 0; i < 13; i++) { const q = mulberry(100 + j * 20 + i); for (let n = 0; n < 72; n++) q(); vert[j * 13 + i] = q() < .32 ? 1 : 0; } gl.uniform1fv(u("uVert"), vert);

  // ---- the words. They are real text in the page, drawn again here so that the light falls on them.
  const sheet = (w, h) => { const c = document.createElement("canvas"); c.width = w; c.height = h; return c.getContext("2d"); }, words = sheet(2048, 1024), label = sheet(2048, 2048);
  const wall = () => { words.clearRect(0, 0, 2048, 1024); words.fillStyle = "#000"; words.font = `500 424px ${FACE}`; if ("letterSpacing" in words) words.letterSpacing = "-20px"; words.fillText($("name").textContent, 14, 437); words.font = `400 115px ${FACE}`; if ("letterSpacing" in words) words.letterSpacing = "-1.4px"; [...document.querySelectorAll("#tag span")].forEach((s, i) => words.fillText(s.textContent, 25, 669 + i * 143)); if (ask.has("bare")) words.clearRect(0, 0, 2048, 1024); put("tWords", words.canvas); };
  wall();
  let said = "", mark = "";
  const letter = () => { const c = label, s = 512; c.clearRect(0, 0, 2048, 2048); c.lineCap = c.lineJoin = "round"; const sp = (v) => { if ("letterSpacing" in c) c.letterSpacing = v + "px"; };
    c.fillStyle = c.strokeStyle = "#fff7f0"; c.font = `500 ${s * .46}px ${FACE}`; sp(-6); c.fillText($("install").dataset.label, s * .31, s * .5 + s * .163); c.lineWidth = s * .042; const ax = s * 3.33, ay = s * .5; c.beginPath(); c.moveTo(ax - s * .16, ay); c.lineTo(ax + s * .20, ay); c.moveTo(ax + s * .05, ay - s * .15); c.lineTo(ax + s * .20, ay); c.lineTo(ax + s * .05, ay + s * .15); c.stroke();
    c.fillStyle = PENCIL; c.font = `500 ${s * .30}px ${FACE}`; sp(0); c.fillText(said || $("copy").dataset.label, s * .30, s * 1.60); if (!said) c.fillText($("github").dataset.label, s * 2.05, s * 1.60);
    c.fillText(mark, s * .055, s * 2.42); if (ask.has("bare")) c.clearRect(0, 0, 2048, 2048); put("tLabel", c.canvas); };
  letter();

  // ---- fit the room to the window
  let shape = "", G, half = [1, 1], box = null; const pushed = { x: 0, y: 0, tx: 0, ty: 0 };
  const lay = async () => { const W = innerWidth, H = innerHeight, A = W / H, want = A < 1.17 ? "tall" : "wide";
    if (want !== shape) { const [a, b, c] = await big(want); if (innerWidth / innerHeight < 1.17 !== (want === "tall")) return lay(); put("tSky", a); put("tSun", b); put("tMask", c); shape = want; G = GEO[want]; f3("uEye", G.eye); f3("uRight", G.right); f3("uUp", G.up); f3("uAhead", G.ahead); f2("uTan", G.tan); }
    const hy = want === "wide" ? Math.min(Math.max(.2626, .405 / A), .5749 / A, .3463) : Math.min(Math.max(.205 / A, .30), .4348, .4271 / A); half = [hy * A, hy];
    if (want === "wide") { f2("uWordAt", [-1.74, 1.40]); f2("uWordSize", [1.62, .81]); } else { const top = G.eye[1] + hy * 6.45, w = 1.75; f2("uWordAt", [-.30 + w / 2 - .06, Math.min(top - .62, 3.35)]); f2("uWordSize", [w, w / 2]); }
    const k = Math.min(devicePixelRatio || 1, 2) * scale; view.width = Math.round(W * k); view.height = Math.round(H * k); gl.viewport(0, 0, view.width, view.height); f2("uRes", [view.width, view.height]); place(); dirty = true; };
  // where a spot of the painting is on the screen
  const spot = (px, py) => { const a = (px / P.w - .5) * CV.w, b = (.5 - py / P.h) * CV.h, q = [0, 1, 2].map((i) => CV.o[i] + CV.x[i] * a + CV.y[i] * b - G.eye[i]), z = dot(q, G.ahead); return [(dot(q, G.right) / z / half[0] / zoom * .5 + .5) * innerWidth, (.5 - dot(q, G.up) / z / half[1] / zoom * .5) * innerHeight]; };
  const cover = (el, x0, y0, x1, y1, grow) => { const c = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(([x, y]) => spot(P.x + x * P.s, P.y + y * P.s)); let l = Math.min(c[0][0], c[3][0]), t = Math.min(c[0][1], c[1][1]), r = Math.max(c[1][0], c[2][0]), b = Math.max(c[2][1], c[3][1]), more = Math.max(0, 40 - (b - t)); if (grow < 0) t -= more; else b += more; Object.assign(el.style, { left: l + "px", top: t + "px", width: r - l + "px", height: b - t + "px" }); };
  const place = () => { cover($("install"), 9, 3, 13, 4, -1); cover($("copy"), 9.05, 4.12, 10.75, 4.9, 1); cover($("github"), 10.85, 4.12, 12.6, 4.9, 1); };
  // the screen point's square in the painting
  const square = (x, y) => { const a = spot(0, 0), t = (x / innerWidth * 2 - 1) * half[0] * zoom, s = (1 - y / innerHeight * 2) * half[1] * zoom, d = [0, 1, 2].map((i) => G.ahead[i] + G.right[i] * t + G.up[i] * s), l = dot([0, 1, 2].map((i) => CV.o[i] - G.eye[i]), CV.n) / dot(d, CV.n), c = [0, 1, 2].map((i) => G.eye[i] + d[i] * l - CV.o[i]), gx = ((dot(c, CV.x) / CV.w + .5) * P.w - P.x) / P.s, gy = ((.5 - dot(c, CV.y) / CV.h) * P.h - P.y) / P.s, i = Math.floor(gx), j = Math.floor(gy); return i < 0 || j < 0 || i > 12 || j > 4 || (j > 2 && i > 8) ? -1 : j * 13 + i; };

  // ---- time
  const cells = new Float32Array(68), start = new Float32Array(66).fill(1e9), long = new Float32Array(66).fill(.34), still = () => quiet.matches || ask.has("still"); let zoom = 1, dirty = true, scale = 1, t0 = performance.now(), hot = -1, lift = 0, press = 0, pressed = false, over = -1, held;
  const TODO = [35, 10, 23, 36, 11, 24, 37, 12, 25, 38];   // weeks 10 to 13 of the first three units, in the order they are painted
  for (let j = 0; j < 5; j++) for (let i = 0; i < 9; i++) start[j * 13 + i] = 1.75 + i * .17 + j * .055; start[9] = 3.42; start[22] = 3.52; start[65] = 3.75; long[65] = .62; TODO.forEach((n, i) => { start[n] = 8 + i * 11; long[n] = .9; });   // then one square every 11 seconds
  const now = () => ask.has("at") ? window.easelAt ?? +ask.get("at") : (performance.now() - t0) / 1000;
  const brush = (n, t) => { if (start[n] > t) { start[n] = still() ? 0 : t; long[n] = .8; } }, tell = (n) => { const s = n < 0 ? "" : `Week ${n % 13 + 1}`; if (s && s !== mark) { mark = s; letter(); } };
  const draw = () => { const S_ = still(), t = S_ ? 60 : now(), IN = S_ ? 1 : 0;
    for (let n = 0; n < 66; n++) { const a = S_ ? (start[n] < 5 ? 1 : 0) : span(t, start[n], start[n] + long[n]); cells[n] = a * (1.6 - .6 * a); }
    if (!S_ && over < 0) { const n = TODO.find((n) => t > start[n] && t < start[n] + 3.2 && long[n] > .85); hot = n === undefined ? (hot >= 0 ? -1 : hot) : n; if (hot >= 0) tell(hot); }
    lift += ((hot >= 0 ? 1 : 0) - lift) * (S_ ? 1 : .09); press += ((pressed ? 1 : 0) - press) * .3; pushed.x += (pushed.tx - pushed.x) * .035; pushed.y += (pushed.ty - pushed.y) * .035;
    const cloud = S_ ? 1 : 1 - .55 * ease(clamp(Math.sin(t * .115 - 1.9) * 2.2 - 1.15)), rise = IN || ease(span(t, .5, 2.5)); zoom = 1 - .035 * (1 - (IN || 1 - Math.pow(1 - span(t, 0, 5), 3)));
    f2("uHalf", [half[0] * zoom, half[1] * zoom]); f2("uPush", [pushed.x + (1 - rise) * .55, pushed.y - (1 - rise) * .30]); f1("uTime", S_ ? 0 : t); f1("uSway", 1); f1("uSun", rise * cloud); f1("uSky", (.42 + .58 * (IN || ease(span(t, 0, 1.9)))) * (1 + (1 - cloud) * .06)); f1("uWords", IN || ease(span(t, .7, 1.7))); f1("uPencil", IN || ease(span(t, .6, 1.7))); f1("uLift", lift); f1("uPress", press); if (hot >= 0) gl.uniform1i(u("uHot"), hot); gl.uniform4fv(u("uCell"), cells);
    gl.drawArrays(gl.TRIANGLES, 0, 3); if (!S_ && t < 5.2) place(); };
  await lay(); addEventListener("resize", lay); quiet.addEventListener("change", () => { dirty = true; wake(); });

  // ---- hands
  addEventListener("pointermove", (e) => { if (e.pointerType === "touch") return; pushed.tx = -(e.clientX / innerWidth - .5) * .16; pushed.ty = (e.clientY / innerHeight - .5) * .10; over = square(e.clientX, e.clientY); if (over >= 0) { hot = over; tell(over); } else hot = -1; dirty = true; });
  view.addEventListener("click", (e) => { const n = square(e.clientX, e.clientY); if (n >= 0) { hot = over = n; tell(n); brush(n, now()); dirty = true; clearTimeout(held); if (e.pointerType === "touch") held = setTimeout(() => { over = hot = -1; dirty = true; }, 3000); } });
  const ins = $("install"); for (const [on, off] of [["pointerdown", "pointerup"], ["keydown", "keyup"]]) { ins.addEventListener(on, () => { pressed = true; dirty = true; }); addEventListener(off, () => { pressed = false; dirty = true; }); } addEventListener("pointercancel", () => { pressed = false; });
  ins.addEventListener("click", () => { const t = now(); TODO.forEach((n, i) => { if (start[n] > t) { start[n] = still() ? 0 : t + i * .07; long[n] = .4; } }); });
  addEventListener("easel:said", (e) => { said = e.detail; letter(); dirty = true; }); addEventListener("easel:wall", () => { wall(); dirty = true; });

  // ---- run. If the machine is slow, draw fewer dots and keep it smooth.
  let on = false, last = 0, slow = 0, seen = 0; const loop = (n) => { if (!on) return; if (document.hidden) { on = false; return; } const d = n - last; last = n; if (d < 200 && now() > 1) { seen++; slow += d > 24 ? 1 : 0; if (seen > 90) { if (slow > 40 && scale > .5) { scale *= .8; lay(); } seen = slow = 0; } } if (still()) { if (dirty || lift > .01 || press > .01) { dirty = false; draw(); } } else draw(); requestAnimationFrame(loop); };
  const wake = () => { if (!on) { on = true; last = performance.now(); requestAnimationFrame(loop); } }; document.addEventListener("visibilitychange", () => { if (!document.hidden) wake(); });
  view.addEventListener("webglcontextlost", (e) => { e.preventDefault(); root.className = "js plain"; });
  t0 = performance.now(); draw(); if (ask.has("still") || ask.has("at")) view.style.transition = "none"; root.classList.add("live"); wake(); window.easelRoom = () => ({ scale, shape });
}
open().catch((e) => { console.warn("easel: plain page,", e.message); root.classList.remove("live"); root.classList.add("plain"); });

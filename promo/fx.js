// vegam promo: a WebGL2 compositor. Every frame is a pure function of its index, so frames can render in any
// order and in parallel. Footage frames come from build/footage/<demo>/fNNNNN.jpg (30 fps, from record.mjs), or
// build/footage-v/ for the vertical cut. window.renderFrame(i) draws frame i; render.mjs screenshots the canvas.
//
// URL parameters: ?v=1 renders the vertical 1080 x 1920 cut; ?bpm=N sets the tempo (default 84, as in music.py).
// The timeline below is written in seconds at 100 BPM (one bar = 2.4 s) and stretched to the tempo, so text holds,
// transitions and cuts stay on the music's beat. Footage still plays at its recorded speed.
const QS = new URLSearchParams(location.search);
const VERT = QS.get('v') === '1';
const W = VERT ? 1080 : 1920, H = VERT ? 1920 : 1080, FPS = 30;
const BPM = +(QS.get('bpm') || 84);
const K = 100 / BPM;                    // real seconds per timeline second
const BEAT = 0.6, BAR = 2.4;            // timeline units (100 BPM)
const TOTAL = 14 * BAR;                 // 33.6 timeline s = 40 s at 84 BPM
const BLUE = '#7fb0ff', ORANGE = '#e8875f', INK = '#f2f1ee', DIM = 'rgba(232,234,240,0.72)';

const cv = document.getElementById('gl');
cv.width = W; cv.height = H;
const gl = cv.getContext('webgl2', { preserveDrawingBuffer: true, antialias: false, premultipliedAlpha: false });
if (!gl) throw new Error('fx.js: could not create a WebGL context');
const tc = document.createElement('canvas'); tc.width = W; tc.height = H;
const ctx = tc.getContext('2d');

// ---------------------------------------------------------------- GL plumbing
const VS = `#version 300 es
out vec2 vUv;
void main(){ vec2 p = vec2((gl_VertexID<<1)&2, gl_VertexID&2); vUv = p; gl_Position = vec4(p*2.-1., 0., 1.); }`;
const LIB = `#version 300 es
precision highp float;
in vec2 vUv; out vec4 o;
float hash(vec2 p){ p = fract(p*vec2(123.34, 456.21)); p += dot(p, p+45.32); return fract(p.x*p.y); }
float noise(vec2 p){ vec2 i=floor(p), f=fract(p); f=f*f*(3.-2.*f);
  return mix(mix(hash(i),hash(i+vec2(1,0)),f.x), mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),f.x), f.y); }
float fbm(vec2 p){ float s=0., a=.5; for(int i=0;i<5;i++){ s+=a*noise(p); p*=2.03; a*=.5; } return s; }
const float ASPECT = ${(W / H).toFixed(6)};
`;
const FS = {
  clip: LIB + `
uniform sampler2D uTex; uniform float uZoom, uExpo, uSat, uSx; uniform vec2 uPan;
void main(){
  vec2 uv = (vUv-.5)/uZoom + .5;
  uv.x = (uv.x-.5)*uSx + .5;                               // uSx < 1: a narrower crop of wider footage
  uv += uPan;
  vec3 c = texture(uTex, uv).rgb;
  float l = dot(c, vec3(.2126,.7152,.0722));
  c = mix(vec3(l), c, uSat);
  c = c*vec3(1.05,1.,.95) + vec3(.0,.025,.06)*(1.-l);      // warm highs, blue shadows
  c = smoothstep(.06, .97, c);                             // contrast
  o = vec4(c*uExpo, 1.);
}`,
  bg: LIB + `
uniform float uTime, uAmt, uGrid, uSpeed;
void main(){
  vec2 p = (vUv-.5)*vec2(ASPECT,1.);
  vec3 col = mix(vec3(.02,.024,.034), vec3(.05,.065,.1), smoothstep(1.,0.,length(p*vec2(.8,1.2))));
  if (p.y < -.02) {                                        // perspective floor grid
    float z = .32/(-p.y);
    vec2 g = vec2(p.x*z, z + uTime*uSpeed);
    vec2 gf = abs(fract(g)-.5);
    float ln = smoothstep(.47,.5,max(gf.x,gf.y));
    col += vec3(.3,.5,1.)*ln*.16*exp(-z*.12)*uGrid;
  }
  float glow = 0.;
  for (int i=0;i<9;i++){
    float fi = float(i);
    float y = .16*sin(p.x*(1.2+fi*.15)+uTime*(.35+.04*fi)+fi*1.7) + .05*sin(p.x*3.3-uTime*.6+fi*2.1) + (fi-4.)*.04;
    float d = abs(p.y - y);
    glow += .0014/(d+.0025) * (.35+.65*hash(vec2(fi,2.)));
  }
  col += vec3(.5,.69,1.)*glow*.1*uAmt;
  o = vec4(col,1.);
}`,
  trans: LIB + `
uniform sampler2D uA, uB; uniform float uP, uTime, uSeed; uniform int uType;
vec3 zb(sampler2D t, vec2 uv, float s){ vec3 a=vec3(0); for(int i=0;i<14;i++){ float k=1.-s*float(i)/13.; a+=texture(t,.5+(uv-.5)*k).rgb; } return a/14.; }
vec3 hb(sampler2D t, vec2 uv, float s){ vec3 a=vec3(0); for(int i=0;i<14;i++){ a+=texture(t, uv+vec2(s*(float(i)/13.-.5),0.)).rgb; } return a/14.; }
void main(){
  vec2 uv = vUv; float p = clamp(uP,0.,1.); vec3 col;
  if (uType==0) { col = texture(uA,uv).rgb; }
  else if (uType==1) {                                      // zoom-blur push
    float e = smoothstep(0.,1.,p);
    col = mix(zb(uA,uv,.4*e), zb(uB,uv,.4*(1.-e)), e)*(1.-.25*pow(1.-abs(p*2.-1.),2.)) + pow(1.-abs(p*2.-1.),6.)*.1;
  } else if (uType==2) {                                    // noise dissolve with a glowing edge
    float n = fbm(uv*vec2(3.2,1.8)+uSeed);
    float e = p*1.25-.12;
    float m = smoothstep(e-.035, e+.035, n);
    col = mix(texture(uB,uv).rgb, texture(uA,uv).rgb, m);
    col += vec3(.5,.7,1.)*exp(-abs(n-e)*42.)*1.8*step(.001,p)*step(p,.999);
  } else if (uType==3) {                                    // glitch slices + RGB split
    float row = floor(uv.y*22.+hash(vec2(uSeed,1.))*5.);
    float r = hash(vec2(row, uSeed));
    float s = sin(p*3.14159);
    vec2 o2 = vec2((hash(vec2(row,floor(p*6.)+uSeed))-.5)*.22*s, 0.);
    float ca = .025*s;
    bool useB = r < p;
    vec3 a, b;
    a = vec3(texture(uA,uv+o2+vec2(ca,0)).r, texture(uA,uv+o2).g, texture(uA,uv+o2-vec2(ca,0)).b);
    b = vec3(texture(uB,uv+o2+vec2(ca,0)).r, texture(uB,uv+o2).g, texture(uB,uv+o2-vec2(ca,0)).b);
    col = useB ? b : a;
    col += vec3(.45,.65,1.)*s*.25*step(.85, hash(vec2(row, floor(uTime*30.))));
  } else if (uType==4) {                                    // lens iris with refraction ring
    vec2 d = (uv-.5)*vec2(ASPECT,1.); float r = length(d);
    float R = p*1.15, w = .09;
    float ring = exp(-pow((r-R)/w,2.));
    vec2 ref = uv - normalize(d+1e-5)*ring*.06*vec2(1./ASPECT,1.);
    float k = smoothstep(R-.01, R+.01, r);
    vec3 a = texture(uA,ref).rgb;
    vec3 b = vec3(texture(uB,ref+vec2(.006*ring,0)).r, texture(uB,ref).g, texture(uB,ref-vec2(.006*ring,0)).b);
    col = mix(b, a, k) + vec3(.5,.7,1.)*ring*.3*(1.-p)*smoothstep(0.,.25,p);
  } else {                                                  // whip pan
    float e = smoothstep(0.,1.,p); float s = sin(p*3.14159)*.35;
    vec3 a = hb(uA, uv+vec2(e,0.), s), b = hb(uB, uv-vec2(1.-e,0.), s);
    col = mix(a, b, smoothstep(.35,.65,p));
  }
  o = vec4(col,1.);
}`,
  post: LIB + `
uniform sampler2D uS, uT; uniform float uCA, uBloom, uGrain, uVig, uFlash, uFade, uTime, uTG, uTGlow;
void main(){
  vec2 d = vUv-.5;
  float ca = uCA*.012*dot(d,d)*4.;
  vec3 col = vec3(texture(uS, vUv-d*ca).r, texture(uS, vUv).g, texture(uS, vUv+d*ca).b);
  vec3 bl = textureLod(uS,vUv,2.5).rgb*.45 + textureLod(uS,vUv,4.5).rgb*.4 + textureLod(uS,vUv,6.5).rgb*.35;
  col += max(bl-.6, 0.)*uBloom;
  float fr = floor(uTime*24.);
  float row = floor(vUv.y*36.);
  float jump = (hash(vec2(row,fr))-.5)*.06*uTG*step(.72, hash(vec2(row,fr+7.)));
  vec2 tuv = vUv + vec2(jump, 0.);
  vec2 go = vec2(.006*uTG + .0012, 0.);
  vec4 tr = texture(uT, tuv+go), tg = texture(uT, tuv), tb = texture(uT, tuv-go);
  vec3 trgb = vec3(tr.r, tg.g, tb.b);
  float ta = tg.a;
  vec3 tglow = textureLod(uT, vUv, 3.).rgb*.55 + textureLod(uT, vUv, 4.5).rgb*.55 + textureLod(uT, vUv, 6.).rgb*.4;
  col *= mix(1., smoothstep(1.4, .35, length(d*vec2(1.15,1.))), uVig);   // vignette the picture only
  col = col*(1.-ta) + trgb;
  col += tglow*uTGlow*vec3(.6,.75,1.);
  col += (hash(vUv*vec2(1931.,1087.)+fract(uTime*7.31)*91.)-.5)*uGrain;
  col = mix(col, vec3(1.), uFlash);
  col *= 1.-uFade;
  o = vec4(col,1.);
}`,
};

function prog(fs) {
  const p = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, fs]]) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) + '\n' + src);
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  const u = {}; const n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
  for (let i = 0; i < n; i++) { const a = gl.getActiveUniform(p, i); u[a.name] = gl.getUniformLocation(p, a.name); }
  return { p, u };
}
const P = Object.fromEntries(Object.entries(FS).map(([k, v]) => [k, prog(v)]));

function tex(mips = false) {
  const t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, mips ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  return t;
}
function target(mips = false) {
  const t = tex(mips);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, W, H, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
  const f = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, f);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
  return { t, f };
}
const RT = { a: target(), b: target(), s: target(true) };
const TX = { foot: tex(), foot2: tex(), text: tex(true) };
gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);

function draw(pr, fbo, uniforms, textures = {}) {
  gl.bindFramebuffer(gl.FRAMEBUFFER, fbo); gl.viewport(0, 0, W, H);
  gl.useProgram(pr.p);
  let unit = 0;
  for (const [name, t] of Object.entries(textures)) {
    gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t); gl.uniform1i(pr.u[name], unit++);
  }
  for (const [name, v] of Object.entries(uniforms)) {
    const loc = pr.u[name]; if (!loc) continue;
    if (name === 'uType') gl.uniform1i(loc, v);
    else if (Array.isArray(v)) gl.uniform2f(loc, v[0], v[1]);
    else gl.uniform1f(loc, v);
  }
  gl.drawArrays(gl.TRIANGLES, 0, 3);
}

// ---------------------------------------------------------------- assets
const imgCache = new Map();
function img(url) {
  if (!imgCache.has(url)) {
    const im = new Image(); im.src = url;
    imgCache.set(url, im.decode().then(() => im));
    if (imgCache.size > 40) imgCache.delete(imgCache.keys().next().value);
  }
  return imgCache.get(url);
}
const FRAMES = 120;   // use the first 4 s of each recording; a shot that runs past it holds the last frame
// Where the robot sits in each recording (x, y from the top-left), so zooms push in toward it.
const FOCUS = { 'adhesive-dispensing': [0.45, 0.45], 'arc-welding': [0.33, 0.45], palletizing: [0.47, 0.42], 'robot-drawing': [0.42, 0.42],
  'spray-painting': [0.6, 0.4], 'machine-tending': [0.58, 0.45], 'robot-milling': [0.5, 0.45], 'hole-drilling': [0.52, 0.48], 'bin-picking': [0.38, 0.52], 'two-robot-sync': [0.47, 0.48] };
// Vertical cut: portrait recordings are mostly framed by the pages themselves. VZOOM pushes in on small subjects.
// VCROP demos have no usable portrait recording (the page's camera frames an empty view in a tall window),
// so their landscape footage is cropped to the robot.
const FOCUS_V = { 'arc-welding': [0.5, 0.42], 'robot-milling': [0.5, 0.45], 'adhesive-dispensing': [0.48, 0.42] };
const VZOOM = { 'arc-welding': 1.2, 'robot-milling': 1.15, 'machine-tending': 1.1 };
const VCROP = new Set(['adhesive-dispensing']);
const footUrl = (demo, f) => `build/${VERT && !VCROP.has(demo) ? 'footage-v' : 'footage'}/${demo}/f${String(Math.max(0, Math.min(FRAMES - 1, Math.round(f)))).padStart(5, '0')}.jpg`;
let LOGO, ACCEL;

// ---------------------------------------------------------------- easing & text helpers
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const seg = (t, a, b) => clamp((t - a) / (b - a));
const eo = (p) => 1 - Math.pow(1 - clamp(p), 3);
const smoother = (p) => { p = clamp(p); return p * p * p * (p * (p * 6 - 15) + 10); };
const pulse = (t, at, k = 10) => (t >= at ? Math.exp(-(t - at) * k) : 0);

function text(s, x, y, o = {}) {
  let { size = 48, weight = 600, color = INK, align = 'center', alpha = 1, blur = 0, ls = -0.02, family = 'Inter', base = 'alphabetic', max = W - 120 } = o;
  if (alpha <= 0.002) return;
  ctx.save();
  ctx.font = `${weight} ${size}px ${family}`; ctx.letterSpacing = `${(ls * size).toFixed(1)}px`;
  const w0 = ctx.measureText(s).width;
  if (w0 > max) size *= max / w0;
  ctx.globalAlpha = alpha;
  ctx.filter = blur > 0.3 ? `blur(${blur.toFixed(1)}px)` : 'none';
  ctx.font = `${weight} ${size}px ${family}`;
  ctx.letterSpacing = `${(ls * size).toFixed(1)}px`;
  ctx.textAlign = align; ctx.textBaseline = base;
  ctx.fillStyle = color;
  ctx.fillText(s, x, y);
  ctx.restore();
}
// Blur-in reveal used for most lines: p in [0,1] in, q in [0,1] out.
function reveal(s, x, y, p, q = 0, o = {}) {
  const a = eo(p) * (1 - eo(q));
  text(s, x, y + (1 - eo(p)) * 26 - eo(q) * 14, { ...o, alpha: a * (o.alpha ?? 1), blur: (1 - eo(p)) * 22 + eo(q) * 16, ls: (o.ls ?? -0.02) + (1 - eo(p)) * 0.06 });
}
// Several centered (or left-aligned) lines, each revealed a little after the one above.
function lines(arr, x, y, lh, t, a, b, q, o = {}) {
  arr.forEach((ln, i) => reveal(ln, x, y + i * lh, seg(t, a + i * 0.12, b + i * 0.12), q, o));
}
// Rich line: [[text, color], ...] centered as one line.
function rich(parts, cx, y, p, q, o = {}) {
  const { size = 64, weight = 650 } = o;
  ctx.font = `${weight} ${size}px Inter`; ctx.letterSpacing = `${(-0.025 * size).toFixed(1)}px`;
  const widths = parts.map(([s]) => ctx.measureText(s).width);
  let x = cx - widths.reduce((a, b) => a + b, 0) / 2;
  parts.forEach(([s, c], i) => { reveal(s, x, y, p, q, { ...o, align: 'left', color: c, ls: -0.025 }); x += widths[i]; });
}
function scrim(kind, a) {
  ctx.save();
  let g;
  if (kind === 'bottom') { g = ctx.createLinearGradient(0, H, 0, H * 0.45); g.addColorStop(0, `rgba(4,6,10,${0.86 * a})`); g.addColorStop(1, 'rgba(4,6,10,0)'); }
  else { g = ctx.createRadialGradient(W / 2, H / 2, 60, W / 2, H / 2, Math.max(W, H) * 0.55); g.addColorStop(0, `rgba(4,6,10,${0.7 * a})`); g.addColorStop(1, `rgba(4,6,10,${0.12 * a})`); }
  ctx.fillStyle = g; ctx.fillRect(0, 0, W, H); ctx.restore();
}

// The vegam mark: a trajectory from a ring (start) to a dot (end). SVG units, from vegam-logo-mark.
function bez(p0, p1, p2, p3, n) { const out = []; for (let i = 0; i <= n; i++) { const t = i / n, u = 1 - t; out.push([u*u*u*p0[0] + 3*u*u*t*p1[0] + 3*u*t*t*p2[0] + t*t*t*p3[0], u*u*u*p0[1] + 3*u*u*t*p1[1] + 3*u*t*t*p2[1] + t*t*t*p3[1]]); } return out; }
const MARK = (() => {
  const pts = [...bez([19.54, 22.97], [22.76, 33.98], [25.5, 46], [32, 46], 120), ...bez([32, 46], [39.5, 46], [42, 30], [46, 18], 120).slice(1)];
  const cum = [0]; for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]));
  return { pts, cum, len: cum[cum.length - 1] };
})();
function drawMark(cx, cy, sc, prog, o = {}) {
  const X = (p) => cx + (p[0] - 32) * sc, Y = (p) => cy + (p[1] - 30) * sc;
  const { alpha = 1, color = BLUE } = o;
  ctx.save(); ctx.globalAlpha = alpha; ctx.lineCap = 'round';
  // ring at the start
  const ringP = eo(seg(prog, 0, 0.06));
  if (ringP > 0) { ctx.strokeStyle = color; ctx.lineWidth = 3.6 * sc * 0.75; ctx.beginPath(); ctx.arc(X([18, 18]), Y([18, 18]), 5.5 * sc * ringP, 0, Math.PI * 2); ctx.stroke(); }
  // the curve up to prog
  const L = MARK.len * clamp(prog);
  ctx.strokeStyle = color; ctx.lineWidth = 7.5 * sc * 0.75; ctx.lineCap = 'butt';
  ctx.shadowColor = color; ctx.shadowBlur = 18;
  ctx.beginPath(); let head = MARK.pts[0];
  for (let i = 0; i < MARK.pts.length; i++) {
    if (MARK.cum[i] > L) { const a = MARK.pts[i - 1], b = MARK.pts[i], f = (L - MARK.cum[i - 1]) / (MARK.cum[i] - MARK.cum[i - 1]); head = [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]; ctx.lineTo(X(head), Y(head)); break; }
    head = MARK.pts[i]; i === 0 ? ctx.moveTo(X(head), Y(head)) : ctx.lineTo(X(head), Y(head));
  }
  if (L > 0) ctx.stroke();
  // moving point
  if (prog > 0 && prog < 1) { ctx.fillStyle = '#fff'; ctx.shadowColor = '#fff'; ctx.shadowBlur = 24; ctx.beginPath(); ctx.arc(X(head), Y(head), 5 * sc * 0.45, 0, Math.PI * 2); ctx.fill(); }
  // dot at the end
  const dotP = o.dot ?? 0;
  if (dotP > 0) {
    ctx.shadowColor = color; ctx.shadowBlur = 20; ctx.fillStyle = color;
    ctx.beginPath(); ctx.arc(X([46, 18]), Y([46, 18]), 6.4 * sc * eo(dotP * 1.4), 0, Math.PI * 2); ctx.fill();
    const rp = clamp(dotP); ctx.globalAlpha = alpha * (1 - rp) * 0.8; ctx.lineWidth = 3; ctx.strokeStyle = color; ctx.shadowBlur = 0;
    ctx.beginPath(); ctx.arc(X([46, 18]), Y([46, 18]), 6.4 * sc + rp * 220, 0, Math.PI * 2); ctx.stroke();
  }
  ctx.restore();
}
function logo(cx, cy, w, a, blur = 0) {
  if (a <= 0.002) return;
  const h = w * 40.76 / 174.37;
  ctx.save(); ctx.globalAlpha = a; ctx.filter = blur > 0.3 ? `blur(${blur.toFixed(1)}px)` : 'none';
  ctx.drawImage(LOGO, cx - w / 2, cy - h / 2, w, h); ctx.restore();
}

// ---------------------------------------------------------------- layout
// Positions and sizes for the two formats. Text is about 20% larger than the first cut's; the vertical cut
// breaks long lines in two and keeps titles in the lower part of the frame, under the robot.
const L = VERT ? {
  open: { mark: [540, 760, 13], y: 1300, lh: 88, size: 76, a: ['A path tells your', 'robot where to go.'], b: [[['vegam', BLUE], [' tells it', INK]], [['how fast.', INK]]] },
  title: { logo: [540, 820, 880], y: 1010, lh: 70, size: 56, sub: ['Time-optimal path', 'parameterization for robots.'] },
  word: { y: 1060, size: 190 },
  feat: { x: 80, bar: 1336, eyebrow: 1388, title: 1530, size: 132, l1: 1608, l2: 1666, sub: 46, split: true },
  plot: { title: 330, tsize: 100, sub: [410, 464], ssize: 44, subl: ['Add a jerk limit and acceleration', 'steps become smooth ramps.'],
          box: [90, 990, 640, 1240], axis: 26, legend: [[90, 1350], [90, 1416]], lsize: 38 },
  speed: { big: 900, bsize: 240, sub: ['median compute time', 'for a UR5e move'], suby: 1010, slh: 66, ssize: 54,
           blue: ['Fastest of four TOPP-RA engines', 'at every grid size tested.'], bluey: 1200, blh: 58, blsize: 44,
           foot: ['vegam v0.0.4 benchmark on an Apple M4 Max:', '3 blended UR5e moves, 41 waypoints, 321 grid points,',
                  'constant-acceleration output, median of 60 runs,', 'vs TOPPRA Python and two TOPPRA C++ builds.'], footy: 1640, flh: 38, fsize: 27 },
  mont: { y: 1650, lh: 72, a: ['C++17  ·  Python  ·  Rust', 'WebAssembly  ·  ROS 2'], asize: 52, b: ['Open source. Every feature', 'free for commercial use.'], bsize: 58 },
  end: { logo: [540, 640, 860], tag: 850, tsize: 76, box: [540 - 410, 950, 820, 200], cmd: [1030, 1112], csize: 52, cx: -360, ctx: -312,
         url: 1320, usize: 84, lic: ['MIT or Apache-2.0', 'github.com/hashb/vegam'], licy: 1410, licl: 52, lsize: 38 },
} : {
  open: { mark: [960, 430, 12.5], y: 885, lh: 0, size: 72, a: ['A path tells your robot where to go.'], b: [[['vegam', BLUE], [' tells it how fast.', INK]]] },
  title: { logo: [960, 455, 980], y: 675, lh: 0, size: 54, sub: ['Time-optimal path parameterization for robots.'] },
  word: { y: 615, size: 270 },
  feat: { x: 120, bar: 700, eyebrow: 754, title: 880, size: 124, l1: 950, l2: 1004, sub: 41 },
  plot: { title: 190, tsize: 104, sub: [262], ssize: 41, subl: ['Add a jerk limit and acceleration steps become smooth ramps.'],
          box: [250, 1670, 350, 850], axis: 24, legend: [[250, 945], [900, 945]], lsize: 32 },
  speed: { big: 545, bsize: 290, sub: ['median compute time for a UR5e move'], suby: 650, slh: 0, ssize: 52,
           blue: ['Fastest of four TOPP-RA engines at every grid size tested.'], bluey: 730, blh: 0, blsize: 44,
           foot: ['vegam v0.0.4 benchmark on an Apple M4 Max: 3 blended UR5e moves, 41 waypoints, 321 grid points,',
                  'constant-acceleration output, median of 60 runs, vs TOPPRA Python and two TOPPRA C++ builds.'], footy: 975, flh: 36, fsize: 24 },
  mont: { y: 960, lh: 0, a: ['C++17  ·  Python  ·  Rust  ·  WebAssembly  ·  ROS 2'], asize: 48, b: ['Open source. Every feature free for commercial use.'], bsize: 54 },
  end: { logo: [960, 330, 840], tag: 515, tsize: 70, box: [960 - 380, 585, 760, 175], cmd: [655, 725], csize: 46, cx: -335, ctx: -290,
         url: 868, usize: 62, lic: ['MIT or Apache-2.0   ·   github.com/hashb/vegam'], licy: 928, licl: 0, lsize: 30 },
};

// ---------------------------------------------------------------- timeline
// Each shot: footage (demo, start frame) or the procedural background, an optional enter transition, and a text layer.
// Times are timeline seconds (100 BPM); see K.
const B = BEAT;
const SHOTS = [];
function shot(t0, t1, o) { SHOTS.push({ t0, t1, ...o }); }

// 1. Open (bars 1-2): the vegam mark is drawn as a trajectory on the shader background.
shot(0, 4.8, {
  bg: { amt: (t) => eo(seg(t, 0, 1.8)), grid: (t) => eo(seg(t, 0.4, 2.4)), speed: 0.25 },
  text(t) {
    const o = L.open;
    const pr = smoother(seg(t, 0.5, 3.7));
    drawMark(o.mark[0], o.mark[1], o.mark[2], pr, { dot: seg(t, 3.7, 4.5), alpha: 1 - eo(seg(t, 4.55, 4.8)) });
    lines(o.a, W / 2, o.y, o.lh, t, 0.45, 1.15, seg(t, 2.25, 2.55), { size: o.size, weight: 650 });
    o.b.forEach((parts, i) => rich(parts, W / 2, o.y + i * o.lh, seg(t, 2.65 + 0.12 * i, 3.3 + 0.12 * i), seg(t, 4.45, 4.75), { size: o.size, weight: 650 }));
  },
  post: { tglow: 0.38 },
});
// 2. Title (bar 3) on the bonding cell, through an iris.
shot(4.8, 7.2, {
  demo: 'adhesive-dispensing', start: 5, zoom: [1.02, 1.12], expo: 0.62,
  enter: { type: 4, dur: 0.7 },
  text(t) {
    const o = L.title;
    scrim('center', eo(seg(t, 0.2, 0.8)));
    logo(o.logo[0], o.logo[1], o.logo[2], eo(seg(t, 0.3, 0.85)), (1 - eo(seg(t, 0.3, 0.85))) * 30);
    lines(o.sub, W / 2, o.y, o.lh, t, 0.7, 1.25, seg(t, 2.2, 2.4), { size: o.size, weight: 500, color: DIM });
  },
  post: { tglow: 0.55, tg: (t) => 1.2 * pulse(t, 0.3, 8) },
});
// 3. Fast. Smooth. Extensible. (drop, one word per beat)
[['Fast.', 'arc-welding', 30], ['Smooth.', 'robot-drawing', 40], ['Extensible.', 'two-robot-sync', 30]].forEach(([w, demo, st], i) => {
  const t0 = 7.2 + i * B, t1 = i < 2 ? t0 + B : 9.6;
  shot(t0, t1, {
    demo, start: st, zoom: [1.1, 1.18], expo: 0.8,
    enter: { type: 3, dur: 0.14 },
    text(t) {
      scrim('center', 0.8);
      text(w, W / 2, L.word.y, { size: L.word.size, weight: 800, ls: -0.05, max: W - 100, alpha: eo(seg(t, 0, 0.06)), blur: (1 - eo(seg(t, 0, 0.1))) * 18 });
    },
    post: { tglow: 0.7, tg: (t) => 2.2 * pulse(t, 0, 12), flash: (t) => 0.22 * pulse(t, 0, 16) },
  });
});
// 4. Three kinds of limits (bars 5-7), copy from vegam.fyi.
const FEAT = [
  ['01', 'Joint limits', 'Velocity, acceleration and jerk per joint.', 'Slow near fixtures, speed up in open space.', 'hole-drilling', 20, { type: 1, dur: 0.4 }],
  ['02', 'Tool limits', 'Cap tool speed, acceleration and jerk', 'in Cartesian space.', 'spray-painting', 20, { type: 2, dur: 0.6 }],
  ['03', 'Torque limits', 'Torque and torque rate from inverse dynamics,', 'with inertia, gravity and payload.', 'palletizing', 20, { type: 5, dur: 0.36 }],
];
FEAT.forEach(([n, title, l1, l2, demo, st, enter], i) => {
  const t0 = 9.6 + i * BAR;
  shot(t0, t0 + BAR, {
    demo, start: st, zoom: [1.04, 1.12], expo: 0.85, enter,
    text(t) {
      const o = L.feat;
      scrim('bottom', eo(seg(t, 0, 0.4)));
      const out = seg(t, BAR - 0.22, BAR);
      const lw = 100 * eo(seg(t, 0.15, 0.55)) * (1 - eo(out));
      ctx.save(); ctx.fillStyle = BLUE; ctx.shadowColor = BLUE; ctx.shadowBlur = 18; ctx.fillRect(o.x, o.bar, lw, 5); ctx.restore();
      reveal(`${n}  /  ${title.toUpperCase()}`, o.x, o.eyebrow, seg(t, 0.15, 0.5), out, { size: 30, weight: 600, family: 'Mono', align: 'left', color: BLUE, ls: 0.06 });
      reveal(title, o.x - 4, o.title, seg(t, 0.25, 0.65), out, { size: o.size, weight: 750, align: 'left', ls: -0.045, max: W - 2 * o.x });
      reveal(l1, o.x, o.l1, seg(t, 0.4, 0.8), out, { size: o.sub, weight: 500, align: 'left', color: DIM, max: W - 2 * o.x });
      reveal(l2, o.x, o.l2, seg(t, 0.5, 0.9), out, { size: o.sub, weight: 500, align: 'left', color: DIM, max: W - 2 * o.x });
    },
    post: { tglow: 0.35, tg: (t) => 0.8 * pulse(t, 0.25, 9) },
  });
});
// 5. Up to third order (bars 8-9): acceleration with and without a jerk limit, computed by vegam (accel.py).
shot(16.8, 21.6, {
  bg: { amt: () => 0.45, grid: () => 0.7, speed: 0.15 },
  enter: { type: 2, dur: 0.6 },
  text(t) {
    const o = L.plot;
    const out = seg(t, 4.55, 4.8);
    reveal('Up to third order.', W / 2, o.title, seg(t, 0.3, 0.8), out, { size: o.tsize, weight: 750, ls: -0.045 });
    o.subl.forEach((ln, i) => reveal(ln, W / 2, o.sub[i], seg(t, 0.55 + 0.1 * i, 1.0 + 0.1 * i), out, { size: o.ssize, weight: 500, color: DIM }));
    const [x0, x1, y0, y1] = o.box, Tmax = 1.95;
    const ga = eo(seg(t, 0.2, 0.8)) * (1 - eo(out));
    ctx.save(); ctx.globalAlpha = ga * 0.5; ctx.strokeStyle = 'rgba(150,170,210,.35)'; ctx.lineWidth = 1;
    for (let k = 0; k <= 8; k++) { const x = x0 + (x1 - x0) * k / 8; ctx.beginPath(); ctx.moveTo(x, y0); ctx.lineTo(x, y1); ctx.stroke(); }
    for (let k = 0; k <= 6; k++) { const y = y0 + (y1 - y0) * k / 6; ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke(); }
    ctx.globalAlpha = ga; ctx.strokeStyle = 'rgba(200,210,230,.6)'; ctx.beginPath(); ctx.moveTo(x0, (y0 + y1) / 2); ctx.lineTo(x1, (y0 + y1) / 2); ctx.stroke();
    ctx.restore();
    text('JOINT 3 ACCELERATION', x0, y0 - 20, { size: o.axis, weight: 600, family: 'Mono', align: 'left', color: 'rgba(200,210,230,.75)', alpha: ga, ls: 0.06 });
    text('TIME', x1, y1 + 38, { size: o.axis, weight: 600, family: 'Mono', align: 'right', color: 'rgba(200,210,230,.75)', alpha: ga, ls: 0.06 });
    const amax = 5.6;
    const line = (key, color, width, p, glow) => {
      const d = ACCEL[key], n = d.qdd.length, upto = Math.floor(n * clamp(p));
      if (upto < 2) return;
      const X = (k) => x0 + (x1 - x0) * (d.T * k / (n - 1)) / Tmax, Y = (k) => (y0 + y1) / 2 - (y1 - y0) / 2 * d.qdd[k] / amax;
      ctx.save(); ctx.globalAlpha = 1 - eo(out); ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = 'round';
      ctx.shadowColor = color; ctx.shadowBlur = glow;
      ctx.beginPath();
      for (let k = 0; k < upto; k++) k ? ctx.lineTo(X(k), Y(k)) : ctx.moveTo(X(k), Y(k));
      ctx.stroke();
      if (p < 1) { ctx.fillStyle = '#fff'; ctx.shadowColor = color; ctx.shadowBlur = 30; ctx.beginPath(); ctx.arc(X(upto - 1), Y(upto - 1), width * 1.6, 0, 7); ctx.fill(); }
      ctx.restore();
    };
    line('toppra', 'rgba(232,135,95,.85)', 3.5, smoother(seg(t, 0.8, 2.2)), 10);
    line('toppra3', BLUE, 6, smoother(seg(t, 2.0, 3.6)), 26);
    const la = eo(seg(t, 0.9, 1.3)) * (1 - eo(out)), lb = eo(seg(t, 2.1, 2.5)) * (1 - eo(out));
    const [pa, pb] = o.legend;
    ctx.save(); ctx.globalAlpha = la; ctx.fillStyle = ORANGE; ctx.fillRect(pa[0], pa[1] - 12, 40, 5); ctx.restore();
    text('Velocity and acceleration limits', pa[0] + 56, pa[1], { size: o.lsize, weight: 500, align: 'left', color: DIM, alpha: la });
    ctx.save(); ctx.globalAlpha = lb; ctx.fillStyle = BLUE; ctx.fillRect(pb[0], pb[1] - 12, 40, 5); ctx.restore();
    text('Plus a jerk limit', pb[0] + 56, pb[1], { size: o.lsize, weight: 500, align: 'left', color: INK, alpha: lb });
  },
  post: { tglow: 0.8 },
});
// 6. Speed (bar 10, breakdown): numbers from benchmarks/ur5e in this repository.
shot(21.6, 24.0, {
  bg: { amt: () => 0.7, grid: () => 1, speed: (t) => 0.4 + 2.5 * t * t / 5.76 },
  enter: { type: 1, dur: 0.4 },
  text(t) {
    const o = L.speed;
    const out = seg(t, 2.25, 2.4);
    text('0.24 ms', W / 2, o.big, { size: o.bsize, weight: 800, ls: -0.05, max: W - 100, alpha: eo(seg(t, 0.12, 0.27)) * (1 - out), blur: (1 - eo(seg(t, 0.12, 0.32))) * 20 });
    lines(o.sub, W / 2, o.suby, o.slh, t, 0.35, 0.75, out, { size: o.ssize, weight: 500, color: DIM });
    lines(o.blue, W / 2, o.bluey, o.blh, t, 0.6, 1.0, out, { size: o.blsize, weight: 600, color: BLUE });
    lines(o.foot, W / 2, o.footy, o.flh, t, 0.8, 1.15, out, { size: o.fsize, weight: 500, color: 'rgba(214,219,229,.85)', ls: 0 });
  },
  post: { tglow: 0.6, tg: (t) => 2 * pulse(t, 0.12, 7) + 0.6 * seg(t, 1.9, 2.4) },
});
// 7. Montage (bars 11-12, second drop): one cell per beat.
const MONT = [['robot-milling', 30, 1], ['bin-picking', 30, 3], ['machine-tending', 30, 5], ['two-robot-sync', 70, 3],
  ['arc-welding', 80, 1], ['adhesive-dispensing', 70, 5], ['robot-drawing', 90, 3], ['palletizing', 80, 1]];
MONT.forEach(([demo, st, type], i) => {
  const t0 = 24.0 + i * B;
  shot(t0, t0 + B, {
    demo, start: st, zoom: [1.12, 1.2], expo: 0.95, enter: { type: i === 0 ? 3 : type, dur: i === 0 ? 0.2 : 0.16 },
    text(t, T) {
      const o = L.mont;
      const first = T < 26.4;
      const tt = first ? T - 24.0 : T - 26.4;
      scrim('bottom', 0.85);
      if (first) lines(o.a, W / 2, o.y, o.lh, tt, 0.08, 0.45, seg(tt, 2.22, 2.4), { size: o.asize, weight: 600, family: 'Mono', ls: 0 });
      else lines(o.b, W / 2, o.y, o.lh, tt, 0.08, 0.45, seg(tt, 2.25, 2.4), { size: o.bsize, weight: 650 });
    },
    post: { tglow: 0.3, tg: (t) => 0.9 * pulse(t, 0, 14), flash: (t) => 0.12 * pulse(t, 0, 18) },
    beatZoom: true,
  });
});
// 8. End card (bars 13-14).
shot(28.8, TOTAL, {
  bg: { amt: (t) => 0.9 - 0.4 * seg(t, 3, 4.8), grid: () => 0.8, speed: 0.2 },
  enter: { type: 4, dur: 0.5 },
  text(t) {
    const o = L.end;
    logo(o.logo[0], o.logo[1], o.logo[2], eo(seg(t, 0.2, 0.75)), (1 - eo(seg(t, 0.2, 0.75))) * 26);
    reveal('Move fast and build things.', W / 2, o.tag, seg(t, 0.5, 1.0), 0, { size: o.tsize, weight: 650 });
    const ca = eo(seg(t, 1.0, 1.4));
    const [bx, by, bw, bh] = o.box;
    ctx.save(); ctx.globalAlpha = ca * 0.9; ctx.fillStyle = 'rgba(20,24,34,.85)'; ctx.strokeStyle = 'rgba(127,176,255,.35)'; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.roundRect(bx, by, bw, bh, 20); ctx.fill(); ctx.stroke(); ctx.restore();
    const typed = (str, a) => str.slice(0, Math.max(0, Math.floor((t - a) / 0.03)));
    const cmd = (str, y, a) => {
      text('$', W / 2 + o.cx, y, { size: o.csize, weight: 600, family: 'Mono', align: 'left', color: BLUE, alpha: ca, ls: 0 });
      text(typed(str, a), W / 2 + o.ctx, y, { size: o.csize, weight: 400, family: 'Mono', align: 'left', alpha: ca, ls: 0 });
    };
    cmd('pip install pyvegam', o.cmd[0], 1.15);
    cmd('cargo add vegam', o.cmd[1], 1.75);
    reveal('vegam.fyi', W / 2, o.url, seg(t, 2.2, 2.7), 0, { size: o.usize, weight: 700, color: BLUE });
    lines(o.lic, W / 2, o.licy, o.licl, t, 2.5, 3.0, 0, { size: o.lsize, weight: 500, color: DIM, ls: 0 });
  },
  post: { tglow: 0.6, fade: (t) => seg(t, 4.1, 4.8) },
});

// global beat accents in the drops (bars 4-8 and 11-12)
const inDrop = (T) => (T >= 7.2 && T < 19.2) || (T >= 24.0 && T < 28.8);
const beatPulse = (T) => (inDrop(T) ? Math.exp(-((T % BEAT)) * 9) : 0);

// ---------------------------------------------------------------- frame
const val = (v, t, d) => (typeof v === 'function' ? v(t) : v ?? d);

async function renderShot(s, T, rt, tex) {
  const t = T - s.t0;                    // timeline seconds into the shot
  if (s.bg) {
    draw(P.bg, rt.f, { uTime: T, uAmt: val(s.bg.amt, t, 1), uGrid: val(s.bg.grid, t, 1), uSpeed: val(s.bg.speed, t, 0.3) });
  } else {
    const im = await img(footUrl(s.demo, s.start + t * K * FPS));   // footage at its real speed
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, im);
    const span = s.t1 - s.t0;
    let z = s.zoom[0] + (s.zoom[1] - s.zoom[0]) * (t / span);
    if (s.beatZoom || inDrop(T)) z *= 1 + 0.018 * beatPulse(T);
    const crop = VERT && VCROP.has(s.demo);
    if (VERT) z *= VZOOM[s.demo] ?? 1;
    const sx = crop ? (W / H) / (16 / 9) : 1;
    const f = (VERT ? FOCUS_V : FOCUS)[s.demo] || [0.5, 0.5], mp = (1 - 1 / z) / 2, mpx = (1 - sx / z) / 2;
    const pan = [clamp(f[0] - 0.5, -mpx, mpx), clamp(0.5 - f[1], -mp, mp)];
    draw(P.clip, rt.f, { uZoom: z, uPan: pan, uExpo: s.expo ?? 1, uSat: 1.08, uSx: sx }, { uTex: tex });
  }
}

window.renderFrame = async (i) => {
  const T = i / FPS / K;                 // timeline seconds
  const k = SHOTS.findIndex((s) => T >= s.t0 && T < s.t1 + 1e-9);
  const s = SHOTS[k < 0 ? SHOTS.length - 1 : k];
  const t = T - s.t0;
  const enter = s.enter && k > 0 && t < s.enter.dur ? s.enter : null;
  if (enter) {
    await renderShot(SHOTS[k - 1], T, RT.a, TX.foot2);
    await renderShot(s, T, RT.b, TX.foot);
    draw(P.trans, RT.s.f, { uType: enter.type, uP: t / enter.dur, uTime: T, uSeed: k * 3.17 }, { uA: RT.a.t, uB: RT.b.t });
  } else {
    await renderShot(s, T, RT.a, TX.foot);
    draw(P.trans, RT.s.f, { uType: 0, uP: 0, uTime: T, uSeed: 0 }, { uA: RT.a.t, uB: RT.b.t });
  }
  gl.bindTexture(gl.TEXTURE_2D, RT.s.t); gl.generateMipmap(gl.TEXTURE_2D);
  // text layer
  ctx.clearRect(0, 0, W, H);
  s.text?.(t, T);
  gl.bindTexture(gl.TEXTURE_2D, TX.text);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, tc);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
  gl.generateMipmap(gl.TEXTURE_2D);
  const po = s.post || {};
  const bp = beatPulse(T);
  draw(P.post, null, {
    uCA: 0.4 + 1.1 * bp + (enter ? 1.8 * Math.sin(Math.PI * t / enter.dur) : 0),
    uBloom: 0.45 + 0.35 * bp, uGrain: 0.045, uVig: 0.3,
    uFlash: val(po.flash, t, 0), uFade: Math.max(val(po.fade, t, 0), 1 - clamp(T / 0.35)),
    uTime: T, uTG: val(po.tg, t, 0), uTGlow: val(po.tglow, t, 0.5),
  }, { uS: RT.s.t, uT: TX.text });
  gl.finish();
  return true;
};

window.TOTAL_FRAMES = Math.round(TOTAL * K * FPS);
window.SIZE = [W, H];
window.ready = (async () => {
  await document.fonts.load('700 40px Inter'); await document.fonts.load('400 40px Mono'); await document.fonts.load('600 40px Mono');
  for (const w of [400, 500, 600, 700, 800]) await document.fonts.load(`${w} 40px Inter`);
  LOGO = await img('../assets/brand/vegam-logo-dark.svg');
  ACCEL = await (await fetch('accel.json')).json();
  return true;
})();

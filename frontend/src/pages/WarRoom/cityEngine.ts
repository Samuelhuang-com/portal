/**
 * 戰情 KPI「巡檢城市」— WebGL2 場景（2026-12-23；不依賴 React，也不需要額外套件）
 *
 * 桌上模型風格：格子紙上長出建築，斜射日光＋柔和陰影＋淺景深。
 *   資料：建築樓層＝點位數（紅＝異常，疊在上層並有警示燈；橘＝未填；藍＝今日待巡檢）；公園＝全部正常；斜線空地＝無紀錄
 *   裝飾（不代表資料）：車輛、樹木、屋頂設備、安全帽、鉛筆
 * 使用端：InspectionCityTab.tsx。建立失敗（瀏覽器不支援）會丟例外，由使用端改用 SVG 版。
 */

export interface CityCell {
  key: string
  mi: number
  di: number
  state: 'none' | 'ok' | 'issue'
  abnormal: number
  count: number
  /** 未填或待巡檢的顏色 */
  openColor: string
  /** 當天在工作日誌有紀錄的人數（畫成人偶） */
  people: number
}
export interface CityScene { modules: string[]; days: string[]; baseDay: number; cells: CityCell[] }
export interface CityEngine {
  setScene(s: CityScene): void
  resetView(): void
  destroy(): void
}

const CELL = 1.2             // 一格的邊長
const FOOT = 0.86            // 建築占地
const LABEL_W = 2.2          // 左側模組名稱欄寬
const HEAD_H = 0.72          // 前緣日期列深度
const MAX_H = 2.7
const MAX_FLOORS = 22
const FOV = (27 * Math.PI) / 180
const RED = '#e5432f'
const MAX_FIGURES = 4

/** 一層樓代表幾個點位（件數多時合併，避免樓層細到看不見） */
export const pointsPerFloor = (max: number) => Math.max(1, Math.ceil(max / MAX_FLOORS))

type V3 = [number, number, number]
const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
const norm = (a: V3): V3 => { const l = Math.hypot(...a) || 1; return [a[0] / l, a[1] / l, a[2] / l] }
const clamp = (v: number, a: number, b: number) => Math.max(a, Math.min(b, v))
const ease = (t: number) => { const x = clamp(t, 0, 1); return x * x * x * (x * (x * 6 - 15) + 10) }
const rgb = (hex: string): V3 => { const n = parseInt(hex.slice(1), 16); return [(n >> 16) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255] }
const rnd = (n: number) => { const x = Math.sin(n * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x) }

function mul(a: Float32Array, b: Float32Array) {
  const o = new Float32Array(16)
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3]
  }
  return o
}
const viewMat = (e: V3, r: V3, u: V3, f: V3) => new Float32Array([
  r[0], u[0], -f[0], 0, r[1], u[1], -f[1], 0, r[2], u[2], -f[2], 0, -dot(r, e), -dot(u, e), dot(f, e), 1])

// ── 著色器 ────────────────────────────────────────────────────────────────
const HEAD = `#version 300 es
precision highp float; precision highp sampler2DShadow;
`
const VS = `${HEAD}
layout(location=0) in vec3 aP; layout(location=1) in vec3 aN;
layout(location=2) in vec3 iPos; layout(location=3) in vec3 iScale;
layout(location=4) in vec4 iCol; layout(location=5) in vec4 iM;
uniform mat4 uVP;
out vec3 vP, vN, vL, vLN; flat out vec3 vS, vC; flat out vec4 vM;
void main(){
  float c = cos(iCol.w), s = sin(iCol.w);
  vec3 q = aP * iScale, n = aN / iScale;
  vP = vec3(q.x*c + q.z*s, q.y, q.z*c - q.x*s) + iPos;
  vN = normalize(vec3(n.x*c + n.z*s, n.y, n.z*c - n.x*s));
  vL = aP; vLN = aN; vS = iScale; vC = iCol.rgb; vM = iM;
  gl_Position = uVP * vec4(vP, 1.0);
}`
const FS = `${HEAD}
in vec3 vP, vN, vL, vLN; flat in vec3 vS, vC; flat in vec4 vM;
uniform sampler2D uSheet; uniform sampler2DShadow uShadow;
uniform mat4 uSunVP; uniform vec3 uSun, uCam; uniform vec4 uRect; uniform float uTime, uStorey;
uniform int uBoxN; uniform vec4 uBox[64];
out vec4 o;
vec3 lin(vec3 c){ return pow(c, vec3(2.2)); }
float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float ign(vec2 p){ return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }
float sunlight(vec3 N){
  vec4 h = uSunVP * vec4(vP + N * 0.035, 1.0); vec3 s = h.xyz * 0.5 + 0.5;
  float a = ign(gl_FragCoord.xy) * 6.2832, t = 0.0;
  for (int i = 0; i < 12; i++) {
    float r = sqrt((float(i) + 0.5) / 12.0) * 0.0021, k = a + float(i) * 2.39996;
    t += texture(uShadow, vec3(s.xy + vec2(cos(k), sin(k)) * r, s.z - 0.0012));
  }
  return t / 12.0;
}
void main(){
  vec3 N = normalize(vN), Vd = normalize(uCam - vP);
  int kind = int(vM.x + 0.5);
  vec3 base = lin(vC), glow = vec3(0.0); float ao = 1.0, gloss = 0.12;
  vec2 suv = (vP.xz - uRect.xy) / uRect.zw;
  if (kind == 1 && vLN.y > 0.5) {
    base = lin(texture(uSheet, suv).rgb);
    float e = max(abs(vL.x), abs(vL.z)); base *= mix(1.0, 0.72, smoothstep(0.462, 0.474, e));   // 女兒牆
    base *= 1.0 + 0.25 * vM.w;
  } else if (kind == 1) {
    float y = vL.y * vS.y, along = (abs(vLN.x) > 0.5 ? vL.z : vL.x) + 0.5;
    float fl = y / uStorey, id = floor(fl + 0.001); bool bad = y > vM.y;
    base = bad ? lin(vec3(0.93, 0.30, 0.21)) : mix(base, vec3(1.0), 0.10);
    vec2 g = vec2(along * 5.0, fl), f = fract(g), w = fwidth(g);
    float cell = floor(g.x);
    float win = smoothstep(0.17 - w.x, 0.17 + w.x, f.x) * (1.0 - smoothstep(0.83 - w.x, 0.83 + w.x, f.x))
              * smoothstep(0.26 - w.y, 0.26 + w.y, f.y) * (1.0 - smoothstep(0.80 - w.y, 0.80 + w.y, f.y));
    win = mix(win, 0.36, smoothstep(0.35, 0.8, max(w.x, w.y)));
    float r = hash(vec2(cell + id * 7.0, vM.z + vLN.x * 3.0 + vLN.z * 5.0));
    vec3 R = reflect(-Vd, N);
    vec3 glass = mix(vec3(0.05, 0.10, 0.17), vec3(0.42, 0.62, 0.85), 0.25 + 0.5 * clamp(R.y + 0.35, 0.0, 1.0));
    float on = step(0.60, fract(r + floor(uTime * 0.12 + r * 9.0) * 0.37));      // 零星亮燈，緩慢變換
    if (bad) { glass = vec3(0.30, 0.03, 0.02); glow = vec3(1.7, 0.50, 0.22) * win * (0.40 + 0.60 * (0.5 + 0.5 * sin(uTime * 3.2 + vM.z))); }
    else glow = vec3(1.25, 0.86, 0.40) * win * on * 0.75;
    base = mix(base * (1.0 - 0.20 * smoothstep(0.90, 0.97, f.y)), glass, win);
    gloss = mix(0.08, 0.7, win);
    ao = 0.62 + 0.38 * smoothstep(0.0, 0.38, y);
    base *= 1.0 + 0.30 * vM.w;
  } else if (kind == 2) {
    if (vLN.y > 0.5) {
      base = lin(texture(uSheet, suv).rgb) * 0.74; gloss = 0.03;
      for (int i = 0; i < uBoxN; i++) {                                            // 建築周圍的接觸陰影
        vec2 d = max(abs(vP.xz - uBox[i].xy) - uBox[i].z, 0.0);
        ao *= 1.0 - 0.42 * clamp(uBox[i].w * 1.6, 0.0, 1.0) * exp(-length(d) * 9.0);
      }
    }
  } else if (kind == 3) {                                                          // 工程切割墊
    vec2 g = vP.xz / 0.6, w = fwidth(g), f = abs(fract(g - 0.5) - 0.5) / w;
    vec2 g5 = vP.xz / 3.0, w5 = fwidth(g5), f5 = abs(fract(g5 - 0.5) - 0.5) / w5;
    float fade = exp(-length(vP.xz) * 0.055);
    float l = (1.0 - min(min(f.x, f.y), 1.0)) * 0.07 + (1.0 - min(min(f5.x, f5.y), 1.0)) * 0.20;
    base = mix(lin(vec3(0.125, 0.335, 0.420)), lin(vec3(0.60, 0.84, 0.88)), l * fade) * (0.94 + 0.10 * hash(floor(vP.xz * 60.0)));
    vec2 d = max(abs(vP.xz - (uRect.xy + uRect.zw * 0.5)) - uRect.zw * 0.5, 0.0);
    ao = 1.0 - 0.45 * exp(-length(d) * 5.0); gloss = 0.05;
  } else if (kind == 4) { gloss = 0.9; }                                           // 塑膠光澤（安全帽、車）
  float ndl = max(dot(N, uSun), 0.0), sh = ndl > 0.0 ? sunlight(N) : 0.0;
  vec3 sky = mix(vec3(0.34, 0.31, 0.30), vec3(0.56, 0.68, 0.86), N.y * 0.5 + 0.5);
  vec3 col = base * (sky * ao * 0.92 + vec3(2.35, 2.05, 1.62) * ndl * sh);
  float sp = pow(max(dot(N, normalize(uSun + Vd)), 0.0), 60.0);
  col += gloss * (vec3(1.6, 1.45, 1.2) * sp * sh + 0.16 * pow(1.0 - max(dot(N, Vd), 0.0), 4.0) * vec3(0.7, 0.85, 1.0));
  col += glow + (kind == 0 || kind == 4 ? base * vM.w : vec3(0.0));
  col = col * (1.0 + col * 0.10) / (1.0 + col * 0.42);
  o = vec4(pow(col, vec3(1.0 / 2.2)), 1.0);
}`
const FS_DEPTH = `${HEAD} void main(){}`
const VS_FULL = `${HEAD} void main(){ gl_Position = vec4(vec2((gl_VertexID << 1) & 2, gl_VertexID & 2) * 2.0 - 1.0, 0.0, 1.0); }`
const FS_POST = `${HEAD}
uniform sampler2D uColor, uDepth; uniform vec2 uRes, uNF; uniform float uFocus;
out vec4 o;
float ign(vec2 p){ return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }
float dist(vec2 uv){ float z = texture(uDepth, uv).r * 2.0 - 1.0; return 2.0*uNF.x*uNF.y / (uNF.y + uNF.x - z*(uNF.y - uNF.x)); }
float coc(float z){ return min(uRes.y * 0.030 * max(abs((z - uFocus) / z) - 0.17, 0.0), uRes.y * 0.008); }
void main(){
  vec2 uv = gl_FragCoord.xy / uRes; vec3 c = texture(uColor, uv).rgb;
  float r0 = coc(dist(uv));
  if (r0 > 0.6) {
    vec3 sum = c; float n = 1.0, a = ign(gl_FragCoord.xy) * 6.2832;
    for (int i = 0; i < 14; i++) {
      float r = sqrt((float(i) + 0.5) / 14.0) * r0, k = a + float(i) * 2.39996;
      vec2 q = uv + vec2(cos(k), sin(k)) * r / uRes;
      float w = clamp(coc(dist(q)) - r + 1.0, 0.0, 1.0);
      sum += texture(uColor, q).rgb * w; n += w;
    }
    c = sum / n;
  }
  c = mix(c, c*c*(3.0 - 2.0*c), 0.22);
  c *= 1.0 - 0.24 * smoothstep(0.42, 0.95, length((uv - 0.5) * vec2(1.1, 1.0)));
  o = vec4(c + (ign(gl_FragCoord.xy + 9.0) - 0.5) * 0.012, 1.0);
}`
const VS_HALO = `${HEAD}
uniform mat4 uVP; uniform vec3 uPos, uR, uU; uniform float uSize; out vec2 vQ;
void main(){ vQ = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.0 - 1.0; gl_Position = uVP * vec4(uPos + (uR*vQ.x + uU*vQ.y) * uSize, 1.0); }`
const FS_HALO = `${HEAD} in vec2 vQ; uniform float uA; out vec4 o;
void main(){ float d = max(0.0, 1.0 - length(vQ)); o = vec4(vec3(1.0, 0.30, 0.18) * (d*d*0.75 + pow(d, 8.0)) * uA, 0.0); }`

// ── 基本形狀（位置＋法線）─────────────────────────────────────────────────
function boxMesh() {
  const o: number[] = []
  const q = (n: V3, a: V3, b: V3, c: V3, d: V3) => [a, b, c, a, c, d].forEach(p => o.push(p[0] - 0.5, p[1], p[2] - 0.5, ...n))
  q([-1, 0, 0], [0, 0, 0], [0, 0, 1], [0, 1, 1], [0, 1, 0]); q([1, 0, 0], [1, 0, 0], [1, 0, 1], [1, 1, 1], [1, 1, 0])
  q([0, 0, -1], [0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]); q([0, 0, 1], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1])
  q([0, 1, 0], [0, 1, 0], [1, 1, 0], [1, 1, 1], [0, 1, 1])
  return o
}
function sphereMesh() {
  const o: number[] = [], A = 12, B = 18
  const p = (i: number, j: number): V3 => {
    const t = (i / A) * Math.PI, f = (j / B) * 2 * Math.PI
    return [Math.sin(t) * Math.cos(f), Math.cos(t), Math.sin(t) * Math.sin(f)]
  }
  for (let i = 0; i < A; i++) for (let j = 0; j < B; j++) {
    [p(i, j), p(i, j + 1), p(i + 1, j + 1), p(i, j), p(i + 1, j + 1), p(i + 1, j)]
      .forEach(v => o.push(v[0] / 2, v[1] / 2, v[2] / 2, ...v))
  }
  return o
}
/** 圓柱／圓錐；alongX＝躺平（沿 X 軸） */
function tubeMesh(top: number, sides: number, alongX = false) {
  const o: number[] = []
  const put = (p: V3, n: V3) => (alongX ? o.push(p[1], p[0], p[2], n[1], n[0], n[2]) : o.push(...p, ...n))
  for (let i = 0; i < sides; i++) {
    const a = (i / sides) * 2 * Math.PI, b = ((i + 1) / sides) * 2 * Math.PI
    const pt = (t: number, r: number, y: number): V3 => [Math.cos(t) * r, y, Math.sin(t) * r]
    const nn = (t: number): V3 => norm([Math.cos(t), 0.5 - top, Math.sin(t)])
    ;([[a, 0.5, 0], [b, 0.5, 0], [b, top, 1], [a, 0.5, 0], [b, top, 1], [a, top, 1]] as V3[]).forEach(([t, r, y]) => put(pt(t, r, y), nn(t)))
    put([0, 1, 0], [0, 1, 0]); put(pt(a, top, 1), [0, 1, 0]); put(pt(b, top, 1), [0, 1, 0])
    put([0, 0, 0], [0, -1, 0]); put(pt(a, 0.5, 0), [0, -1, 0]); put(pt(b, 0.5, 0), [0, -1, 0])
  }
  return o
}

type Shape = 'box' | 'ball' | 'tube' | 'cone' | 'hexX' | 'coneX'
const STRIDE = 14

interface Lot extends CityCell {
  x: number; z: number; goal: number; cut: number; seed: number
  h: number; v: number; wait: number; hover: number
}

export function createCityEngine(host: HTMLElement, cb: {
  onHover: (key: string | null) => void
  onPick: (key: string) => void
  onLost: () => void
}): CityEngine {
  const canvas = document.createElement('canvas')
  canvas.style.cssText = 'display:block;width:100%;height:100%;touch-action:pan-y;cursor:grab;outline:none'
  canvas.setAttribute('role', 'img')
  canvas.setAttribute('aria-label', '巡檢城市 3D 圖；可切換「2D 表格」以鍵盤逐格檢視')
  const ctx = canvas.getContext('webgl2', { antialias: false, alpha: false, powerPreference: 'high-performance' })
  if (!ctx) throw new Error('WebGL2 unavailable')
  const gl: WebGL2RenderingContext = ctx

  function program(vs: string, fs: string) {
    const p = gl.createProgram()!
    ;([[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]] as [number, string][]).forEach(([t, src]) => {
      const s = gl.createShader(t)!
      gl.shaderSource(s, src); gl.compileShader(s)
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) || 'shader')
      gl.attachShader(p, s)
    })
    gl.linkProgram(p)
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p) || 'link')
    const cache = new Map<string, WebGLUniformLocation | null>()
    return { p, u: (n: string) => { if (!cache.has(n)) cache.set(n, gl.getUniformLocation(p, n)); return cache.get(n)! } }
  }
  const main = program(VS, FS), depthP = program(VS, FS_DEPTH), post = program(VS_FULL, FS_POST), halo = program(VS_HALO, FS_HALO)
  const emptyVAO = gl.createVertexArray()

  // 每種形狀一組實例緩衝
  const shapes = {} as Record<Shape, { vao: WebGLVertexArrayObject; buf: WebGLBuffer; verts: number; list: number[]; n: number }>
  ;([['box', boxMesh()], ['ball', sphereMesh()], ['tube', tubeMesh(0.5, 16)], ['cone', tubeMesh(0, 10)], ['hexX', tubeMesh(0.5, 6, true)], ['coneX', tubeMesh(0.06, 12, true)]] as [Shape, number[]][])
    .forEach(([k, m]) => {
      const vao = gl.createVertexArray()!, vb = gl.createBuffer(), buf = gl.createBuffer()!
      gl.bindVertexArray(vao)
      gl.bindBuffer(gl.ARRAY_BUFFER, vb); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(m), gl.STATIC_DRAW)
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0)
      gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12)
      gl.bindBuffer(gl.ARRAY_BUFFER, buf)
      ;[[2, 3, 0], [3, 3, 12], [4, 4, 24], [5, 4, 40]].forEach(([loc, n, off]) => {
        gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, n, gl.FLOAT, false, STRIDE * 4, off); gl.vertexAttribDivisor(loc, 1)
      })
      shapes[k] = { vao, buf, verts: m.length / 6, list: [], n: 0 }
    })
  gl.bindVertexArray(null)
  /** kind：0 一般、1 建築、2 格子紙、3 桌墊、4 亮面 */
  const add = (s: Shape, pos: V3, size: V3, col: V3, rot = 0, kind = 0, a = 0, b = 0, e = 0) =>
    shapes[s].list.push(...pos, ...size, ...col, rot, kind, a, b, e)

  // 貼圖與陰影圖
  const sheetCv = document.createElement('canvas')
  const sheetTex = gl.createTexture()
  const SM = 2048
  const shadowTex = gl.createTexture()
  gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, shadowTex)
  gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, SM, SM)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE)
  const shadowFB = gl.createFramebuffer()
  gl.bindFramebuffer(gl.FRAMEBUFFER, shadowFB)
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, shadowTex, 0)
  gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE)
  gl.bindFramebuffer(gl.FRAMEBUFFER, null)

  // 多重取樣場景 → 解析到貼圖供景深使用
  let tw = 0, th = 0
  let msFB: WebGLFramebuffer | null = null, resFB: WebGLFramebuffer | null = null
  let owned: (() => void)[] = []
  function targets(w: number, h: number) {
    if (w === tw && h === th) return
    owned.forEach(f => f()); owned = []
    tw = w; th = h
    const ms = Math.min(4, gl.getParameter(gl.MAX_SAMPLES) as number)
    msFB = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, msFB)
    ;([[gl.RGBA8, gl.COLOR_ATTACHMENT0], [gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]] as [number, number][]).forEach(([fmt, at]) => {
      const rb = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, rb)
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, ms, fmt, w, h)
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, at, gl.RENDERBUFFER, rb)
      owned.push(() => gl.deleteRenderbuffer(rb))
    })
    resFB = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, resFB)
    ;([[gl.RGBA8, gl.COLOR_ATTACHMENT0, 2, gl.LINEAR], [gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT, 3, gl.NEAREST]] as number[][]).forEach(([fmt, at, unit, filter]) => {
      const t = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + unit); gl.bindTexture(gl.TEXTURE_2D, t)
      gl.texStorage2D(gl.TEXTURE_2D, 1, fmt, w, h)
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filter); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filter)
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
      gl.framebufferTexture2D(gl.FRAMEBUFFER, at, gl.TEXTURE_2D, t, 0)
      owned.push(() => gl.deleteTexture(t))
    })
    const a = msFB, b = resFB
    owned.push(() => { gl.deleteFramebuffer(a); gl.deleteFramebuffer(b) })
  }

  // ── 場景資料 ──────────────────────────────────────────────────────────
  const calm = !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  let scene: CityScene = { modules: [], days: [], baseDay: 0, cells: [] }
  let lots: Lot[] = []
  let storey = 0.2, nd = 0, nm = 0, gx = 0, gz = 0
  let rect = [0, 0, 1, 1]                       // 格子紙 [x, z, 寬, 深]
  let sheetSig = ''

  function drawSheet() {
    const sig = JSON.stringify([scene.modules, scene.days, scene.baseDay, scene.cells.map(c => [c.state, c.count, c.abnormal, c.openColor, c.people])])
    if (sig === sheetSig) return
    sheetSig = sig
    const max = gl.getParameter(gl.MAX_TEXTURE_SIZE) as number
    const k = Math.min(210, Math.min(4096, max) / Math.max(rect[2], rect[3]))
    sheetCv.width = Math.round(rect[2] * k); sheetCv.height = Math.round(rect[3] * k)
    const g = sheetCv.getContext('2d')!
    g.scale(k, k); g.translate(-rect[0], -rect[1])
    const font = (px: number, w = 700) => { g.font = `${w} ${px}px "Noto Sans TC","Microsoft JhengHei","PingFang TC",system-ui,sans-serif` }
    g.fillStyle = '#fbfaf6'; g.fillRect(rect[0], rect[1], rect[2], rect[3])
    // 街道
    g.fillStyle = '#b9c2cc'; g.fillRect(-gx - 0.17, -gz - 0.17, gx * 2 + 0.34, gz * 2 + 0.34)
    g.strokeStyle = '#ffffff'; g.lineWidth = 0.018; g.setLineDash([0.09, 0.08])
    g.beginPath()
    for (let i = 0; i <= nd; i++) { g.moveTo(i * CELL - gx, -gz); g.lineTo(i * CELL - gx, gz) }
    for (let i = 0; i <= nm; i++) { g.moveTo(-gx, i * CELL - gz); g.lineTo(gx, i * CELL - gz) }
    g.stroke(); g.setLineDash([])
    g.textAlign = 'center'; g.textBaseline = 'middle'
    lots.forEach(c => {
      const w = FOOT + 0.10
      g.fillStyle = '#f2f0ea'; g.fillRect(c.x - w / 2, c.z - w / 2, w, w)                    // 人行道
      g.fillStyle = c.state === 'issue' ? (c.abnormal ? RED : c.openColor) : c.state === 'ok' ? '#86c95a' : '#d3d9e0'
      g.fillRect(c.x - FOOT / 2, c.z - FOOT / 2, FOOT, FOOT)
      if (c.state === 'none') {
        g.save(); g.beginPath(); g.rect(c.x - FOOT / 2, c.z - FOOT / 2, FOOT, FOOT); g.clip()
        g.strokeStyle = '#aab4bf'; g.lineWidth = 0.03; g.beginPath()
        for (let i = -8; i < 8; i++) { g.moveTo(c.x + i * 0.13, c.z + 0.5); g.lineTo(c.x + i * 0.13 + 1, c.z - 0.5) }
        g.stroke(); g.restore()
      } else if (c.state === 'ok') {
        g.strokeStyle = '#efe3bf'; g.lineWidth = 0.10; g.beginPath(); g.arc(c.x, c.z, 0.23, 0, 7); g.stroke()   // 公園步道
        g.fillStyle = '#5da33a'; g.beginPath(); g.arc(c.x, c.z, 0.18, 0, 7); g.fill()
        g.strokeStyle = '#ffffff'; g.lineWidth = 0.05; g.lineCap = 'round'; g.lineJoin = 'round'
        g.beginPath(); g.moveTo(c.x - 0.08, c.z); g.lineTo(c.x - 0.02, c.z + 0.07); g.lineTo(c.x + 0.09, c.z - 0.07); g.stroke()
      } else {
        g.fillStyle = !c.abnormal && c.openColor === '#faad14' ? '#3d2c00' : '#ffffff'
        font(c.count > 99 ? 0.34 : 0.45, 800); g.fillText(String(c.count), c.x, c.z + 0.06)
      }
    })
    lots.forEach(c => {                                                                     // 超過人偶上限的人數
      if (c.people <= MAX_FIGURES) return
      g.fillStyle = '#1B3A5C'; font(0.21, 800); g.fillText(`+${c.people - MAX_FIGURES}`, c.x + 0.45, c.z + FOOT / 2 + 0.11)
    })
    scene.days.forEach((d, i) => {
      const on = i === scene.baseDay, x = (i + 0.5) * CELL - gx, z = gz + 0.17 + HEAD_H / 2 - 0.02
      if (on) { g.fillStyle = '#1B3A5C'; g.fillRect(x - 0.48, z - 0.2, 0.96, 0.4) }
      g.fillStyle = on ? '#ffffff' : '#55606e'; font(0.27, on ? 800 : 600); g.fillText(d, x, z + 0.015)
    })
    g.textAlign = 'right'; g.fillStyle = '#1B3A5C'
    scene.modules.forEach((m, i) => {
      let px = 0.33; font(px)
      const w = g.measureText(m).width
      if (w > LABEL_W - 0.5) { px *= (LABEL_W - 0.5) / w; font(px) }
      g.fillText(m, -gx - 0.34, (i + 0.5) * CELL - gz)
    })
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, sheetTex)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, sheetCv)
    gl.generateMipmap(gl.TEXTURE_2D)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
    const an = gl.getExtension('EXT_texture_filter_anisotropic')
    if (an) gl.texParameterf(gl.TEXTURE_2D, an.TEXTURE_MAX_ANISOTROPY_EXT, 8)
  }

  // ── 日光 ──────────────────────────────────────────────────────────────
  const SUN = norm([-0.74, 0.60, -0.28])
  let sunVP = new Float32Array(16)
  function aimSun() {
    const f: V3 = [-SUN[0], -SUN[1], -SUN[2]], r = norm(cross(f, [0, 1, 0])), u = cross(r, f)
    const v = viewMat([SUN[0] * 30, SUN[1] * 30, SUN[2] * 30], r, u, f)
    const lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9]
    for (const x of [rect[0] - 0.8, gx + 3.6]) for (const y of [-0.1, MAX_H + 0.9]) for (const z of [-gz - 2.2, rect[1] + rect[3] + 1.4]) {
      for (let i = 0; i < 3; i++) {
        const p = v[i] * x + v[4 + i] * y + v[8 + i] * z + v[12 + i]
        lo[i] = Math.min(lo[i], p); hi[i] = Math.max(hi[i], p)
      }
    }
    const n = -hi[2] - 1, far = -lo[2] + 1
    sunVP = mul(new Float32Array([2 / (hi[0] - lo[0]), 0, 0, 0, 0, 2 / (hi[1] - lo[1]), 0, 0, 0, 0, -2 / (far - n), 0,
      -(hi[0] + lo[0]) / (hi[0] - lo[0]), -(hi[1] + lo[1]) / (hi[1] - lo[1]), -(far + n) / (far - n), 1]), v)
  }

  // ── 鏡頭 ──────────────────────────────────────────────────────────────
  interface Cam { yaw: number; pitch: number; dist: number; x: number; y: number; z: number }
  const cam: Cam = { yaw: 0, pitch: 1.5, dist: 20, x: 0, y: 0, z: 0 }
  let home: Cam = { ...cam }
  let tween: { from: Cam; via?: Cam; to: Cam; t: number; dur: number } | null = null
  let cssW = 1, cssH = 1
  let eye: V3 = [0, 0, 0], R: V3 = [1, 0, 0], U: V3 = [0, 1, 0], F: V3 = [0, 0, -1], VP = new Float32Array(16), near = 1, far = 100
  const basis = (yaw: number, pitch: number): [V3, V3, V3] => {
    const f: V3 = [-Math.cos(pitch) * Math.sin(yaw), -Math.sin(pitch), -Math.cos(pitch) * Math.cos(yaw)]
    const r: V3 = [Math.cos(yaw), 0, -Math.sin(yaw)]
    return [r, cross(r, f), f]
  }
  function fit(yaw: number, pitch: number, tall: boolean): Cam {
    const [r, u, f] = basis(yaw, pitch), ty = Math.tan(FOV / 2), tx = (ty * cssW) / cssH
    const pts: V3[] = []
    for (const x of [rect[0], rect[0] + rect[2]]) for (const z of [rect[1], rect[1] + rect[3]]) pts.push([x, 0, z])
    if (tall) lots.forEach(l => { if (l.goal > 0.2) for (const x of [-0.4, 0.4]) pts.push([l.x + x, l.goal + (l.abnormal ? 0.4 : 0), l.z]) })
    const t: V3 = [0, 0, 0]
    let dist = 20
    for (let n = 0; n < 8; n++) {
      let need = 1, x0 = 9, x1 = -9, y0 = 9, y1 = -9
      pts.forEach(p => {
        const d = sub(p, t), a = dot(d, r), b = dot(d, u), c = dot(d, f)
        need = Math.max(need, Math.abs(a) / (tx * 0.95) - c, Math.abs(b) / (ty * 0.89) - c)
        x0 = Math.min(x0, a / (dist + c)); x1 = Math.max(x1, a / (dist + c)); y0 = Math.min(y0, b / (dist + c)); y1 = Math.max(y1, b / (dist + c))
      })
      if (n < 7) for (let k = 0; k < 3; k++) t[k] += (r[k] * (x0 + x1) + u[k] * (y0 + y1)) * 0.5 * dist
      dist = need
    }
    return { yaw, pitch, dist, x: t[0], y: t[1], z: t[2] }
  }
  function updateCamera() {
    [R, U, F] = basis(cam.yaw, cam.pitch)
    eye = [cam.x - F[0] * cam.dist, cam.y - F[1] * cam.dist, cam.z - F[2] * cam.dist]
    near = Math.max(0.3, cam.dist * 0.12); far = cam.dist * 3 + 60
    const f = 1 / Math.tan(FOV / 2)
    VP = mul(new Float32Array([(f * cssH) / cssW, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, (2 * far * near) / (near - far), 0]), viewMat(eye, R, U, F))
  }

  // ── 造景 ──────────────────────────────────────────────────────────────
  const CARS: V3[] = ['#f7c948', '#ffffff', '#3aa6b9', '#f2784b', '#6c7bd9', '#e85d75'].map(rgb)
  const LEAF: V3[] = ['#4f9e3a', '#6bb544', '#3f8a4a', '#8cc152'].map(rgb)
  const DARK = rgb('#39424d'), METAL = rgb('#c3cbd3')
  let clock = 0
  function cars() {
    const lines = nm + 1 + nd + 1, n = Math.min(16, lines + 3)
    for (let i = 0; i < n; i++) {
      const l = i % lines, alongX = l <= nm, len = (alongX ? gx : gz) * 2, dir = rnd(i + 3) > 0.5 ? 1 : -1
      const p = ((rnd(i * 7 + 1) * len + clock * (0.34 + 0.3 * rnd(i + 11))) % len + len) % len
      const s = clamp(Math.min(p, len - p) * 5, 0, 1)
      if (s < 0.05) continue
      const a = (dir > 0 ? p : len - p) - len / 2, lane = 0.055 * dir
      const x = alongX ? a : (l - nm - 1) * CELL - gx - lane, z = alongX ? l * CELL - gz + lane : a
      const rot = alongX ? 0 : Math.PI / 2, c = CARS[i % CARS.length]
      add('box', [x, 0.018, z], [0.20 * s, 0.055 * s, 0.092 * s], c, rot, 4)
      add('box', [x, 0.018 + 0.055 * s, z], [0.11 * s, 0.045 * s, 0.078 * s], DARK, rot, 4)
    }
  }
  // 人偶站在建築前緣的人行道上
  const SHIRTS: V3[] = ['#1B3A5C', '#f2784b', '#3aa6b9', '#7a5ac8'].map(rgb)
  const SKIN = rgb('#f1c9a5'), HELMET = rgb('#ffc21a')
  function figures(l: Lot) {
    if (l.wait > 0) return
    for (let i = 0; i < Math.min(l.people, MAX_FIGURES); i++) {
      const r = rnd(l.seed + i * 2.3), bob = calm ? 0 : Math.abs(Math.sin(clock * 2.4 + r * 9)) * 0.012
      const x = l.x - 0.36 + i * 0.2, z = l.z + FOOT / 2 + 0.085, k = 1.25 + 0.2 * l.hover
      add('cone', [x, bob, z], [0.13 * k, 0.21 * k, 0.11 * k], SHIRTS[(l.seed + i) % SHIRTS.length])
      add('ball', [x, bob + 0.18 * k, z], [0.085 * k, 0.085 * k, 0.085 * k], SKIN)
      add('ball', [x, bob + 0.215 * k, z], [0.095 * k, 0.055 * k, 0.095 * k], HELMET, 0, 4)
    }
  }
  function build() {
    Object.values(shapes).forEach(s => { s.list = [] })
    add('box', [0, -0.09, 0], [400, 0.001, 400], [1, 1, 1], 0, 3)
    add('box', [rect[0] + rect[2] / 2, -0.088, rect[1] + rect[3] / 2], [rect[2], 0.088, rect[3]], rgb('#e9e4d8'), 0, 2)
    lots.forEach(l => {
      figures(l)
      const h = l.h
      if (l.state === 'issue' && h > 0.004) {
        const s = FOOT * (1 + 0.045 * l.hover)
        const col = l.count > l.abnormal ? rgb(l.openColor) : rgb(RED)
        add('box', [l.x, 0, l.z], [s, h, s], col, 0, 1, l.cut, l.seed, l.hover)
        // 屋頂設備放在後緣，不擋數字
        const k = clamp(h * 4, 0, 1)
        add('box', [l.x - 0.27, h, l.z - 0.32], [0.17 * k, 0.09 * k, 0.12 * k], METAL)
        if (l.seed % 3 < 1.5) add('tube', [l.x - 0.02, h, l.z - 0.33], [0.13 * k, 0.12 * k, 0.13 * k], rgb('#e8edf1'))
        if (l.abnormal) {
          add('tube', [l.x + 0.32, h, l.z - 0.32], [0.022, 0.24 * k, 0.022], DARK)
          add('ball', [l.x + 0.32, h + 0.27 * k, l.z - 0.32], [0.085 * k, 0.085 * k, 0.085 * k], [1, 0.12, 0.06], 0, 0, 0, 0, 0.4 + 5 * blink(l))
        }
      } else if (l.state === 'ok' && h > 0.004) {
        // 公園：樹沿外圈，中央留給勾號
        for (let i = 0; i < 6; i++) {
          const r1 = rnd(l.seed + i * 3.1), r2 = rnd(l.seed + i * 5.7), a = ((i + r1 * 0.7) / 6) * 2 * Math.PI
          const x = l.x + clamp(Math.cos(a) * 0.46, -0.34, 0.34), z = l.z + clamp(Math.sin(a) * 0.46, -0.34, 0.34)
          const s = (0.75 + 0.5 * r2) * (h / 0.3) * (1 + 0.18 * l.hover), sway = calm ? 0 : Math.sin(clock * 1.6 + r1 * 9) * 0.006
          add('tube', [x, 0, z], [0.028 * s, 0.09 * s, 0.028 * s], rgb('#7a5636'))
          if (r2 > 0.45) { add('ball', [x + sway, 0.155 * s, z], [0.17 * s, 0.18 * s, 0.17 * s], LEAF[Math.floor(r1 * 4)]) }
          else {
            add('cone', [x, 0.06 * s, z], [0.18 * s, 0.17 * s, 0.18 * s], LEAF[Math.floor(r1 * 4)])
            add('cone', [x + sway, 0.14 * s, z], [0.13 * s, 0.16 * s, 0.13 * s], LEAF[Math.floor(r1 * 4)])
          }
        }
      }
    })
    if (nd && nm) cars()
    // 桌上的安全帽與鉛筆
    const D = -0.088, hx = gx + 1.5, hz = gz * 0.25, Y = rgb('#ffc21a')
    add('tube', [hx, D, hz], [1.62, 0.05, 1.86], Y, -0.5, 4)
    add('ball', [hx, D + 0.03, hz], [1.36, 1.5, 1.6], Y, -0.5, 4)
    add('ball', [hx, D + 0.03, hz], [0.26, 1.62, 1.68], rgb('#ffb300'), -0.5, 4)
    const px = rect[0] + 0.7, pz = rect[1] + rect[3] + 0.42
    add('hexX', [px, D + 0.075, pz], [0.28, 0.16, 0.16], rgb('#e98a8a'), 0.06)
    add('hexX', [px + 0.28, D + 0.075, pz - 0.017], [0.16, 0.168, 0.168], METAL, 0.06, 4)
    add('hexX', [px + 0.44, D + 0.075, pz - 0.026], [2.9, 0.16, 0.16], rgb('#2f7fd0'), 0.06, 4)
    add('coneX', [px + 0.44 + 2.895, D + 0.075, pz - 0.2], [0.36, 0.15, 0.15], rgb('#e3bd88'), 0.06)
  }
  const blink = (l: Lot) => (calm ? 0.6 : Math.max(0, Math.sin(clock * 3.2 + l.seed)) ** 2)

  function drawAll() {
    (Object.keys(shapes) as Shape[]).forEach(k => {
      const s = shapes[k]
      if (!s.n) return
      gl.bindVertexArray(s.vao); gl.drawArraysInstanced(gl.TRIANGLES, 0, s.verts, s.n)
    })
  }
  function render() {
    updateCamera(); build()
    Object.values(shapes).forEach(s => {
      s.n = s.list.length / STRIDE
      gl.bindBuffer(gl.ARRAY_BUFFER, s.buf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(s.list), gl.DYNAMIC_DRAW)
    })
    targets(canvas.width, canvas.height)
    gl.enable(gl.DEPTH_TEST); gl.disable(gl.BLEND); gl.depthMask(true)
    gl.bindFramebuffer(gl.FRAMEBUFFER, shadowFB); gl.viewport(0, 0, SM, SM); gl.clear(gl.DEPTH_BUFFER_BIT)
    gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(2, 3)
    gl.useProgram(depthP.p); gl.uniformMatrix4fv(depthP.u('uVP'), false, sunVP); drawAll()
    gl.disable(gl.POLYGON_OFFSET_FILL)

    gl.bindFramebuffer(gl.FRAMEBUFFER, msFB); gl.viewport(0, 0, tw, th)
    gl.clearColor(0.13, 0.28, 0.35, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
    gl.useProgram(main.p)
    gl.uniformMatrix4fv(main.u('uVP'), false, VP); gl.uniformMatrix4fv(main.u('uSunVP'), false, sunVP)
    gl.uniform3fv(main.u('uSun'), SUN); gl.uniform3fv(main.u('uCam'), eye); gl.uniform4fv(main.u('uRect'), rect)
    gl.uniform1f(main.u('uTime'), calm ? 1 : clock); gl.uniform1f(main.u('uStorey'), storey)
    gl.uniform1i(main.u('uSheet'), 0); gl.uniform1i(main.u('uShadow'), 1)
    const up = lots.filter(l => l.state === 'issue').slice(0, 64)
    gl.uniform1i(main.u('uBoxN'), up.length)
    if (up.length) gl.uniform4fv(main.u('uBox'), up.flatMap(l => [l.x, l.z, FOOT / 2, l.h]))
    gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, sheetTex)
    drawAll()

    // 警示燈光暈
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); gl.depthMask(false)
    gl.useProgram(halo.p); gl.bindVertexArray(emptyVAO)
    gl.uniformMatrix4fv(halo.u('uVP'), false, VP); gl.uniform3fv(halo.u('uR'), R); gl.uniform3fv(halo.u('uU'), U)
    lots.forEach(l => {
      if (l.state !== 'issue' || !l.abnormal || l.h < 0.05) return
      gl.uniform3f(halo.u('uPos'), l.x + 0.32, l.h + 0.27, l.z - 0.32)
      gl.uniform1f(halo.u('uSize'), 0.42); gl.uniform1f(halo.u('uA'), 0.12 + 0.95 * blink(l))
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    })
    gl.depthMask(true); gl.disable(gl.BLEND)

    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, msFB); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, resFB)
    gl.blitFramebuffer(0, 0, tw, th, 0, 0, tw, th, gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT, gl.NEAREST)
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.disable(gl.DEPTH_TEST)
    gl.useProgram(post.p); gl.bindVertexArray(emptyVAO)
    gl.uniform1i(post.u('uColor'), 2); gl.uniform1i(post.u('uDepth'), 3)
    gl.uniform2f(post.u('uRes'), tw, th); gl.uniform2f(post.u('uNF'), near, far); gl.uniform1f(post.u('uFocus'), cam.dist)
    gl.drawArrays(gl.TRIANGLES, 0, 3)
  }

  // ── 互動 ──────────────────────────────────────────────────────────────
  let hoverKey: string | null = null, touched = false, spin = 0
  let press: { x: number; y: number; yaw: number; pitch: number; moved: boolean } | null = null
  function pick(e: PointerEvent | MouseEvent): Lot | null {
    const b = canvas.getBoundingClientRect(), ty = Math.tan(FOV / 2)
    const nx = (((e.clientX - b.left) / b.width) * 2 - 1) * ty * (cssW / cssH), ny = (1 - ((e.clientY - b.top) / b.height) * 2) * ty
    const d = norm([F[0] + R[0] * nx + U[0] * ny, F[1] + R[1] * nx + U[1] * ny, F[2] + R[2] * nx + U[2] * ny])
    let best: Lot | null = null, bt = Infinity
    lots.forEach(l => {
      const lo = [l.x - FOOT / 2, -0.01, l.z - FOOT / 2], hi = [l.x + FOOT / 2, l.state === 'issue' ? l.h : 0.01, l.z + FOOT / 2]
      let t0 = 0, t1 = Infinity
      for (let i = 0; i < 3; i++) {
        const inv = 1 / (Math.abs(d[i]) < 1e-9 ? 1e-9 : d[i])
        const a = (lo[i] - eye[i]) * inv, c = (hi[i] - eye[i]) * inv
        t0 = Math.max(t0, Math.min(a, c)); t1 = Math.min(t1, Math.max(a, c))
      }
      if (t0 <= t1 && t0 < bt) { bt = t0; best = l }
    })
    return best
  }
  const setHover = (k: string | null) => {
    if (k === hoverKey) return
    hoverKey = k; canvas.style.cursor = k ? 'pointer' : 'grab'; cb.onHover(k); wake()
  }
  const onDown = (e: PointerEvent) => { if (e.button === 0) { press = { x: e.clientX, y: e.clientY, yaw: cam.yaw, pitch: cam.pitch, moved: false }; spin = 0 } }
  const onMove = (e: PointerEvent) => {
    if (!press) { if (e.pointerType !== 'touch') setHover(pick(e)?.key ?? null); return }
    const dx = e.clientX - press.x, dy = e.clientY - press.y
    if (!press.moved && Math.hypot(dx, dy) > 5) {
      if (tween) press = { ...press, yaw: cam.yaw, pitch: cam.pitch }
      press.moved = true; touched = true; tween = null; canvas.setPointerCapture(e.pointerId); setHover(null); canvas.style.cursor = 'grabbing'
    }
    if (!press.moved) return
    const yaw = clamp(press.yaw - dx * 0.005, -1.25, 1.25)
    spin = (yaw - cam.yaw) * 30; cam.yaw = yaw
    if (e.pointerType !== 'touch') cam.pitch = clamp(press.pitch + dy * 0.004, 0.16, 1.45)
    wake()
  }
  const onUp = (e: PointerEvent) => {
    const p = press; press = null
    canvas.style.cursor = 'grab'
    if (p && !p.moved) { const l = pick(e); if (l) cb.onPick(l.key) }
  }
  const onCancel = () => { press = null; canvas.style.cursor = 'grab' }
  const onLeave = () => { if (!press?.moved) { press = null; setHover(null) } }
  // 只有按住 Ctrl 才縮放，避免攔截頁面捲動
  const onWheel = (e: WheelEvent) => {
    if (!e.ctrlKey) return
    e.preventDefault(); touched = true; tween = null
    cam.dist = clamp(cam.dist * Math.exp(e.deltaY * 0.0016), home.dist * 0.35, home.dist * 1.5); wake()
  }
  const onLost = (e: Event) => { e.preventDefault(); if (!dead) cb.onLost() }
  canvas.addEventListener('pointerdown', onDown); canvas.addEventListener('pointermove', onMove)
  canvas.addEventListener('pointerup', onUp); canvas.addEventListener('pointercancel', onCancel)
  canvas.addEventListener('pointerleave', onLeave); canvas.addEventListener('wheel', onWheel, { passive: false })
  canvas.addEventListener('webglcontextlost', onLost)

  // ── 主迴圈 ────────────────────────────────────────────────────────────
  let raf = 0, last = 0, lastDraw = 0, idleFrom = 0, quality = 1, slow = 0, dead = false, dirty = true, started = false
  const wake = () => { dirty = true }
  function step(dt: number): boolean {
    let busy = !!press?.moved
    lots.forEach(l => {
      if (l.wait > 0) { l.wait -= dt; busy = true; return }
      const x = l.goal - l.h
      if (Math.abs(x) > 0.0005 || Math.abs(l.v) > 0.002) {
        l.v += (125 * x - 10 * l.v) * dt; l.h += l.v * dt
        if (l.h < 0) { l.h = 0; l.v = 0 }
        busy = true
      } else l.h = l.goal
      const g = l.key === hoverKey ? 1 : 0
      if (Math.abs(g - l.hover) > 0.005) { l.hover += (g - l.hover) * (1 - Math.exp(-dt * 14)); busy = true } else l.hover = g
    })
    if (tween) {
      tween.t += dt / tween.dur
      const e = ease(tween.t), { from, via, to } = tween
      ;(Object.keys(cam) as (keyof Cam)[]).forEach(k => {
        cam[k] = via ? (1 - e) ** 2 * from[k] + 2 * e * (1 - e) * via[k] + e * e * to[k] : from[k] + (to[k] - from[k]) * e
      })
      if (tween.t >= 1) { tween = null; idleFrom = clock }
      busy = true
    } else if (!press && Math.abs(spin) > 0.01) {
      cam.yaw = clamp(cam.yaw + spin * dt, -1.25, 1.25); spin *= Math.exp(-dt * 5); busy = true
    } else if (!touched && !calm) {
      cam.yaw = home.yaw + 0.07 * Math.sin((clock - idleFrom) * 0.22)       // 無人操作時緩慢擺動
    }
    return busy
  }
  function tick(now: number) {
    if (dead) return
    raf = requestAnimationFrame(tick)
    const dt = Math.min(0.05, last ? (now - last) / 1000 : 0.016)
    last = now
    if (!started) return
    let busy = false
    if (!calm) clock += dt
    for (let left = dt; left > 1e-5; left -= 1 / 120) busy = step(Math.min(left, 1 / 120)) || busy
    if (calm && !busy && !dirty) return
    if (!busy && !dirty && now - lastDraw < 31) return                        // 靜置時約 30 fps，降低負載
    if (busy && now - lastDraw < 250) {                                       // 太慢就降解析度
      if (now - lastDraw > 30) { if (++slow > 20 && quality > 0.5) { quality *= 0.8; slow = 0; resize() } } else slow = Math.max(0, slow - 1)
    }
    lastDraw = now; dirty = false
    render()
  }
  function resize() {
    cssW = Math.max(1, host.clientWidth); cssH = Math.max(1, host.clientHeight)
    let s = Math.min(window.devicePixelRatio || 1, 2) * quality
    s = Math.min(s, Math.sqrt(3.6e6 / (cssW * cssH)))
    const w = Math.max(1, Math.round(cssW * s)), h = Math.max(1, Math.round(cssH * s))
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h }
    if (started) {
      home = fit(-0.38, 0.60, true)
      if (!touched) { if (tween) tween.to = home; else Object.assign(cam, home) }
    }
    dirty = true
  }

  function intro() {
    home = fit(-0.38, 0.60, true)
    if (calm) { Object.assign(cam, home); lots.forEach(l => { l.h = l.goal }); return }
    // 先俯視平面格子紙，再俯衝貼近街道，同時城市依日期長出來，最後拉回全景
    Object.assign(cam, fit(0, 1.45, false))
    cam.dist *= 0.86
    tween = { from: { ...cam }, via: { yaw: -1.0, pitch: 0.02, dist: home.dist * 0.30, x: 0, y: 0.6, z: 0 }, to: home, t: 0, dur: 3 }
    lots.forEach(l => { l.wait = 0.45 + 0.10 * l.di + 0.05 * l.mi + 0.08 * rnd(l.seed) })
  }

  const ro = new ResizeObserver(resize)
  ro.observe(host)
  host.appendChild(canvas)
  raf = requestAnimationFrame(tick)

  return {
    setScene(s) {
      const old = new Map(lots.map(l => [l.key, l] as const))
      scene = s; nd = s.days.length; nm = s.modules.length
      gx = (nd * CELL) / 2; gz = (nm * CELL) / 2
      rect = [-gx - 0.17 - LABEL_W, -gz - 0.32, gx * 2 + 0.49 + LABEL_W, gz * 2 + 0.49 + HEAD_H]
      const max = Math.max(1, ...s.cells.map(c => c.count)), per = pointsPerFloor(max)
      storey = Math.min(0.26, MAX_H / Math.ceil(max / per))
      lots = s.cells.map(c => {
        const floors = Math.ceil(c.count / per), open = c.count - c.abnormal
        // 異常至少占一層；同時有未填時，下方至少留半層
        const bad = !c.abnormal ? 0 : !open ? floors : Math.min(floors - 0.5, Math.max(1, Math.round(c.abnormal / per)))
        const o = old.get(c.key)
        const goal = c.state === 'issue' ? floors * storey : c.state === 'ok' ? 0.3 : 0
        // 換狀態（公園↔建築）時從地面重新長出
        const keep = o && o.state === c.state
        return {
          ...c, x: (c.di + 0.5) * CELL - gx, z: (c.mi + 0.5) * CELL - gz, seed: c.mi * 17 + c.di * 3 + 1,
          goal, cut: c.abnormal ? (floors - bad) * storey : 1e3,
          h: calm ? goal : keep ? o.h : 0, v: keep ? o.v : 0, hover: o?.hover ?? 0,
          wait: o && !calm && Math.abs(o.goal - goal) > 1e-4 ? 0.02 * (c.di + c.mi) : 0,
        }
      })
      aimSun(); drawSheet()
      if (!started && lots.length) { resize(); started = true; intro() } else resize()
      dirty = true
    },
    resetView() { touched = false; spin = 0; tween = { from: { ...cam }, to: home, t: 0, dur: calm ? 0.01 : 1.1 }; wake() },
    destroy() {
      dead = true
      cancelAnimationFrame(raf); ro.disconnect(); canvas.remove()
      gl.getExtension('WEBGL_lose_context')?.loseContext()
    },
  }
}

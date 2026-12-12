// Renderizador da prévia (WebGL2).
// modo 0: quadro do vídeo leve + lente/rotação/zoom do Gyroflow (parado e arrastando a agulha)
// modo 1: quadro já estabilizado pelo próprio Gyroflow (tocando)
// modo 2: original, sem estabilizar
// Por cima de todos: o LUT de cor (quando a cor está ligada).

const VS = `#version 300 es
in vec2 a; out vec2 vUV;
void main() { vUV = vec2(a.x * .5 + .5, .5 - a.y * .5); gl_Position = vec4(a, 0., 1.); }`

const FS = `#version 300 es
precision highp float;
precision highp sampler3D;
uniform sampler2D uImg;
uniform sampler2D uTab;
uniform sampler2D uInv;
uniform float uUMax, uInvN;
uniform sampler3D uLut;
uniform int uModo;
uniform bool uCor;
uniform float uLutN;
uniform mat3 uR;
uniform vec2 uFonte, uC, uCalib, uSaida;
uniform float uFo, uThetaMax, uTabN;
uniform vec4 uRet;
in vec2 vUV; out vec4 saida;

float raio(float th) {                 // tabela ângulo -> raio (px), interpolada à mão (precisão total)
  float x = th / uThetaMax * (uTabN - 1.);
  float i = floor(x);
  float a = texelFetch(uTab, ivec2(int(i), 0), 0).r;
  float b = texelFetch(uTab, ivec2(int(min(i + 1., uTabN - 1.)), 0), 0).r;
  return mix(a, b, x - i);
}

void main() {
  vec2 p = (vUV - uRet.xy) / uRet.zw;
  if (any(lessThan(p, vec2(0.))) || any(greaterThan(p, vec2(1.)))) { saida = vec4(0., 0., 0., 1.); return; }
  vec3 c;
  if (uModo == 0) {
    vec2 o = (p - .5) * uSaida;                          // px do quadro de saída
    vec2 u = o / uFo;
    if (uUMax > 0.) {                                    // motor FlowFPV com correção de lente parcial
      float n = length(u);
      float x = min(n, uUMax) / uUMax * (uInvN - 1.);
      float i = floor(x);
      float a0 = texelFetch(uInv, ivec2(int(i), 0), 0).r;
      float a1 = texelFetch(uInv, ivec2(int(min(i + 1., uInvN - 1.)), 0), 0).r;
      u = u / max(n, 1e-12) * tan(mix(a0, a1, x - i));
    }
    vec3 r = uR * vec3(u, 1.);                           // estabilizado -> câmera original
    float rxy = length(r.xy);
    float th = atan(rxy, r.z);
    if (th >= uThetaMax) { saida = vec4(0., 0., 0., 1.); return; }
    vec2 s = uC + (rxy > 1e-7 ? r.xy / rxy * raio(th) : vec2(0.));
    vec2 uv = s / uCalib;
    if (any(lessThan(uv, vec2(0.))) || any(greaterThan(uv, vec2(1.)))) { saida = vec4(0., 0., 0., 1.); return; }
    c = texture(uImg, uv).rgb;
  } else {
    c = texture(uImg, p).rgb;
  }
  if (uCor) {
    vec3 q = clamp(c, 0., 1.) * ((uLutN - 1.) / uLutN) + .5 / uLutN;
    c = texture(uLut, q).rgb;
  }
  saida = vec4(c, 1.);
}`

function compilar(gl, tipo, src) {
  const s = gl.createShader(tipo)
  gl.shaderSource(s, src)
  gl.compileShader(s)
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s))
  return s
}

// matriz de rotação de um quaternion (w,x,y,z), em colunas (como o WebGL quer)
export function matriz(w, x, y, z) {
  const n = Math.hypot(w, x, y, z) || 1
  w /= n; x /= n; y /= n; z /= n
  const m = [
    1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y),
    2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
    2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y),
  ]
  return [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]]
}

export class Previa {
  constructor(canvas) {
    const gl = canvas.getContext('webgl2', { antialias: false, premultipliedAlpha: false, preserveDrawingBuffer: true })
    if (!gl) throw new Error('WebGL2 indisponível')
    gl.getExtension('EXT_color_buffer_float')
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE)   // os valores Log chegam intactos ao LUT
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false)
    this.gl = gl
    this.canvas = canvas
    const prog = gl.createProgram()
    gl.attachShader(prog, compilar(gl, gl.VERTEX_SHADER, VS))
    gl.attachShader(prog, compilar(gl, gl.FRAGMENT_SHADER, FS))
    gl.linkProgram(prog)
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog))
    this.prog = prog
    gl.useProgram(prog)
    const buf = gl.createBuffer()
    gl.bindBuffer(gl.ARRAY_BUFFER, buf)
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
    const a = gl.getAttribLocation(prog, 'a')
    gl.enableVertexAttribArray(a)
    gl.vertexAttribPointer(a, 2, gl.FLOAT, false, 0, 0)
    this.u = new Proxy({}, { get: (c, k) => (c[k] ??= gl.getUniformLocation(prog, k)) })
    this.texImg = this._tex2d(gl.LINEAR)
    this.texTab = this._tex2d(gl.NEAREST)
    this.texInv = this._tex2d(gl.NEAREST)
    this.texLut = gl.createTexture()
    gl.uniform1i(this.u.uImg, 0)
    gl.uniform1i(this.u.uTab, 1)
    gl.uniform1i(this.u.uLut, 2)
    gl.uniform1i(this.u.uInv, 3)
    gl.uniform1f(this.u.uUMax, 0)
    this.temLente = false
    this.temLut = false
  }

  _tex2d(filtro) {
    const gl = this.gl
    const t = gl.createTexture()
    gl.bindTexture(gl.TEXTURE_2D, t)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, filtro)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, filtro)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
    return t
  }

  lente(l) {
    // l: {fx, c, calib, theta_max, tabela}
    const gl = this.gl
    this.temLente = !!l
    if (!l) return
    gl.activeTexture(gl.TEXTURE1)
    gl.bindTexture(gl.TEXTURE_2D, this.texTab)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, l.tabela.length, 1, 0, gl.RED, gl.FLOAT, new Float32Array(l.tabela))
    gl.uniform1f(this.u.uTabN, l.tabela.length)
    gl.uniform1f(this.u.uThetaMax, l.theta_max)
    gl.uniform2f(this.u.uC, l.c[0], l.c[1])
    gl.uniform2f(this.u.uCalib, l.calib[0], l.calib[1])
    this.fx = l.fx
    // correção de lente parcial do motor FlowFPV (tabela raio da saída -> ângulo)
    if (l.inversa && l.u_max > 0) {
      gl.activeTexture(gl.TEXTURE3)
      gl.bindTexture(gl.TEXTURE_2D, this.texInv)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, l.inversa.length, 1, 0, gl.RED, gl.FLOAT, new Float32Array(l.inversa))
      gl.uniform1f(this.u.uInvN, l.inversa.length)
      gl.uniform1f(this.u.uUMax, l.u_max)
    } else {
      gl.uniform1f(this.u.uUMax, 0)
    }
  }

  lut(d) {
    const gl = this.gl
    this.temLut = !!(d && d.n)
    if (!this.temLut) return
    gl.activeTexture(gl.TEXTURE2)
    gl.bindTexture(gl.TEXTURE_3D, this.texLut)
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
    gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
    for (const p of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) gl.texParameteri(gl.TEXTURE_3D, p, gl.CLAMP_TO_EDGE)
    gl.texImage3D(gl.TEXTURE_3D, 0, gl.RGB16F, d.n, d.n, d.n, 0, gl.RGB, gl.FLOAT, new Float32Array(d.valores))
    gl.uniform1f(this.u.uLutN, d.n)
  }

  // desenha. img: <video> ou <img>; modo 0/1/2; q: correção [w,x,y,z]; fov; saida/fonte em px
  desenhar({ img, modo, q = [1, 0, 0, 0], fov = 1, saida, fonte, cor = false }) {
    const gl = this.gl
    const c = this.canvas
    const dpr = window.devicePixelRatio || 1
    const W = Math.round(c.clientWidth * dpr), H = Math.round(c.clientHeight * dpr)
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H }
    gl.viewport(0, 0, W, H)
    if (modo === 0 && !this.temLente) modo = 2
    // proporção da imagem dentro do quadro (tarjas pretas quando não bate)
    const asp = modo === 0 ? saida[0] / saida[1]
      : (img.videoWidth || img.naturalWidth || img.width || 16) / (img.videoHeight || img.naturalHeight || img.height || 9)
    let rw = 1, rh = 1
    if (asp > W / H) rh = (W / H) / asp
    else rw = asp / (W / H)
    gl.uniform4f(this.u.uRet, (1 - rw) / 2, (1 - rh) / 2, rw, rh)
    gl.activeTexture(gl.TEXTURE0)
    gl.bindTexture(gl.TEXTURE_2D, this.texImg)
    try {
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img)
    } catch { return false }
    gl.uniform1i(this.u.uModo, modo)
    gl.uniform1i(this.u.uCor, cor && this.temLut ? 1 : 0)
    if (modo === 0) {
      gl.uniformMatrix3fv(this.u.uR, false, matriz(...q))
      // o Gyroflow encaixa a largura da fonte na largura da saída (9:16, 1:1, 4:5 ficam mais estreitas);
      // medido contra quadros renderizados por ele: 9:16, 4:5 e 16:9 batem com saida/fonte exato
      gl.uniform1f(this.u.uFo, (this.fx * (saida[0] / fonte[0])) / Math.max(0.05, fov))
      gl.uniform2f(this.u.uSaida, saida[0], saida[1])
      gl.uniform2f(this.u.uFonte, fonte[0], fonte[1])
    }
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    return true
  }
}

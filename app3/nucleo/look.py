"""Motor de cor do Gyroflow Auto (código próprio, só biblioteca padrão do Python).

Trabalha como um grading "de cena" (scene referred):
  1. Log da câmera -> luz da cena (modelo log calibrado no LUT oficial de cada câmera: cinza 18% e stops por código)
  2. na luz da cena: balanço de branco/tint (adaptação cromática de Bradford), exposição (2^stops) e
     contraste (multiplica a inclinação em stops em volta do cinza 18%)
  3. volta para o Log e passa pelo LUT oficial da câmera (Log -> Rec709) — a "curva base"
  4. na imagem de tela: sombras, altas (ombro + rolloff), fade (pé + rolloff), saturação subtrativa, riqueza,
     bleach bypass, split tone e look (LUT) a X %
Tudo vira um LUT 3D único. Halation, bloom, grão e vinheta dependem dos vizinhos e viram filtros do ffmpeg.
"""
import hashlib
import math
from pathlib import Path

PADRAO = {
    "exposicao": 0.0,      # stops (-5..+5), na luz da cena: recupera altas do Log ao baixar
    "temperatura": 6500,   # K (2000..20000): a luz da cena que vira branco (3200 neutraliza tungstênio)
    "tint": 0,             # -150 verde .. +150 magenta (cada ponto = 0,0003 Δuv)
    "contraste": 1.0,      # 0.1..2 multiplica a inclinação (stops) em volta do cinza 18%
    "altas": 1.0,          # 0..1 onde começa o ombro das altas (1 = só a curva da câmera)
    "altas_suave": 0.5,    # 0..1 suavidade do ombro (alto também escurece o meio)
    "saturacao": 1.0,      # 0..3 subtrativa: saturar escurece a cor, como filme
    "riqueza": 1.0,        # 0..3 age nas cores já saturadas
    "sombras": 0,          # -100..+100 clareia (+) ou escurece (-) só as partes escuras; o preto puro fica no lugar
    "fade": 0.0,           # 0..1 levanta o piso do preto
    "fade_suave": 0.65,    # 0..1 até onde o levantamento sobe
    "bleach": 0.0,         # 0..1 bleach bypass
    "split": 0.0,          # 0..1 split tone
    "split_cor": 35,       # matiz das altas (graus); as sombras vão para o oposto
    "split_pivo": 0.3,     # 0..1 onde troca de sombra para alta
    "halation": 0.0,       # 0..1 brilho vermelho em volta das luzes
    "halation_raio": 0.5,  # 0..1
    "bloom": 0.0,          # 0..1 brilho suave das luzes
    "grao": 0.0,           # 0..1
    "vinheta": 0.0,        # 0..1
    "look": "fuji_classico.cube",  # LUT de look (pasta luts) ou "" para nenhum
    "look_pct": 50,        # 0..100
    "lut": "",             # LUT da pessoa (pasta luts/meus) ou "" para nenhum
    "lut_pct": 100,        # 0..100
    "lut_entrada": "rec709",   # rec709: LUT criativo, por cima da imagem pronta | log: converte o Log da câmera
}
PASTA_MEUS = None   # pasta dos LUTs carregados pela pessoa (definida em cor.py)

PRESETS = {
    "Neutro": {},
    "Fuji Clássico": {"look": "fuji_classico.cube", "look_pct": 50},
    "Quente de fim de tarde": {"look": "", "temperatura": 5200, "tint": 6, "contraste": 1.1, "saturacao": 1.1,
                               "split": 0.35, "split_cor": 40, "halation": 0.25},
    "Frio limpo": {"look": "", "temperatura": 7800, "contraste": 1.08, "saturacao": 0.92, "split": 0.2,
                   "split_cor": 200},
    "Bleach": {"look": "", "bleach": 0.6, "contraste": 1.05, "saturacao": 0.95, "grao": 0.25},
    "Filme 35mm": {"look": "fuji_classico.cube", "look_pct": 40, "fade": 0.25, "halation": 0.35, "bloom": 0.2,
                   "grao": 0.35, "vinheta": 0.25, "contraste": 1.05},
}


def completar(p):
    q = dict(PADRAO)
    q.update({k: v for k, v in (p or {}).items() if k in PADRAO})
    return q


# ---------------------------------------------------------------- cor
def _planck_xy(t):
    """Cromaticidade (x, y) do corpo negro (aproximação de Kim et al., 1667–25000 K)."""
    t = max(1667.0, min(25000.0, float(t)))
    if t <= 4000:
        x = -0.2661239e9 / t ** 3 - 0.2343589e6 / t ** 2 + 0.8776956e3 / t + 0.179910
    else:
        x = -3.0258469e9 / t ** 3 + 2.1070379e6 / t ** 2 + 0.2226347e3 / t + 0.240390
    if t <= 2222:
        y = -1.1063814 * x ** 3 - 1.34811020 * x ** 2 + 2.18555832 * x - 0.20219683
    elif t <= 4000:
        y = -0.9549476 * x ** 3 - 1.37418593 * x ** 2 + 2.09137015 * x - 0.16748867
    else:
        y = 3.0817580 * x ** 3 - 5.87338670 * x ** 2 + 3.75112997 * x - 0.37001483
    return x, y


def _xy_uv(x, y):
    d = -2 * x + 12 * y + 3
    return 4 * x / d, 6 * y / d


def _uv_xy(u, v):
    d = 2 * u - 8 * v + 4
    return 3 * u / d, 2 * v / d


def _branco(t, duv=0.0):
    """Branco (XYZ, Y=1) na temperatura t, deslocado duv na perpendicular ao lócus (+ = verde)."""
    u, v = _xy_uv(*_planck_xy(t))
    u2, v2 = _xy_uv(*_planck_xy(t * 1.01))
    du, dv = u2 - u, v2 - v
    n = math.hypot(du, dv) or 1.0
    nu, nv = -dv / n, du / n          # normal ao lócus
    if nv < 0:
        nu, nv = -nu, -nv             # aponta para cima (verde)
    x, y = _uv_xy(u + nu * duv, v + nv * duv)
    return [x / y, 1.0, (1 - x - y) / y]


_BRAD = [[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]]
_R709_XYZ = [[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]]


def _mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _mv(m, v):
    return [m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2] for i in range(3)]


def _inv(m):
    a, b, c = m[0]; d, e, f = m[1]; g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    return [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
            [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
            [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]


def _ganhos(p):
    """Matriz 3x3 (RGB Rec709 linear) do balanço de branco: a luz da cena (temperatura + tint) vira o
    branco de 6500 K. Adaptação cromática de Bradford. None quando não muda nada."""
    t, tint = float(p["temperatura"]), float(p["tint"])
    if abs(t - 6500) < 1 and abs(tint) < 1e-6:
        return None
    src = _branco(t, 0.0003 * tint)   # tint + = magenta: a luz "verde" vira branco, a imagem puxa para magenta
    dst = _branco(6500)
    ls, ld = _mv(_BRAD, src), _mv(_BRAD, dst)
    cat = _mm(_inv(_BRAD), _mm([[ld[0] / ls[0], 0, 0], [0, ld[1] / ls[1], 0], [0, 0, ld[2] / ls[2]]], _BRAD))
    return _mm(_inv(_R709_XYZ), _mm(cat, _R709_XYZ))


# ---------------------------------------------------------------- Log da câmera
_CALIB = {}


def calibrar(conv):
    """Do LUT oficial da câmera (Log -> Rec709): código do cinza 18% e código por stop.
    18% aparece ~0,42 numa conversão Rec709; a inclinação de tela dividida pela gama de sistema (~1,2)
    dá os stops da cena por código."""
    k = id(conv)
    if k in _CALIB:
        return _CALIB[k]

    def y(c):
        return max(1e-5, amostrar(conv, c, c, c)[1])
    lo, hi = 0.0, 1.0
    for _ in range(40):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if y(m) < 0.42 else (lo, m)
    cinza = (lo + hi) / 2
    h = 0.03
    stops_tela = 2.4 * (math.log2(y(cinza + h)) - math.log2(y(cinza - h))) / (2 * h)
    por_stop = 1.2 / max(1e-3, stops_tela)
    # quanto o LUT da câmera amplia uma mudança de cor no cinza (a conversão de gamut satura):
    # o balanço de branco é dividido por isso, para 3200 K / tint terem a mesma força em qualquer câmera
    def croma(rgb):
        lin = [max(1e-6, v) ** 2.4 for v in rgb]
        L = _lum(lin)
        return math.sqrt(sum((v / L - 1) ** 2 for v in lin))
    d = 0.02
    alvo = [0.18 * (1 + d), 0.18, 0.18 * (1 - d)]
    pura = croma([v ** (1 / 2.4) for v in alvo])
    via = croma(amostrar(conv, *[cinza + por_stop * math.log2(v / 0.18) for v in alvo]))
    _CALIB[k] = (cinza, por_stop, max(0.5, min(3.0, via / pura)))
    return _CALIB[k]


def _lum(v):
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def _smooth(a, b, x):
    t = max(0.0, min(1.0, (x - a) / (b - a))) if b != a else float(x >= b)
    return t * t * (3 - 2 * t)


def cena(c, p, cal, gk):
    """Código Log (r,g,b) -> código Log com balanço, exposição e contraste aplicados na luz da cena."""
    cinza, ps, ganho_croma = cal
    lin = [0.18 * 2.0 ** ((v - cinza) / ps) for v in c]
    if gk:
        gk = [[(gk[i][j] - (i == j)) / ganho_croma + (i == j) for j in range(3)] for i in range(3)]
        lin = _mv(gk, lin)
    e = 2.0 ** float(p["exposicao"])
    ct = float(p["contraste"])
    return [cinza + ps * ct * math.log2(max(1e-7, v * e) / 0.18) for v in lin]


def tela(out, p):
    """Ajustes criativos na imagem de tela (Rec709 0..1)."""
    lin = [max(0.0, v) ** 2.4 for v in out]
    L = _lum(lin)
    sh = max(-1.0, min(1.0, float(p.get("sombras", 0) or 0) / 100))
    if abs(sh) > 1e-4 and L > 0:
        # ganho em stops que é máximo no escuro e some até os meios-tons (pelo brilho de tela, não pela luz);
        # multiplicar mantém o preto puro preto e não mexe na cor
        w = 1.0 - _smooth(0.0, 0.62, L ** (1 / 2.4))
        g = 2.0 ** (sh * 1.3 * w * w)
        lin = [v * g for v in lin]
        L = _lum(lin)
    s = float(p["saturacao"])
    if abs(s - 1) > 1e-4 and L > 0:
        mx = max(lin)
        sat = (mx - min(lin)) / mx if mx > 0 else 0.0
        lin = [max(0.0, L + (v - L) * s) for v in lin]
        dens = 1.0 / max(0.25, 1.0 + 0.5 * (s - 1.0) * sat)   # subtrativa: mais cor = mais densa (escura)
        lin = [v * dens for v in lin]
        L = _lum(lin)
    r = float(p.get("riqueza", 1.0))
    if abs(r - 1) > 1e-4 and L > 0:
        mx = max(lin)
        sat = (mx - min(lin)) / mx if mx > 0 else 0.0
        k = max(0.0, 1 + (r - 1) * sat ** 1.5)                   # só as cores fortes mudam de verdade
        dens = 1.0 / max(0.4, 1.0 + 0.25 * max(0.0, r - 1) * sat)
        lin = [max(0.0, (L + (v - L) * k) * dens) for v in lin]
        L = _lum(lin)
    bb = float(p["bleach"])
    if bb > 0:
        lin = [L + (v - L) * (1 - 0.6 * bb) for v in lin]
        lin = [max(0.0, 0.18 * 2 ** ((1 + 0.4 * bb) * math.log2(max(1e-7, v) / 0.18))) for v in lin]
        L = _lum(lin)
    sp = float(p["split"])
    if sp > 0:
        h = math.radians(float(p["split_cor"]))
        dirc = (math.cos(h), math.cos(h - 2.094), math.cos(h + 2.094))
        piv = float(p.get("split_pivo", 0.3))
        t = _smooth(piv - 0.25, piv + 0.25, L ** (1 / 2.4))       # 0 sombras .. 1 altas
        k = sp * 0.12 * (2 * t - 1)
        lin = [max(0.0, lin[i] + k * dirc[i] * max(L, 0.03)) for i in range(3)]
    al = float(p.get("altas", 1.0))
    if al < 0.999:   # ombro: branco máximo mais baixo e compressão que começa mais cedo
        branco = (0.85 + 0.15 * al) ** 2.4
        suave = float(p.get("altas_suave", 0.5))
        ini = branco * (0.75 - 0.55 * suave) * (0.6 + 0.4 * al)
        mx = max(lin)
        if mx > ini:
            novo = ini + (branco - ini) * (1 - math.exp(-(mx - ini) / max(1e-4, branco - ini)))
            lin = [v * novo / mx for v in lin]
    out = [min(1.0, max(0.0, v)) ** (1 / 2.4) for v in lin]
    fd = float(p["fade"])
    if fd > 0:   # pé: piso do preto sobe; a suavidade decide até onde
        piso = 0.115 * fd ** 1.6
        joelho = max(3 * piso, 0.08 + 0.5 * float(p.get("fade_suave", 0.65)))
        out = [v + piso * (1 - v) * max(0.0, 1 - v / joelho) ** 2 for v in out]
    return out


def transformar(r, g, b, p, ganhos=None, conv=None, meu=None):
    """Um pixel Log da câmera (0..1) -> pixel final de tela (0..1). meu = (LUT, mistura) de um LUT de entrada Log
    da pessoa: troca (ou mistura com) a conversão oficial da câmera, depois dos ajustes de cena."""
    if conv is None:   # sem LUT da câmera: trata a entrada como Rec709 (só os ajustes de tela)
        return tela([r, g, b], p)
    gk = ganhos if ganhos is not None else _ganhos(p)
    c = [min(1.0, max(0.0, v)) for v in cena([r, g, b], p, calibrar(conv), gk)]
    cc = amostrar(conv, *c)
    if meu:
        u = amostrar(meu[0], *c)
        cc = [cc[i] * (1 - meu[1]) + u[i] * meu[1] for i in range(3)]
    return tela(cc, p)


def meu_lut(p):
    """O LUT carregado pela pessoa: (lut, mistura, entrada) ou None."""
    nome = p.get("lut")
    if not nome or not PASTA_MEUS or float(p.get("lut_pct") or 0) <= 0:
        return None
    path = Path(PASTA_MEUS) / Path(nome).name
    if not path.exists():
        return None
    try:
        lut = _lut_cacheado(path)
    except (AssertionError, ValueError, OSError):
        return None
    return lut, float(p["lut_pct"]) / 100.0, "log" if p.get("lut_entrada") == "log" else "rec709"


def _pixel(ri, gi, bi, m, p, gk, conv, look, mix, meu):
    """Um ponto do LUT final: ajustes + conversão da câmera (ou o LUT Log da pessoa) + look + LUT criativo da pessoa."""
    log_meu = (meu[0], meu[1]) if meu and meu[2] == "log" and conv else None
    c = transformar(ri / m, gi / m, bi / m, p, gk, conv, log_meu)
    if look:
        l = amostrar(look, *c)
        c = [c[i] * (1 - mix) + l[i] * mix for i in range(3)]
    if meu and not log_meu:
        u = amostrar(meu[0], *[min(1.0, max(0.0, v)) for v in c])
        c = [c[i] * (1 - meu[1]) + u[i] * meu[1] for i in range(3)]
    return c


# ---------------------------------------------------------------- LUT
def ler_cube(path):
    size, data = None, []
    dmin, dmax = [0.0] * 3, [1.0] * 3
    for line in open(path, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        u = line.upper()
        if u.startswith("LUT_3D_SIZE"):
            size = int(line.split()[-1]); continue
        if u.startswith("DOMAIN_MIN"):
            dmin = [float(x) for x in line.split()[1:4]]; continue
        if u.startswith("DOMAIN_MAX"):
            dmax = [float(x) for x in line.split()[1:4]]; continue
        if u[0].isalpha():
            continue
        q = line.split()
        if len(q) >= 3:
            data.append((float(q[0]), float(q[1]), float(q[2])))
    assert size and len(data) == size ** 3, f"LUT inválido: {path}"
    return size, data, dmin, dmax


def amostrar(lut, r, g, b):
    """Interpolação tetraédrica."""
    n, data, dmin, dmax = lut
    m = n - 1

    def nrm(v, i):
        v = (v - dmin[i]) / (dmax[i] - dmin[i]) * m
        return min(max(v, 0.0), m)
    x, y, z = nrm(r, 0), nrm(g, 1), nrm(b, 2)
    x0, y0, z0 = min(int(x), m - 1), min(int(y), m - 1), min(int(z), m - 1)
    fx, fy, fz = x - x0, y - y0, z - z0

    def P(i, j, k):
        return data[(x0 + i) + (y0 + j) * n + (z0 + k) * n * n]
    c000, c111 = P(0, 0, 0), P(1, 1, 1)
    if fx > fy:
        if fy > fz:   a, b_, w = P(1, 0, 0), P(1, 1, 0), (fx, fy, fz)
        elif fx > fz: a, b_, w = P(1, 0, 0), P(1, 0, 1), (fx, fz, fy)
        else:         a, b_, w = P(0, 0, 1), P(1, 0, 1), (fz, fx, fy)
    else:
        if fz > fy:   a, b_, w = P(0, 0, 1), P(0, 1, 1), (fz, fy, fx)
        elif fz > fx: a, b_, w = P(0, 1, 0), P(0, 1, 1), (fy, fz, fx)
        else:         a, b_, w = P(0, 1, 0), P(1, 1, 0), (fy, fx, fz)
    w1, w2, w3 = w
    return tuple(c000[i] * (1 - w1) + a[i] * (w1 - w2) + b_[i] * (w2 - w3) + c111[i] * w3 for i in range(3))


_CACHE = {}


def _lut_cacheado(path):
    k = (str(path), Path(path).stat().st_mtime)
    if k not in _CACHE:
        _CACHE[k] = ler_cube(path)
    return _CACHE[k]


def valores_lut(conv_path, p, pasta_looks, size=17):
    """O mesmo LUT do export, mas direto na memória (para a prévia ao vivo): lista r,g,b (R mais rápido)."""
    p = completar(p)
    look_path = Path(pasta_looks) / p["look"] if p.get("look") else None
    conv = _lut_cacheado(conv_path) if conv_path else None
    look = _lut_cacheado(look_path) if look_path and Path(look_path).exists() and p["look_pct"] > 0 else None
    mix = float(p["look_pct"]) / 100.0
    gk = _ganhos(p) or []
    meu = meu_lut(p)
    if conv:
        calibrar(conv)
    m = size - 1
    out = []
    for bi in range(size):
        for gi in range(size):
            for ri in range(size):
                out.extend(_pixel(ri, gi, bi, m, p, gk, conv, look, mix, meu))
    return out


def assar_lut(conv_path, p, pasta, size=33):
    """LUT final (Log da câmera -> imagem pronta). Fica em cache pelo conjunto de ajustes."""
    p = completar(p)
    look_path = Path(pasta) / p["look"] if p.get("look") else None
    if look_path and not look_path.exists():
        look_path = None
    meu_path = Path(PASTA_MEUS) / Path(p["lut"]).name if p.get("lut") and PASTA_MEUS else None
    meu_mt = meu_path.stat().st_mtime if meu_path and meu_path.exists() else None
    chave = hashlib.md5(repr((str(conv_path), conv_path and Path(conv_path).stat().st_mtime, str(look_path),
                              sorted(p.items()), size, meu_mt)).encode()).hexdigest()[:12]
    out = Path(pasta) / f"look_{chave}.cube"
    if out.exists():
        return out
    conv = _lut_cacheado(conv_path) if conv_path else None
    look = _lut_cacheado(look_path) if look_path and p["look_pct"] > 0 else None
    mix = float(p["look_pct"]) / 100.0
    gk = _ganhos(p) or []
    meu = meu_lut(p)
    if conv:
        calibrar(conv)
    m = size - 1
    linhas = [f'TITLE "Gyroflow Auto cor {chave}"', f"LUT_3D_SIZE {size}"]
    for bi in range(size):
        for gi in range(size):
            for ri in range(size):
                c = _pixel(ri, gi, bi, m, p, gk, conv, look, mix, meu)
                linhas.append(f"{c[0]:.6f} {c[1]:.6f} {c[2]:.6f}")
    tmp = out.with_suffix(".tmp")
    tmp.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    tmp.replace(out)
    return out


# ---------------------------------------------------------------- efeitos (ffmpeg)
def filtros_efeitos(p, largura=3840, altura=None, semente=0):
    """Cadeia ffmpeg (entrada/saída gbrp16le) com halation, bloom, grão e vinheta. "" se nada ligado.
    O brilho (halation/bloom) é calculado em 1/4 da resolução e ampliado: mesmo visual, ~10x mais rápido.
    O raio acompanha a resolução, para o preview pequeno ficar igual ao vídeo final."""
    p = completar(p)
    altura = altura or int(largura * 9 / 16)
    esc = largura / 1920.0
    pw, ph = max(16, (largura // 4) // 2 * 2), max(16, (altura // 4) // 2 * 2)
    partes = []
    hal, blo = float(p["halation"]), float(p["bloom"])
    limiar = "lutrgb=r='clip((val-{t}*maxval)*{k},0,maxval)':g='clip((val-{t}*maxval)*{k},0,maxval)':b='clip((val-{t}*maxval)*{k},0,maxval)'"
    etapas = []
    if hal > 0:
        sig = max(0.5, (6 + 40 * float(p["halation_raio"])) * esc / 4)
        etapas.append((limiar.format(t=0.72, k=3.5) + f",gblur=sigma={sig:.2f},"
                       "colorchannelmixer=rr=1:rg=0:rb=0:gr=0.28:gg=0.08:gb=0:br=0.05:bg=0:bb=0.02", 0.9 * hal))
    if blo > 0:
        sig = max(0.5, 60 * esc / 4)
        etapas.append((limiar.format(t=0.6, k=2.5) + f",gblur=sigma={sig:.2f}", 0.6 * blo))
    if etapas:
        n = len(etapas)
        cad = f"split={n + 1}[base]" + "".join(f"[e{i}]" for i in range(n)) + ";"
        for i, (f, _) in enumerate(etapas):
            cad += f"[e{i}]scale={pw}:{ph}:flags=area,{f},scale={largura}:{altura}:flags=bicubic,format=gbrp16le[e{i}x];"
        atual = "base"
        for i, (_, op) in enumerate(etapas):
            cad += f"[{atual}][e{i}x]blend=all_mode=screen:all_opacity={op:.3f}[m{i}];"
            atual = f"m{i}"
        partes.append(cad + f"[{atual}]null")
    if float(p["grao"]) > 0:
        partes.append(f"noise=alls={int(4 + 22 * float(p['grao']))}:allf=t:all_seed={semente}")
    if float(p["vinheta"]) > 0:
        partes.append(f"vignette=angle={0.25 + 0.6 * float(p['vinheta']):.3f}")
    return ",".join(partes)

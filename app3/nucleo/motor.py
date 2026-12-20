"""Motor FlowFPV: estabilização própria (caminho ótimo com zoom que respira devagar) + anti-jello.

Do Gyroflow só vêm os dados (giro de cada quadro, giro bruto de alta taxa e o perfil da lente);
o caminho da câmera, o zoom e a correção do rolling shutter são calculados aqui.
"""
import math
import os
import struct
from collections import deque

import numpy as np

# ---------- quaternions (w, x, y, z) ----------


def qn(a):
    return a / np.linalg.norm(a, axis=-1, keepdims=True)


def conj(a):
    return a * np.array([1, -1, -1, -1])


def qmul(a, b):
    w1, x1, y1, z1 = np.moveaxis(a, -1, 0)
    w2, x2, y2, z2 = np.moveaxis(b, -1, 0)
    return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                     w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], -1)


def q2v(q):
    q = qn(q)
    q = np.where(q[:, :1] < 0, -q, q)
    s = np.linalg.norm(q[:, 1:], axis=1, keepdims=True)
    return q[:, 1:] / np.maximum(s, 1e-12) * (2 * np.arctan2(s, q[:, :1]))


def v2q(v):
    a = np.linalg.norm(v, axis=1, keepdims=True)
    return np.concatenate([np.cos(a / 2), v / np.maximum(a, 1e-12) * np.sin(a / 2)], 1)


def matrizes(org, stab):
    """Correção de cada quadro como matriz 3x3 (a mesma conta do shader da prévia)."""
    r = qn(qmul(conj(qn(org)), qn(stab)))
    w, x, y, z = r[:, 0], r[:, 1], -r[:, 2], -r[:, 3]
    return np.stack([np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
                     np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
                     np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1)], -2)


def _slerp(a, b, t):
    d = float(np.dot(a, b))
    if d < 0:
        b, d = -b, -d
    if d > 0.9995:
        r = a + t * (b - a)
        return r / np.linalg.norm(r)
    th = math.acos(min(1.0, d))
    s = math.sin(th)
    return (math.sin((1 - t) * th) * a + math.sin(t * th) * b) / s


def _suavizar(q, dt, tc):
    al = 1 - math.exp(-dt / tc)
    f = qn(q.copy())
    for i in range(1, len(f)):
        f[i] = _slerp(f[i - 1], f[i], al)
    for i in range(len(f) - 2, -1, -1):
        f[i] = _slerp(f[i + 1], f[i], al)
    return f


def _janela_max(x, w):
    w = max(1, int(w))
    n = len(x)
    pad = np.concatenate([np.full(w, -np.inf), x, np.full(w, -np.inf)])
    out = np.empty(n)
    dq = deque()
    for i in range(len(pad)):
        while dq and pad[dq[-1]] <= pad[i]:
            dq.pop()
        dq.append(i)
        if dq[0] <= i - 2 * w - 1:
            dq.popleft()
        if i >= 2 * w:
            out[i - 2 * w] = pad[dq[0]]
    return out


def _gauss(x, sig):
    if sig < 0.5:
        return x
    k = np.exp(-0.5 * (np.arange(-int(3 * sig), int(3 * sig) + 1) / sig) ** 2)
    k /= k.sum()
    p = np.concatenate([np.full(len(k) // 2, x[0]), x, np.full(len(k) // 2, x[-1])])
    return np.convolve(p, k, "valid")


# ---------- geometria do recorte (igual à da prévia) ----------


N_INV = 1024
TH_SAIDA = math.radians(88)


def tabela_saida(lente, pct):
    """Correção de lente parcial: o raio na saída é uma mistura do olho de peixe da câmera com o reto
    (u = (1-a)·d(θ) + a·tan θ). Devolve (u_max, tabela u -> θ com N_INV pontos) ou (0, None) quando a = 100%."""
    a = max(0.0, min(1.0, pct / 100))
    if a >= 0.999:
        return 0.0, None
    tab = np.asarray(lente["tabela"], float)
    th = np.linspace(0, min(TH_SAIDA, lente["theta_max"]), 4096)
    x = th / lente["theta_max"] * (len(tab) - 1)
    i = np.clip(np.floor(x).astype(int), 0, len(tab) - 2)
    d = (tab[i] + (tab[i + 1] - tab[i]) * (x - i)) / lente["fx"]
    u = np.maximum.accumulate((1 - a) * d + a * np.tan(th))
    umax = float(u[-1])
    inv = np.interp(np.linspace(0, umax, N_INV), u, th)
    return umax, inv


class Geo:
    def __init__(self, lente, saida, fonte, n=24, lente_pct=100):
        self.l = lente
        self.tab = np.asarray(lente["tabela"], float)
        self.umax, self.inv = tabela_saida(lente, lente_pct)
        ow, oh = saida
        t = np.linspace(-.5, .5, n)
        borda = np.concatenate([np.stack([t, np.full(n, -.5)], 1), np.stack([t, np.full(n, .5)], 1),
                                np.stack([np.full(n, -.5), t], 1), np.stack([np.full(n, .5), t], 1)])
        self.o = borda * np.array([ow, oh])
        self.base = lente["fx"] * (ow / fonte[0])

    def raio(self, th):
        x = th / self.l["theta_max"] * (len(self.tab) - 1)
        i = np.clip(np.floor(x).astype(int), 0, len(self.tab) - 2)
        return self.tab[i] + (self.tab[i + 1] - self.tab[i]) * (x - i)

    def raios(self, o, Fo):
        """Pixels da saída (centrados) -> direção no referencial estabilizado (z = 1)."""
        u = o / Fo
        if self.inv is None:
            return np.concatenate([u, np.ones(u.shape[:-1] + (1,))], -1)
        n = np.linalg.norm(u, axis=-1, keepdims=True)
        th = np.interp(np.minimum(n, self.umax), np.linspace(0, self.umax, N_INV), self.inv)
        return np.concatenate([u / np.maximum(n, 1e-12) * np.tan(th), np.ones(u.shape[:-1] + (1,))], -1)

    def dentro(self, R, fov):
        Fo = self.base / np.maximum(fov, 0.05)
        v = self.raios(self.o[None], Fo[:, None, None])
        # r = v · Rᵀ escrito à mão (3 termos): o matmul em lote passa pela BLAS, e a OpenBLAS do numpy que vai
        # no app dava quadros errados quando chamada de várias threads (zoom 2x no 9:16 do FlowFPV)
        Rt = R[:, None]
        r = v[..., 0:1] * Rt[..., :, 0] + v[..., 1:2] * Rt[..., :, 1] + v[..., 2:3] * Rt[..., :, 2]
        rxy = np.linalg.norm(r[..., :2], axis=-1)
        th = np.arctan2(rxy, r[..., 2])
        tm = self.l["theta_max"]
        ok = th < tm
        s = np.array(self.l["c"]) + r[..., :2] / np.maximum(rxy, 1e-9)[..., None] * self.raio(np.minimum(th, tm))[..., None]
        cw, ch = self.l["calib"]
        ok &= (s[..., 0] >= 0) & (s[..., 0] <= cw) & (s[..., 1] >= 0) & (s[..., 1] <= ch)
        return ok.all(-1)

    def fov_max(self, R, passos=16):
        """Maior campo de visão sem borda preta, por quadro (bisseção). Takes longos vão em pedaços, em
        paralelo (o numpy solta a trava do Python nas contas grandes): mesmo resultado, ~3x mais rápido."""
        n = len(R)
        if n < 1200:
            return self._fov_max(R, passos)
        from concurrent.futures import ThreadPoolExecutor
        k = min(8, max(2, (os.cpu_count() or 4)))
        cortes = np.array_split(np.arange(n), k)
        with ThreadPoolExecutor(k) as ex:
            partes = list(ex.map(lambda c: self._fov_max(R[c], passos), cortes))
        return np.concatenate(partes)

    def _fov_max(self, R, passos):
        lo, hi = np.full(len(R), 0.2), np.full(len(R), 1.8)
        for _ in range(passos):
            mid = (lo + hi) / 2
            ok = self.dentro(R, mid)
            lo = np.where(ok, mid, lo)
            hi = np.where(ok, hi, mid)
        return lo


# ---------- caminho ótimo (o take inteiro numa conta em faixa; por trechos só fora do Mac) ----------

_A = {}


def _matriz(n, w2, w3, rho, w1=0.0):
    k = (n, round(w1, 6), round(w2, 6), round(w3, 6), rho)
    if k not in _A:
        if len(_A) > 6:
            _A.clear()
        D1 = np.diff(np.eye(n), 1, axis=0)
        D2 = np.diff(np.eye(n), 2, axis=0)
        D3 = np.diff(np.eye(n), 3, axis=0)
        Q = w1 * D1.T @ D1 + w2 * D2.T @ D2 + w3 * D3.T @ D3
        _A[k] = np.linalg.inv((1.0 + rho) * np.eye(n) + Q)
    return _A[k]


# ---- sistema em faixa (a matriz do suavizador só tem 3 diagonais de cada lado): resolvido pela LAPACK do
# Accelerate (macOS), dezenas de vezes mais rápido que multiplicar pela inversa cheia; fora do Mac, a inversa.
_BANDA = {}
try:
    import ctypes as _ct
    _LAPACK = _ct.CDLL("/System/Library/Frameworks/Accelerate.framework/Accelerate")
    _LAPACK.dpbtrf_, _LAPACK.dpbtrs_   # noqa: B018 (confere que existem)
except (OSError, AttributeError):
    _LAPACK = None


def _fator_banda(n, w2, w3, rho, kd=3, w1=0.0):
    """Cholesky em faixa de (1+rho)I + w1 D1'D1 + w2 D2'D2 + w3 D3'D3, guardado; None se não der."""
    k = (n, round(w1, 6), round(w2, 6), round(w3, 6), rho)
    if k in _BANDA:
        return _BANDA[k]
    if _LAPACK is None:
        return None
    if len(_BANDA) > 24:
        _BANDA.clear()
    # a mesma matriz da versão densa, montada direto na faixa (sem multiplicar matrizes cheias: além de mais
    # leve, não passa pela biblioteca de contas, que errava quando dois vídeos calculavam ao mesmo tempo)
    AB = np.zeros((kd + 1, n), order="F")
    AB[kd] = 1.0 + rho
    for peso, coef in ((w1, (-1.0, 1.0)), (w2, (1.0, -2.0, 1.0)), (w3, (-1.0, 3.0, -3.0, 1.0))):
        m = n - len(coef) + 1          # linhas do operador de diferença
        if m <= 0 or not peso:
            continue
        for a in range(len(coef)):     # cada linha r soma coef[a]*coef[b] em M[r+a, r+b]
            for b in range(a, len(coef)):
                d = b - a              # diagonal d acima da principal: AB[kd-d, j] = M[j-d, j]
                AB[kd - d, b:b + m] += peso * coef[a] * coef[b]
    c = _ct.c_int
    info = c(0)
    _LAPACK.dpbtrf_(_ct.byref(_ct.c_char(b"U")), _ct.byref(c(n)), _ct.byref(c(kd)),
                    AB.ctypes.data_as(_ct.c_void_p), _ct.byref(c(kd + 1)), _ct.byref(info))
    _BANDA[k] = AB if info.value == 0 else None
    return _BANDA[k]


def _resolver_banda(AB, B, kd=3):
    """Resolve M X = B (B: n×k, Fortran) no lugar, com o fator em faixa."""
    c = _ct.c_int
    info = c(0)
    n, k = B.shape
    _LAPACK.dpbtrs_(_ct.byref(_ct.c_char(b"U")), _ct.byref(c(n)), _ct.byref(c(kd)), _ct.byref(c(k)),
                    AB.ctypes.data_as(_ct.c_void_p), _ct.byref(c(kd + 1)), B.ctypes.data_as(_ct.c_void_p),
                    _ct.byref(c(n)), _ct.byref(info))
    return info.value == 0


def _resolver_lote(xs, los, his, w2, w3, it=600, w1=None):
    """min |p-x|² + w2|D²p|² + w3|D³p|² com lo<=p<=hi, para vários trechos de uma vez (x: n×3 cada, w2/w3 por
    eixo). Trechos do mesmo tamanho e eixos com o mesmo peso andam juntos numa multiplicação de matrizes só:
    o mesmo resultado de resolver um por um, muitas vezes mais rápido (a matriz é lida uma vez por passo)."""
    outs = [np.empty_like(x) for x in xs]
    w1 = w1 or [0.0] * xs[0].shape[1]
    grupos = {}
    for e in range(xs[0].shape[1]):
        grupos.setdefault((w1[e], w2[e], w3[e]), []).append(e)
    tamanhos = {}
    for i, x in enumerate(xs):
        tamanhos.setdefault(len(x), []).append(i)
    tarefas = []
    for n, idx in tamanhos.items():
        for (a1, a2, a3), es in grupos.items():
            xe = np.concatenate([xs[i][:, es] for i in idx], 1)
            lo = np.concatenate([los[i][:, es] for i in idx], 1)
            hi = np.concatenate([his[i][:, es] for i in idx], 1)
            # cada coluna é independente: em pedaços, em paralelo (a LAPACK solta a trava do Python)
            pedacos = np.array_split(np.arange(xe.shape[1]), min(4, xe.shape[1]))
            tarefas += [(n, a1, a2, a3, idx, es, c, xe[:, c], lo[:, c], hi[:, c]) for c in pedacos if len(c)]

    def admm(t):
        n, a1, a2, a3, idx, es, c, xe, lo, hi = t
        # rho alto + 600 passos = exatamente o caminho aprovado no laboratório (a convergência parcial
        # deixa o caminho mais macio; resolver "até o fim" encosta na borda e fica menos suave)
        rho = max(1.0, math.sqrt(a2))
        AB = _fator_banda(n, a2, a3, rho, w1=a1)
        A = None if AB is not None else _matriz(n, a2, a3, rho, a1)
        xe = np.asfortranarray(xe)
        z = np.clip(xe, lo, hi)
        u = np.zeros_like(xe)
        p = np.empty_like(xe, order="F")
        for _ in range(it):
            if A is None:
                np.multiply(z - u, rho, out=p)
                p += xe
                if not _resolver_banda(AB, p):
                    A = _matriz(n, a2, a3, rho, a1)
                    p = A @ (xe + rho * (z - u))
            else:
                p = A @ (xe + rho * (z - u))
            np.clip(p + u, lo, hi, out=z)
            u += p - z
        return z

    # os fatores primeiro (uma vez cada), depois as contas em paralelo
    for t in tarefas:
        _fator_banda(t[0], t[2], t[3], max(1.0, math.sqrt(t[2])), w1=t[1])
    if len(tarefas) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(min(8, len(tarefas))) as ex:
            res = list(ex.map(admm, tarefas))
    else:
        res = [admm(t) for t in tarefas]
    for (n, a1, a2, a3, idx, es, c, *_), z in zip(tarefas, res):
        k = len(es)
        for col, zc in zip(c, z.T):
            j, e = divmod(int(col), k)
            outs[idx[j]][:, es[e]] = zc
    return outs


def _resolver(x, lo, hi, w2, w3, it=600, w1=None):
    return _resolver_lote([x], [lo], [hi], w2, w3, it, w1)[0]


def _por_trechos(x, lo, hi, w2, w3, trecho=900, sobra=240, w1=None, it=600):
    n = len(x)
    if n <= trecho + sobra:
        return _resolver(x, lo, hi, w2, w3, it, w1=w1)
    passo = trecho
    cortes = []
    a = 0
    while a < n:
        i0, i1 = max(0, a - sobra), min(n, a + passo + sobra)
        if i1 - i0 < trecho + 2 * sobra and i0 > 0:
            i0 = max(0, i1 - (trecho + 2 * sobra))
        cortes.append((i0, i1))
        a += passo
    ps = _resolver_lote([x[i0:i1] for i0, i1 in cortes], [lo[i0:i1] for i0, i1 in cortes],
                        [hi[i0:i1] for i0, i1 in cortes], w2, w3, it, w1=w1)
    out = np.zeros_like(x)
    peso = np.zeros((n, 1))
    for (i0, i1), p in zip(cortes, ps):
        w = np.ones(i1 - i0)
        r = min(sobra, (i1 - i0) // 4)
        if i0 > 0:
            w[:r] = np.linspace(0, 1, r)
        if i1 < n:
            w[-r:] = np.linspace(1, 0, r)
        out[i0:i1] += p * w[:, None]
        peso[i0:i1, 0] += w
    return out / np.maximum(peso, 1e-9)


def _resolver_inteiro(x, lo, hi, w1s, w2s, w3s, it=1000, alfa=1.7):
    """min |p-x|² + w1|Dp|² + w2|D²p|² + w3|D³p|² com lo<=p<=hi, no take inteiro, eixo por eixo (None se a
    conta em faixa falhar). Parte do caminho livre exato (uma conta só); o ADMM sobre-relaxado só acerta onde a
    borda aperta, até o fim (parar no meio deixava as curvas lentas menos macias). Sem cortar em trechos: as
    emendas deixavam vazar tremida."""
    n = len(x)
    tarefas = []
    for e in range(x.shape[1]):
        w1, w2, w3 = w1s[e], w2s[e], w3s[e]
        rho = max(1.0, math.sqrt(w2))
        A0, AB = _fator_banda(n, w2, w3, 0.0, w1=w1), _fator_banda(n, w2, w3, rho, w1=w1)
        if A0 is None or AB is None:
            return None
        tarefas.append((e, A0, AB, rho))

    def eixo(t):
        e, A0, AB, rho = t
        xe = np.asfortranarray(x[:, e:e + 1], dtype=float)
        l, h = lo[:, e:e + 1], hi[:, e:e + 1]
        livre = xe.copy(order="F")
        if not _resolver_banda(A0, livre):
            return None
        if ((livre >= l) & (livre <= h)).all():
            return livre[:, 0]
        z = np.clip(livre, l, h)
        u = np.zeros_like(xe)
        p = np.empty_like(xe, order="F")
        for _ in range(it):
            np.multiply(z - u, rho, out=p)
            p += xe
            if not _resolver_banda(AB, p):
                return None
            p *= alfa
            p += (1.0 - alfa) * z
            np.clip(p + u, l, h, out=z)
            u += p - z
        return z[:, 0]

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(len(tarefas)) as ex:   # a LAPACK solta a trava do Python: os eixos andam juntos
        res = list(ex.map(eixo, tarefas))
    if any(r is None for r in res):
        return None
    return np.stack(res, 1)


def _caminho(x, lo, hi, w1, w2, w3, it=None):
    if _LAPACK is not None:
        p = _resolver_inteiro(x, lo, hi, w1, w2, w3, it or 1000)
        if p is not None:
            return p
    return _por_trechos(x, lo, hi, w2, w3, w1=w1, it=it or 600)


def _abrir(mascara, raio):
    """Espalha uma máscara por ±raio quadros."""
    if not mascara.any():
        return mascara.copy()
    if len(mascara) <= 2 * raio + 1:
        return np.ones_like(mascara)
    return np.convolve(mascara.astype(float), np.ones(2 * raio + 1), "same") > 0


def _rampa(z_min, fps, rampa_s, teto):
    jan = max(2, int(rampa_s * fps))
    z = _gauss(_janela_max(z_min, jan // 2), jan / 4)
    z = np.maximum(z, z_min)
    lim = 0.10 / rampa_s / fps * float(np.mean(z))
    for i in range(1, len(z)):
        z[i] = max(z[i], z[i - 1] - lim)
    for i in range(len(z) - 2, -1, -1):
        z[i] = max(z[i], z[i + 1] - lim)
    return np.minimum(z, max(teto, float(z_min.max())))


def _girar_vetor(q, v):
    vq = np.concatenate([np.zeros((len(q), 1)), np.broadcast_to(v, (len(q), 3))], 1)
    return qmul(qmul(q, vq), conj(q))[:, 1:]


def _nivelar(s, forca):
    """Gira em torno do eixo da lente até o horizonte ficar reto (o "para cima" do giro é o eixo Z)."""
    s = qn(s)
    Z = np.array([0, 0, 1.0])
    x = _girar_vetor(s, np.array([1, 0, 0.])) @ Z
    y = _girar_vetor(s, np.array([0, 1, 0.])) @ Z
    a = np.arctan2(-x, y)
    sinal = np.sign(np.median(y)) or 1.0
    a = np.where(np.cos(a) * sinal < 0, a + np.pi, a)
    a = ((a + np.pi) % (2 * np.pi) - np.pi) * forca
    return qmul(s, np.stack([np.cos(a / 2), 0 * a, 0 * a, np.sin(a / 2)], 1))


PADRAO = {"suavidade": 40, "velocidade_zoom": 60, "zoom_base": 110, "zoom_max": 120, "firmeza_horizonte": 33,
          "nivelar": 0, "anti_jello": True}   # o mesmo de estado.PADRAO_ESTAB


def ajustes(estab):
    a = dict(PADRAO)
    a.update({k: v for k, v in (estab or {}).items() if k in PADRAO and v is not None})
    return a


PASSOS_RAPIDO = 120
# Versão do cálculo do caminho: muda quando o resultado muda (a prévia guardada é refeita).
VERSAO = 2
# Pesos do filtro do caminho: velocidade, aceleração e solavanco (multiplicam (T·fps)^2, ^4 e ^6). O termo de
# velocidade amacia a entrada e a saída das curvas (a fluidez que o olho vê); os outros dois cortam a tremida.
FILTRO = (1.5, 0.2, 0.002)
# O zoom é planejado com o filtro de antes (mais justo): o filtro novo trabalha dentro desse zoom, sem pedir mais.
FILTRO_PLANO = (0.0, 0.05, 0.002)
MARGEM_PLANO = 1.1


def _pesos(T, fps, c):
    return ([(t * fps) ** 2 * c[0] for t in T], [(t * fps) ** 4 * c[1] for t in T],
            [(t * fps) ** 6 * c[2] for t in T])


def estabilizar(org, geo: Geo, fps, estab, rapido=False):
    """org: orientação de cada quadro (N×4). Devolve (stab N×4, fov N) — fov = 1/zoom.
    `rapido`: só para a prévia abrir logo; o mesmo caminho com menos passos (o completo entra em seguida)."""
    it = PASSOS_RAPIDO if rapido else None
    a = ajustes(estab)
    suav = 0.4 + 1.6 * a["suavidade"] / 100
    rampa_s = 0.5 + 7.5 * (100 - a["velocidade_zoom"]) / 100    # 60 -> 3,5 s: o zoom quase não respira
    base = max(1.0, a["zoom_base"] / 100)
    teto = max(base, a["zoom_max"] / 100)
    giro = 1.0 + 3.0 * a["firmeza_horizonte"] / 100
    nivel = max(0.0, min(1.0, a["nivelar"] / 100))
    org = qn(np.asarray(org, float))
    n = len(org)
    if getattr(geo, "_pct", None) != estab.get("correcao_lente", 100):
        geo.umax, geo.inv = tabela_saida(geo.l, estab.get("correcao_lente", 100))
        geo._pct = estab.get("correcao_lente", 100)
    amostra = org[::max(1, n // 200)]
    f0 = float(np.median(geo.fov_max(matrizes(amostra, amostra))))
    # ângulos "desenrolados" (soma do giro quadro a quadro, no referencial da câmera)
    w = q2v(qmul(conj(org[:-1]), org[1:]))
    rel = np.vstack([np.zeros((1, 3)), np.cumsum(w, 0)])
    # quanto cada eixo pode desviar para cada zoom
    zs = np.linspace(1.0, 2.2, 25)
    # (as 75 buscas, 25 zooms x 3 eixos, andam juntas: mesma bisseção, uma chamada por passo)
    zz = np.repeat(zs, 3)
    ee = np.tile(np.arange(3), len(zs))
    lo, hi = np.zeros(len(zz)), np.full(len(zz), 0.9)
    q0 = v2q(np.zeros((len(zz), 3)))
    for _ in range(22):
        m = (lo + hi) / 2
        v = np.zeros((len(zz), 3))
        v[np.arange(len(zz)), ee] = m
        ok = geo.dentro(matrizes(q0, v2q(v)), f0 / zz)
        lo = np.where(ok, m, lo)
        hi = np.where(ok, hi, m)
    tab = lo.reshape(len(zs), 3)
    T = [suav, suav, suav * giro]
    # 1) o zoom: quanto o caminho de referência (livre) precisa desviar, com folga, em rampa lenta
    livre = _caminho(rel, rel - 9, rel + 9, *_pesos(T, fps, FILTRO_PLANO))
    r = np.abs(livre - rel)[:, None, :] * MARGEM_PLANO / np.maximum(tab[None], 1e-6)
    cabe = r.max(2) <= 1
    quer = np.where(cabe.any(1), zs[np.argmax(cabe, 1)], zs[-1])
    z1 = _rampa(np.clip(quer, base, teto), fps, rampa_s, teto)
    # 2) dentro desse zoom, o caminho mais macio que cabe. Onde o recorte ainda escapa, a folga aperta só ali
    W = _pesos(T, fps, FILTRO)
    k = np.full(n, 0.8)
    raio = max(1, int(0.5 * fps))
    for _ in range(2 if rapido else 10):
        F = np.stack([np.interp(z1, zs, tab[:, e]) for e in range(3)], 1) * k[:, None]
        p = _caminho(rel, rel - F, rel + F, *W, it)
        s = qmul(org, v2q(p - rel))
        # 2ª passada, no referencial do caminho já achado: somar ângulos com desvio grande deixava passar um
        # pouco do giro bruto (a tremida vazava); aqui o que falta corrigir é pequeno e a soma é exata
        u = q2v(qmul(conj(s[:-1]), s[1:]))
        U = np.vstack([np.zeros((1, 3)), np.cumsum(u, 0)])
        rel2 = U - (p - rel)
        p2 = _caminho(rel2, rel2 - F, rel2 + F, *W, it)
        s = qmul(s, v2q(p2 - U))
        if nivel > 0:
            s = _nivelar(s, nivel)
        fm = geo.fov_max(matrizes(org, s))
        falha = fm < f0 / z1 * 0.999
        if not falha.any():
            break
        k = np.where(_abrir(falha, raio), k * 0.88, k)
        k = np.minimum(k, _gauss(k, raio / 2) + 1e-9)      # sem degrau no aperto
    precisa = np.maximum(f0 / fm, 1.0)
    z = _rampa(precisa, fps, rampa_s, max(teto, float(precisa.max())))
    if estab.get("corte_estatico"):
        z = np.full(n, float(z.max()))
    return s, f0 / z


# ---------- anti-jello: correção por faixas de linhas com o giro de alta taxa ----------

FAIXAS = 32


def calibrar_bruto(org, t_ms, bruto_t_us, bruto_q):
    """Acha a troca de eixos entre o giro bruto (alta taxa) e a orientação da câmera de cada quadro."""
    tt = np.asarray(bruto_t_us, float) / 1000.0
    cq = conj(qn(np.asarray(bruto_q, float)))
    i = np.clip(np.searchsorted(tt, t_ms) - 1, 0, len(tt) - 2)
    qf = cq[i]
    wo = q2v(qmul(conj(org[:-1]), org[1:]))
    wq = q2v(qmul(conj(qf[:-1]), qf[1:]))
    U, _, Vt = np.linalg.svd(wq.T @ wo)
    D = np.diag([1, 1, np.sign(np.linalg.det(Vt.T @ U.T))])
    P = Vt.T @ D @ U.T
    P = np.round(P)            # a troca de eixos é sempre uma permutação com sinais
    if abs(abs(np.linalg.det(P)) - 1) > 1e-6:
        return None
    erro = float(np.degrees(np.linalg.norm(wo - wq @ P.T, axis=1)).mean())
    return {"tt": tt, "cq": cq, "P": P, "erro": erro}


def matrizes_faixas(org, stab, t_ms, cal, leitura_ms, faixas=FAIXAS):
    """N×faixas×3×3: correção de cada faixa de linhas (de cima para baixo) no instante em que foi lida."""
    n = len(org)
    if not cal or not leitura_ms:
        R = matrizes(org, stab)
        return np.repeat(R[:, None], faixas, 1)
    tt, cq, P = cal["tt"], cal["cq"], cal["P"]

    def interp(ts):
        i = np.clip(np.searchsorted(tt, ts) - 1, 0, len(tt) - 2)
        a = ((ts - tt[i]) / np.maximum(tt[i + 1] - tt[i], 1e-9))[..., None]
        q1, q2 = cq[i], cq[i + 1]
        q2 = q2 * np.sign(np.sum(q1 * q2, -1))[..., None]
        return qn(q1 * (1 - a) + q2 * a)
    # as linhas são lidas de t-leitura/2 até t+leitura/2 (centradas no instante do quadro). Medido no contorno
    # céu/árvores de um voo da O4 Pro: com -leitura/2 o anti-jello ACRESCENTAVA micro tremor (cintilação 20,1
    # contra 17,7 sem anti-jello); centrado fica 16,0, melhor que sem e que o Gyroflow (16,5)
    desl = 0.0
    frac = np.arange(faixas) / (faixas - 1) - 0.5
    t0 = np.asarray(t_ms, float) + desl
    q0 = interp(t0)
    qs = interp(t0[:, None] + frac[None] * leitura_ms)                      # N×F×4
    dq = qmul(np.repeat(conj(q0)[:, None], faixas, 1).reshape(-1, 4), qs.reshape(-1, 4))
    dv = q2v(dq) @ P.T
    orgs = qmul(np.repeat(qn(org), faixas, 0), v2q(dv))
    R = matrizes(orgs, np.repeat(qn(stab), faixas, 0))
    return R.reshape(n, faixas, 3, 3)


def gravar_trajeto(caminho, R, fov, t_ms, lente, fonte, saida, lente_pct=100):
    """Arquivo binário que o renderizador da placa de vídeo lê: cabeçalho + lente (+ tabela da correção de lente
    parcial) + por quadro (t, fov, faixas×9)."""
    umax, inv = tabela_saida(lente, lente_pct)
    n, F = R.shape[:2]
    tab = np.asarray(lente["tabela"], np.float32)
    with open(caminho, "wb") as f:
        f.write(b"FFPV1\0\0\0")
        f.write(struct.pack("<9i", n, F, len(tab), int(fonte[0]), int(fonte[1]), int(saida[0]), int(saida[1]),
                            int(lente["calib"][0]), int(lente["calib"][1])))
        f.write(struct.pack("<5f", float(lente["fx"]), float(lente["c"][0]), float(lente["c"][1]),
                            float(lente["theta_max"]), umax))
        f.write(tab.tobytes())
        if inv is not None:
            f.write(np.asarray(inv, np.float32).tobytes())
        bloco = np.concatenate([np.asarray(t_ms, np.float32)[:, None], np.asarray(fov, np.float32)[:, None],
                                R.reshape(n, F * 9).astype(np.float32)], 1)
        f.write(np.ascontiguousarray(bloco).tobytes())

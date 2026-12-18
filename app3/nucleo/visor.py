"""Visor do editor: proxy leve, miniatura, dados da prévia (lente + giro + zoom) e a reprodução
renderizada pelo próprio Gyroflow (imagens gravadas uma a uma, tocadas enquanto ele renderiza)."""
import hashlib
import json
import math
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from . import cor as COR
from . import gyro as G
from . import look as LK
from . import plataforma as P
from . import previa as PV
from .base import CACHE, DADOS, eventos, log
from .midia import FFMPEG, ler_info, no_volume, tamanho_saida

PASTA = DADOS / "proxies"
LARGURA_PROXY = 960
TIRA_N = 60       # quadros da tira de passar o mouse na miniatura
TIRA_L = 240      # largura de cada um (px)
VOO_DE_NOVO_S = 60     # decolagem/pouso falhou: só tenta de novo depois disso (ou se trocarem o Gyroflow nos ajustes)
RENDERIZANDO = {"juntando", "analisando", "estabilizando", "aplicando_cor"}   # a fila está usando a máquina
SEM_GYROFLOW = "o Gyroflow não foi encontrado — instale ou escolha em Ajustes do app"


class FonteAusente(RuntimeError):
    """O vídeo original não está acessível (cartão ou HD desconectado): mensagem que a pessoa entende."""


def _durs(c):
    """Duração de cada parte (s), na ordem: o voo DJI dividido em dois arquivos vira um vídeo só."""
    fontes = c.get("brutos") or c.get("partes") or []
    ds = c.get("partes_dur")
    if ds and len(ds) == len(fontes):
        return list(ds)
    return [float((c.get("info") or {}).get("duracao") or 0)] if len(fontes) <= 1 else None


def _parte(c, ms):
    """(arquivo, info da parte, início da parte em ms) para o tempo `ms` do vídeo emendado."""
    fontes = [Path(x) for x in (c.get("brutos") or c.get("partes"))]
    info = c["info"]
    ds = _durs(c)
    if len(fontes) == 1 or not ds:
        return fontes[0], info, 0.0
    ini = 0.0
    for i, (f, d) in enumerate(zip(fontes, ds)):
        if ms < (ini + d) * 1000 or i == len(fontes) - 1:
            return f, dict(info, duracao=d), ini * 1000
        ini += d
    return fontes[0], info, 0.0


def _ausente(c):
    f = Path((c.get("brutos") or c.get("partes"))[0])
    partes = f.parts
    onde = f"no cartão “{partes[2]}”" if len(partes) > 2 and partes[1] == "Volumes" else "numa pasta"
    msg = (f"O vídeo original está {onde}, que não está conectado. Conecte de novo para ver a prévia "
           "e mudar os ajustes.")
    if any(Path(s).exists() for s in (c.get("saidas") or [])):
        msg += " O vídeo estabilizado continua na pasta do projeto."
    return FonteAusente(msg)


def _impressao(c):
    """Tamanho e data do original: do arquivo, ou os guardados no clipe (cartão tirado)."""
    f = Path((c.get("brutos") or c.get("partes"))[0])
    try:
        st = f.stat()
        return f, st.st_size, st.st_mtime
    except OSError:
        fs = c.get("fonte_st") or _recuperar_impressao(c, f)
        if not fs:
            raise _ausente(c) from None
        return f, fs[0], fs[1]


def _recuperar_impressao(c, f):
    """Clipes de antes de o app guardar a impressão: o tamanho está nas chaves do clipe e a data do arquivo da
    câmera é o início da gravação + a duração (± alguns segundos). Confere contra o nome do vídeo leve, que foi
    feito com a impressão verdadeira."""
    leve = Path(c.get("proxy") or c.get("miniatura") or "").stem.split(".")[0]
    info = c.get("info") or {}
    if len(leve) != 14 or not info.get("inicio"):
        return None
    tams = {int(x.rsplit("|", 1)[1]) for x in (c.get("chaves") or []) if "|" in x and x.rsplit("|", 1)[1].isdigit()}
    base = int(info["inicio"] + ((_durs(c) or [0])[0] or info.get("duracao") or 0))   # data do 1º arquivo
    for tam in tams:
        for d in range(-120, 121):
            mt = float(base + d)
            if hashlib.md5(f"{f}|{tam}|{mt}|".encode()).hexdigest()[:14] == leve:
                return [tam, mt]
    return None


def _chave(c, extra=""):
    f, tam, mt = _impressao(c)
    return hashlib.md5(f"{f}|{tam}|{mt}|{extra}".encode()).hexdigest()[:14]


class Visor:
    def __init__(self, estado):
        self.estado = estado
        self._fila = []
        self._lock = threading.Lock()
        self._acorda = threading.Event()
        self._sessoes = {}          # reprodução pelo Gyroflow: token -> {...}
        self._dados = {}            # cache em memória dos dados da prévia
        self._travas_dados = {}     # uma trava por conjunto de ajustes
        self._mexendo_ate = 0.0     # a pessoa está tocando/pulando na prévia: o vídeo leve espera
        self._voo_falhou = {}       # clipe -> {"t", "msg", "pref"}: não insistir no que acabou de falhar
        self._exato_lock = threading.Lock()   # quadro exato: só um Gyroflow por vez, o mais novo vence
        self._exato_proc = None
        self._exato_vez = 0
        self._soltos = set()        # cartões que vão ser ejetados: nada de ler deles em segundo plano
        PASTA.mkdir(parents=True, exist_ok=True)
        threading.Thread(target=self._preparar_laco, daemon=True, name="proxies").start()
        threading.Thread(target=self._vigiar_sessoes, daemon=True, name="sessoes").start()
        for c in estado.foto()["clipes"]:   # clipes antigos sem miniatura/proxy/tira
            if any(not c.get(x) or not Path(c[x]).exists() for x in ("proxy", "tira")):
                self.preparar(c["id"])

    # ------------------------------------------------------------ proxy + miniatura (em segundo plano)
    def preparar(self, cid, primeiro=False):
        with self._lock:
            if cid in self._fila:
                self._fila.remove(cid)
            self._fila.insert(0, cid) if primeiro else self._fila.append(cid)
        self._acorda.set()

    # ------------------------------------------------------------ cartão saindo
    def soltar(self, vol):
        """O cartão vai ser ejetado: para o vídeo leve que estiver lendo dele (os arquivos abertos seguram o cartão)."""
        self._soltos.add(str(vol))

    def prender(self, vol):
        """O cartão voltou (ou não saiu): o que ficou sem vídeo leve volta para a fila."""
        if str(vol) not in self._soltos:
            return
        self._soltos.discard(str(vol))
        for c in self.estado.foto()["clipes"]:
            if not c.get("proxy") and c.get("estado") != "copiando" and no_volume(c, vol):
                self.preparar(c["id"])

    def _solto(self, cid):
        c = self.estado.clipe(cid) if self._soltos else None
        return bool(c) and any(no_volume(c, v) for v in list(self._soltos))

    def _preparar_laco(self):
        while True:
            self._acorda.wait(2)
            self._acorda.clear()
            while True:
                with self._lock:
                    cid = self._fila.pop(0) if self._fila else None
                if not cid:
                    break
                try:
                    self._preparar(cid)
                except Exception as e:
                    log(f"Prévia: não consegui preparar o vídeo leve de um clipe ({e}).", "aviso")

    def _lembrar_fonte(self, c):
        """Guarda tamanho e data do original no clipe: com o cartão tirado, a prévia já feita continua abrindo."""
        try:
            st = Path((c.get("brutos") or c.get("partes"))[0]).stat()
        except (OSError, IndexError, TypeError):
            return c
        fs = [st.st_size, st.st_mtime]
        if c.get("fonte_st") != fs:
            self.estado.mudar(c["id"], fonte_st=fs)
            c = dict(c, fonte_st=fs)
        return c

    def _somar_partes(self, c):
        """Vídeo em várias partes: guarda a duração de cada uma e a total (a linha do tempo vai até o fim)."""
        fontes = [Path(x) for x in (c.get("brutos") or c.get("partes") or [])]
        if len(fontes) < 2 or _durs(c) or not all(f.exists() for f in fontes):
            return c
        ds = [float((ler_info(str(f)) or {}).get("duracao") or 0) for f in fontes]
        if not all(ds):
            return c
        info = dict(c["info"], duracao=sum(ds))
        self.estado.mudar(c["id"], partes_dur=ds, info=info)
        return dict(c, partes_dur=ds, info=info)

    def _preparar(self, cid):
        c = self.estado.clipe(cid)
        if not c or self._solto(cid):
            return
        c = self._somar_partes(self._lembrar_fonte(c))
        fontes = [Path(x) for x in (c.get("brutos") or c.get("partes")) if Path(x).exists()]
        if not fontes:
            return
        try:   # o giro e o caminho primeiro (segundos): a prévia abre estabilizada antes do vídeo leve (minutos)
            self.dados(cid)
        except Exception:
            pass
        # decolagem e pouso também antes do vídeo leve (segundos, contra minutos num take longo)
        try:
            self._voo(cid, fontes)
        except Exception:
            pass
        k = _chave(c)
        mini = PASTA / f"{k}.jpg"
        prox = PASTA / f"{k}.mp4"
        if not mini.exists():
            dur = (c.get("info") or {}).get("duracao") or 4
            subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{min(dur * 0.3, 8):.2f}", "-i", str(fontes[0]),
                            "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", str(mini)], capture_output=True)
            if mini.exists():
                self.estado.mudar(cid, miniatura=str(mini))
        try:   # tira de passar o mouse na miniatura (segundos): antes do vídeo leve (minutos)
            self._tira(cid, c, fontes, PASTA / f"{k}.tira.jpg")
        except Exception:
            pass
        if not prox.exists():
            tmp = prox.with_suffix(".part.mp4")
            enc = (["-c:v", "h264_videotoolbox", "-b:v", "8M"] if P.IS_MAC else
                   ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"])
            entrada = ["-i", str(fontes[0])] if len(fontes) == 1 else \
                ["-f", "concat", "-safe", "0", "-i", self._lista(fontes, k)]
            rc = self._rodar_leve([FFMPEG, "-v", "error", "-y", *(["-hwaccel", "videotoolbox"] if P.IS_MAC else []),
                                   *entrada, "-vf", f"scale={LARGURA_PROXY}:-2:flags=bicubic,format=yuv420p",
                                   "-an", *enc, "-g", "12", "-color_range", "pc", "-movflags", "+faststart", str(tmp)], cid)
            if self._solto(cid):
                tmp.unlink(missing_ok=True)
                return
            if rc == 0 and tmp.exists():
                tmp.replace(prox)
            else:
                tmp.unlink(missing_ok=True)
        if prox.exists():
            novo = {"proxy": str(prox), "miniatura": str(mini) if mini.exists() else None}
            atual = self.estado.clipe(cid) or {}
            if any(atual.get(k) != v for k, v in novo.items()):   # sem mudança, sem aviso: a interface pede de
                self.estado.mudar(cid, **novo)                     # novo a cada aviso e isso virava um laço
        self._voo(cid, fontes)

    def _tira(self, cid, c, fontes, alvo):
        """Tira de quadros para passar o mouse na miniatura (como no Resolve): TIRA_N quadros espalhados pelo
        vídeo, lado a lado num JPG só. Lê só os quadros-chave do original: ~6 s num voo de 4 min, uma vez."""
        if not alvo.exists():
            dur = sum(float((ler_info(str(f)) or {}).get("duracao") or 0) for f in fontes) if len(fontes) > 1 else \
                float((c.get("info") or {}).get("duracao") or 0)
            if dur <= 0:
                return
            tmp = alvo.with_suffix(".part.jpg")
            entrada = ["-i", str(fontes[0])] if len(fontes) == 1 else \
                ["-f", "concat", "-safe", "0", "-i", self._lista(fontes, _chave(c))]
            subprocess.run([FFMPEG, "-v", "error", "-y", "-skip_frame", "nokey",
                            *(["-hwaccel", "videotoolbox"] if P.IS_MAC else []), *entrada, "-an",
                            "-vf", f"fps={TIRA_N}/{dur:.3f},scale={TIRA_L}:-2,tile={TIRA_N}x1", "-frames:v", "1",
                            "-q:v", "5", "-f", "image2", str(tmp)], capture_output=True, **P.prioridade_baixa())
            if not tmp.exists():
                return
            tmp.replace(alvo)
        if (self.estado.clipe(cid) or {}).get("tira") != str(alvo):
            self.estado.mudar(cid, tira=str(alvo))

    def mexendo(self):
        """A prévia está tocando ou a agulha andou: o vídeo leve pausa por alguns segundos."""
        self._mexendo_ate = time.monotonic() + 4.0
        return {}

    def _rodar_leve(self, cmd, cid=None):
        """Roda o ffmpeg do vídeo leve sem disputar a máquina com a estabilização: enquanto a fila estiver
        trabalhando ele fica congelado e continua de onde parou quando ela terminar. (No Windows de teste, um take
        de 6 s que exportava em 51 s passou de 20 min com o vídeo leve de outro clipe rodando junto.)
        Devolve o código de saída do ffmpeg."""
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                **P.popen_group_kwargs(), **P.prioridade_baixa())
        parado = False
        try:
            while proc.poll() is None:
                if cid and self._solto(cid):      # o cartão vai ser ejetado: larga o arquivo agora
                    break
                # parado enquanto a fila renderiza ou enquanto a pessoa mexe na prévia: o original de 5.3K
                # sai do mesmo disco e do mesmo decodificador, e pular na agulha levava ~3 s com os dois juntos
                ocupada = (time.monotonic() < getattr(self, "_mexendo_ate", 0.0)
                           or any(c.get("estado") in RENDERIZANDO for c in self.estado.foto()["clipes"]))
                if ocupada != parado and P.suspend(proc, ocupada):
                    parado = ocupada
                time.sleep(0.5)
        finally:
            if proc.poll() is None:      # saiu por erro no meio: não deixa o ffmpeg congelado para sempre
                P.suspend(proc, False)
                proc.kill()
                proc.wait()
        return proc.returncode

    def _voo(self, cid, fontes):
        """Decolagem e pouso já na prévia (a linha do tempo mostra o mesmo recorte que vai sair no render)."""
        c = self.estado.clipe(cid)
        if not c:      # excluído enquanto preparava
            return
        auto = c.get("corte_auto")
        if G.voo_atual(auto):
            return
        pref = self.estado.prefs.get("gyroflow") or ""
        falha = self._voo_falhou.get(cid)
        if falha and falha["pref"] == pref and time.monotonic() - falha["t"] < VOO_DE_NOVO_S:
            return   # acabou de falhar do mesmo jeito: não insiste nem enche o histórico
        try:
            exe = self._exe()
            ds = _durs(c) if len(fontes) > 1 else None
            if len(fontes) > 1 and not ds:
                c = self._somar_partes(c)
                ds = _durs(c)
                if not ds:
                    return
            giro, ini, nq = [], 0.0, 0
            # vídeo em várias partes (voo DJI dividido): o giro de cada uma emendado no tempo, senão o pouso
            # caía no fim da primeira parte e a exportação cortava o resto
            for i, f in enumerate(fontes):
                src, _ = G.no_alcance(f, CACHE / f"previa_{cid}")
                gi = G.giro(exe, src, estabilizado=False, acelerometro=True)
                giro += [dict(x, timestamp_ms=x["timestamp_ms"] + ini * 1000, frame=x.get("frame", 0) + nq)
                         for x in gi] if i else gi
                nq += len(gi)
                ini += ds[i] if ds else 0
            novo = G.achar_voo(giro, camera=c.get("camera")) or dict(G.SEM_VOO)
        except Exception as e:
            if not falha or falha["msg"] != str(e):   # a mesma falha só entra uma vez no histórico
                log(f"{c['nome']}: não consegui achar a decolagem e o pouso ({e}).", "aviso")
            self._voo_falhou[cid] = {"t": time.monotonic(), "msg": str(e), "pref": pref}
            return
        self._voo_falhou.pop(cid, None)
        self.estado.mudar(cid, corte_auto=novo)

    def _exe(self):
        """Caminho do Gyroflow, ou um erro que a pessoa entende (em vez de um erro interno do Python)."""
        exe = G.gyroflow(self.estado.prefs.get("gyroflow"))
        if not exe or not Path(exe).exists():
            raise RuntimeError(SEM_GYROFLOW)
        return exe

    def tentar_de_novo(self):
        """Trocaram o Gyroflow nos ajustes: o que tinha falhado por causa dele é calculado de novo."""
        falhos, self._voo_falhou = list(self._voo_falhou), {}
        for cid in falhos:
            if self.estado.clipe(cid):
                self.preparar(cid)

    def _lista(self, fontes, k):
        lista = PASTA / f"{k}.txt"
        lista.write_text("".join(f"file '{str(f).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n"
                                 for f in fontes), encoding="utf-8")
        return str(lista)

    # ------------------------------------------------------------ dados da prévia na placa de vídeo
    def dados(self, cid):
        """Lente (tabela ângulo -> raio), giro e zoom de cada quadro, e o tamanho de saída — tudo do Gyroflow,
        com os ajustes ATUAIS do clipe. ~1 s; fica guardado pelos ajustes."""
        c = self.estado.clipe(cid)
        if not c:
            raise KeyError(cid)
        c = self._somar_partes(self._lembrar_fonte(c))
        estab = c["ajustes"]["estab"]
        np_ = len(c.get("brutos") or c.get("partes") or [])
        extra = json.dumps(estab, sort_keys=True) + (f"|{np_}p" if np_ > 1 else "")
        if estab.get("motor") == "flowfpv":   # caminho calculado aqui: muda com a versão do motor
            from . import motor as MO
            extra += f"|m{MO.VERSAO}"
        k = _chave(c, extra)
        if k in self._dados:
            return self._dados[k]
        # o mesmo cálculo pedido duas vezes (a tela e a preparação) espera o primeiro em vez de refazer
        with self._lock:
            trava = self._travas_dados.setdefault(k, threading.Lock())
        with trava:
            if k in self._dados:
                return self._dados[k]
            return self._dados_calc(c, estab, k)

    def _dados_calc(self, c, estab, k):
        cid = c["id"]
        arq = PASTA / f"{k}.previa.json"
        if arq.exists():
            d = json.loads(arq.read_text(encoding="utf-8"))
            self._dados[k] = d
            return d
        exe = self._exe()
        fontes = [Path(x) for x in (c.get("brutos") or c.get("partes"))]
        if not all(f.exists() for f in fontes):
            raise _ausente(c)
        info = c["info"]
        ds = _durs(c) if len(fontes) > 1 else None
        if len(fontes) > 1 and not ds:
            raise RuntimeError("ainda lendo as partes do vídeo; tente de novo em alguns segundos")
        area = CACHE / f"previa_{cid}"
        ow, oh = tamanho_saida(info["largura"], info["altura"], estab.get("proporcao", "original"))
        q, lente, ini = [], None, 0.0
        # vídeo em várias partes (voo DJI dividido): cada parte é calculada e emendada no tempo
        for i, f in enumerate(fontes):
            inf = dict(info, duracao=ds[i]) if ds else info
            qi, le = self._quadros(exe, f, estab, inf, area)
            q += [[round(x[0] + ini * 1000, 3), *x[1:]] for x in qi]
            lente = lente or le
            ini += ds[i] if ds else 0
        d = {"fps": info.get("fps") or 30, "fonte": [info["largura"], info["altura"]], "saida": [ow, oh],
             "quadros": q, "lente": lente, "proporcao": estab.get("proporcao", "original")}
        arq.write_text(json.dumps(d), encoding="utf-8")
        self._dados[k] = d
        return d

    def _quadros(self, exe, fonte, estab, info, area):
        """Correção e zoom de cada quadro de um arquivo, e a lente: [(t_ms, q0..q3, fov)], lente."""
        src, _ = G.no_alcance(fonte, area)
        p, _ = G.preset(estab, self.estado.prefs, info, area, "x.mp4", src)
        if estab.get("motor") == "flowfpv":
            from . import motor as MO
            from . import proprio as PR
            c2 = PR.caminho(exe, src, estab, info, p)
            r = MO.qn(MO.qmul(MO.conj(c2["org"]), c2["stab"]))
            q = [[round(float(t), 3), round(float(a[0]), 7), round(float(a[1]), 7), round(float(-a[2]), 7),
                  round(float(-a[3]), 7), round(float(f), 5)] for t, a, f in zip(c2["t"], r, c2["fov"])]
            le = dict(c2["lente"])
            umax, inv = MO.tabela_saida(le, estab.get("correcao_lente", 100))
            if inv is not None:
                le.update(u_max=umax, inversa=[round(float(x), 6) for x in inv])
            return q, le
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as ex:   # as duas perguntas ao Gyroflow ao mesmo tempo (~metade do tempo)
            fq = ex.submit(G.giro, exe, src, p)
            fl = ex.submit(self._lente, exe, src, p)
            quadros, lente = sorted(fq.result(), key=lambda x: x["frame"]), fl.result()
        q = []
        for x in quadros:
            o, s_ = x.get("org_quat"), x.get("stab_quat")
            if not o or not s_:
                continue
            r = PV.q_mul(PV.q_conj(o), s_)          # correção: estabilizado -> original (referencial da câmera)
            q.append([round(x["timestamp_ms"], 3), round(r[0], 7), round(r[1], 7), round(-r[2], 7), round(-r[3], 7),
                      round(x.get("fov_scale") or 1.0, 5)])
        return q, lente

    def _lente(self, exe, src, p):
        """Perfil da lente como tabela: para cada ângulo (0..θmax), o raio na imagem em pixels da fonte."""
        # o arquivo passageiro vai para a pasta de trabalho do app: gravar junto do vídeo falhava no cartão
        d = G.projeto_lente(exe, src, p, timeout=120)
        cal = d.get("calibration_data") or {}
        fp = cal.get("fisheye_params") or {}
        K, D = fp.get("camera_matrix"), fp.get("distortion_coeffs") or []
        modelo = cal.get("distortion_model") or "opencv_fisheye"
        dim = cal.get("calib_dimension") or {}
        if not K or not dim.get("w"):
            return None
        fx, cx, cy = K[0][0], K[0][2], K[1][2]
        n, tmax = 512, math.radians(89)
        tab = []
        if modelo == "gopro" and len(D) >= 3:
            # GoPro: ângulo = polinômio(raio / (fx·c1)); invertido por busca
            rr = [i / 20000 for i in range(20001)]
            th, m = [], 0.0
            for r in rr:
                m = max(m, sum(c * r ** i for i, c in enumerate(D)))
                th.append(m)
            j = 0
            for i in range(n):
                t = tmax * i / (n - 1)
                while j < len(th) - 1 and th[j + 1] < t:
                    j += 1
                if th[-1] < t:
                    tab.append(None)
                    continue
                a = (t - th[j]) / max(1e-12, th[j + 1] - th[j])
                tab.append((rr[j] + a * (rr[j + 1] - rr[j])) * fx * D[1])
        elif modelo in ("opencv_fisheye", "") and len(D) >= 4:
            for i in range(n):
                t = tmax * i / (n - 1)
                tab.append(fx * PV._theta_d(t, D[:4]))
        else:
            return None
        ultimo = next((v for v in reversed(tab) if v is not None), 0)
        tab = [v if v is not None else ultimo * 4 for v in tab]   # fora do alcance da lente: joga para fora da imagem
        return {"modelo": modelo, "fx": fx, "c": [cx, cy], "calib": [dim["w"], dim["h"]], "theta_max": tmax,
                "tabela": [round(v, 3) for v in tab]}

    # ------------------------------------------------------------ LUT de cor da prévia
    def lut(self, cid, params=None, tamanho=33):
        """LUT (Log da câmera -> imagem pronta) como lista de floats, para a placa de vídeo.
        Arrastando um controle: 17³ calculado na memória (~30 ms); ao soltar: 33³, igual ao export."""
        c = self.estado.clipe(cid)
        if not c:
            raise KeyError(cid)
        p = LK.completar(params if params is not None else c["ajustes"]["cor"])
        conv = COR.lut_camera(c["camera"])
        if not conv:
            return None
        valores = LK.valores_lut(conv, p, COR.LUTS, size=tamanho)
        return {"n": tamanho, "valores": [round(v, 4) for v in valores]}

    # ------------------------------------------------------------ tocar pelo Gyroflow
    def tocar(self, cid, ini_ms, largura=640):
        """Começa o render do próprio Gyroflow a partir de ini_ms, em PNG pequeno; devolve o token."""
        self.parar_todas()
        c = self.estado.clipe(cid)
        if not c:
            raise KeyError(cid)
        exe = self._exe()
        fonte, info, desl = _parte(c, ini_ms)
        area = CACHE / f"previa_{cid}"
        src, _ = G.no_alcance(fonte, area)
        token = uuid.uuid4().hex[:10]
        pasta = CACHE / f"seq_{token}"
        pasta.mkdir(parents=True, exist_ok=True)
        a = max(0.0, ini_ms - desl)
        fim = min(info["duracao"] * 1000, a + 180_000)
        p, _ = G.preset(c["ajustes"]["estab"], self.estado.prefs, info, pasta, "q_%05d.png", src,
                        trecho=(a, fim), largura_max=largura)
        p["output"].update(codec="PNG Sequence", audio=False, interpolation="Bilinear")
        for k in ("bitrate", "encoder_options", "codec_options"):
            p["output"].pop(k, None)
        proc = subprocess.Popen([exe, str(src), "--preset", json.dumps(p), "-f"], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, **P.escondido())
        self._sessoes[token] = {"proc": proc, "pasta": pasta, "lido": 0, "parado": False, "t": time.time(),
                                "cid": cid}
        return {"token": token, "fps": info.get("fps") or 30, "ini_ms": ini_ms,
                "tamanho": [p["output"]["output_width"], p["output"]["output_height"]]}

    def exato(self, cid, ms, largura=1080):
        """O quadro do tempo `ms` renderizado pelo próprio Gyroflow (igual ao vídeo final), em PNG; ~0,8 s.
        Fica guardado pelos ajustes; pedido novo cancela o anterior (a agulha andou)."""
        c = self.estado.clipe(cid)
        if not c:
            raise KeyError(cid)
        info = c["info"]
        fps = info.get("fps") or 30
        n = max(0, int(round(ms / 1000 * fps)))
        largura = max(320, min(1920, int(largura) // 16 * 16))
        estab = c["ajustes"]["estab"]
        k = _chave(c, json.dumps(estab, sort_keys=True))
        pasta = PASTA / "exatos" / k
        alvo = pasta / f"{n:06d}_{largura}.png"
        if alvo.exists():
            return {"arquivo": str(alvo), "n": n}
        with self._exato_lock:
            ant = self._exato_proc
            if ant and ant.poll() is None:
                ant.kill()
            self._exato_vez += 1
            vez = self._exato_vez
        exe = self._exe()
        fonte, info, desl = _parte(c, ms)
        if not fonte.exists():
            raise _ausente(c)
        area = CACHE / f"previa_{cid}"
        src, _ = G.no_alcance(fonte, area)
        tmp = CACHE / f"exato_{uuid.uuid4().hex[:8]}"
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            # começo no quadro n e meio quadro de duração: o Gyroflow entrega exatamente o quadro n (medido)
            a = max(0.0, n / fps * 1000 - desl)
            p, _ = G.preset(estab, self.estado.prefs, info, tmp, "q_%05d.png", src, trecho=(a, a + 500 / fps),
                            largura_max=largura)
            p["output"].update(codec="PNG Sequence", audio=False)
            for x in ("bitrate", "encoder_options", "codec_options"):
                p["output"].pop(x, None)
            proc = subprocess.Popen([exe, str(src), "--preset", json.dumps(p), "-f"], stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, **P.escondido())
            with self._exato_lock:
                self._exato_proc = proc
            proc.wait(timeout=60)
            if vez != self._exato_vez:
                return {"cancelado": True}
            pngs = sorted(tmp.glob("q_*.png"))
            if not pngs:
                raise RuntimeError("o Gyroflow não devolveu o quadro")
            pasta.mkdir(parents=True, exist_ok=True)
            pngs[0].replace(alvo)
            self._limpar_exatos(pasta.parent)
            return {"arquivo": str(alvo), "n": n}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def hsp(self, cid, ms, segundos=4.0):
        """Prévia de verdade do HyperSmooth Pro: `segundos` a partir de `ms` passam pelo GoPro Player (o mesmo
        caminho da exportação, com os ajustes do clipe) e voltam como um vídeo curto para tocar no editor.
        Fica guardada pelos ajustes. O Player pisca na frente uns 3 s, como na exportação."""
        from . import hsp as HSP
        c = self.estado.clipe(cid)
        if not c:
            raise KeyError(cid)
        if c.get("camera") != "GoPro" or not P.IS_MAC:
            raise ValueError("o HyperSmooth Pro só funciona com vídeo de GoPro, no Mac")
        if not HSP.instalado():
            raise ValueError("o GoPro Player não está instalado")
        if HSP._UM.locked():
            raise ValueError("o GoPro Player está exportando um vídeo da fila agora; tente quando ele terminar")
        info = c["info"]
        dur = info["duracao"] * 1000
        ini = max(0.0, min(float(ms), dur - segundos * 1000))
        fim = min(dur, ini + segundos * 1000)
        estab = c["ajustes"]["estab"]
        k = _chave(c, json.dumps(estab, sort_keys=True))
        pasta = PASTA / "hsp"
        pasta.mkdir(parents=True, exist_ok=True)
        alvo = pasta / f"{k}_{int(ini)}.mp4"
        if alvo.exists():
            return {"arquivo": str(alvo), "ini_ms": ini, "fim_ms": fim}
        fonte = Path((c.get("brutos") or c.get("partes"))[0])
        if not fonte.exists():
            raise _ausente(c)
        tmp = CACHE / f"hspprev_{uuid.uuid4().hex[:8]}"
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            pedaco = tmp / f"{fonte.stem}_previa.MP4"
            a, b = HSP.cortar(fonte, pedaco, ini, fim)
            saida = tmp / f"{fonte.stem}_previa_hsp.mp4"
            HSP.estabilizar(pedaco, saida, estab, info, (b - a) / 1000, mbps=40)
            if not saida.exists():
                raise RuntimeError("o GoPro Player não devolveu a prévia")
            shutil.move(str(saida), str(alvo))
            for f in sorted(pasta.glob("*.mp4"), key=lambda f: f.stat().st_mtime)[:-12]:   # só cache
                f.unlink(missing_ok=True)
            return {"arquivo": str(alvo), "ini_ms": a, "fim_ms": b}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _limpar_exatos(self, raiz, guardar=400):
        """Os quadros exatos são só cache: fica no máximo `guardar` (os mais novos)."""
        try:
            fs = sorted(raiz.glob("*/*.png"), key=lambda f: f.stat().st_mtime)
            for f in fs[:-guardar]:
                f.unlink(missing_ok=True)
        except OSError:
            pass

    def quadro(self, token, n):
        """Caminho do PNG n (1..) se já estiver pronto; None se ainda não; False se acabou."""
        s = self._sessoes.get(token)
        if not s:
            return False
        f = s["pasta"] / f"q_{n:05d}.png"
        vivo = s["proc"].poll() is None
        pronto = f.exists() and ((s["pasta"] / f"q_{n + 1:05d}.png").exists() or not vivo)
        s["lido"] = max(s["lido"], n)
        s["t"] = time.time()
        if pronto:
            return f
        return None if vivo else False

    def parar(self, token):
        s = self._sessoes.pop(token, None)
        if s:
            if s["proc"].poll() is None:
                P.suspend(s["proc"], False)
                s["proc"].kill()
            shutil.rmtree(s["pasta"], ignore_errors=True)

    def parar_todas(self):
        for t in list(self._sessoes):
            self.parar(t)

    def _vigiar_sessoes(self):
        """Apaga o que já foi mostrado e segura o Gyroflow se ele correr demais na frente (disco)."""
        while True:
            time.sleep(0.25)
            for token, s in list(self._sessoes.items()):
                if time.time() - s["t"] > 20:      # a interface parou de pedir: encerra
                    self.parar(token)
                    continue
                lido = s["lido"]
                for f in list(s["pasta"].glob("q_*.png"))[:400]:
                    try:
                        if int(f.stem[2:]) < lido - 4:
                            f.unlink(missing_ok=True)
                    except ValueError:
                        pass
                vivo = s["proc"].poll() is None
                adiante = (s["pasta"] / f"q_{lido + 240:05d}.png").exists()
                if vivo and adiante and not s["parado"]:
                    P.suspend(s["proc"], True)
                    s["parado"] = True
                elif s["parado"] and not (s["pasta"] / f"q_{lido + 120:05d}.png").exists():
                    P.suspend(s["proc"], False)
                    s["parado"] = False

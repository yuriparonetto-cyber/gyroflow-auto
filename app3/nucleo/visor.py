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
from contextlib import contextmanager
from pathlib import Path

from . import casca as CA
from . import cor as COR
from . import gyro as G
from . import look as LK
from . import plataforma as P
from . import previa as PV
from .base import CACHE, DADOS, eventos, log
from .leitor import Leitor
from .midia import FFMPEG, ler_info, no_volume, tamanho_saida

PASTA = DADOS / "proxies"
TIRA_N = 60       # quadros da tira de passar o mouse na miniatura
TIRA_L = 240      # largura de cada um (px)
LARGURA_PRONTO = 1280   # o vídeo já estabilizado aparece inteiro, sem zoom: um pouco mais nítido que o leve
VOO_DE_NOVO_S = 60     # decolagem/pouso falhou: só tenta de novo depois disso (ou se trocarem o Gyroflow nos ajustes)
RENDERIZANDO = {"juntando", "analisando", "estabilizando", "aplicando_cor"}   # a fila está usando a máquina
SEM_GYROFLOW = "o Gyroflow não foi encontrado — instale ou escolha em Ajustes do app"


class FonteAusente(RuntimeError):
    """O vídeo original não está acessível (cartão ou HD desconectado): mensagem que a pessoa entende."""


_LENTES, _LENTES_VEZ = {}, {}


def lente_do_arquivo(exe, src, p):
    """A lente é a do vídeo, não a dos ajustes: perguntada ao Gyroflow uma vez só. Trocar de motor ou mexer num
    controle faz uma leitura em vez de duas."""
    st = Path(src).stat()
    k = (str(exe), str(src), st.st_size, st.st_mtime)
    with _LENTES_VEZ.setdefault(k, threading.Lock()):
        if not _LENTES.get(k):
            _LENTES[k] = Visor._lente(None, exe, src, p)
        return _LENTES[k] and dict(_LENTES[k])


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


def _tem(caminho):
    return bool(caminho) and Path(caminho).exists()


def _giro_guardado(c):
    """O giro de todas as partes deste clipe já está no computador?"""
    giro = c.get("giro") or []
    return bool(giro) and len(giro) == len(c.get("brutos") or c.get("partes") or []) and all(map(_tem, giro))


def _irmao_da_camera(f):
    """O vídeo leve que a câmera grava junto do original: GX010123.MP4 -> GL010123.LRV (GoPro), …LRF (DJI)."""
    f = Path(f)
    nomes = ["GL" + f.stem[2:] + ".LRV"] if f.stem[:2].upper() in ("GX", "GH") else []
    nomes += [f.stem + ".LRV", f.stem + ".LRF"]
    for n in nomes:
        for x in (n, n.lower()):
            try:
                if (f.parent / x).is_file():
                    return f.parent / x
            except OSError:
                pass
    return None


def _mesma_gravacao(leve, info, dur, inicio):
    """O arquivo leve tem os mesmos quadros do original? A prévia corrige quadro a quadro: tem que bater tudo."""
    fps = info.get("fps") or 0
    if not (fps and dur and info.get("altura") and leve.get("altura")):
        return False
    if inicio and leve.get("inicio") and abs(leve["inicio"] - inicio) > 2:
        return False      # outro vídeo com o mesmo nome (cartão formatado, outra câmera)
    forma, forma_leve = info["largura"] / info["altura"], leve["largura"] / leve["altura"]
    return (abs(leve["fps"] - fps) < 0.02 and abs(leve["duracao"] - dur) <= 1.5 / fps
            and abs(forma_leve / forma - 1) < 0.015)


def _amostra(f, seg):
    """Um quadro bem pequeno (bytes) para comparar dois arquivos."""
    r = subprocess.run([FFMPEG, "-v", "error", "-ss", f"{seg:.3f}", "-i", str(f), "-frames:v", "1", "-vf",
                        "scale=32:32:flags=area,format=yuvj444p", "-f", "rawvideo", "-"], capture_output=True,
                       timeout=30, **P.escondido())
    return r.stdout


def _mesma_imagem(a, b, seg):
    """Mesmo enquadramento e mesma cor (há câmera que grava o leve já com cor pronta, e o original em Log)."""
    qa, qb = _amostra(a, seg), _amostra(b, seg)
    return bool(qa) and len(qa) == len(qb) and sum(abs(x - y) for x, y in zip(qa, qb)) / len(qa) < 8


class Visor:
    _passa, _no_rapido, _mexendo_ate, _soltos, _abrindo = None, False, 0.0, (), 0

    def __init__(self, estado):
        self.estado = estado
        self._fila_camera = []      # 1º: trazer o vídeo leve que a câmera já gravou (~1 s cada), de todos
        self._fila = []             # 2º: giro, decolagem/pouso, miniatura e tira (segundos)
        self._fila_leve = []        # 3º, em separado: o vídeo leve mais nítido, feito do original (minutos)
        self._aberto = None         # o clipe que está na tela passa na frente
        self._passa = None          # ele não tem nenhum vídeo leve: quem estiver sendo feito cede a vez
        self._no_rapido = False
        self._leitores = {}         # chave -> Leitor: o original lido a partir da agulha (vira o vídeo leve no fim)
        self._abrindo = 0           # a tela está abrindo um vídeo agora: o resto para de ler o cartão até abrir
        self._nao_deu = set()       # (o quê, chave) que falhou: não insiste até o cartão voltar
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
        threading.Thread(target=self._leve_laco, daemon=True, name="leves").start()
        clipes = estado.foto()["clipes"]
        usados = {c.get("proxy") for c in clipes}
        for f in PASTA.glob("*.camera.mp4"):   # já trocados pelo mais nítido
            if str(f) not in usados:
                f.unlink(missing_ok=True)
        for d in PASTA.glob("*.leitor"):       # leituras que já viraram vídeo leve, ou largadas há muito tempo
            if (PASTA / f"{d.stem}.mp4").exists() or time.time() - d.stat().st_mtime > 7 * 86400:
                shutil.rmtree(d, ignore_errors=True)
        for c in clipes:   # clipes antigos sem miniatura/proxy/tira
            if self.falta(c):
                self.preparar(c["id"])

    # ------------------------------------------------------------ proxy + miniatura (em segundo plano)
    @staticmethod
    def falta(c):
        """Ainda falta alguma coisa da prévia deste clipe (ou só tem o vídeo leve da câmera)?"""
        return not _tem(c.get("proxy")) or not _tem(c.get("tira")) or c["proxy"].endswith(".camera.mp4") \
            or Visor.falta_giro(c)

    @staticmethod
    def falta_giro(c):
        """O giro deste clipe ainda não está guardado no computador, e dá para guardar agora? ([] = vídeo sem giro)"""
        fontes = c.get("brutos") or c.get("partes") or []
        return c.get("giro") != [] and not _giro_guardado(c) and c.get("estado") != "copiando" \
            and bool(fontes) and all(map(_tem, fontes))

    def preparar(self, cid, primeiro=False):
        with self._lock:
            if primeiro:
                self._aberto = cid
            for fila in (self._fila_camera, self._fila):
                if cid in fila:
                    fila.remove(cid)
                fila.insert(0, cid) if primeiro else fila.append(cid)
        self._acorda.set()

    def da_camera(self, cid):
        """Só o vídeo leve da câmera: durante a cópia do cartão a prévia já abre."""
        with self._lock:
            if cid not in self._fila_camera:
                self._fila_camera.append(cid)
        self._acorda.set()

    def _pedir_leve(self, cid):
        with self._lock:
            if cid in self._fila_leve:
                self._fila_leve.remove(cid)
            if cid == self._aberto:
                self._fila_leve.insert(0, cid)
                if not _tem((self.estado.clipe(cid) or {}).get("proxy")):
                    self._passa = cid
            else:
                self._fila_leve.append(cid)

    # ------------------------------------------------------------ cartão saindo
    def soltar(self, vol):
        """O cartão vai ser ejetado: para o vídeo leve que estiver lendo dele (os arquivos abertos seguram o cartão)."""
        self._soltos.add(str(vol))
        for k, le in list(self._leitores.items()):
            if any(Path(vol) in f.parents for f in le.fontes):
                le.encerrar()
                self._leitores.pop(k, None)

    def prender(self, vol):
        """O cartão apareceu (ou não saiu): o que ficou sem vídeo leve volta para a fila."""
        self._soltos.discard(str(vol))
        self._nao_deu.clear()
        for c in self.estado.foto()["clipes"]:
            if c.get("estado") != "copiando" and no_volume(c, vol) and self.falta(c):
                self.preparar(c["id"])

    def guardar_giros(self, vol, limite=60):
        """Antes de ejetar: o giro de todo vídeo deste cartão fica no computador (menos de 1 s por vídeo, e quase
        sempre já está). Sem ele, mudar o motor ou os ajustes depois exigia o cartão de volta."""
        fim = time.monotonic() + limite
        for c in self.estado.foto()["clipes"]:
            if no_volume(c, vol) and self.falta_giro(c) and time.monotonic() < fim:
                try:
                    self._guardar_giro(c)
                except OSError:
                    pass                            # tiraram o cartão no meio

    def _guardar_giro(self, c):
        """Cópia do original sem as imagens, uma por parte (ver casca.py). Devolve os arquivos; [] se não serve."""
        k = _chave(c)
        with self._lock:
            trava = self._travas_dados.setdefault(f"{k}.giro", threading.Lock())
        with trava:
            fontes = [Path(x) for x in c.get("brutos") or c.get("partes") or []]
            alvos = [PASTA / f"{k}.giro{i}.mp4" for i in range(len(fontes))]
            for f, a in zip(fontes, alvos):
                if not a.exists() and not CA.fazer(f, a):
                    alvos = []
                    break
            giro = [str(a) for a in alvos]
            if (self.estado.clipe(c["id"]) or {}).get("giro") != giro:
                self.estado.mudar(c["id"], giro=giro)
            return alvos

    def _para_o_giro(self, c):
        """De onde o Gyroflow lê o giro: da cópia guardada no computador; sem ela, do original."""
        if _giro_guardado(c):
            return [Path(g) for g in c["giro"]]
        fontes = [Path(x) for x in c.get("brutos") or c.get("partes") or []]
        if not fontes or not all(f.exists() for f in fontes):
            raise _ausente(c)
        if c.get("estado") == "copiando" or self._solto(c["id"]):
            return fontes
        try:
            return self._guardar_giro(c) or fontes
        except OSError as e:
            log(f"{c.get('nome')}: não consegui guardar o giro no computador ({e}).", "aviso")
            return fontes

    def saindo(self, p):
        """Este arquivo está num cartão que vai ser ejetado agora? (tocar direto dele seguraria o cartão)"""
        return any(Path(v) in Path(p).parents for v in list(self._soltos))

    def _solto(self, cid):
        c = self.estado.clipe(cid) if self._soltos else None
        return bool(c) and any(no_volume(c, v) for v in list(self._soltos))

    def _preparar_laco(self):
        while True:
            self._acorda.wait(2)
            self._acorda.clear()
            while True:
                while self._tela_usa():
                    time.sleep(0.05)
                with self._lock:
                    camera = bool(self._fila_camera)
                    fila = self._fila_camera if camera else self._fila
                    cid = fila.pop(0) if fila else None
                    self._no_rapido = bool(cid)
                if not cid:
                    break
                try:
                    self._da_camera(cid) if camera else self._preparar(cid)
                except Exception as e:
                    log(f"Prévia: não consegui preparar a prévia de um clipe ({e}).", "aviso")

    def _leve_laco(self):
        while True:
            with self._lock:
                cid = self._fila_leve.pop(0) if self._fila_leve else None
            if not cid:
                for k, le in list(self._leitores.items()):   # a tela já trocou para o vídeo leve
                    if time.monotonic() - le.uso > 60 and (PASTA / f"{k}.mp4").exists():
                        self._leitores.pop(k, None)
                        le.encerrar(apagar=True)
                time.sleep(0.5)
                continue
            try:
                self._leve(cid)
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

    def _da_camera(self, cid):
        """A câmera já grava junto um vídeo leve com os mesmos quadros (GoPro: GL….LRV). Trazer esse arquivo do
        cartão leva ~1 s, contra minutos para fazer outro do original de 5.3K, e ele fica no computador: a prévia
        abre na hora e continua abrindo depois que o cartão é ejetado."""
        c = self.estado.clipe(cid)
        if not c or _tem(c.get("proxy")) or self._solto(cid):
            return
        c = self._lembrar_fonte(c)
        try:
            k = _chave(c)
        except FonteAusente:
            return
        alvo = next((x for x in (PASTA / f"{k}.mp4", PASTA / f"{k}.camera.mp4") if x.exists()), None)
        if not alvo:
            if ("camera", k) in self._nao_deu:
                return
            alvo = self._trazer_da_camera(c, k)
            if not alvo:
                self._nao_deu.add(("camera", k))
                return
        self.estado.mudar(cid, proxy=str(alvo))

    def _trazer_da_camera(self, c, k):
        info = c.get("info") or {}
        for fontes in (c.get("partes") or [], c.get("brutos") or []):
            leves = [_irmao_da_camera(f) for f in fontes]
            if not leves or not all(leves):
                continue
            ds = _durs(self._somar_partes(c)) or []
            if len(ds) != len(leves) or not all(
                    _mesma_gravacao(ler_info(x), info, d, None if i else info.get("inicio"))
                    for i, (x, d) in enumerate(zip(leves, ds))):
                continue
            if Path(fontes[0]).exists() and not _mesma_imagem(leves[0], fontes[0], min(ds[0] * 0.3, 8)):
                continue
            alvo = PASTA / f"{k}.camera.mp4"
            tmp = PASTA / f"{k}.camera.part.mp4"
            entrada = ["-i", str(leves[0])] if len(leves) == 1 else \
                ["-f", "concat", "-safe", "0", "-i", self._lista(leves, f"{k}.camera")]
            # sem recodificar; a GoPro marca a faixa de brilho errada no arquivo leve (os pixels são iguais aos do
            # original, em faixa cheia): sem corrigir a marca a prévia abria esverdeada
            faixa = ["-bsf:v", "h264_metadata=video_full_range_flag=1", "-color_range", "pc"] \
                if info.get("range") == "pc" else []
            self._rodar_atras([FFMPEG, "-v", "error", "-y", "-nostdin", *entrada, "-map", "0:v:0", "-c", "copy",
                               *faixa, "-movflags", "+faststart", str(tmp)], c["id"])
            if tmp.exists() and abs(ler_info(tmp)["duracao"] - sum(ds)) < 0.5:
                tmp.replace(alvo)
                return alvo
            tmp.unlink(missing_ok=True)
        return None

    def _preparar(self, cid):
        """O que fica pronto em segundos: giro, caminho, decolagem/pouso, miniatura e tira."""
        self._da_camera(cid)
        c = self.estado.clipe(cid)
        if not c or self._solto(cid):
            return
        c = self._somar_partes(self._lembrar_fonte(c))
        fontes = [Path(x) for x in (c.get("brutos") or c.get("partes")) if Path(x).exists()]
        leve = c.get("proxy") if _tem(c.get("proxy")) else None
        if not fontes and not leve:
            return
        if fontes:
            try:   # o giro e o caminho primeiro: a prévia já abre estabilizada
                if self.falta_giro(c):
                    self._guardar_giro(c)
                self.dados(cid)
            except Exception:
                pass
            try:
                self._voo(cid, fontes)
            except Exception:
                pass
        k = _chave(c)
        # miniatura e tira saem do vídeo leve quando ele já existe: do original no cartão a tira levava 30 s
        de = [Path(leve)] if leve else fontes
        mini = PASTA / f"{k}.jpg"
        if not mini.exists():
            dur = (c.get("info") or {}).get("duracao") or 4
            subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{min(dur * 0.3, 8):.2f}", "-i", str(de[0]),
                            "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", str(mini)], capture_output=True,
                           **P.escondido())
        if mini.exists() and c.get("miniatura") != str(mini):
            self.estado.mudar(cid, miniatura=str(mini))
        if ("tira", k) not in self._nao_deu:
            try:   # tira de passar o mouse na miniatura
                self._tira(cid, c, de, PASTA / f"{k}.tira.jpg")
            except Exception:
                pass
            if not (PASTA / f"{k}.tira.jpg").exists():
                self._nao_deu.add(("tira", k))
        if fontes:
            self._pedir_leve(cid)

    def _leve(self, cid):
        """O vídeo leve mais nítido, feito do original (minutos num take longo). A prévia não espera por ele quando
        a câmera já gravou um."""
        if self._passa == cid:
            self._passa = None
        c = self.estado.clipe(cid)
        if not c or self._solto(cid):
            return
        fontes = [Path(x) for x in (c.get("brutos") or c.get("partes")) if Path(x).exists()]
        if not fontes:
            return
        k = _chave(c)
        prox = PASTA / f"{k}.mp4"
        if not prox.exists():
            if ("leve", k) in self._nao_deu:
                return
            fez = self._encher(self._leitor(c, k, fontes), cid, prox)
            if not fez:
                if self._solto(cid) or not self.estado.clipe(cid):
                    return
                if fez is None:               # cedeu a vez para o clipe que abriram agora
                    self._pedir_leve(cid)
                else:
                    self._nao_deu.add(("leve", k))
                return
        if (self.estado.clipe(cid) or {}).get("proxy") != str(prox):   # sem mudança, sem aviso: a interface pede de
            self.estado.mudar(cid, proxy=str(prox))                     # novo a cada aviso e isso virava um laço
        self._voo(cid, fontes)

    @contextmanager
    def na_frente(self):
        """Enquanto a tela abre um vídeo, o cartão é só dela (com três voos importados juntos, o que a pessoa abria
        esperava ~5 s pelos outros)."""
        with self._lock:
            self._abrindo += 1
        try:
            yield
        finally:
            with self._lock:
                self._abrindo -= 1

    def _tela_usa(self):
        """A tela precisa do cartão agora: abrindo um vídeo, ou tocando com pouca folga à frente da agulha."""
        return self._abrindo > 0 or any(le.apertado() for le in list(self._leitores.values()))

    def _rodar_atras(self, cmd, cid=None):
        """ffmpeg curto de segundo plano: congela enquanto a tela precisa do cartão, e larga tudo se ele vai ser
        ejetado."""
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                **P.popen_group_kwargs(), **P.prioridade_baixa())
        parado = False
        try:
            while proc.poll() is None and not self._solto(cid):
                if self._tela_usa() != parado and P.suspend(proc, not parado):
                    parado = not parado
                time.sleep(0.02)
        finally:
            if proc.poll() is None:
                P.suspend(proc, False)
                proc.kill()
                proc.wait()

    # ------------------------------------------------------------ o original lido a partir da agulha
    def _leitor(self, c, k, fontes):
        with self._lock:
            le = self._leitores.get(k)
            if not le or le.fechado or le.erro:
                entrada = ["-i", str(fontes[0])] if len(fontes) == 1 else \
                    ["-f", "concat", "-safe", "0", "-i", self._lista(fontes, f"{k}.leitor")]
                info = c.get("info") or {}
                le = self._leitores[k] = Leitor(PASTA / f"{k}.leitor", entrada, info.get("fps") or 30,
                                                sum(_durs(c) or [info.get("duracao") or 0]), c["id"],
                                                disputado=lambda: self._abrindo > 0, fontes=fontes,
                                                pix=info.get("pix_fmt") or "")
            return le

    def _fluxo_pronto(self, c):
        """O vídeo já estabilizado, lido a partir da agulha como o original: o arquivo final de 5.3K tocado direto
        chega à tela a uns 10 quadros por segundo."""
        f = next((Path(x) for x in c.get("saidas") or [c.get("saida")] if _tem(x)), None)
        if not f:
            raise FileNotFoundError("o vídeo estabilizado não está na pasta do projeto")
        st = f.stat()
        k = "p" + hashlib.md5(f"{f}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()[:13]
        with self._lock:
            for x, le in list(self._leitores.items()):     # os de outros vídeos prontos que ninguém está vendo
                if x[0] == "p" and x != k and time.monotonic() - le.uso > 60:
                    self._leitores.pop(x).encerrar()
            le = self._leitores.get(k)
            if not le or le.fechado or le.erro:
                info = ler_info(f)
                le = self._leitores[k] = Leitor(PASTA / f"{k}.leitor", ["-i", str(f)], info.get("fps") or 30,
                                                info.get("duracao") or 0, c["id"], fontes=[f],
                                                pix=info.get("pix_fmt") or "", largura=LARGURA_PRONTO)
        return k, le

    def fluxo(self, cid, ms=0, pronto=False):
        """O que a tela toca agora: o vídeo leve, se a câmera gravou um, ou o original lido a partir da agulha.
        `pronto`: o vídeo já estabilizado (`ms` conta do começo dele)."""
        with self._lock:
            self._aberto = cid
        c = self.estado.clipe(cid)
        if not c:
            raise KeyError(cid)
        if pronto:
            return self._abrir_leitura(*self._fluxo_pronto(c), ms)
        if _tem(c.get("proxy")):
            return {"proxy": c["proxy"]}
        c = self._somar_partes(self._lembrar_fonte(c))
        fontes = next((fs for fs in ([Path(x) for x in c.get(k) or []] for k in ("brutos", "partes"))
                       if fs and all(f.exists() for f in fs)), None) if c.get("estado") != "copiando" else \
            [Path(x) for x in c.get("partes") or [] if Path(x).exists()]
        if not fontes or self._solto(cid):
            raise _ausente(c)
        k = _chave(c)
        return self._abrir_leitura(k, self._leitor(c, k, fontes), ms)

    @staticmethod
    def _abrir_leitura(k, le, ms):
        r = le.abrir(max(0, min(le.total - 1, int(ms / 1000 * le.num / le.den / 12 + 1e-6))))
        if not r:
            raise RuntimeError(le.erro or "não consegui ler o vídeo")
        return dict(r, k=k)

    def trecho(self, k, v, i, de):
        """Arquivo do pedaço i (-1 = o começo, que diz como decodificar), ou o código da resposta: 410 = acabou esta
        leitura, 204 = o vídeo termina antes, 202 = a agulha já foi para outro ponto."""
        le = self._leitores.get(k)
        if not le or le.fechado or not le.cabeca.exists() or le.versao() != v:
            return 410
        if i < 0:
            return le.cabeca
        return le.pedir(i, de) or (410 if le.erro or le.fechado else 204 if i >= le.total else 202)

    def _encher(self, le, cid, alvo):
        """Segue a leitura até o fim sem disputar a máquina com a estabilização: com a fila trabalhando, só lê o que
        a tela pede. (No Windows de teste, um take de 6 s que exportava em 51 s passou de 20 min com o vídeo leve de
        outro clipe rodando junto.) True = pronto, False = não deu, None = cedeu a vez a outro clipe."""
        try:
            while True:
                if self._solto(cid) or not self.estado.clipe(cid):
                    le.encerrar()
                    return False
                if le.erro:
                    return False
                if le.completo():
                    return le.juntar(alvo)
                if self._passa not in (None, cid):
                    return None
                le.livre = not self._ocupada()
                if le.livre:
                    le.seguir()
                elif time.monotonic() - le.uso > 5:     # ninguém está vendo este: larga o cartão e a placa já
                    le.parar()
                time.sleep(0.3)
        finally:
            le.livre = False
            if time.monotonic() - le.uso > 5:      # ninguém está vendo: solta a placa de vídeo já
                le.parar()

    def _tira(self, cid, c, fontes, alvo):
        """Tira de quadros para passar o mouse na miniatura (como no Resolve): TIRA_N quadros espalhados pelo
        vídeo, lado a lado num JPG só. Lê só os quadros-chave (-discard: nem busca os outros no cartão)."""
        if not alvo.exists():
            dur = sum(float((ler_info(str(f)) or {}).get("duracao") or 0) for f in fontes) if len(fontes) > 1 else \
                float((c.get("info") or {}).get("duracao") or 0)   # (o vídeo leve já vem com as partes emendadas)
            if dur <= 0:
                return
            tmp = alvo.with_suffix(".part.jpg")
            entrada = ["-i", str(fontes[0])] if len(fontes) == 1 else \
                ["-f", "concat", "-safe", "0", "-i", self._lista(fontes, _chave(c))]
            subprocess.run([FFMPEG, "-v", "error", "-y", "-discard", "nokey", "-skip_frame", "nokey",
                            *(["-hwaccel", "videotoolbox"] if P.IS_MAC else []), *entrada, "-an",
                            "-vf", f"fps={TIRA_N}/{dur:.3f},scale={TIRA_L}:-2,tile={TIRA_N}x1", "-frames:v", "1",
                            "-q:v", "5", "-f", "image2", str(tmp)], capture_output=True, **P.prioridade_baixa())
            if not tmp.exists():
                return
            tmp.replace(alvo)
        if (self.estado.clipe(cid) or {}).get("tira") != str(alvo):
            self.estado.mudar(cid, tira=str(alvo))

    def mexendo(self, original=True):
        """A prévia está tocando ou a agulha andou: por alguns segundos as contas de fundo deixam o processador
        para a tela e, se ela lê o original, o vídeo leve pausa."""
        G.tela_tocando_ate = time.monotonic() + 4.0
        if original:
            self._mexendo_ate = G.tela_tocando_ate
        return {}

    def _ocupada(self):
        """Hora de o vídeo leve esperar: a fila renderiza, outro clipe está sendo preparado ou a tela toca o próprio
        original (do mesmo disco e do mesmo decodificador)."""
        return (time.monotonic() < self._mexendo_ate or self._no_rapido or self._tela_usa()
                or any(c.get("estado") in RENDERIZANDO for c in self.estado.foto()["clipes"]))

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
            fontes = self._para_o_giro(c)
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
    def dados(self, cid, rapido=False):
        """Lente (tabela ângulo -> raio), giro e zoom de cada quadro, e o tamanho de saída — tudo do Gyroflow,
        com os ajustes ATUAIS do clipe. ~1 s; fica guardado pelos ajustes. `rapido`: o motor FlowFPV leva ~3 s num
        voo de 5 min; a tela abre com uma versão de 0,5 s ("rapido": true) e pede a completa em seguida."""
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
        if rapido and estab.get("motor") == "flowfpv" and not (PASTA / f"{k}.previa.json").exists():
            return dict(self._montar_dados(c, estab, rapido=True), rapido=True)
        # o mesmo cálculo pedido duas vezes (a tela e a preparação) espera o primeiro em vez de refazer
        with self._lock:
            trava = self._travas_dados.setdefault(k, threading.Lock())
        with trava:
            if k in self._dados:
                return self._dados[k]
            return self._dados_calc(c, estab, k)

    def _dados_calc(self, c, estab, k):
        arq = PASTA / f"{k}.previa.json"
        if arq.exists():
            d = json.loads(arq.read_text(encoding="utf-8"))
            self._dados[k] = d
            return d
        d = self._montar_dados(c, estab)
        arq.write_text(json.dumps(d), encoding="utf-8")
        self._dados[k] = d
        return d

    def _montar_dados(self, c, estab, rapido=False):
        cid = c["id"]
        exe = self._exe()
        fontes = self._para_o_giro(c)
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
            qi, le = self._quadros(exe, f, estab, inf, area, rapido)
            q += [[round(x[0] + ini * 1000, 3), *x[1:]] for x in qi]
            lente = lente or le
            ini += ds[i] if ds else 0
        return {"fps": info.get("fps") or 30, "fonte": [info["largura"], info["altura"]], "saida": [ow, oh],
                "quadros": q, "lente": lente, "proporcao": estab.get("proporcao", "original")}

    def _quadros(self, exe, fonte, estab, info, area, rapido=False):
        """Correção e zoom de cada quadro de um arquivo, e a lente: [(t_ms, q0..q3, fov)], lente."""
        src, _ = G.no_alcance(fonte, area)
        p, _ = G.preset(estab, self.estado.prefs, info, area, "x.mp4", src)
        if estab.get("motor") == "flowfpv":
            from . import motor as MO
            from . import proprio as PR
            c2 = PR.caminho(exe, src, estab, info, p, rapido=rapido)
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
            fl = ex.submit(lente_do_arquivo, exe, src, p)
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

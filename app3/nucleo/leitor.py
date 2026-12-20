"""Leitura do vídeo para a prévia a partir da agulha, do jeito que o Gyroflow lê: a placa de vídeo decodifica o
original (mesmo no cartão), reduz e entrega pedaços de 12 quadros que a tela toca na hora. O 1º sai em ~0,6 s em
qualquer ponto do vídeo e o resto vem a várias vezes a velocidade normal.

Os pedaços ficam guardados pelo número deles; quando não falta nenhum, viram o vídeo leve do clipe. Parar no meio
(renderizar, ejetar o cartão, fechar o app) não perde o que já foi lido."""
import hashlib
import math
import shutil
import struct
import subprocess
import threading
import time
import weakref
from pathlib import Path

from . import plataforma as P
from .midia import FFMPEG, ler_info

QUADROS = 12        # por pedaço: cada um começa num quadro-chave, então pular para qualquer ponto é imediato
ADIANTE_S = 20      # lendo só porque a tela pediu: para quando estiver isto à frente da agulha
LARGURA = 960
NA_PLACA = {"yuv420p": "nv12", "yuvj420p": "nv12", "yuv420p10le": "p010le"}   # formatos que a placa do Mac reduz


_VIVOS = weakref.WeakSet()


def largar(*arquivos):
    """Vão trocar ou apagar estes arquivos: a prévia para de ler. No Windows um arquivo aberto não deixa."""
    alvos = {Path(x) for x in arquivos}
    for le in list(_VIVOS):
        if not le.fechado and alvos.intersection(le.fontes):
            le.encerrar()


def taxa(fps):
    """Quadros por segundo como fração exata (23,976 = 24000/1001): o tempo de cada pedaço não pode escorregar."""
    n = round(fps * 1.001)
    if abs(fps - round(fps)) > 0.004 and abs(fps - n / 1.001) < 0.004:
        return n * 1000, 1001
    return round(fps * 1000), 1000


def _caixa(f):
    """Próxima caixa do MP4 que o ffmpeg escreve: (tipo, bytes), ou (None, b"") no fim."""
    h = f.read(8)
    if len(h) < 8:
        return None, b""
    n, tipo = struct.unpack(">I4s", h)
    corpo = f.read(n - 8)
    return (tipo, h + corpo) if len(corpo) == n - 8 else (None, b"")


def _quadros_de(moof):
    i = moof.index(b"trun")
    return struct.unpack(">I", moof[i + 8:i + 12])[0]


def _no_tempo(moof, n, den):
    """O pedaço sai do ffmpeg contando do zero; aqui ele vai para o lugar certo na linha do tempo (quadro n)."""
    m = bytearray(moof)
    i = m.index(b"mfhd")
    m[i + 8:i + 12] = struct.pack(">I", n // QUADROS + 1)
    i = m.index(b"tfdt")
    if m[i + 4] == 1:
        m[i + 8:i + 16] = struct.pack(">Q", n * den)
    else:
        m[i + 8:i + 12] = struct.pack(">I", n * den)
    return bytes(m)


class Leitor:
    def __init__(self, pasta, entrada, fps, dur, cid=None, disputado=lambda: False, fontes=(), pix="", largura=LARGURA):
        self.disputado = disputado       # alguém espera pelo mesmo cartão (o giro deste vídeo): lê só o necessário
        self.pasta, self.entrada, self.cid = Path(pasta), list(entrada), cid
        self.fontes = [Path(f) for f in fontes]     # os arquivos que ele mantém abertos
        self.pix, self.largura = pix, largura
        self.num, self.den = taxa(fps)
        self.total = max(1, math.ceil(round(dur * self.num / self.den) / QUADROS))
        self.uso = time.monotonic()      # última vez que a tela pediu algo
        self.pedido = 0                  # pedaço onde a agulha está
        self.livre = False               # pode seguir até o fim (ninguém está usando a máquina)
        self.erro, self.fechado = "", False
        self._cond = threading.Condition()
        self._proc = self._vem = None    # processo lendo e o próximo pedaço que ele entrega
        _VIVOS.add(self)
        self._sem_placa = False
        self._aperto = 0.0
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.tem = {int(f.stem) for f in self.pasta.glob("*.m4s") if f.stem.isdigit()} if self.cabeca.exists() else set()

    cabeca = property(lambda self: self.pasta / "inicio.mp4")

    # ------------------------------------------------------------ o que a tela pede
    def abrir(self, i=0, espera=15):
        """Começa a ler em `i` e devolve o que a tela precisa para tocar; None se não deu."""
        if self.pedir(i, i, espera) is None:
            return None
        cab = self.cabeca.read_bytes()
        a = cab.index(b"avcC") + 4
        return {"codec": "avc1." + cab[a + 1:a + 4].hex(), "v": self.versao(), "total": self.total,
                "g": QUADROS, "num": self.num, "den": self.den}

    def versao(self):
        return hashlib.md5(self.cabeca.read_bytes()).hexdigest()[:8]

    def pedir(self, i, de=None, espera=15):
        """Arquivo do pedaço i, esperando ficar pronto. `de`: onde a agulha está. O pedido mais novo manda: quem
        esperava por um ponto que a agulha já largou desiste."""
        fim = time.monotonic() + espera
        de = i if de is None else de
        adiante = self._adiante()
        with self._cond:
            self.uso, self.pedido = time.monotonic(), de
            while i not in self.tem:
                if self.fechado or self.erro or i >= self.total or not self.pedido <= i <= self.pedido + adiante \
                        or time.monotonic() > fim:
                    return None
                b = self._buraco(self.pedido)
                if not self._proc or not self._vem <= b <= self._vem + 4:
                    self._ler_de(b)
                self._cond.wait(0.5)
            if not self._proc and not self.fechado and not self.erro and not self.disputado():   # a folga está acabando: continua a ler
                b = self._buraco(i)
                if b is not None and b - i < adiante // 2:
                    self._ler_de(b)
        return self.pasta / f"{i}.m4s"

    def apertado(self):
        """A tela está usando esta leitura e tem menos de 3 s prontos à frente da agulha: o cartão é dela. (Por no
        máximo 8 s seguidos: num cartão lento demais, o arquivo leve da câmera é que resolve, e ele precisa passar.)"""
        agora = time.monotonic()
        with self._cond:
            b = self._buraco(self.pedido)
            sim = not self.fechado and not self.erro and agora - self.uso < 1.5 and b is not None \
                and b - self.pedido < self._pedacos(3)
            self._aperto = (self._aperto or agora) if sim else 0.0
            return sim and agora - self._aperto < 8

    def _adiante(self):
        return max(8, self._pedacos(ADIANTE_S))

    def _pedacos(self, seg):
        return math.ceil(seg * self.num / self.den / QUADROS)

    def _buraco(self, i):
        """O primeiro pedaço que falta de i em diante."""
        return next((x for x in range(i, self.total) if x not in self.tem), None)

    # ------------------------------------------------------------ em segundo plano, até o fim
    def seguir(self):
        with self._cond:
            if not self._proc and not self.fechado and not self.erro:
                b = self._buraco(min(self.pedido, self.total - 1))
                b = self._buraco(0) if b is None else b
                if b is not None:
                    self._ler_de(b, fundo=True)

    def completo(self):
        with self._cond:
            return not self.erro and self._buraco(0) is None

    def juntar(self, alvo):
        """Todos os pedaços num arquivo só (sem recodificar): o vídeo leve do clipe."""
        alvo = Path(alvo)
        bruto, tmp = alvo.with_suffix(".junta.mp4"), alvo.with_suffix(".part.mp4")
        try:
            with open(bruto, "wb") as s:
                for f in [self.cabeca, *(self.pasta / f"{i}.m4s" for i in range(self.total))]:
                    s.write(f.read_bytes())
            subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(bruto), "-c", "copy", "-movflags", "+faststart",
                            str(tmp)], capture_output=True, **P.prioridade_baixa())
            if tmp.exists() and abs(ler_info(tmp)["duracao"] - self.total * QUADROS * self.den / self.num) < 1:
                tmp.replace(alvo)
                return True
        finally:
            bruto.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
        return False

    # ------------------------------------------------------------ parar
    def parar(self):
        with self._cond:
            self._matar()

    def encerrar(self, apagar=False):
        """Larga o original agora (um arquivo aberto segura o cartão)."""
        with self._cond:
            self.fechado = True
            self._matar()
            self._cond.notify_all()
        if apagar:
            shutil.rmtree(self.pasta, ignore_errors=True)

    def _matar(self):
        p, self._proc, self._vem = self._proc, None, None
        if p and p.poll() is None:
            p.kill()
            p.wait()

    # ------------------------------------------------------------ a leitura
    def _ler_de(self, i, fundo=False):   # chamado com a trava
        self._matar()
        hw = [] if self._sem_placa else ["-hwaccel", "videotoolbox" if P.IS_MAC else "auto"]
        reduz = f"scale={self.largura}:-2:flags=bicubic,format=yuv420p"
        if hw and P.IS_MAC and self.pix in NA_PLACA:
            # a placa decodifica e também reduz: trazer cada quadro de 5.3K inteiro para o processador ocupava 3
            # núcleos (assim, pouco mais de 1), e a imagem é a mesma
            hw += ["-hwaccel_output_format", "videotoolbox_vld"]
            reduz = f"scale_vt=w={self.largura}:h=-2,hwdownload,format={NA_PLACA[self.pix]},format=yuv420p"
        # o codificador é sempre o do processador: em 960 px é mais rápido que o da placa, e o da placa fica para a
        # exportação (com a fila trabalhando, a prévia de um 4K a 100 quadros caía para 40 por segundo)
        enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-sc_threshold", "0"]
        # meio quadro antes: o primeiro que sai é exatamente o quadro i * QUADROS
        ini = max(0.0, (i * QUADROS - 0.5) * self.den / self.num)
        cmd = [FFMPEG, "-v", "error", "-nostdin", *hw, "-ss", f"{ini:.6f}", *self.entrada, "-map", "0:v:0",
               "-map_metadata", "-1", "-an", "-vf", reduz,
               "-fps_mode", "passthrough", *enc, "-bf", "0", "-g", str(QUADROS),
               "-force_key_frames", f"expr:eq(mod(n,{QUADROS}),0)", "-color_range", "pc",
               "-video_track_timescale", str(self.num),
               "-movflags", "+frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1"]
        self._proc = proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, bufsize=1 << 20,
                                             **(P.prioridade_baixa() if fundo else P.escondido()))
        self._vem = i
        threading.Thread(target=self._receber, args=(proc, i), daemon=True, name="leitor").start()

    def _receber(self, proc, i0):
        i, cab, moof, junto, n = i0, b"", None, b"", 0
        try:
            while True:
                tipo, b = _caixa(proc.stdout)
                if tipo in (b"ftyp", b"moov"):
                    cab += b
                    if tipo == b"moov" and not self._por_cabeca(proc, cab):
                        return
                elif tipo == b"moof":
                    moof = b
                elif tipo == b"mdat" and moof:
                    junto += _no_tempo(moof, i * QUADROS + n, self.den) + b
                    n += _quadros_de(moof)
                    if n > QUADROS:
                        raise ValueError("pedaço fora do lugar")
                    if n == QUADROS:
                        if not self._guardar(proc, i, junto):
                            return
                        i, junto, n = i + 1, b"", 0
                elif tipo is None:
                    break
            self._acabou(proc, i0, i, junto, proc.wait())
        except (OSError, ValueError, struct.error) as e:
            with self._cond:
                if self._proc is proc:
                    self._matar()
                    self.erro = str(e)
                    self._cond.notify_all()
        finally:
            proc.stdout.close()

    def _por_cabeca(self, proc, cab):
        with self._cond:
            if self._proc is not proc:
                return False
            if not self.cabeca.exists() or self.cabeca.read_bytes() != cab:
                # outro codificador (ou outra versão do app): os pedaços de antes não servem com este começo
                for x in self.tem:
                    (self.pasta / f"{x}.m4s").unlink(missing_ok=True)
                self.tem = set()
                self.cabeca.write_bytes(cab)
            return True

    def _guardar(self, proc, i, dados):
        """Guarda o pedaço e diz se é para este processo continuar."""
        if self._proc is proc and i not in self.tem:
            tmp = self.pasta / f"{i}.tmp"
            tmp.write_bytes(dados)
            tmp.replace(self.pasta / f"{i}.m4s")
        with self._cond:
            if self._proc is not proc:
                return False
            self.tem.add(i)
            self._vem = i + 1
            self._cond.notify_all()
            b = self._buraco(i + 1)
            if b is None and self.livre:
                b = self._buraco(0)
            if b is None and i + 1 < self.total:         # daqui até o fim já tem tudo
                self._matar()
                return False
            folga = self._pedacos(1) if self.disputado() else self._adiante()
            if not self.livre and (b or 0) > self.pedido + folga:
                self._matar()                             # já está bem à frente da agulha: solta a máquina
                return False
            if b is not None and not i < b <= i + 5:      # o que falta está longe: vai direto para lá
                self._ler_de(b, fundo=self.livre)
                return False
        return True

    def _acabou(self, proc, i0, i, resto, rc):
        with self._cond:
            if self._proc is not proc:
                return
            self._proc = self._vem = None
            if rc == 0 and i + bool(resto) >= self.total - 2 and (i > i0 or resto or i0 >= self.total - 2):
                if resto:
                    (self.pasta / f"{i}.m4s").write_bytes(resto)
                    self.tem.add(i)
                    i += 1
                self.total = max(1, i)                    # fim de verdade (a duração do arquivo é aproximada)
            elif i == i0 and not self._sem_placa:
                self._sem_placa = True                    # a placa de vídeo não abriu este arquivo: pelo processador
                self._ler_de(i0)
            else:
                self.erro = "não consegui ler o vídeo até o fim"
            self._cond.notify_all()

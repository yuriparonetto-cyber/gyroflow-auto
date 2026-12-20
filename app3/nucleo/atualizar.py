"""Versão nova: acha, baixa, confere a assinatura, troca o app e abre de novo, tudo de dentro do FlowFPV.

Cada publicação no GitHub leva, além dos instaladores, um FlowFPV-<versão>-atualizacao.json feito por build/assinar.sh:
a versão e o SHA-256 de cada instalador, assinados com a nossa chave. Sem assinatura certa nada é instalado."""
import base64
import hashlib
import hmac
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from . import plataforma as P
from .base import DADOS, TESTE, eventos, log

REPO = "yuriparonetto-cyber/gyroflow-auto"
PAGINA = f"https://github.com/{REPO}/releases/latest"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PRIMEIRA = 2              # s depois de abrir: o aviso já está lá quando a animação de abertura acaba
INTERVALO = 10 * 60       # com o app aberto
MINIMO = 2 * 60           # a janela voltou para a frente: procura, no máximo uma vez a cada tanto (o GitHub limita)
PASTA = DADOS / "atualizacao"
MARCA = PASTA / "de.txt"  # versão que estava instalada quando a troca começou
EM_ANDAMENTO = ("baixando", "esperando", "instalando")
# Chave pública (RSA 2048) da assinatura do FlowFPV. A privada fica só no Mac do Yuri.
CHAVE_E = 65537
CHAVE_N = int("""
BBCE3087734D92ED519F659875C5E304F59DB1D5972C91678F60E8BE44B2EBEC76ECC6171C023B12BFED0FAE76801B0773FFAEC067404F6A
07C0A75276797FC4FF2A02837D61E4F79568465A88DFB977C1A3D74371EC2B0DF94B6F6E6F4FEB00518363A80A169254178B19AE2AC03039
94D8AE67DC43177784281BBCA34AD1ED49E23D2D601528E6B028609FE91E0FE54946756541386A875AF6C68267AD849E1FD5B8FF8B9B296D
AFF07EB3A6D3AEEF46898E2F03033A5902FBF3D354C17C120F7DD690A1A0B17570AE5F40DC117408DD1DD18D1051AFA5D6CF4567EDE7DA0D
57CCAD5F303F07E52887218CA7913EA1A289B0533435226C35C0A0C9251F5BE1
""".replace("\n", ""), 16)


def _v(txt):
    return tuple(int(x) for x in re.findall(r"\d+", str(txt))[:3]) or (0,)


def _marca():
    if P.IS_WIN:
        return "Windows"
    return "Mac-AppleSilicon" if platform.machine() == "arm64" else "Mac-Intel"


def _origem():
    """Onde procurar. A cópia de teste nunca se troca pela versão publicada: só procura se houver um endereço
    escrito no arquivo TESTE dela (a assinatura vale do mesmo jeito)."""
    if not TESTE:
        return API
    try:
        t = (Path(__file__).resolve().parents[1] / "TESTE").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return t if t.startswith("http") else None


def escolher(release, atual):
    """A publicação, se for mais nova que a versão atual (com o instalador certo deste computador); senão None."""
    v = (release.get("tag_name") or "").lstrip("vV")
    if not v or _v(v) <= _v(atual):
        return None
    marca, anexos = _marca(), release.get("assets") or []
    inst = next((a for a in anexos if marca in a.get("name", "") and a["name"].lower().endswith((".dmg", ".exe"))), {})
    man = next((a for a in anexos if a.get("name", "").endswith("-atualizacao.json")), {})
    return {"v": v, "url": inst.get("browser_download_url") or release.get("html_url") or PAGINA,
            "nome": inst.get("name"), "manifesto": man.get("browser_download_url")}


# ---------------------------------------------------------------- assinatura
def assinatura_certa(texto: bytes, assinatura: bytes):
    """RSA com SHA-256 (PKCS#1 v1.5), comparando o bloco inteiro."""
    k = (CHAVE_N.bit_length() + 7) // 8
    if len(assinatura) != k:
        return False
    resumo = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(texto).digest()
    esperado = b"\x00\x01" + b"\xff" * (k - len(resumo) - 3) + b"\x00" + resumo
    obtido = pow(int.from_bytes(assinatura, "big"), CHAVE_E, CHAVE_N).to_bytes(k, "big")
    return hmac.compare_digest(obtido, esperado)


def ler_manifesto(cru: bytes, v, nome):
    """{'sha256', 'tam'} do instalador, só se o manifesto for nosso e desta versão."""
    try:
        m = json.loads(cru)
        dados, assinatura = m["dados"].encode(), base64.b64decode(m["assinatura"])
    except Exception:
        raise ValueError("a assinatura desta versão não pôde ser lida")
    if not assinatura_certa(dados, assinatura):
        raise ValueError("a assinatura desta versão não confere")
    d = json.loads(dados)
    if d.get("versao") != v or nome not in d.get("arquivos", {}):
        raise ValueError("a assinatura é de outra versão")
    return d["arquivos"][nome]


def _sha(arq):
    with open(arq, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


# ---------------------------------------------------------------- internet
def _abrir(url, inicio=0, espera=20):
    cab = {"User-Agent": "FlowFPV"}
    if inicio:
        cab["Range"] = f"bytes={inicio}-"
    return urllib.request.urlopen(urllib.request.Request(url, headers=cab), timeout=espera)


def _ler(url):
    with _abrir(url) as r:
        return r.read(4_000_000)


def baixar(url, destino: Path, tam, andou=None, cancelado=None, tentativas=6, pausa=2.0):
    """Baixa para um arquivo parcial e continua de onde parou se a internet cair no meio."""
    parcial, erro = destino.with_name(destino.name + ".parcial"), None
    for vez in range(tentativas):
        feito = parcial.stat().st_size if parcial.exists() else 0
        if feito > tam:
            parcial.unlink()
            feito = 0
        try:
            if feito < tam:
                with _abrir(url, feito, 30) as r:
                    if r.status != 206:
                        feito = 0
                    with open(parcial, "ab" if feito else "wb") as f:
                        while bloco := r.read(256 * 1024):
                            if cancelado and cancelado():
                                raise InterruptedError("cancelado")
                            f.write(bloco)
                            feito += len(bloco)
                            if andou:
                                andou(feito / tam * 100)
            if feito == tam:
                os.replace(parcial, destino)
                return destino
            erro = OSError("a conexão caiu")
        except InterruptedError:
            raise
        except Exception as x:      # sem internet, conexão derrubada, resposta cortada
            erro = x
        for _ in range(int(pausa * (vez + 1) * 10)):
            if cancelado and cancelado():
                raise InterruptedError("cancelado")
            time.sleep(0.1)
    log(f"Atualização: o download parou ({erro}).", "aviso")
    raise OSError("o download não terminou; confira a internet")


# ---------------------------------------------------------------- Mac: trocar o .app
def _meu_app():
    """O .app de onde este programa está rodando, ou None (Windows, ou rodando direto do código)."""
    return next((p for p in Path(__file__).resolve().parents if p.suffix == ".app"), None)


def _palco(app: Path):
    """Pasta escondida ao lado do app: no mesmo disco, a troca é só mudar o nome."""
    return app.parent / f".{app.stem}-atualizacao"


def _rodar(*cmd):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        raise OSError(f"{Path(str(cmd[0])).name}: {(r.stderr or r.stdout).strip()[-200:]}")
    return r.stdout + r.stderr


def preparar_mac(dmg: Path, v, app: Path):
    """Tira o app novo do .dmg e confere: inteiro, assinado por nós (a mesma identidade do que está rodando) e da
    versão anunciada. Devolve onde ele ficou."""
    palco = _palco(app)
    shutil.rmtree(palco, ignore_errors=True)
    palco.mkdir()
    ponto = Path(tempfile.mkdtemp(prefix="flowfpv_"))
    _rodar("/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", ponto, dmg)
    try:
        dentro = next(ponto.glob("*.app"), None)
        if not dentro:
            raise OSError("o instalador veio sem o app")
        _rodar("/usr/bin/ditto", dentro, palco / "novo.app")
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", "-force", str(ponto)], capture_output=True)
        try:
            ponto.rmdir()
        except OSError:
            pass
    novo = palco / "novo.app"
    exigido = re.search(r"designated => (.+)", _rodar("/usr/bin/codesign", "-d", "-r-", app))
    if not exigido:
        raise OSError("não consegui ler a assinatura do app instalado")
    _rodar("/usr/bin/codesign", "--verify", "--deep", "--strict", f"-R={exigido.group(1)}", novo)
    with open(novo / "Contents/Info.plist", "rb") as f:
        if plistlib.load(f).get("CFBundleShortVersionString") != v:
            raise OSError("o instalador é de outra versão")
    return novo


def trocar_mac(novo: Path, app: Path):
    """Põe o app novo no lugar do antigo (que fica guardado até o novo abrir). Se não der, volta como estava."""
    antigo = novo.with_name("anterior.app")
    os.rename(app, antigo)
    try:
        os.rename(novo, app)
    except OSError:
        os.rename(antigo, app)
        raise


def reabrir_mac(app: Path):
    """Abre o app assim que este processo acabar. Quem abre é o próprio sistema, como um clique no ícone (o Dock
    mantém o ícone fixado). Fica solto deste processo: ao sair, o app encerra os filhos dele."""
    amb = [x for k, val in os.environ.items() if k.startswith("GFA3_") for x in ("--env", f"{k}={val}")]   # só em testes
    subprocess.run(["/bin/sh", "-c", '(while kill -0 "$0" 2>/dev/null; do sleep 0.2; done; exec /usr/bin/open "$@") &',
                    str(os.getpid()), *amb, str(app)],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def instalar_windows(exe: Path):
    """O instalador troca os arquivos mostrando só o andamento e abre o app no fim (ver /ATUALIZAR em windows3.iss).
    os.startfile, e não subprocess: ele precisa continuar vivo quando este app fechar (ver _grupo em plataforma.py)."""
    os.startfile(str(exe), "open", "/SILENT /SUPPRESSMSGBOXES /NORESTART /ATUALIZAR=1")


# ----------------------------------------------------------------
class Atualizacao:
    """fase: nova → baixando → esperando (há vídeo sendo feito) → instalando; ou erro."""

    def __init__(self, atual, ocupado=lambda: False):
        self.atual, self.ocupado = atual, ocupado
        self.sair = lambda: os._exit(0)      # quem tem janela põe aqui como fechar o app (app.py)
        self.nova, self.fase, self.pct, self.motivo = None, None, None, None
        self.veio_de = self._arrumar()       # versão anterior, se este é o primeiro ligar depois de atualizar
        self._origem, self._ultima = _origem(), 0.0
        self._trava, self._cancelar = threading.Lock(), threading.Event()
        if self._origem:
            threading.Thread(target=self._laco, daemon=True, name="atualizar").start()

    # ------------------------------------------------------------ procurar
    def foto(self):
        if not self.nova:
            return None
        return {"v": self.nova["v"], "fase": self.fase, "pct": self.pct, "motivo": self.motivo}

    def _mudar(self, fase, pct=None, motivo=None):
        self.fase, self.pct, self.motivo = fase, pct, motivo
        eventos.emitir("atualizacao", self.foto())

    def _laco(self):
        time.sleep(PRIMEIRA)
        while True:
            achou = self.procurar()
            time.sleep(INTERVALO if achou else 30)      # sem internet: tenta logo de novo

    def procurar(self):
        """Olha a última publicação. Devolve False se não deu para verificar."""
        if not self._origem:
            return False
        self._ultima = time.time()
        try:
            nova = escolher(json.loads(_ler(self._origem)), self.atual)
        except Exception:
            return False
        with self._trava:
            if self.fase not in EM_ANDAMENTO and nova != self.nova:
                self.nova = nova
                self._mudar("nova" if nova else None)
        return True

    def voltou(self):
        """A janela voltou para a frente."""
        if self._ultima and time.time() - self._ultima > MINIMO:
            threading.Thread(target=self.procurar, daemon=True, name="procurar").start()

    def perguntar(self):
        """Botão Procurar atualização."""
        if not self.procurar():
            raise ValueError("Não deu para verificar agora. Confira a internet e tente de novo.")
        return {"v": self.nova and self.nova["v"]}

    # ------------------------------------------------------------ atualizar
    def instalar(self):
        with self._trava:
            if not self.nova or self.fase in EM_ANDAMENTO:
                return
            self._cancelar.clear()
            self._mudar("baixando", 0)
        threading.Thread(target=self._fazer, args=(dict(self.nova),), daemon=True, name="instalar").start()

    def cancelar(self):
        self._cancelar.set()

    def no_navegador(self):
        """Saída de emergência: baixa o instalador pelo navegador, para instalar à mão."""
        webbrowser.open((self.nova or {}).get("url") or PAGINA)

    def _fazer(self, nova):
        try:
            app = _meu_app()
            if P.IS_MAC and (not app or "/AppTranslocation/" in str(app) or not os.access(app.parent, os.W_OK)):
                raise OSError("o FlowFPV precisa estar na pasta Aplicativos para se atualizar sozinho")
            if not nova["nome"] or not nova["manifesto"]:
                raise OSError("esta versão só dá para instalar pelo navegador")
            arq = self._baixar(nova)
            pronto = preparar_mac(arq, nova["v"], app) if P.IS_MAC else arq
            self._esperar_vez()
            self._mudar("instalando")
            log(f"Atualizando da versão {self.atual} para a {nova['v']}: o app fecha e abre sozinho.")
            MARCA.write_text(self.atual, encoding="utf-8")
            time.sleep(0.8)                # tempo de a tela mostrar o que vai acontecer
            if P.IS_MAC:
                trocar_mac(pronto, app)
                reabrir_mac(app)
            else:
                instalar_windows(pronto)
        except InterruptedError:
            self._mudar("nova")
        except Exception as x:
            MARCA.unlink(missing_ok=True)
            log(f"Não consegui atualizar para a versão {nova['v']}: {x}.", "aviso")
            self._mudar("erro", motivo=str(x))
        else:
            self.sair()

    def _baixar(self, nova):
        info = ler_manifesto(_ler(nova["manifesto"]), nova["v"], nova["nome"])
        PASTA.mkdir(parents=True, exist_ok=True)
        arq = PASTA / nova["nome"]
        for velho in PASTA.iterdir():      # sobra de outra versão
            if velho.is_file() and velho.name not in (arq.name, arq.name + ".parcial"):
                velho.unlink(missing_ok=True)
        if not (arq.exists() and _sha(arq) == info["sha256"]):
            if shutil.disk_usage(PASTA).free < info["tam"] * 5:
                raise OSError("falta espaço no disco")

            def andou(pct):
                if int(pct) != self.pct:
                    self._mudar("baixando", int(pct))
            baixar(nova["url"], arq, info["tam"], andou, self._cancelar.is_set)
            if _sha(arq) != info["sha256"]:
                arq.unlink(missing_ok=True)
                raise OSError("o arquivo baixado veio com defeito")
        return arq

    def _esperar_vez(self):
        """Vídeo sendo feito, ou cartão em uso, não é interrompido: instala quando tudo terminar."""
        livres = 0
        while livres < 2:                  # duas olhadas seguidas: entre um vídeo e outro há um instante parado
            if self._cancelar.is_set():
                raise InterruptedError("cancelado")
            if self.ocupado():
                livres = 0
                if self.fase != "esperando":
                    self._mudar("esperando")
            else:
                livres += 1
            time.sleep(0.5)

    def _arrumar(self):
        """Ao ligar: apaga o que sobrou da atualização (o instalador e o app anterior)."""
        de = None
        try:
            de = MARCA.read_text(encoding="utf-8").strip()
            log(f"Atualizado da versão {de} para a {self.atual}." if de != self.atual else
                "A atualização não terminou; continua a mesma versão.", "info" if de != self.atual else "aviso")
        except OSError:
            pass
        MARCA.unlink(missing_ok=True)
        app = _meu_app()
        sobras = [PASTA] + ([_palco(app)] if app else [])

        def limpar():
            for _ in range(4):             # no Windows o instalador ainda pode estar terminando
                for s in sobras:
                    if self.fase not in EM_ANDAMENTO:
                        shutil.rmtree(s, ignore_errors=True)
                if not any(s.exists() for s in sobras):
                    return
                time.sleep(15)
        threading.Thread(target=limpar, daemon=True, name="arrumar").start()
        return de if de and de != self.atual else None

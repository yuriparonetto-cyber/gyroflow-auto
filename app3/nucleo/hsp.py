"""HyperSmooth Pro: estabiliza clipes de GoPro pelo GoPro Player (só Mac).
O GoPro Player não tem linha de comando: o app comanda a janela dele pela Acessibilidade do macOS (abre o clipe,
manda para a fila de exportação, grava os ajustes, aperta Início e espera terminar). Nada do algoritmo da GoPro
é copiado: quem estabiliza é o próprio GoPro Player do usuário, com a compra dele.
O corte (in/out, decolagem e pouso) é feito ANTES, sem recodificar, levando junto os dados de movimento."""
import ctypes
import json
import shutil
import struct
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from . import plataforma as P
from .base import DADOS, log
from .midia import FFMPEG, FFPROBE, ler_info

PLAYER = Path("/Applications/GoPro Player.app")
PASTAS_LATERAL = ("Filmes", "Movies")     # onde o Player grava (pasta Filmes do usuário); depois o app move
_UM = threading.Lock()                    # uma conversa com o Player por vez


class NaoEstabiliza(RuntimeError):
    """O GoPro Player abriu o arquivo mas não liberou o HyperSmooth Pro nele."""


# ------------------------------------------------------------ situação (para a tela)
def instalado():
    return P.IS_MAC and PLAYER.exists()


def permissao():
    """O macOS deixa este app comandar outras janelas? (Ajustes > Privacidade e Segurança > Acessibilidade)"""
    if not P.IS_MAC:
        return False
    try:
        ax = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        ax.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(ax.AXIsProcessTrusted())
    except (OSError, AttributeError):
        return False


def situacao():
    return {"suporta": P.IS_MAC, "instalado": instalado(), "permissao": permissao()}


def abrir_permissao():
    """Pede a permissão ao macOS (isso põe o app na lista de Acessibilidade) e abre a tela onde se liga a chave."""
    if permissao():
        return {"ok": True}
    if ".app/Contents/" in sys.executable:
        # Até a 3.4.0 cada versão tinha outra assinatura: a chave da versão anterior aparece ligada na lista,
        # mas não vale mais. Apaga só a entrada do FlowFPV, para o pedido abaixo criar a certa.
        try:
            subprocess.run(["/usr/bin/tccutil", "reset", "Accessibility", "com.paroneto.gyroflowauto3"],
                           capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as e:
            log(f"Não consegui limpar a permissão antiga de Acessibilidade ({e}).", "aviso")
    try:
        ax = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        chaves = (ctypes.c_void_p * 1)(ctypes.c_void_p.in_dll(ax, "kAXTrustedCheckOptionPrompt").value)
        valores = (ctypes.c_void_p * 1)(ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue").value)
        cf.CFDictionaryCreate.restype = ctypes.c_void_p
        cf.CFDictionaryCreate.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long,
                                          ctypes.c_void_p, ctypes.c_void_p]
        d = cf.CFDictionaryCreate(None, chaves, valores, 1,
                                  ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks")),
                                  ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks")))
        ax.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
        ax.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
        ax.AXIsProcessTrustedWithOptions(d)
    except (OSError, AttributeError, ValueError) as e:
        log(f"Não consegui pedir a permissão de Acessibilidade ao macOS ({e}).", "aviso")
    subprocess.run(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"])
    return {"ok": True}


# ------------------------------------------------------------ corte sem recodificar
def _caixas(f, ini, fim):
    pos = ini
    while pos + 8 <= fim:
        f.seek(pos)
        cab = f.read(8)
        if len(cab) < 8:
            return
        tam, tipo = struct.unpack(">I4s", cab)
        h = 8
        if tam == 1:
            tam, h = struct.unpack(">Q", f.read(8))[0], 16
        elif tam == 0:
            tam = fim - pos
        if tam < h:
            return
        yield pos, tam, tipo, h
        pos += tam


def enxertar_udta(original: Path, corte: Path):
    """Copia para o corte a caixa 'udta' do original (modelo da câmera, lente, ajustes de gravação).
    Sem ela o GoPro Player abre o arquivo mas não oferece o HyperSmooth Pro."""
    udta = None
    with open(original, "rb") as f:
        for pos, tam, tipo, h in _caixas(f, 0, Path(original).stat().st_size):
            if tipo == b"moov":
                for p2, t2, tp2, _ in _caixas(f, pos + h, pos + tam):
                    if tp2 == b"udta":
                        f.seek(p2)
                        udta = f.read(t2)
    if not udta:
        raise RuntimeError("o original não tem os dados da câmera (udta)")
    with open(corte, "r+b") as f:
        tops = list(_caixas(f, 0, Path(corte).stat().st_size))
        if not tops or tops[-1][2] != b"moov":
            raise RuntimeError("corte em formato inesperado (índice fora do fim do arquivo)")
        pos, tam, _, h = tops[-1]
        partes = []
        for p2, t2, tp2, _ in _caixas(f, pos + h, pos + tam):
            if tp2 != b"udta":
                f.seek(p2)
                partes.append(f.read(t2))
        corpo = b"".join(partes) + udta
        if len(corpo) + 8 >= 2 ** 32:
            raise RuntimeError("índice grande demais para regravar")
        f.seek(pos)
        f.truncate()
        f.write(struct.pack(">I4s", 8 + len(corpo), b"moov") + corpo)


def _sonda(args):
    r = subprocess.run([FFPROBE, "-v", "error", *args], capture_output=True, text=True, errors="replace",
                       **P.escondido())
    return r.stdout or ""


def faixa_movimento(src: Path):
    """Índice da faixa 'gpmd' (giroscópio da GoPro) ou None."""
    d = json.loads(_sonda(["-print_format", "json", "-show_streams", str(src)]) or "{}")
    for s in d.get("streams", []):
        if s.get("codec_tag_string") == "gpmd":
            return int(s["index"])
    return None


def ponto_de_corte(src: Path, in_s: float, faixa: int):
    """Último ponto antes do in em que dá para cortar sem perder a sincronia: um quadro-chave do vídeo que
    coincide com o começo de um bloco de dados de movimento (na GoPro, de 1 em 1 segundo)."""
    if in_s <= 0.05:
        return 0.0
    janela = f"{max(0.0, in_s - 6):.3f}%{in_s + 0.2:.3f}"
    chaves = [float(x) for x in _sonda(["-select_streams", "v:0", "-skip_frame", "nokey", "-show_entries",
                                        "frame=pts_time", "-of", "csv=p=0", "-read_intervals", janela,
                                        str(src)]).replace(",", "\n").split() if _num(x)]
    blocos = [float(x) for x in _sonda(["-select_streams", str(faixa), "-show_entries", "packet=pts_time", "-of",
                                        "csv=p=0", "-read_intervals", janela, str(src)]).replace(",", "\n").split()
              if _num(x)]
    bons = [k for k in chaves if k <= in_s + 0.002 and any(abs(k - b) < 0.02 for b in blocos)]
    if not bons:
        raise RuntimeError("não achei um ponto de corte que mantenha os dados de movimento em sincronia")
    return max(bons)


def _num(x):
    try:
        float(x)
        return True
    except ValueError:
        return False


def cortar(src: Path, destino: Path, in_ms: float, out_ms: float):
    """Corta [in, out] do original sem recodificar, com a faixa de movimento e os dados da câmera.
    O começo recua até o quadro-chave anterior (até ~1 s). Devolve (in_real_ms, out_real_ms)."""
    faixa = faixa_movimento(src)
    if faixa is None:
        raise RuntimeError("este arquivo não tem os dados de movimento da GoPro")
    ini = ponto_de_corte(src, in_ms / 1000, faixa)
    dur = max(0.5, out_ms / 1000 - ini)
    destino.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([FFMPEG, "-v", "error", "-y", "-ss", f"{ini + 0.002:.3f}", "-i", str(src), "-t", f"{dur:.3f}",
                        "-map", "0:v:0", "-map", "0:a?", "-map", f"0:{faixa}", "-c", "copy", "-map_metadata", "0",
                        str(destino)], capture_output=True, text=True, errors="replace", **P.escondido())
    if r.returncode != 0 or not destino.exists() or destino.stat().st_size < 1000:
        raise RuntimeError(f"não consegui cortar o original: {(r.stderr or '')[-200:]}")
    enxertar_udta(src, destino)
    return round(ini * 1000), round((ini + dur) * 1000)


# ------------------------------------------------------------ conversa com o GoPro Player
def _osa(script, t=90):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=t)
    return (r.stdout or r.stderr or "").strip()


def _gp(corpo, t=90):
    return _osa('tell application "System Events"\ntell process "GoPro Player"\n' + corpo + "\nend tell\nend tell", t)


def _t(s):
    """Texto dentro de aspas do AppleScript."""
    return str(s).replace("\\", "\\\\").replace('"', '\\"')


def _clique(x, y):
    """Clique de mouse de verdade (os botões da fila do Player não aceitam o clique da Acessibilidade).
    O cursor volta para onde estava."""
    import Quartz
    antes = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    for tipo, espera in ((Quartz.kCGEventMouseMoved, 0.15), (Quartz.kCGEventLeftMouseDown, 0.08),
                         (Quartz.kCGEventLeftMouseUp, 0.2)):
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, tipo, (x, y),
                                                                                Quartz.kCGMouseButtonLeft))
        time.sleep(espera)
    Quartz.CGWarpMouseCursorPosition(antes)


_ANTES = {"app": "", "quando": 0.0}   # o app que estava na frente antes do Player (vale para a fila toda)


def _frente_atual():
    """O app que o usuário estava usando. Se o Player ficou na frente por causa do clipe anterior da fila,
    vale o app de antes dele."""
    b = _osa('tell application "System Events" to get bundle identifier of first application process '
             'whose frontmost is true')
    if "gopro" in b.lower() and time.monotonic() - _ANTES["quando"] < 3600:
        return _ANTES["app"]
    if b and "error" not in b and "gopro" not in b.lower():
        _ANTES.update(app=b, quando=time.monotonic())
    return b


def _devolver_frente(bundle):
    if bundle and "gopro" not in bundle.lower() and "error" not in bundle:
        _osa(f'tell application id "{_t(bundle)}" to activate')


def _trazer(janela):
    return _gp(f'''set frontmost to true
delay 0.3
set w to (first window whose name is "{_t(janela)}")
perform action "AXRaise" of w
delay 0.4
return name of window 1''')


def _fechar(janela):
    _gp(f'''set w to (first window whose name is "{_t(janela)}")
click (first button of w whose subrole is "AXCloseButton")''')


def _menu():
    return _gp('''set mi to menu item 1 of menu 1 of menu bar item "HyperSmooth Pro" of menu bar 1
set f to menu item "Enviar para a fila" of menu 1 of menu bar item "Arquivo" of menu bar 1
return (name of mi) & "|" & (enabled of mi) & "|" & (enabled of f) & "|" & (name of window 1)''')


FILA = '(first window whose name is "Fila de exportação")'


def _linha(destino, acao="return name of UI element 4 of rw"):
    """Roda uma ação na linha da fila cujo destino é este arquivo (o destino é único; o nome pode repetir)."""
    return _gp(f'''set w to {FILA}
repeat with rw in rows of table 1 of scroll area 1 of splitter group 1 of w
try
if (name of UI element 2 of rw) is "{_t(destino)}" then
{acao}
end if
end try
end repeat
return "fora"''')


def _status(destino):
    """'Pronto', 'Concluído', 'exportando|0.42' (com a fração já feita), 'fora' ou o texto de erro do Player."""
    return _linha(destino, """set c to UI element 4 of rw
if (name of c) is missing value then
try
return "exportando|" & (value of progress indicator 1 of c)
end try
return "exportando|"
end if
return name of c""")


def _selecionar(destino):
    r = _gp(f'''set w to {FILA}
set achou to "fora"
repeat with rw in rows of table 1 of scroll area 1 of splitter group 1 of w
set alvo to false
try
set alvo to ((name of UI element 2 of rw) is "{_t(destino)}")
end try
if alvo then
set selected of rw to true
set achou to name of UI element 1 of rw
else
try
set selected of rw to false
end try
end if
end repeat
if achou is "fora" then return "fora"
delay 0.8
set pn to UI element 3 of splitter group 1 of w
if (value of static text 2 of pn) is not achou then return "painel"
return "ok"''')
    if r != "ok":
        raise RuntimeError(f"não consegui selecionar o clipe na fila do GoPro Player ({r})")


PROPORCOES = ("21:9", "16:9", "4:3", "8:7", "1:1", "4:5", "3:4", "9:16")   # as do Player ("Padrão" = a do arquivo)


def proporcao_player(prop, largura, altura):
    """A proporção do app no nome que o Player usa. 'original' = a proporção em que o arquivo foi gravado."""
    if prop in PROPORCOES:
        return prop
    if largura and altura:
        for nome in ("8:7", "4:3", "16:9"):
            a, b = (float(x) for x in nome.split(":"))
            if abs(largura / altura - a / b) < 0.012:
                return nome
    return "Padrão"


# "Taxa de bits" do Player: um deslizante de 1 a 100, sem número. Medido em 08/12/2026 (HERO12 5.3K 8:7,
# 29,97 fps, HEVC 10 bits): bits por pixel por quadro em cada posição; entre os pontos vale a reta.
TAXA_PLAYER = ((1, 0.0132), (25, 0.0327), (50, 0.0699), (75, 0.1238), (100, 0.1878))
ARQ_TAXA = DADOS / "hsp_taxa.json"     # correção aprendida por formato (o que saiu ÷ o que a tabela previa)
_TAXA = threading.Lock()


def _formato(largura, altura, fps):
    return f"{int(largura)}x{int(altura)}@{round(float(fps or 30))}"


def fator_taxa(largura, altura, fps):
    try:
        f = float(json.loads(ARQ_TAXA.read_text(encoding="utf-8")).get(_formato(largura, altura, fps), 1.0))
        return min(max(f, 0.4), 2.5)
    except (OSError, ValueError, TypeError, AttributeError):
        return 1.0


def taxa_da_posicao(pos, largura, altura, fps, fator=1.0):
    """Mbps que o Player entrega nessa posição do deslizante, para esse tamanho de vídeo."""
    pts = TAXA_PLAYER
    pos = min(max(float(pos), pts[0][0]), pts[-1][0])
    bpp = pts[-1][1]
    for (s0, b0), (s1, b1) in zip(pts, pts[1:]):
        if pos <= s1:
            bpp = b0 + (b1 - b0) * (pos - s0) / (s1 - s0)
            break
    return bpp * fator * largura * altura * (fps or 30) / 1e6


def posicao_taxa(mbps, largura, altura, fps, fator=1.0):
    """Posição do deslizante (1 a 100) que chega mais perto desse bitrate."""
    alvo = float(mbps) * 1e6 / (largura * altura * (fps or 30)) / fator
    pts = TAXA_PLAYER
    if alvo <= pts[0][1]:
        return pts[0][0]
    if alvo >= pts[-1][1]:
        return pts[-1][0]
    for (s0, b0), (s1, b1) in zip(pts, pts[1:]):
        if alvo <= b1:
            return int(round(s0 + (s1 - s0) * (alvo - b0) / (b1 - b0)))
    return pts[-1][0]


def aprender_taxa(pos, largura, altura, fps, saiu_mbps):
    """Guarda quanto o Player entregou de verdade: o próximo vídeo desse formato chega mais perto do número."""
    previsto = taxa_da_posicao(pos, largura, altura, fps)
    if previsto <= 0 or saiu_mbps <= 0:
        return
    novo = min(max(saiu_mbps / previsto, 0.4), 2.5)
    with _TAXA:
        try:
            d = json.loads(ARQ_TAXA.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        k = _formato(largura, altura, fps)
        d[k] = round((float(d[k]) + novo) / 2, 4) if isinstance(d.get(k), (int, float)) else round(novo, 4)
        try:
            ARQ_TAXA.parent.mkdir(parents=True, exist_ok=True)
            ARQ_TAXA.write_text(json.dumps(d), encoding="utf-8")
        except OSError:
            pass


def _gravar_taxa(destino, mbps, fps):
    """Converte o bitrate pedido (Mbps) na posição do deslizante do Player, já com o tamanho de saída deste
    clipe. Devolve (posição, largura, altura) ou None se o Player não mostrou o controle."""
    r = _gp(f'''set w to {FILA}
set sa to scroll area 1 of UI element 3 of splitter group 1 of w
return (value of static text 1 of sa) & "x" & (value of text field 1 of sa)''')
    try:
        larg, alt = (int(float(x.replace(".", "").replace(",", "."))) for x in r.split("x"))
    except ValueError:
        log(f"HyperSmooth Pro: não achei o tamanho de saída no GoPro Player ({r[:60]}); o bitrate ficou como estava.", "aviso")
        return None
    pos = posicao_taxa(mbps, larg, alt, fps, fator_taxa(larg, alt, fps))
    r = _gp(f'''set w to {FILA}
set pn to UI element 3 of splitter group 1 of w
set sa to scroll area 1 of pn
set value of slider 1 of sa to {pos}
delay 0.3
if enabled of button "Aplicar as alterações" of pn then
click button "Aplicar as alterações" of pn
delay 0.8
end if
return value of slider 1 of sa''')
    try:
        ficou = round(float(r.replace(",", ".")))
    except ValueError:
        ficou = None
    if ficou != pos:
        raise RuntimeError(f"o GoPro Player não aceitou a taxa de bits (pedi a posição {pos}, ficou {r[:20]})")
    return pos, larg, alt


LER = ('"r=" & (value of last pop up button of sa) & ";u=" & (value of text field 2 of sa) & ";v=" & (value of text field 3 of sa) & ";l=" & '
       '(value of text field 4 of sa) & ";h=" & (value of checkbox "Nivelamento de horizonte" of sa) & ";e=" & '
       '(value of checkbox "Corte estático" of sa) & ";p=" & (value of checkbox 1 of (first group of sa whose '
       'name of button 1 is "HyperSmooth Pro"))')


def _gravar_ajustes(destino, estab, prop):
    """Grava os ajustes do clipe na fila (o Player nasce com os últimos que o usuário usou nele)."""
    u = max(0, min(100, int(estab.get("uniformidade", 60))))
    v = max(0, min(100, int(estab.get("velocidade_corte", 50))))
    le = max(0, min(100, int(estab.get("correcao_lente", 100))))
    h = 1 if estab.get("horizonte") else 0
    e = 1 if estab.get("corte_estatico") else 0
    _selecionar(destino)
    r = _gp(f'''set w to {FILA}
set pn to UI element 3 of splitter group 1 of w
set sa to scroll area 1 of pn
set hp to checkbox 1 of (first group of sa whose name of button 1 is "HyperSmooth Pro")
if (value of hp) is 0 then
click hp
delay 0.4
end if
set ch to checkbox "Nivelamento de horizonte" of sa
if (value of ch) is not {h} and (enabled of ch) then
click ch
delay 0.3
end if
set ce to checkbox "Corte estático" of sa
if (value of ce) is not {e} then
click ce
delay 0.3
end if
set value of slider 3 of sa to {u}
delay 0.3
if (enabled of slider 4 of sa) then set value of slider 4 of sa to {v}
delay 0.3
set value of slider 5 of sa to {le}
delay 0.3
set pb to last pop up button of sa
if (value of pb) is not "{prop}" then
click pb
delay 0.5
click menu item "{prop}" of menu 1 of pb
delay 0.5
end if
if enabled of button "Aplicar as alterações" of pn then
click button "Aplicar as alterações" of pn
delay 0.8
end if
return {LER}''')
    lido = dict(x.split("=", 1) for x in r.split(";") if "=" in x)
    quero = {"u": str(u), "l": str(le), "e": str(e), "p": "1", "r": prop}
    if not e:
        quero["v"] = str(v)       # com o corte estático a velocidade não vale
    errado = {k: (lido.get(k), q) for k, q in quero.items() if lido.get(k) != q}
    if errado:
        raise RuntimeError(f"o GoPro Player não aceitou os ajustes ({errado})")
    if h and lido.get("h") != "1":
        log("HyperSmooth Pro: o nivelamento de horizonte não está disponível para este clipe; segui sem ele.", "aviso")


def _botao(nome_botao, grupo):
    pos = _gp(f'''set frontmost to true
set w to {FILA}
perform action "AXRaise" of w
delay 0.5
set e to UI element 1 of group {grupo} of toolbar 1 of w
if (name of e) is not "{nome_botao}" then return "x"
set p to position of e
set tam to size of e
return ((item 1 of p) + (item 1 of tam) div 2) & " " & ((item 2 of p) + (item 2 of tam) div 2) as text''')
    try:
        x, y = (float(n) for n in pos.split())
    except ValueError:
        raise RuntimeError(f'não achei o botão "{nome_botao}" na fila do GoPro Player')
    _clique(x, y)


def _checar():
    if not P.IS_MAC:
        raise RuntimeError("o HyperSmooth Pro só funciona no Mac por enquanto")
    if not instalado():
        raise RuntimeError("o GoPro Player não está instalado (o HyperSmooth Pro roda dentro dele)")
    if not permissao():
        raise RuntimeError("falta liberar o FlowFPV em Ajustes do Sistema > Privacidade e Segurança > "
                           "Acessibilidade (é assim que ele comanda o GoPro Player)")


RASTROS = ("com.apple.lastuseddate#PS", "com.apple.quarantine")   # o macOS marca o arquivo que o Player abre


def _atributos(src: Path):
    try:
        r = subprocess.run(["/usr/bin/xattr", str(src)], capture_output=True, text=True, timeout=10)
        return set(r.stdout.split())
    except Exception:
        return None


def _limpar_rastros(src: Path, antes):
    """Lendo direto do cartão: tira as marcas que apareceram no original ao abrir no Player (em cartão exFAT/FAT
    elas viram um arquivo oculto "._nome"). O que já estava lá antes fica."""
    if antes is None:
        return
    for a in RASTROS:
        if a not in antes and a in (_atributos(src) or ()):
            try:
                subprocess.run(["/usr/bin/xattr", "-d", a, str(src)], capture_output=True, timeout=10)
            except Exception:
                pass


def estabilizar(src: Path, saida: Path, estab: dict, info: dict, duracao_s: float, progresso=None, cancelado=None,
                mbps=None):
    """Passa um arquivo de GoPro pelo HyperSmooth Pro (ver `_estabilizar`), sem deixar marcas no original."""
    antes = _atributos(Path(src)) if P.IS_MAC else None
    try:
        return _estabilizar(src, saida, estab, info, duracao_s, progresso, cancelado, mbps)
    finally:
        _limpar_rastros(Path(src), antes)


def _estabilizar(src: Path, saida: Path, estab: dict, info: dict, duracao_s: float, progresso=None, cancelado=None,
                 mbps=None):
    """Passa um arquivo de GoPro pelo HyperSmooth Pro. `saida` é o arquivo final (o Player grava na pasta
    Filmes e o app move). O Player fica na frente só enquanto o clipe entra na fila (alguns segundos).
    `mbps` = bitrate do vídeo exportado; no Player ele é um deslizante de 1 a 100, que o app converte."""
    _checar()
    taxa = None
    src, saida = Path(src), Path(saida)
    nome = src.name
    temp = Path.home() / "Movies" / f"{saida.stem}_{uuid.uuid4().hex[:6]}.mp4"   # único na pasta e na fila do Player
    destino = str(temp)
    with _UM:
        frente = _frente_atual()
        try:
            subprocess.run(["open", "-a", str(PLAYER), str(src)], check=True)
            t0 = time.monotonic()
            while _gp(f'return exists (first window whose name is "{_t(nome)}")') != "true":
                if time.monotonic() - t0 > 90:
                    raise RuntimeError("o GoPro Player não abriu o clipe")
                time.sleep(0.4)
            _trazer(nome)
            if "Arquivo" not in _gp("return name of menu bar items of menu bar 1"):
                raise RuntimeError("por enquanto o HyperSmooth Pro só funciona com o GoPro Player em português")
            # 1. a estabilização fica pronta quando o menu oferece "Desligar a estabilização"
            t0 = time.monotonic()
            trazido, ligou = t0, False
            while True:
                m = _menu()
                if m.startswith("Desligar a estabilização|true|true|"):
                    break
                dt = time.monotonic() - t0
                if m.startswith("Ligar a estabilização|true|") and not ligou and dt > 4:
                    _gp('click menu item 1 of menu 1 of menu bar item "HyperSmooth Pro" of menu bar 1')
                    ligou = True
                if m.startswith("Ligar a estabilização|false|") and dt > 45:
                    _fechar(nome)
                    raise NaoEstabiliza("o GoPro Player não liberou o HyperSmooth Pro neste arquivo (costuma ser "
                                        "arquivo danificado ou sem os dados de movimento)")
                if dt > 240:
                    _fechar(nome)
                    raise RuntimeError("o GoPro Player não terminou de preparar a estabilização")
                if cancelado and cancelado():
                    _fechar(nome)
                    raise InterruptedError()
                if not m.endswith("|" + nome) and time.monotonic() - trazido > 15:
                    _trazer(nome)       # outra janela tomou a frente: traz de volta, sem insistir a cada segundo
                    trazido = time.monotonic()
                time.sleep(1.0)
            # 2. manda para a fila (janela de salvar: pasta pela barra lateral + nome)
            if _trazer(nome) != nome:
                raise RuntimeError("outra janela tomou a frente do GoPro Player; tente de novo sem mexer no Mac")
            lateral = "{" + ", ".join(f'"{x}"' for x in PASTAS_LATERAL) + "}"
            r = _gp(f'''set w to (first window whose name is "{_t(nome)}")
click menu item "Enviar para a fila" of menu 1 of menu bar item "Arquivo" of menu bar 1
set n to 0
repeat while (count of sheets of w) is 0 and n < 40
delay 0.2
set n to n + 1
end repeat
if (count of sheets of w) is 0 then return "sem janela de salvar"
set sh to sheet 1 of w
set achou to ""
repeat with rw in rows of outline 1 of scroll area 1 of splitter group 1 of sh
try
if {lateral} contains (name of UI element 1 of rw) then
set selected of rw to true
set achou to name of UI element 1 of rw
exit repeat
end if
end try
end repeat
if achou is "" then
click button "Cancelar" of splitter group 1 of sh
return "sem a pasta Filmes na barra lateral"
end if
delay 1.0
set value of text field "Salvar Como:" of splitter group 1 of sh to "{_t(temp.stem)}"
delay 0.4
if (value of pop up button "Onde:" of splitter group 1 of sh) is not achou then
click button "Cancelar" of splitter group 1 of sh
return "a pasta de destino não ficou em Filmes"
end if
click button "Próximo..." of splitter group 1 of sh
return "ok"''')
            if r != "ok":
                _fechar(nome)
                raise RuntimeError(f"não consegui mandar o clipe para a fila do GoPro Player ({r})")
            t0 = time.monotonic()
            while _status(destino) != "Pronto":
                if time.monotonic() - t0 > 60:
                    raise RuntimeError("o clipe não apareceu na fila do GoPro Player")
                time.sleep(0.5)
            _fechar(nome)
            # 3. ajustes do clipe e Início
            _gravar_ajustes(destino, estab, proporcao_player(estab.get("proporcao"), info.get("largura"),
                                                             info.get("altura")))
            if mbps:
                taxa = _gravar_taxa(destino, mbps, info.get("fps"))
            for tentativa in range(3):
                _botao("Início", 1)
                t0 = time.monotonic()
                while time.monotonic() - t0 < 6 and _status(destino) == "Pronto":
                    time.sleep(0.5)
                if _status(destino) != "Pronto":
                    break
            else:
                raise RuntimeError("não consegui apertar Início na fila do GoPro Player")
        finally:
            _devolver_frente(frente)
        # 4. espera exportar (em segundo plano; o Mac fica livre)
        t0 = time.monotonic()
        limite = max(900, duracao_s * 20)
        inicio_exp = None
        while True:
            s = _status(destino)
            if s == "Concluído":
                break
            if s == "fora" or not (s == "Pronto" or s.startswith("exportando")):
                raise RuntimeError(f"o GoPro Player não exportou o clipe ({s})")
            if cancelado and cancelado():
                try:
                    _selecionar(destino)
                    _botao("Remover", 4)
                finally:
                    _devolver_frente(frente)
                time.sleep(1.0)
                temp.unlink(missing_ok=True)
                raise InterruptedError()
            dt = time.monotonic() - t0
            if dt > limite:
                raise RuntimeError("o GoPro Player demorou demais para exportar")
            _frente_atual()    # anota o app que o usuário está usando agora (para devolver a frente no fim)
            if progresso and s.startswith("exportando|"):
                try:
                    feito = float(s.split("|", 1)[1].replace(",", "."))
                except ValueError:
                    feito = 0.0
                if feito > 0.01:
                    inicio_exp = inicio_exp or (time.monotonic(), feito)
                    passou, andou = time.monotonic() - inicio_exp[0], feito - inicio_exp[1]
                    progresso(min(99.0, feito * 100), (1 - feito) * passou / andou if andou > 0.02 else 0)
            time.sleep(1.0)
    if "gopro" in _osa('tell application "System Events" to get bundle identifier of first application process '
                       'whose frontmost is true').lower():
        _devolver_frente(_ANTES["app"] or frente)   # o Player vem para a frente sozinho ao terminar: devolve
    if not temp.exists() or temp.stat().st_size < 1000:
        raise RuntimeError("o GoPro Player terminou sem gravar o vídeo")
    if taxa:
        try:
            pos, larg, alt = taxa
            saiu = (ler_info(temp).get("bitrate") or 0) / 1e6
            if saiu > 0:
                teto = pos >= TAXA_PLAYER[-1][0] and saiu < mbps * 0.9
                log(f"HyperSmooth Pro: bitrate pedido {mbps} Mbps, saiu {saiu:.0f} Mbps"
                    + (" (é o máximo do GoPro Player para este tamanho de vídeo)." if teto else "."))
                if duracao_s >= 3:
                    aprender_taxa(pos, larg, alt, info.get("fps"), saiu)
        except Exception as e:
            log(f"HyperSmooth Pro: não consegui medir o bitrate que saiu ({e}).", "aviso")
    saida.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(temp), str(saida))
    if progresso:
        progresso(100.0, 0)
    return saida

"""Base do núcleo do Gyroflow Auto 3: pastas, histórico, JSON seguro e eventos ao vivo."""
import json
import os
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

from . import plataforma as P

# "FlowFPV Teste": a cópia de teste (build com TESTE=1) tem um arquivo TESTE ao lado do núcleo. Ela guarda
# projetos e ajustes numa pasta só dela, abre junto com o FlowFPV normal e não mexe nele nem nos apps antigos.
TESTE = (Path(__file__).resolve().parent.parent / "TESTE").exists() or bool(os.environ.get("GFA3_TESTE"))
# Dados da 3.0 ficam numa pasta própria (convive com a 2.x). GFA3_DADOS troca a pasta (testes).
DADOS = Path(os.environ.get("GFA3_DADOS") or (P.APP_DIR / ("teste" if TESTE else "v3")))
# O Gyroflow da App Store só lê/escreve dentro da pasta dele: o trabalho temporário fica lá.
CACHE = Path(os.environ.get("GFA3_CACHE") or (P.GYRO_DATA / ("GyroflowAuto3_cache_teste" if TESTE else "GyroflowAuto3_cache")))
HISTORICO = DADOS / "historico.log"
AQUI = Path(__file__).resolve().parent
LUTS = AQUI / "luts"


def garantir_pastas():
    for p in (DADOS, CACHE, DADOS / "proxies", DADOS / "luts"):
        p.mkdir(parents=True, exist_ok=True)


_log_lock = threading.Lock()
HISTORICO_MAX = 5_000_000   # bytes; passou disso, o arquivo vira historico.antigo.log e começa outro
_log_n = [0]


def _mostrar(linha):
    """Escreve na saída do programa sem nunca derrubar quem chamou: no Windows a saída é cp1252 e não aceita
    todo caractere (uma seta "→" já fez um vídeo pronto aparecer como erro), e pode nem existir saída."""
    try:
        print(linha, flush=True)
    except UnicodeError:
        try:
            print(linha.encode("ascii", "replace").decode("ascii"), flush=True)
        except Exception:
            pass
    except Exception:
        pass


def log(msg, nivel="info"):
    """Histórico detalhado (arquivo) + evento para a interface."""
    linha = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    with _log_lock:
        _mostrar(linha)
        try:
            HISTORICO.parent.mkdir(parents=True, exist_ok=True)
            _log_n[0] += 1
            if _log_n[0] % 200 == 1 and HISTORICO.exists() and HISTORICO.stat().st_size > HISTORICO_MAX:
                os.replace(HISTORICO, HISTORICO.with_name("historico.antigo.log"))
            with open(HISTORICO, "a", encoding="utf-8") as f:
                f.write(linha + "\n")
        except OSError:
            pass
    eventos.emitir("historico", {"t": time.time(), "msg": msg, "nivel": nivel})


def ler_json(caminho, padrao):
    try:
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return json.loads(json.dumps(padrao))
    if isinstance(padrao, dict) and isinstance(d, dict):
        out = json.loads(json.dumps(padrao))
        out.update(d)
        return out
    return d


def gravar_json(caminho, dados):
    """Grava de uma vez (arquivo temporário + troca), nunca deixa JSON pela metade."""
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_name(f".{caminho.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, indent=2, ensure_ascii=False)
    for tentativa in range(10):
        try:
            os.replace(tmp, caminho)
            return
        except PermissionError:   # Windows: outro processo lendo
            if tentativa == 9:
                raise
            time.sleep(0.2)


class Eventos:
    """Publica eventos para quem estiver ouvindo (a interface, via SSE)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ouvintes = []

    def ouvir(self):
        q = queue.Queue(maxsize=2000)
        with self._lock:
            self._ouvintes.append(q)
        return q

    def parar(self, q):
        with self._lock:
            if q in self._ouvintes:
                self._ouvintes.remove(q)

    def emitir(self, tipo, dados=None):
        msg = {"tipo": tipo, "dados": dados if dados is not None else {}}
        with self._lock:
            for q in list(self._ouvintes):
                try:
                    q.put_nowait(msg)
                except queue.Full:   # ouvinte travado: descarta para não segurar o núcleo
                    pass


eventos = Eventos()

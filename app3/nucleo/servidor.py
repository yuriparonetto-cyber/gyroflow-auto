"""Servidor local (127.0.0.1) que a interface usa: API JSON, eventos ao vivo (SSE) e arquivos de vídeo."""
import json
import mimetypes
import os
import queue
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import plataforma as P
from .base import CACHE, DADOS, HISTORICO, eventos

VERSAO = "3.6.7"


class Servidor:
    def __init__(self, nucleo, pasta_interface=None, porta=0):
        self.nucleo = nucleo
        self.chave = os.environ.get("GFA3_CHAVE") or secrets.token_urlsafe(18)   # GFA3_CHAVE: desenvolvimento
        self.pasta_interface = Path(pasta_interface) if pasta_interface else None
        dono = self

        class H(Handler):
            servidor = dono
        self.http = ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("GFA3_PORTA") or porta)), H)
        self.http.daemon_threads = True
        self.porta = self.http.server_address[1]

    @property
    def url(self):
        return f"http://127.0.0.1:{self.porta}/?chave={self.chave}"

    def iniciar(self):
        threading.Thread(target=self.http.serve_forever, daemon=True, name="servidor").start()
        return self


class Handler(BaseHTTPRequestHandler):
    servidor = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):   # sem barulho no terminal
        pass

    def handle(self):
        try:
            super().handle()
        except ConnectionError:      # a tela largou o pedido no meio (pulou para outro ponto): normal
            pass

    # ------------------------------------------------------------ util
    def _q(self):
        return parse_qs(urlparse(self.path).query)

    def _autorizado(self):
        chave = self.headers.get("X-Chave") or (self._q().get("chave") or [""])[0]
        return secrets.compare_digest(chave, self.servidor.chave)

    def _json(self, dados, codigo=200):
        corpo = json.dumps(dados, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)

    def _corpo(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    # ------------------------------------------------------------ GET
    def do_GET(self):
        rota = urlparse(self.path).path
        if rota.startswith("/api/") or rota in ("/arquivo", "/quadro", "/trecho"):
            if not self._autorizado():
                return self._json({"erro": "sem chave"}, 403)
            if rota == "/api/eventos":
                return self._sse()
            if rota == "/arquivo":
                return self._arquivo(unquote((self._q().get("c") or [""])[0]))
            if rota == "/trecho":   # pedaço do original lido a partir da agulha
                q = self._q()
                f = self.servidor.nucleo.visor.trecho(q["k"][0], q["v"][0], int(q["i"][0]), int(q["de"][0]))
                return self._vazio(f) if isinstance(f, int) else self._enviar(f)
            if rota == "/quadro":   # quadro da reprodução feita pelo Gyroflow
                q = self._q()
                f = self.servidor.nucleo.visor.quadro(q["token"][0], int(q["n"][0]))
                if f is None:
                    return self._vazio(204)
                if f is False:
                    return self._vazio(410)
                return self._enviar(f)
            try:
                return self._json(self.servidor.nucleo.consultar(rota[5:], self._q()))
            except KeyError as e:
                return self._json({"erro": f"não achei {e}"}, 404)
            except Exception as e:
                return self._json({"erro": str(e)}, 500)
        return self._estatico(rota)

    def do_POST(self):
        rota = urlparse(self.path).path
        if not rota.startswith("/api/") or not self._autorizado():
            return self._json({"erro": "sem chave"}, 403)
        try:
            return self._json(self.servidor.nucleo.comando(rota[5:], self._corpo()) or {"ok": True})
        except KeyError as e:
            return self._json({"erro": f"não achei {e}"}, 404)
        except ValueError as e:
            return self._json({"erro": str(e)}, 400)
        except Exception as e:
            return self._json({"erro": str(e)}, 500)

    def _vazio(self, codigo):
        self.send_response(codigo)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    # ------------------------------------------------------------ eventos ao vivo
    def _sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = eventos.ouvir()
        try:
            self.wfile.write(b"retry: 1000\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    dados = json.dumps(msg, ensure_ascii=False)
                    self.wfile.write(f"data: {dados}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": oi\n\n")   # mantém a conexão viva
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            eventos.parar(q)

    # ------------------------------------------------------------ arquivos
    def _permitido(self, p: Path):
        p = p.resolve()
        raizes = [DADOS, CACHE, P.GYRO_DATA] + [
            Path(x[k]) for x in list(self.servidor.nucleo.estado.projetos.values()) for k in ("pasta", "exportar") if x.get(k)]
        raizes += [Path(b).parent for c in self.servidor.nucleo.estado.clipes.values() for b in (c.get("brutos") or []) + (c.get("partes") or [])]
        return any(str(p).startswith(str(Path(r).resolve())) for r in raizes)

    def _arquivo(self, caminho):
        p = Path(caminho)
        if not caminho or not p.is_file() or not self._permitido(p) or self.servidor.nucleo.visor.saindo(p):
            return self._json({"erro": "arquivo não disponível"}, 404)
        self._enviar(p, parar=lambda: self.servidor.nucleo.visor.saindo(p))

    def _estatico(self, rota):
        base = self.servidor.pasta_interface
        if not base:
            return self._json({"app": "Gyroflow Auto", "versao": VERSAO})
        alvo = (base / (rota.lstrip("/") or "index.html")).resolve()
        if not str(alvo).startswith(str(base.resolve())) or not alvo.is_file():
            alvo = base / "index.html"   # rotas da interface
        self._enviar(alvo, cache=rota.startswith("/assets/"))

    def _enviar(self, p: Path, cache=False, parar=lambda: False):
        tam = p.stat().st_size
        tipo = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        ini, fim = 0, tam - 1
        faixa = self.headers.get("Range")
        if faixa and faixa.startswith("bytes="):
            a, _, b = faixa[6:].partition("-")
            ini = int(a) if a else max(0, tam - int(b))
            fim = int(b) if a and b else tam - 1
            fim = min(fim, tam - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {ini}-{fim}/{tam}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(fim - ini + 1))
        self.send_header("Cache-Control", "max-age=31536000" if cache else "no-cache")
        self.end_headers()
        try:
            with open(p, "rb") as f:
                f.seek(ini)
                falta = fim - ini + 1
                while falta > 0:
                    if parar():        # vão ejetar o cartão: larga o arquivo no meio
                        self.close_connection = True
                        break
                    bloco = f.read(min(1024 * 1024, falta))
                    if not bloco:
                        break
                    self.wfile.write(bloco)
                    falta -= len(bloco)
        except (BrokenPipeError, ConnectionResetError):
            pass


def ultimas_linhas(n=300):
    try:
        with open(HISTORICO, "rb") as f:
            f.seek(0, os.SEEK_END)
            tam = f.tell()
            f.seek(max(0, tam - 200_000))
            return f.read().decode("utf-8", "replace").splitlines()[-n:]
    except OSError:
        return []

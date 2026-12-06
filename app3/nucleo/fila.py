"""Fila de trabalho: um clipe por vez, lendo os ajustes DO CLIPE na hora de estabilizar."""
import shutil
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from . import cor as COR
from . import gyro as G
from . import plataforma as P
from .base import CACHE, eventos, log
from .estado import assinatura
from .midia import devolver_metadados, juntar, ler_info


def tempo_txt(ms):
    s = int(round((ms or 0) / 1000))
    return f"{s // 60}:{s % 60:02d}"


class Fila:
    def __init__(self, estado, renderizar=None):
        self.estado = estado
        self.ordem = []                 # ids na ordem em que vão rodar
        self.cancelar_ids = set()
        self.atual = None
        self._pausada = threading.Event()
        self._acorda = threading.Event()
        self._lock = threading.Lock()
        self._render = renderizar or G.renderizar   # trocável nos testes
        self._fez = 0
        self._erros = 0
        # clipes que estavam na fila quando o app fechou voltam para a fila
        for c in sorted(estado.foto()["clipes"], key=lambda c: c.get("criado", 0)):
            if c["estado"] == "na_fila":
                self.ordem.append(c["id"])
        threading.Thread(target=self._laco, daemon=True, name="fila").start()

    # ------------------------------------------------------------ comandos
    def enfileirar(self, cid):
        with self._lock:
            self.cancelar_ids.discard(cid)
            if cid not in self.ordem and cid != self.atual:
                self.ordem.append(cid)
        self.estado.mudar(cid, estado="na_fila", erro=None)
        self._avisar()
        self._acorda.set()

    def cancelar(self, cid=None):
        """Cancela um clipe (ou todos, sem id). O que estava rodando para na hora."""
        with self._lock:
            alvos = [cid] if cid else list(self.ordem) + ([self.atual] if self.atual else [])
            for a in alvos:
                self.cancelar_ids.add(a)
                if a in self.ordem:
                    self.ordem.remove(a)
                    self.estado.mudar(a, estado="cancelado")
        self._avisar()

    def pausar(self, sim=True):
        (self._pausada.set if sim else self._pausada.clear)()
        log("Fila pausada." if sim else "Fila retomada.")
        self._avisar()

    def mover(self, cid, posicao):
        with self._lock:
            if cid in self.ordem:
                self.ordem.remove(cid)
                self.ordem.insert(max(0, min(posicao, len(self.ordem))), cid)
        self._avisar()

    @property
    def pausada(self):
        return self._pausada.is_set()

    def foto(self):
        with self._lock:
            return {"ordem": list(self.ordem), "atual": self.atual, "pausada": self.pausada}

    def _avisar(self):
        eventos.emitir("fila", self.foto())

    # ------------------------------------------------------------ laço
    def _laco(self):
        while True:
            self._acorda.wait(1.0)
            self._acorda.clear()
            if self.pausada:
                continue
            with self._lock:
                cid = self.ordem.pop(0) if self.ordem else None
                self.atual = cid
            if not cid:
                continue
            self._avisar()
            try:
                self._processar(cid)
            finally:
                with self._lock:
                    self.atual = None
                    vazia = not self.ordem
                self._avisar()
                if vazia:
                    self._terminou()
            self._acorda.set()

    def _terminou(self):
        if self._erros:
            P.notify("Gyroflow Auto", f"Terminou com {self._erros} erro(s). Veja o clipe marcado em vermelho.", "Basso")
        elif self._fez:
            P.notify("Gyroflow Auto", f"Pronto: {self._fez} vídeo(s) estabilizado(s).", "Glass")
        self._fez = self._erros = 0

    # ------------------------------------------------------------ um clipe
    def _processar(self, cid):
        c = self.estado.clipe(cid)
        if not c:
            return
        cancelado = lambda: cid in self.cancelar_ids
        pausado = lambda: self.pausada
        trabalho = CACHE / cid
        trabalho.mkdir(parents=True, exist_ok=True)
        acordado = threading.Event()

        def manter():
            while not acordado.wait(60):
                P.manter_acordado(90)
        P.manter_acordado(90)
        threading.Thread(target=manter, daemon=True).start()
        try:
            fontes = [Path(x) for x in (c["brutos"] or c["partes"])]
            falta = [f.name for f in fontes if not f.exists()]
            if falta:
                raise RuntimeError(f"não achei {', '.join(falta)} (o cartão ou o HD está conectado?)")
            prefs = self.estado.prefs
            exe = G.gyroflow(prefs.get("gyroflow"))
            if not exe or not Path(exe).exists():
                raise RuntimeError("o Gyroflow não foi encontrado — instale ou escolha em Ajustes do app")
            # 1. juntar partes
            if len(fontes) > 1:
                self.estado.mudar(cid, persistir=False, estado="juntando")
                self.estado.progresso(cid, "juntando", 0)
                junto = trabalho / (fontes[0].stem + "_JUNTO.MP4")
                if not junto.exists():
                    juntar(fontes, junto)
                fonte = junto
                info = ler_info(junto)
            else:
                fonte = fontes[0]
                info = c["info"] or ler_info(fonte)
            src, _ = G.no_alcance(fonte, trabalho)
            if cancelado():
                raise G.Cancelado()
            # 2. ajustes lidos AGORA (o que estiver na tela vale)
            aj = self.estado.clipe(cid)["ajustes"]
            corte = aj["corte"]
            trecho = None
            if corte.get("in_ms") is not None and corte.get("out_ms") is not None:
                trecho = (corte["in_ms"], corte["out_ms"])
                log(f"{c['nome']}: corte marcado {tempo_txt(trecho[0])} → {tempo_txt(trecho[1])}.")
            elif corte.get("auto", True):
                auto = c.get("corte_auto")
                if not G.voo_atual(auto):   # sem análise, ou da regra antiga
                    self.estado.mudar(cid, persistir=False, estado="analisando")
                    self.estado.progresso(cid, "analisando", 0)
                    try:
                        auto = G.achar_voo(G.giro(exe, src, estabilizado=False, acelerometro=True)) or dict(G.SEM_VOO)
                    except Exception as e:
                        log(f"{c['nome']}: não consegui ler o giro para o corte automático ({e}).", "aviso")
                        auto = {}
                    self.estado.mudar(cid, corte_auto=auto)
                if auto.get("in_ms") is not None:
                    trecho = (auto["in_ms"], auto["out_ms"])
                    log(f"{c['nome']}: corte automático {tempo_txt(auto['in_ms'])} → {tempo_txt(auto['out_ms'])} "
                        f"(da decolagem ao pouso).")
            # 3. Gyroflow
            nome = fontes[0].stem + prefs["sufixo"] + ".mp4"
            p, params = G.preset(aj["estab"], prefs, info, trabalho, nome, src, trecho)
            self.estado.mudar(cid, persistir=False, estado="estabilizando")
            self.estado.progresso(cid, "estabilizando", 0)
            t0 = time.time()
            for tentativa in (1, 2):
                try:
                    self._render(exe, src, p, params, info["duracao"],
                                 progresso=lambda pct, eta: self.estado.progresso(cid, "estabilizando", pct, eta),
                                 pausado=pausado, cancelado=cancelado, gpu=prefs.get("gpu"))
                    break
                except G.Travou:
                    if tentativa == 2:
                        raise
                    # típico depois de bloquear o Mac ou ele dormir: encerra e começa este vídeo de novo
                    log(f"{c['nome']}: o Gyroflow travou (o Mac pode ter dormido). Começando este vídeo de novo.",
                        "aviso")
                    for f in trabalho.glob(fontes[0].stem + "*.tmp"):
                        f.unlink(missing_ok=True)
                    self.estado.progresso(cid, "estabilizando", 0)
            out = trabalho / nome
            if not out.exists() or out.stat().st_size < 1000:
                raise RuntimeError("o Gyroflow terminou sem gerar o vídeo")
            st = fontes[0].stat()
            devolver_metadados(out, c["info"] or {}, fontes[0].name,
                               (getattr(st, "st_birthtime", st.st_mtime), st.st_mtime), prefs["codec"])
            log(f"{c['nome']}: estabilizado em {time.time() - t0:.0f} s "
                f"({aj['estab']['proporcao']}, uniformidade {aj['estab']['uniformidade']}).")
            # 4. cor (um arquivo só)
            if aj["cor"].get("ativa"):
                self.estado.mudar(cid, persistir=False, estado="aplicando_cor")
                self.estado.progresso(cid, "aplicando_cor", 0)
                com_cor = trabalho / (out.stem + prefs["sufixo_cor"] + ".mp4")
                COR.aplicar(out, com_cor, c["camera"], aj["cor"],
                            progresso=lambda pct, eta: self.estado.progresso(cid, "aplicando_cor", pct, eta),
                            cancelado=cancelado)
                out.unlink(missing_ok=True)
                out = com_cor
            # 5. entrega na pasta do projeto
            proj = self.estado.projeto(c["projeto"])
            pasta = Path(proj["pasta"]) if proj else Path(prefs["pasta_destino"])
            pasta.mkdir(parents=True, exist_ok=True)
            final = pasta / out.name
            if final.exists() and str(final) != c.get("saida"):
                final = pasta / f"{out.stem}_{datetime.now():%H%M%S}.mp4"
            shutil.move(str(out), str(final))
            self.estado.mudar(cid, estado="pronto", saida=str(final), assinatura_saida=assinatura(aj), erro=None,
                              feito=time.time())
            self._fez += 1
            log(f"{c['nome']}: pronto → {final.name}")
        except (G.Cancelado, InterruptedError):
            self.estado.mudar(cid, estado="cancelado")
            log(f"{c['nome']}: cancelado.")
        except Exception as e:
            self._erros += 1
            self.estado.mudar(cid, estado="erro", erro=str(e))
            log(f"{c['nome']}: erro — {e}", "erro")
            log(traceback.format_exc(), "detalhe")
        finally:
            acordado.set()
            self.cancelar_ids.discard(cid)
            shutil.rmtree(trabalho, ignore_errors=True)

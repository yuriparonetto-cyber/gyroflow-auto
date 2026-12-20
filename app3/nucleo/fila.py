"""Fila de trabalho: lê os ajustes DO CLIPE na hora de estabilizar.
Exportação padrão: um clipe por vez. Exportação rápida: dois ao mesmo tempo (medido: três já rende menos)."""
import shutil
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

from . import cor as COR
from . import gyro as G
from . import hsp as HSP
from . import plataforma as P
from . import proprio as PR
from . import look as LK
from .base import CACHE, eventos, log
from .estado import assinatura, trechos_marcados
from .leitor import largar
from .midia import devolver_metadados, juntar, ler_info, taxa_mbps


def tempo_txt(ms):
    s = int(round((ms or 0) / 1000))
    return f"{s // 60}:{s % 60:02d}"


class Fila:
    def __init__(self, estado, renderizar=None):
        self.estado = estado
        self.ordem = []                 # ids na ordem em que vão rodar
        self.cancelar_ids = set()
        self.atuais = []                # ids rodando agora (um; dois na exportação rápida)
        self._pausada = threading.Event()
        self._acorda = threading.Event()
        self._lock = threading.Lock()
        self._entrega = threading.Lock()
        self._render = renderizar or G.renderizar   # trocável nos testes
        self._fez = 0
        self._erros = 0
        self._diretos = 0   # prontos lidos direto do cartão (sem cópia no computador)
        self.vai_ejetar = lambda: False   # o cartão vai ser ejetado sozinho? (quem sabe é o Cartoes)
        # clipes que estavam na fila quando o app fechou voltam para a fila
        for c in sorted(estado.foto()["clipes"], key=lambda c: c.get("criado", 0)):
            if c["estado"] == "na_fila":
                self.ordem.append(c["id"])
        threading.Thread(target=self._laco, daemon=True, name="fila").start()

    # ------------------------------------------------------------ comandos
    def enfileirar(self, cid):
        with self._lock:
            self.cancelar_ids.discard(cid)
            if cid not in self.ordem and cid not in self.atuais:
                self.ordem.append(cid)
        self.estado.mudar(cid, estado="na_fila", erro=None)
        self._avisar()
        self._acorda.set()

    def cancelar(self, cid=None):
        """Cancela um clipe (ou todos, sem id). O que estava rodando para na hora."""
        with self._lock:
            alvos = [cid] if cid else list(self.ordem) + list(self.atuais)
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

    @property
    def atual(self):
        return self.atuais[0] if self.atuais else None

    def foto(self):
        with self._lock:
            return {"ordem": list(self.ordem), "atual": self.atual, "atuais": list(self.atuais), "pausada": self.pausada}

    def _avisar(self):
        eventos.emitir("fila", self.foto())

    # ------------------------------------------------------------ laço
    def _laco(self):
        while True:
            self._acorda.wait(1.0)
            self._acorda.clear()
            if self.pausada:
                continue
            while True:
                with self._lock:
                    cid = self._proximo()
                    if cid:
                        self.ordem.remove(cid)
                        self.atuais.append(cid)
                if not cid:
                    break
                self._avisar()
                threading.Thread(target=self._trabalhar, args=(cid,), daemon=True, name=f"clipe-{cid[:6]}").start()

    def _vagas(self):
        """Quantos clipes rodam juntos: 1 na exportação padrão, 2 na rápida."""
        return 2 if self.estado.prefs.get("velocidade") == "rapida" else 1

    def _e_hsp(self, cid):
        c = self.estado.clipe(cid)
        return bool(c) and c["ajustes"]["estab"].get("motor") == "hsp"

    def _proximo(self):
        """(com a trava) O próximo da fila, se há vaga. Clipe do GoPro Player roda sozinho: ele é comandado
        pela tela, e outro vídeo pesado ao mesmo tempo atrapalha esse comando."""
        if not self.ordem or len(self.atuais) >= self._vagas():
            return None
        cid = self.ordem[0]
        if self.atuais and (self._e_hsp(cid) or any(self._e_hsp(a) for a in self.atuais)):
            return None
        return cid

    def _trabalhar(self, cid):
        try:
            self._processar(cid)
        finally:
            with self._lock:
                if cid in self.atuais:
                    self.atuais.remove(cid)
                acabou = not self.ordem and not self.atuais
            self._avisar()
            if acabou:
                self._terminou()
            self._acorda.set()

    def _terminou(self):
        ejeta = self.vai_ejetar()     # quem avisa que pode tirar é a ejeção: antes dela é cedo
        if self._erros:
            P.notify(P.NOME_APP, f"Terminou com {self._erros} erro(s). Veja o clipe marcado em vermelho.", "Basso")
        elif self._fez:
            P.notify(P.NOME_APP, f"Pronto: {self._fez} vídeo(s) estabilizado(s)."
                     + (" Já pode tirar o cartão." if self._diretos and not ejeta else ""), "Glass")
        if self._diretos and not self._erros and not ejeta:
            log("Tudo estabilizado direto do cartão: já pode tirar o cartão.")
        self._fez = self._erros = self._diretos = 0

    def _pasta_entrega(self, c, prefs, avisar=True):
        """A pasta onde o vídeo pronto deste clipe é salvo (a de exportação do projeto, se ele tiver uma)."""
        proj = self.estado.projeto(c["projeto"])
        pasta = Path(proj["pasta"]) if proj else Path(prefs["pasta_destino"])
        if proj and proj.get("exportar"):
            if Path(proj["exportar"]).is_dir():
                pasta = Path(proj["exportar"])
            elif avisar:          # o HD saiu no meio: não perde o vídeo que já ficou pronto
                log(f"{c['nome']}: a pasta de exportação sumiu; salvei na pasta do projeto.", "aviso")
        return pasta

    # ------------------------------------------------------------ um clipe
    def _processar(self, cid):
        c = self.estado.clipe(cid)
        if not c:
            return
        cancelado = lambda: cid in self.cancelar_ids or cid not in self.estado.clipes   # excluído também para
        pausado = lambda: self.pausada
        trabalho = CACHE / cid
        trabalho.mkdir(parents=True, exist_ok=True)
        parcial = None      # HyperSmooth Pro: o vídeo que o GoPro Player exporta direto na pasta do projeto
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
            proj = self.estado.projeto(c["projeto"])
            if proj and proj.get("exportar") and not Path(proj["exportar"]).is_dir():
                raise RuntimeError(f"não achei a pasta de exportação do projeto: {proj['exportar']} (o HD está conectado?)")
            prefs = self.estado.prefs
            exe = G.gyroflow(prefs.get("gyroflow"))
            tem_gyro = bool(exe and Path(exe).exists())
            quer_hsp = c["ajustes"]["estab"].get("motor") == "hsp"
            if not tem_gyro and not quer_hsp:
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
            if cancelado():
                raise G.Cancelado()
            # 2. ajustes lidos AGORA (o que estiver na tela vale)
            aj = (self.estado.clipe(cid) or c)["ajustes"]
            usar_hsp = aj["estab"].get("motor") == "hsp"
            if usar_hsp and (c["camera"] != "GoPro" or not P.IS_MAC):
                log(f"{c['nome']}: o HyperSmooth Pro só vale para GoPro no Mac; este vai pelo Gyroflow.", "aviso")
                usar_hsp = False
            usar_proprio = not usar_hsp and aj["estab"].get("motor") == "flowfpv"
            if usar_proprio and not PR.disponivel():
                log(f"{c['nome']}: o motor FlowFPV só roda no Mac; este vai pelo Gyroflow.", "aviso")
                usar_proprio = False
            if not usar_hsp and not tem_gyro:
                raise RuntimeError("o Gyroflow não foi encontrado — instale ou escolha em Ajustes do app")
            # o Gyroflow da App Store só lê dentro da pasta dele (cópia passageira); o do site e o GoPro Player
            # abrem o original onde ele estiver
            src = None if usar_hsp else G.no_alcance(fonte, trabalho)[0]
            corte = aj["corte"]
            trechos = trechos_marcados(corte)        # vários cortes = um arquivo para cada
            if trechos:
                for a, b in trechos:
                    log(f"{c['nome']}: corte marcado {tempo_txt(a)} → {tempo_txt(b)}.")
            elif corte.get("auto", True):
                auto = c.get("corte_auto")
                if not G.voo_atual(auto):   # sem análise, ou da regra antiga
                    self.estado.mudar(cid, persistir=False, estado="analisando")
                    self.estado.progresso(cid, "analisando", 0)
                    try:
                        if not tem_gyro:
                            raise RuntimeError("sem o Gyroflow instalado")
                        para_ler = src or G.no_alcance(fonte, trabalho)[0]
                        auto = G.achar_voo(G.giro(exe, para_ler, estabilizado=False, acelerometro=True),
                                          camera=c.get("camera")) or dict(G.SEM_VOO)
                    except Exception as e:
                        log(f"{c['nome']}: não consegui ler o giro para o corte automático ({e}).", "aviso")
                        auto = {}
                    self.estado.mudar(cid, corte_auto=auto)
                if auto.get("in_ms") is not None:
                    trechos = [(auto["in_ms"], auto["out_ms"])]
                    log(f"{c['nome']}: corte automático {tempo_txt(auto['in_ms'])} → {tempo_txt(auto['out_ms'])} "
                        f"(da decolagem ao pouso).")
            varios = len(trechos) > 1
            if varios:
                log(f"{c['nome']}: {len(trechos)} cortes, um arquivo para cada.")
            antigos = [x for x in [c.get("saida"), *(c.get("saidas") or [])] if x]
            finais = []
            self.estado.mudar(cid, persistir=False, estado="estabilizando")
            self.estado.progresso(cid, "estabilizando", 0)
            t0 = time.time()
            for n, trecho in enumerate(trechos or [None], 1):
                base = fontes[0].stem + prefs["sufixo"] + (f"_corte{n}" if varios else "")
                nome = base + ".mp4"

                def prog(etapa, pct, eta, n=n):
                    """Progresso do vídeo inteiro: cada corte é uma fatia igual da barra."""
                    k = len(trechos) or 1
                    self.estado.progresso(cid, etapa, ((n - 1) * 100 + (pct or 0)) / k, eta or 0)
                prog("estabilizando", 0, None)
                cor_feita = False
                # 3a. HyperSmooth Pro (GoPro Player): o corte é feito antes, sem recodificar
                if usar_hsp:
                    entrada, dur = fonte, info["duracao"]
                    if trecho:
                        entrada = trabalho / f"{fontes[0].stem}_{cid[:6]}_{n}.MP4"
                        ini, fim = HSP.cortar(fonte, entrada, trecho[0], trecho[1])
                        dur = (fim - ini) / 1000
                        if abs(ini - trecho[0]) > 40:
                            log(f"{c['nome']}: o corte começa em {ini / 1000:.1f} s (o ponto de corte sem recodificar "
                                f"mais perto antes de {trecho[0] / 1000:.1f} s).")
                    if cancelado():
                        raise G.Cancelado()
                    # o GoPro Player exporta direto na pasta do projeto (o "Diretório de saída" dele), com um nome
                    # passageiro; na entrega o arquivo só muda de nome, sem ser copiado de novo
                    parcial = self._pasta_entrega(c, prefs, avisar=False) / f"{base}.{cid[:6]}.parcial.mp4"
                    parcial.parent.mkdir(parents=True, exist_ok=True)
                    HSP.estabilizar(entrada, parcial, aj["estab"], info, dur,
                                    progresso=lambda pct, eta: prog("estabilizando", pct, eta),
                                    cancelado=cancelado, mbps=taxa_mbps(prefs.get("bitrate_mbps"), info.get("bitrate")))
                    if entrada != fonte:
                        Path(entrada).unlink(missing_ok=True)
                # 3b. motor FlowFPV: caminho nosso, render numa passada só (estabilização + anti-jello + cor)
                elif usar_proprio:
                    p, _ = G.preset(aj["estab"], prefs, info, trabalho, nome, src, trecho)
                    cor_junto = aj["cor"].get("ativa") and not LK.filtros_efeitos(
                        aj["cor"], largura=info.get("largura") or 3840, altura=info.get("altura") or 2160)
                    cor_feita = cor_junto
                    if cor_junto:
                        nome = base + prefs["sufixo_cor"] + ".mp4"
                    PR.exportar(exe, src, trabalho / nome, aj["estab"], info, p, trecho, c["camera"],
                                aj["cor"] if cor_junto else None,
                                taxa_mbps(prefs.get("bitrate_mbps"), info.get("bitrate")),
                                progresso=lambda pct, eta: prog("estabilizando", pct, eta), cancelado=cancelado)
                # 3c. Gyroflow
                else:
                    p, params = G.preset(aj["estab"], prefs, info, trabalho, nome, src, trecho)
                    for tentativa in (1, 2):
                        try:
                            self._render(exe, src, p, params, info["duracao"],
                                         progresso=lambda pct, eta: prog("estabilizando", pct, eta),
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
                            prog("estabilizando", 0, None)
                out = parcial or trabalho / nome
                if not out.exists() or out.stat().st_size < 1000:
                    raise RuntimeError(("o GoPro Player" if usar_hsp else "o motor FlowFPV" if usar_proprio else "o Gyroflow")
                                   + " terminou sem gerar o vídeo")
                st = fontes[0].stat()
                orig, codec = c["info"] or {}, prefs["codec"]
                if usar_proprio:
                    # o motor FlowFPV grava sempre HEVC em faixa cheia (0-1023): marcar como "limitada" (a do original)
                    # faz o player esticar o contraste e estourar as altas. Com a cor aplicada junto, já é Rec.709.
                    orig = dict(orig, range="pc")
                    if cor_feita:
                        orig.update(trc="bt709", pri="bt709", mat="bt709")
                    codec = "H.265/HEVC"
                devolver_metadados(out, orig, fontes[0].name,
                                   (getattr(st, "st_birthtime", st.st_mtime), st.st_mtime), codec)
                # 4. cor (um arquivo só; no motor FlowFPV ela já saiu junto, salvo grão/halation/vinheta)
                if aj["cor"].get("ativa") and not (usar_proprio and cor_feita):
                    self.estado.mudar(cid, persistir=False, estado="aplicando_cor")
                    prog("aplicando_cor", 0, None)
                    com_cor = trabalho / (base + prefs["sufixo_cor"] + ".mp4")
                    COR.aplicar(out, com_cor, c["camera"], aj["cor"],
                                progresso=lambda pct, eta: prog("aplicando_cor", pct, eta),
                                cancelado=cancelado, bitrate=prefs.get("bitrate_mbps"))
                    out.unlink(missing_ok=True)
                    out = com_cor
                    nome = com_cor.name
                    if n < len(trechos):
                        self.estado.mudar(cid, persistir=False, estado="estabilizando")
                # 5. entrega na pasta do projeto
                if cancelado():
                    raise G.Cancelado()
                pasta = self._pasta_entrega(c, prefs)
                pasta.mkdir(parents=True, exist_ok=True)
                with self._entrega:   # dois clipes terminando juntos não podem escolher o mesmo nome
                    final = pasta / nome
                    k = 1
                    while final.exists() and str(final) not in antigos:
                        final = pasta / f"{Path(nome).stem}_{datetime.now():%H%M%S}{'' if k == 1 else f'_{k}'}.mp4"
                        k += 1
                    largar(final)
                    shutil.move(str(out), str(final))
                parcial = None
                finais.append(str(final))
                if varios:
                    log(f"{c['nome']}: corte {n} de {len(trechos)} pronto → {final.name}")
            # refeito com menos cortes que antes: os arquivos que sobraram da vez anterior vão para o Lixo
            for x in antigos:
                if x not in finais and Path(x).exists() and Path(x).parent == Path(finais[0]).parent:
                    try:
                        largar(x)
                        P.para_lixo(Path(x))
                    except Exception:
                        pass
            log(f"{c['nome']}: estabilizado em {time.time() - t0:.0f} s "
                f"({'HyperSmooth Pro' if usar_hsp else ('motor FlowFPV, ' if usar_proprio else '') + aj['estab']['proporcao']}, "
                f"{('suavidade ' + str(aj['estab'].get('suavidade', 40))) if usar_proprio else ('uniformidade ' + str(aj['estab']['uniformidade']))}).")
            self.estado.mudar(cid, estado="pronto", saida=finais[0], saidas=finais, assinatura_saida=assinatura(aj),
                              saidas_ini=[t[0] if t else 0 for t in (trechos or [None])],   # onde cada arquivo começa
                              erro=None, feito=time.time())
            self.estado.anotar_feito(cid)
            with self._lock:
                self._fez += 1
                if c.get("direto"):
                    self._diretos += 1
            log(f"{c['nome']}: pronto → " + (f"{len(finais)} arquivos ({Path(finais[0]).name} …)" if varios
                                             else Path(finais[0]).name))
        except (G.Cancelado, InterruptedError):
            self.estado.mudar(cid, estado="cancelado")
            log(f"{c['nome']}: cancelado.")
        except Exception as e:
            if cid not in self.estado.clipes:      # excluído no meio: não é erro
                return
            with self._lock:
                self._erros += 1
            self.estado.mudar(cid, estado="erro", erro=str(e))
            log(f"{c['nome']}: erro — {e}", "erro")
            log(traceback.format_exc(), "detalhe")
        finally:
            acordado.set()
            self.cancelar_ids.discard(cid)
            shutil.rmtree(trabalho, ignore_errors=True)
            if parcial:
                parcial.unlink(missing_ok=True)

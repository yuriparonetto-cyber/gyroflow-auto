"""Núcleo do Gyroflow Auto 3: junta estado, fila e cartões, e atende os comandos da interface."""
import json
import os
import threading
from pathlib import Path

from . import excluir as EX
from . import gyro as G
from . import hsp as HSP
from . import proprio as PR
from . import cor as COR
from . import plataforma as P
from .base import HISTORICO, TESTE, eventos, garantir_pastas, log
from .estado import ESTADOS_ATIVOS, Estado


class Nucleo:
    def __init__(self, olhar_cartoes=True, renderizar=None):
        from .cartao import Cartoes
        from .fila import Fila
        garantir_pastas()
        from . import migrar
        if migrar.precisa():
            try:
                migrar.migrar()
            except Exception as e:
                log(f"Não consegui trazer os dados da versão 2 ({e}); começando do zero.", "aviso")
        self.estado = Estado()
        n = self.estado.recuperar_feitos(HISTORICO)
        if n:
            log(f"Registro do cartão: {n} vídeo(s) já estabilizados recuperados do Histórico.")
        self.fila = Fila(self.estado, renderizar=renderizar)
        self.cartoes = Cartoes(self.estado, self.fila) if olhar_cartoes else None
        from .visor import Visor
        self.visor = Visor(self.estado)
        if self.cartoes:
            self.cartoes.visor = self.visor
        threading.Thread(target=self._novos_clipes, daemon=True, name="novos").start()
        from . import gyro as G
        for c in self.estado.foto()["clipes"]:
            a = c.get("corte_auto")
            if a is not None and not G.voo_atual(a):
                self.estado.mudar(c["id"], corte_auto=None)      # regra antiga: some da linha do tempo
                if c.get("brutos") and c.get("estado") != "copiando":
                    self.visor.preparar(c["id"])                 # e é recalculado em segundo plano
        from .atualizar import Atualizacao
        from .servidor import VERSAO
        self.atualizacao = Atualizacao(VERSAO, self.ocupado)
        log(f"{P.NOME_APP} ligado.")

    def _novos_clipes(self):
        """Clipe novo (já copiado): prepara o vídeo leve e a miniatura em segundo plano."""
        q = eventos.ouvir()
        while True:
            m = q.get()
            if m["tipo"] == "clipe":
                c = m["dados"]
                if c.get("brutos") and c.get("estado") != "copiando":
                    if not c.get("proxy") or not c.get("tira"):
                        self.visor.preparar(c["id"])
                elif not c.get("proxy"):
                    self.visor.da_camera(c["id"])      # ainda copiando do cartão: a prévia já pode abrir

    def ocupado(self):
        """Vídeo na fila ou sendo feito, ou cartão em uso: não é hora de fechar o app para atualizar."""
        f = self.fila.foto()
        return bool(f["ordem"] or f["atuais"] or (self.cartoes and self.cartoes.ocupado())
                    or any(c["estado"] in ESTADOS_ATIVOS for c in self.estado.foto()["clipes"]))

    # ------------------------------------------------------------ leituras (GET /api/<rota>)
    def consultar(self, rota, q):
        from .servidor import VERSAO, ultimas_linhas
        if rota == "foto":
            f = self.estado.foto()
            exe = G.gyroflow(self.estado.prefs.get("gyroflow"))
            f.update(fila=self.fila.foto(), versao=VERSAO, teste=TESTE, plataforma="mac" if P.IS_MAC else "windows",
                     cartoes=list(self.cartoes.pendentes.values()) if self.cartoes else [],
                     entregas=self.cartoes.entregas() if self.cartoes else [],
                     sinais=self.cartoes.sinais() if self.cartoes else [],
                     atualizacao=self.atualizacao.foto(), veio_de=self.atualizacao.veio_de, hsp=HSP.situacao(), flowfpv=PR.disponivel(), luts=COR.meus_luts(),
                     gyro={"achou": bool(exe), "loja": bool(exe) and P.gyroflow_da_loja(exe)})
            return f
        if rota == "hsp":
            return HSP.situacao()
        if rota == "historico":
            return {"linhas": ultimas_linhas(int((q.get("n") or ["300"])[0]))}
        if rota == "previa/dados":
            if not q.get("rapido"):
                return self.visor.dados(q["id"][0])
            with self.visor.na_frente():
                return self.visor.dados(q["id"][0], rapido=True)
        if rota == "previa/fluxo":
            with self.visor.na_frente():
                return self.visor.fluxo(q["id"][0], float((q.get("ms") or ["0"])[0]), bool(q.get("pronto")))
        if rota == "previa/mexendo":
            return self.visor.mexendo(bool(q.get("original")))
        if rota == "previa/exato":
            return self.visor.exato(q["id"][0], float(q["ms"][0]), int((q.get("largura") or ["1080"])[0]))
        if rota == "previa/lut":
            p = json.loads(q["p"][0]) if q.get("p") else None
            return self.visor.lut(q["id"][0], p, int((q.get("n") or ["33"])[0])) or {}
        if rota == "clipe":
            c = self.estado.clipe((q.get("id") or [""])[0])
            if not c:
                raise KeyError("clipe")
            return c
        raise KeyError(rota)

    # ------------------------------------------------------------ comandos (POST /api/<rota>)
    def comando(self, rota, d):
        e, f = self.estado, self.fila
        if rota == "projetos/criar":
            return e.criar_projeto(_texto(d, "nome"), d.get("pasta"))
        if rota == "projetos/ativar":
            return e.ativar(d["id"])
        if rota == "cor/lut":             # carrega um .cube da pessoa
            from . import cor as COR
            return {"nome": COR.carregar_lut(d["caminho"]), "luts": COR.meus_luts()}
        if rota == "clipes/ajustar":       # vale para o clipe na hora (a interface mostra o aviso)
            return e.ajustar_clipe(d["id"], d["ajustes"])
        if rota == "clipes/aplicar_todos":
            return e.aplicar_a_todos(d["id"], tuple(d.get("secoes") or ("estab", "cor")))
        if rota == "clipes/estabilizar":   # novo, desatualizado, erro ou cancelado: entra na fila
            for cid in d["ids"]:
                if e.clipe(cid):
                    f.enfileirar(cid)
            return {"ok": True}
        if rota == "clipes/cancelar":
            return f.cancelar(d.get("id"))
        if rota == "clipes/remover":
            return EX.clipes(e, f, d.get("ids") or [d["id"]], bool(d.get("arquivos")))
        if rota == "projetos/remover":
            return EX.projeto(e, f, d["id"], bool(d.get("arquivos")))
        if rota == "projetos/exportar":    # onde os estabilizados deste projeto são salvos
            return e.mudar_exportacao(d["id"], d.get("pasta"))
        if rota == "fila/pausar":
            return f.pausar(bool(d.get("sim", True)))
        if rota == "fila/mover":
            return f.mover(d["id"], int(d["posicao"]))
        if rota == "padrao":
            return e.ajustar_padrao(d["ajustes"])
        if rota == "predef/salvar":
            return e.salvar_predef(_texto(d, "nome"), d.get("motor"), d.get("estab"))
        if rota == "predef/apagar":
            return e.apagar_predef(d["id"])
        if rota == "prefs":
            r = e.ajustar_prefs(d["prefs"])
            if "gyroflow" in d["prefs"]:      # trocaram o Gyroflow: refaz o que tinha falhado por causa dele
                self.visor.tentar_de_novo()
            return r
        if rota == "cartoes/situacao":
            if d["id"] not in self.cartoes.vistos:
                raise ValueError("esse cartão não está mais conectado")
            return self.cartoes.situacao(d["id"])
        if rota == "cartoes/importar":
            return self.cartoes.importar(d["id"], d.get("projeto"))
        if rota == "cartoes/refazer":
            return self.cartoes.refazer(d["id"])
        if rota == "cartoes/segurar":
            return self.cartoes.segurar(d["id"])
        if rota == "cartoes/ejetar":
            return self.cartoes.ejetar(d["id"])
        if rota == "cartoes/dispensar":
            return self.cartoes.dispensar(d["id"])
        if rota == "cartoes/ignorar":
            return self.cartoes.ignorar(d["id"])
        if rota == "importar":
            return self.cartoes.importar_arquivos(d["caminhos"], d.get("projeto"), bool(d.get("copiar")),
                                                  bool(d.get("iniciar", True)))
        if rota == "previa/tocar":
            return self.visor.tocar(d["id"], float(d.get("ini_ms") or 0), int(d.get("largura") or 640))
        if rota == "previa/hsp":
            return self.visor.hsp(d["id"], float(d.get("ms") or 0))
        if rota == "previa/parar":
            return self.visor.parar(d["token"])
        if rota == "previa/preparar":
            return self.visor.preparar(d["id"], primeiro=True)
        if rota == "debug/salvar" and os.environ.get("GFA3_DEBUG_DIR"):   # só testes: grava uma captura do visor
            import base64
            dados = d["png"].split(",", 1)[1]
            alvo = Path(os.environ["GFA3_DEBUG_DIR"]) / Path(d["nome"]).name
            alvo.write_bytes(base64.b64decode(dados))
            return {"ok": str(alvo)}
        if rota == "janela/mostrar":       # o app foi aberto de novo: traz a janela para a frente
            if getattr(self, "mostrar_janela", None):
                self.mostrar_janela()
            return {"ok": True}
        if rota == "hsp/permissao":        # abre Ajustes do Sistema > Acessibilidade
            return HSP.abrir_permissao()
        if rota == "atualizacao/procurar":
            return self.atualizacao.perguntar() if d.get("pediu") else self.atualizacao.voltou()
        if rota == "atualizacao/instalar":   # baixa, confere, troca o app e abre de novo
            return self.atualizacao.instalar()
        if rota == "atualizacao/cancelar":
            return self.atualizacao.cancelar()
        if rota == "atualizacao/navegador":  # se não der por dentro: baixa o instalador no navegador
            return self.atualizacao.no_navegador()
        if rota == "mostrar":              # abre a pasta / mostra o arquivo no Finder ou Explorer
            P.open_path(Path(d["caminho"]))
            return {"ok": True}
        raise KeyError(rota)


def _texto(d, k):
    v = (d.get(k) or "").strip()
    if not v:
        raise ValueError(f"falta '{k}'")
    return v

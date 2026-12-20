"""Estado único do app: projetos, clipes e os ajustes de cada clipe.
A prévia, a fila e a interface leem e escrevem só aqui — nunca há duas versões dos ajustes."""
import copy
import hashlib
import json
import re
import threading
import time
import uuid
from pathlib import Path

from . import look as LK
from . import plataforma as P
from .base import DADOS, eventos, gravar_json, ler_json

PADRAO_ESTAB = {
    "uniformidade": 60,        # 0..100 (suavização: 0,3 s .. 1,0 s)
    "velocidade_corte": 50,    # 0..100 (quão rápido o zoom acompanha)
    "corte_estatico": False,   # um zoom fixo para o vídeo todo
    "correcao_lente": 100,     # 0..100 (0 = mantém o olho de peixe)
    "horizonte": False,        # nivelar horizonte
    "proporcao": "original",   # original | 16:9 | 4:3 | 9:16 | 1:1 | 4:5
    "motor": "gyroflow",       # gyroflow | flowfpv (motor próprio; só Mac) | hsp (HyperSmooth Pro pelo GoPro Player; só GoPro, só Mac)
    # motor FlowFPV (ver nucleo/motor.py)
    "suavidade": 40,           # 0..100 (0,4 s .. 2,0 s)
    "velocidade_zoom": 60,     # 0..100 (quão rápido o zoom muda)
    "zoom_base": 110,          # % do zoom nos trechos calmos
    "zoom_max": 120,           # % máximo nos apertos
    "firmeza_horizonte": 33,   # 0..100 (o giro em volta da lente fica mais firme que os outros eixos)
    "nivelar": 0,              # 0..100 (% da inclinação do horizonte que é tirada)
    "anti_jello": True,        # corrige o jello linha a linha com o giro de alta taxa
}
CAMPOS_FLOWFPV = ("suavidade", "velocidade_zoom", "zoom_base", "zoom_max", "firmeza_horizonte", "nivelar", "anti_jello")
PADRAO_COR = dict(LK.PADRAO, ativa=False)
PADRAO_CORTE = {"auto": True, "in_ms": None, "out_ms": None,   # in/out à mão vencem o automático
                "trechos": []}   # vários cortes: [[in_ms, out_ms], ...]; cada um sai num arquivo próprio
PADRAO_AJUSTES = {"estab": PADRAO_ESTAB, "cor": PADRAO_COR, "corte": PADRAO_CORTE}
MOTORES = ("gyroflow", "flowfpv", "hsp")   # cada motor calcula de um jeito: cada um guarda os seus ajustes e predefinições

PREFS_PADRAO = {
    "pasta_destino": str(P.saida_dir()),
    "gyroflow": "",
    "velocidade": "padrao",      # padrao: um vídeo por vez | rapida: dois ao mesmo tempo (usa tudo da placa de vídeo)
    "modo": "automatico",        # automatico: cartão e arrastar já estabilizam | manual: entram e esperam você exportar
    "auto_iniciar": True,        # cartão plugado: começa sozinho depois de alguns segundos
    "segundos_auto": 10,
    "ejetar_auto": True,         # modo automático: ejeta o cartão quando a cópia (ou a estabilização direta) termina
    "entregar_no_cartao": False, # automático e direto do cartão: no fim, copia os estabilizados para a raiz dele (e só então ejeta)
    "guardar_brutos": True,      # copia os brutos para <Projeto>/BRUTOS (dá para refazer sem o cartão)
    "codec": "H.265/HEVC",
    "bitrate_mbps": None,        # bitrate do vídeo exportado em Mbps; None = o mesmo do original
    "interpolacao": "Lanczos4",
    "audio": True,
    "gpu": None,
    "sufixo": "_stabilized",
    "sufixo_cor": "_COR",
    "horas_novo_projeto": 10,
    "dji_tamanho_corte": 3_700_000_000,   # O4: 1º arquivo >= isto e o próximo começa até X s depois = corte
    "dji_intervalo_max_s": 3.0,
}

ESTADOS_ATIVOS = ("copiando", "na_fila", "juntando", "analisando", "estabilizando", "aplicando_cor")
ARQ_PROJETO = ".gyroflowauto.json"   # dentro da pasta do projeto (viaja junto com o HD)


def mesclar(base, novo):
    """Mescla dicionários em profundidade (só as chaves enviadas mudam)."""
    out = copy.deepcopy(base)
    for k, v in (novo or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = mesclar(out[k], v)
        else:
            out[k] = v
    return out


def completar_ajustes(a):
    return mesclar(PADRAO_AJUSTES, a or {})


def assinatura(ajustes):
    """O que muda o arquivo final. Se mudar depois de pronto, o clipe fica 'desatualizado'."""
    a = completar_ajustes(ajustes)
    cor = dict(a["cor"]) if a["cor"].get("ativa") else {"ativa": False}
    if not cor.get("sombras"):   # campo novo: zero não conta (vídeos com cor de antes continuam "prontos")
        cor.pop("sombras", None)
    if not cor.get("lut"):   # sem LUT da pessoa: os campos dele não contam
        for k in ("lut", "lut_pct", "lut_entrada"):
            cor.pop(k, None)
    estab = dict(a["estab"])
    if estab.get("motor") != "flowfpv":   # campos só do motor FlowFPV não mudam o arquivo dos outros motores
        for k in CAMPOS_FLOWFPV:
            estab.pop(k, None)
    if estab.get("motor") == "gyroflow":   # o padrão não entra na conta: vídeos prontos de antes continuam "prontos"
        estab.pop("motor")
    corte = dict(a["corte"])
    if not corte.get("trechos"):   # campo novo: vazio não conta (vídeos prontos de antes continuam "prontos")
        corte.pop("trechos", None)
    chave = json.dumps({"estab": estab, "cor": cor, "corte": corte}, sort_keys=True)
    return hashlib.md5(chave.encode()).hexdigest()[:12]


def trechos_marcados(corte):
    """Os trechos marcados à mão, em ordem de início: [(in_ms, out_ms), ...]. Vazio = nada marcado à mão (vale o
    automático ou o vídeo todo). Um trecho só pode vir do jeito antigo (in_ms/out_ms)."""
    corte = corte or {}
    out = []
    for t in corte.get("trechos") or []:
        try:
            a, b = float(t[0]), float(t[1])
        except (TypeError, ValueError, IndexError):
            continue
        if b - a >= 200:
            out.append((round(a), round(b)))
    if not out and corte.get("in_ms") is not None and corte.get("out_ms") is not None:
        out = [(round(corte["in_ms"]), round(corte["out_ms"]))]
    return sorted(set(out))


def nome_seguro(nome):
    return re.sub(r'[/:\\*?"<>|]', "-", (nome or "").strip()) or "Projeto"


class Estado:
    def __init__(self, arquivo=None):
        self.lock = threading.RLock()
        self.arquivo = Path(arquivo or DADOS / "estado.json")
        d = ler_json(self.arquivo, {})
        self.prefs = mesclar(PREFS_PADRAO, d.get("prefs"))
        if self.prefs["segundos_auto"] == 6:      # padrão antigo, curto demais para ver (nunca houve tela para mudar)
            self.prefs["segundos_auto"] = 10
        self.padrao = completar_ajustes(d.get("padrao"))
        # últimos ajustes de estabilização usados em cada motor (voltam ao trocar de motor)
        self.motores = {m: mesclar({k: v for k, v in PADRAO_ESTAB.items() if k != "motor"}, (d.get("motores") or {}).get(m))
                        for m in MOTORES}
        # predefinições do usuário, cada uma de um motor: [{id, nome, motor, estab}]
        self.predef = [x for x in d.get("predef", []) if x.get("motor") in MOTORES and x.get("nome")]
        self.projetos = {p["id"]: p for p in d.get("projetos", [])}
        self.ativo = d.get("ativo")
        self.vistos = d.get("vistos", {})      # chave do bruto -> id do clipe (não importa duas vezes)
        # registro do cartão: chave do bruto -> {nome, quando, projeto, saida}. Excluir vídeo ou projeto não mexe aqui
        self.feitos = d.get("feitos", {})
        self.recuperado = d.get("recuperado", False)
        self.clipes = {}
        for p in list(self.projetos.values()):
            self._carregar_projeto(p)
        self.versao_motor = d.get("versao_motor", 1 if d else 2)   # instalação nova já nasce no padrão novo
        if self.versao_motor < 2:
            self._migrar_motor_2()

    def _migrar_motor_2(self):
        """Motor FlowFPV 2: o caminho novo é mais macio dentro do mesmo zoom, então o teto padrão do zoom caiu de
        150% para 120% (menos zoom que o Gyroflow). Quem ainda estava no padrão antigo passa para o novo."""
        velho, novo = 150, PADRAO_ESTAB["zoom_max"]
        alvos = [self.padrao["estab"], self.motores["flowfpv"]]
        alvos += [x["estab"] for x in self.predef if x.get("motor") == "flowfpv" and isinstance(x.get("estab"), dict)]
        alvos += [c["ajustes"]["estab"] for c in self.clipes.values()]
        for e in alvos:
            if e.get("zoom_max") == velho:
                e["zoom_max"] = novo
        self.versao_motor = 2
        self.salvar()

    # ------------------------------------------------------------ persistência
    def _carregar_projeto(self, p):
        arq = Path(p["pasta"]) / ARQ_PROJETO
        d = ler_json(arq, {"clipes": []})
        p["disponivel"] = Path(p["pasta"]).exists()
        for c in d.get("clipes", []):
            c["ajustes"] = completar_ajustes(c.get("ajustes"))
            if c.get("estado") in ESTADOS_ATIVOS:   # o app fechou no meio: volta para a fila
                c["estado"] = "na_fila" if c.get("brutos") else "novo"
            c.pop("progresso", None)
            self.clipes[c["id"]] = c
            if c.get("saida") and c.get("assinatura_saida"):   # feito antes de existir o registro
                self._anotar_feito(c, p["nome"], c.get("feito"), so_novo=True)

    def _anotar_feito(self, c, projeto, quando, so_novo=False):
        for k in c.get("chaves") or []:
            if not (so_novo and k in self.feitos):
                self.feitos[k] = {"nome": c["nome"], "quando": quando, "projeto": projeto, "saida": c.get("saida")}

    def anotar_feito(self, cid):
        """O vídeo saiu estabilizado: fica no registro do cartão para sempre."""
        with self.lock:
            c = self.clipes.get(cid)
            if c:
                self._anotar_feito(c, (self.projetos.get(c["projeto"]) or {}).get("nome"), time.time())
                self.salvar(c["projeto"])

    def recuperar_feitos(self, historico):
        """Uma vez só: antes do registro, "já estabilizado" só existia na pasta do projeto e sumia com ela.
        O Histórico ainda sabe o que terminou. Nome repetido em dois arquivos diferentes fica de fora (dúvida)."""
        if self.recuperado:
            return 0
        try:
            linhas = Path(historico).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            linhas = []
        with self.lock:
            por_nome = {}
            for k, cid in self.vistos.items():
                if cid != "migrado-2x":
                    por_nome.setdefault(Path(k.split("|")[0]).stem, []).append(k)
            projeto, antes = None, len(self.feitos)
            for li in linhas:
                m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+(.*)$", li)
                if not m:
                    continue
                e = re.match(r"\d+ vídeo\(s\) entrando em (.+)\.$", m[2])
                if e:
                    projeto = e[1]
                f = re.match(r"(.+): pronto → ", m[2])
                ks = por_nome.get(f[1], []) if f else []
                if len(ks) == 1:
                    quando = time.mktime(time.strptime(m[1], "%Y-%m-%d %H:%M:%S"))
                    for k in [k for k, c in self.vistos.items() if c == self.vistos[ks[0]]]:   # e as outras partes dele
                        self.feitos.setdefault(k, {"nome": f[1], "quando": quando, "projeto": projeto, "saida": None})
            self.recuperado = True
            self.salvar()
            return len(self.feitos) - antes

    def situacao_cartao(self, chave):
        """novo | feito (já saiu estabilizado) | no_app (entrou, falta estabilizar) | excluido (saiu sem estabilizar)"""
        with self.lock:
            cid = self.vistos.get(chave)
            if chave in self.feitos or cid == "migrado-2x":   # a versão 2 só anotava o que tinha terminado
                return "feito"
            return "novo" if cid is None else "no_app" if cid in self.clipes else "excluido"

    def salvar(self, projeto_id=None):
        with self.lock:
            gravar_json(self.arquivo, {
                "versao": 3, "versao_motor": self.versao_motor, "prefs": self.prefs, "padrao": self.padrao,
                "ativo": self.ativo,
                "motores": self.motores, "predef": self.predef,
                "projetos": [{k: v for k, v in p.items() if k != "disponivel"} for p in self.projetos.values()],
                "vistos": self.vistos, "feitos": self.feitos,
                "recuperado": self.recuperado})
            for pid in ([projeto_id] if projeto_id else list(self.projetos)):
                p = self.projetos.get(pid)
                if not p or not Path(p["pasta"]).exists():
                    continue
                clipes = [{k: v for k, v in c.items() if k != "progresso" and not k.startswith("_")}
                          for c in self.clipes.values() if c["projeto"] == pid]
                gravar_json(Path(p["pasta"]) / ARQ_PROJETO, {"versao": 3, "id": pid, "nome": p["nome"],
                                                           "clipes": clipes})

    # ------------------------------------------------------------ leitura
    def foto(self):
        """Tudo que a interface precisa para desenhar a tela."""
        with self.lock:
            return copy.deepcopy({"prefs": self.prefs, "padrao": self.padrao, "ativo": self.ativo,
                                  "motores": self.motores, "predef": self.predef,
                                  "projetos": list(self.projetos.values()),
                                  "clipes": list(self.clipes.values())})

    def clipe(self, cid):
        with self.lock:
            c = self.clipes.get(cid)
            return copy.deepcopy(c) if c else None

    def projeto(self, pid):
        with self.lock:
            p = self.projetos.get(pid)
            return copy.deepcopy(p) if p else None

    def clipes_do_projeto(self, pid):
        with self.lock:
            return [copy.deepcopy(c) for c in self.clipes.values() if c["projeto"] == pid]

    # ------------------------------------------------------------ projetos
    def criar_projeto(self, nome, pasta=None, ativar=True):
        nome = nome_seguro(nome)
        with self.lock:
            pasta = Path(pasta) if pasta else Path(self.prefs["pasta_destino"]) / nome
            existente = next((p for p in self.projetos.values() if Path(p["pasta"]) == pasta), None)
            if existente:
                p = existente
            else:
                pasta.mkdir(parents=True, exist_ok=True)
                p = {"id": uuid.uuid4().hex[:10], "nome": nome, "pasta": str(pasta), "criado": time.time(),
                     "disponivel": True}
                self.projetos[p["id"]] = p
                self._carregar_projeto(p)   # pasta que já foi de outro computador: traz os clipes
            if ativar:
                self.ativo = p["id"]
            self.salvar(p["id"])
        eventos.emitir("projeto", copy.deepcopy(p))
        eventos.emitir("ativo", {"id": self.ativo})
        return copy.deepcopy(p)

    def ativar(self, pid):
        with self.lock:
            if pid in self.projetos:
                self.ativo = pid
                self.salvar()
        eventos.emitir("ativo", {"id": self.ativo})

    # ------------------------------------------------------------ clipes
    def adicionar_clipe(self, pid, camera, partes, info, chaves=()):
        with self.lock:
            nome = Path(partes[0]).stem
            c = {"id": uuid.uuid4().hex[:12], "projeto": pid, "nome": nome, "camera": camera,
                 "partes": [str(x) for x in partes], "brutos": [], "info": info, "chaves": list(chaves),
                 "ajustes": copy.deepcopy(self.padrao), "estado": "novo", "saida": None,
                 "assinatura_saida": None, "erro": None, "criado": time.time(), "corte_auto": None}
            self.clipes[c["id"]] = c
            for k in chaves:
                self.vistos[k] = c["id"]
            # a pasta do projeto sumiu (apagada ou movida): entrou vídeo nele, então ela volta a existir;
            # sem ela o clipe não era gravado e sumia ao reabrir o app
            pj = self.projetos.get(pid)
            if pj and not Path(pj["pasta"]).exists():
                try:
                    Path(pj["pasta"]).mkdir(parents=True, exist_ok=True)
                    pj["disponivel"] = True
                except OSError:
                    pass
            self.salvar(pid)
        eventos.emitir("clipe", copy.deepcopy(c))
        return copy.deepcopy(c)

    def ajustar_clipe(self, cid, parcial):
        """Muda os ajustes de um clipe (só as chaves enviadas). Pronto + ajuste novo = desatualizado."""
        with self.lock:
            c = self.clipes[cid]
            parcial = self._por_motor(c["ajustes"], parcial)
            c["ajustes"] = mesclar(c["ajustes"], parcial)
            self._lembrar_motor(c["ajustes"])
            if c["estado"] == "pronto" and c.get("assinatura_saida") != assinatura(c["ajustes"]):
                c["estado"] = "desatualizado"
            elif c["estado"] == "desatualizado" and c.get("assinatura_saida") == assinatura(c["ajustes"]):
                c["estado"] = "pronto"
            self.salvar(c["projeto"])
            out = copy.deepcopy(c)
        eventos.emitir("clipe", out)
        return out

    def aplicar_a_todos(self, cid, secoes=("estab", "cor", "corte")):
        """Copia os ajustes de um clipe para todos do mesmo projeto (e para os próximos)."""
        with self.lock:
            origem = self.clipes[cid]
            for c in self.clipes.values():
                if c["projeto"] == origem["projeto"] and c["id"] != cid:
                    self.ajustar_clipe(c["id"], {s: copy.deepcopy(origem["ajustes"][s]) for s in secoes
                                                 if s != "corte"})
            self.padrao = mesclar(self.padrao, {s: copy.deepcopy(origem["ajustes"][s]) for s in secoes
                                                if s != "corte"})
            self.salvar()
        eventos.emitir("padrao", copy.deepcopy(self.padrao))

    def ajustar_padrao(self, parcial):
        with self.lock:
            parcial = self._por_motor(self.padrao, parcial)
            self.padrao = mesclar(self.padrao, parcial)
            self._lembrar_motor(self.padrao)
            self.salvar()
        eventos.emitir("padrao", copy.deepcopy(self.padrao))

    # ------------------------------------------------------------ motores e predefinições
    def _por_motor(self, ajustes, parcial):
        """Trocar só o motor guarda os ajustes do motor que sai e traz os últimos usados no que entra."""
        est = (parcial or {}).get("estab")
        if not (isinstance(est, dict) and set(est) == {"motor"}):
            return parcial
        novo, velho = est["motor"], ajustes["estab"].get("motor", "gyroflow")
        if novo == velho or novo not in MOTORES:
            return parcial
        self.motores[velho] = {k: v for k, v in ajustes["estab"].items() if k != "motor"}
        return dict(parcial, estab=dict(self.motores[novo], motor=novo))

    def _lembrar_motor(self, ajustes):
        m = ajustes["estab"].get("motor", "gyroflow")
        if m in MOTORES:
            antes = self.motores.get(m)
            self.motores[m] = {k: v for k, v in ajustes["estab"].items() if k != "motor"}
            if antes != self.motores[m]:
                eventos.emitir("motores", copy.deepcopy(self.motores))

    def salvar_predef(self, nome, motor, estab):
        nome = (nome or "").strip()[:40]
        if not nome or motor not in MOTORES:
            raise ValueError("predefinição sem nome ou com motor desconhecido")
        valores = {k: v for k, v in (estab or {}).items() if k in PADRAO_ESTAB and k != "motor"}
        with self.lock:
            existente = next((x for x in self.predef if x["motor"] == motor and x["nome"].lower() == nome.lower()), None)
            if existente:      # mesmo nome no mesmo motor: atualiza
                existente["estab"] = valores
            else:
                self.predef.append({"id": uuid.uuid4().hex[:8], "nome": nome, "motor": motor, "estab": valores})
            self.salvar()
            out = copy.deepcopy(self.predef)
        eventos.emitir("predef", out)
        return out

    def apagar_predef(self, pid):
        with self.lock:
            self.predef = [x for x in self.predef if x["id"] != pid]
            self.salvar()
            out = copy.deepcopy(self.predef)
        eventos.emitir("predef", out)
        return out

    def ajustar_prefs(self, parcial):
        if "bitrate_mbps" in (parcial or {}):   # número em Mbps dentro do que o app aceita, ou None (igual ao original)
            from .midia import TAXA_MAX, TAXA_MIN
            try:
                n = float(parcial["bitrate_mbps"])
            except (TypeError, ValueError):
                n = 0
            parcial = dict(parcial, bitrate_mbps=int(min(max(round(n), TAXA_MIN), TAXA_MAX)) if n > 0 else None)
        with self.lock:
            self.prefs = mesclar(self.prefs, parcial)
            self.salvar()
        eventos.emitir("prefs", copy.deepcopy(self.prefs))

    def mudar(self, cid, persistir=True, **campos):
        """Estado, erro, saída, brutos… de um clipe."""
        with self.lock:
            c = self.clipes.get(cid)
            if not c:
                return None
            c.update(campos)
            if persistir:
                self.salvar(c["projeto"])
            out = copy.deepcopy(c)
        eventos.emitir("clipe", out)
        return out

    def progresso(self, cid, etapa, pct, eta=0):
        """Progresso ao vivo (não grava em disco a cada atualização)."""
        agora = time.monotonic()
        with self.lock:
            c = self.clipes.get(cid)
            if not c:
                return
            ant = c.get("progresso") or {}
            c["progresso"] = {"etapa": etapa, "pct": round(pct, 1), "eta": round(eta)}
            # um aviso por segundo por clipe: cada um redesenha a tela, e a placa de vídeo é da exportação
            if ant.get("etapa") == etapa and pct < 100 and agora - c.get("_ultimo_aviso", 0) < 1:
                return
            c["_ultimo_aviso"] = agora
        eventos.emitir("progresso", {"id": cid, "etapa": etapa, "pct": round(pct, 1), "eta": round(eta)})

    def remover_clipe(self, cid):
        with self.lock:
            c = self.clipes.pop(cid, None)
            if c:
                self.salvar(c["projeto"])
        eventos.emitir("clipe_removido", {"id": cid})
        return c

    def remover_projeto(self, pid):
        """Tira o projeto e os clipes do app. Se era o ativo, fica nenhum: o próximo cartão cria um projeto novo
        em vez de cair sem aviso num projeto antigo. Devolve os clipes que saíram."""
        with self.lock:
            fora = [self.clipes.pop(k) for k in [k for k, c in self.clipes.items() if c["projeto"] == pid]]
            self.projetos.pop(pid, None)
            if self.ativo == pid:
                self.ativo = None
            self.salvar()
        eventos.emitir("projeto_removido", {"id": pid})
        eventos.emitir("ativo", {"id": self.ativo})
        return fora

    def mudar_exportacao(self, pid, pasta):
        """Pasta onde os estabilizados deste projeto são salvos (None = a pasta do projeto)."""
        if pasta and not Path(pasta).is_dir():
            raise ValueError("essa pasta não existe")
        with self.lock:
            p = self.projetos[pid]
            p["exportar"] = str(pasta) if pasta and Path(pasta) != Path(p["pasta"]) else None
            self.salvar(pid)
            out = copy.deepcopy(p)
        eventos.emitir("projeto", out)
        return out

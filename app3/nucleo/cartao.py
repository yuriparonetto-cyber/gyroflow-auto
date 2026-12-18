"""Cartões e arquivos soltos: achar vídeos novos, agrupar partes, copiar para BRUTOS e pôr na fila."""
import threading
import time
from datetime import datetime
from pathlib import Path

from . import gyro as G
from . import plataforma as P
from .base import eventos, log
from .estado import ESTADOS_ATIVOS
from .midia import (RE_DJI, RE_GOPRO, camera_do_nome, chave_arquivo, copiar, entregar, ler_info, no_volume,
                    nome_livre)

SAIU = "ele saiu no meio da cópia; quando voltar, eu termino"
TENTATIVAS_EJETAR = 6     # o sistema às vezes segura o cartão por alguns segundos (Spotlight, antivírus, GoPro Player)


def achar_videos(pasta: Path):
    """Vídeos da GoPro e da DJI num cartão (DCIM/*) ou numa pasta comum (ela e as subpastas)."""
    dcim = pasta / "DCIM"
    if dcim.is_dir():
        pastas = [d for d in sorted(dcim.iterdir()) if d.is_dir()]
    elif pasta.is_dir():
        pastas = [pasta] + [d for d in sorted(pasta.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    else:
        return []
    out = []
    for sub in pastas:
        try:
            for f in sorted(sub.iterdir()):
                if f.is_file() and not f.name.startswith("._") and camera_do_nome(f.name) != "Outra":
                    out.append(f)
        except OSError:
            continue
    return out


def agrupar(arquivos, prefs, info_de=ler_info):
    """Partes que são um vídeo só: capítulos da GoPro (mesmo número) e cortes da DJI O4
    (só quando tem certeza: 1º arquivo grande, mesmo formato e o próximo começa logo em seguida)."""
    grupos = []
    dji = sorted((f for f in arquivos if RE_DJI.match(f.name)), key=lambda p: RE_DJI.match(p.name).group(2))
    i = 0
    while i < len(dji):
        partes, infos = [dji[i]], [info_de(dji[i])]
        while i + 1 < len(dji):
            atual, prox = partes[-1], dji[i + 1]
            ia, ip = infos[-1], info_de(prox)
            grande = atual.stat().st_size >= prefs["dji_tamanho_corte"]
            igual = (ia["largura"], ia["altura"], ia["fps"]) == (ip["largura"], ip["altura"], ip["fps"])
            vao = (ip["inicio"] - (ia["inicio"] + ia["duracao"])) if ia["inicio"] and ip["inicio"] else None
            if grande and igual and vao is not None and -1.0 <= vao <= prefs["dji_intervalo_max_s"]:
                partes.append(prox)
                infos.append(ip)
                i += 1
            else:
                break
        grupos.append({"camera": "DJI", "partes": partes, "info": infos[0]})
        i += 1
    gp = {}
    for f in arquivos:
        m = RE_GOPRO.match(f.name)
        if m:
            gp.setdefault((m.group(1).upper(), m.group(3)), []).append((m.group(2) or "00", f))
    for (_, clip), lst in sorted(gp.items(), key=lambda kv: kv[0][1]):
        partes = [f for _, f in sorted(lst)]
        grupos.append({"camera": "GoPro", "partes": partes, "info": info_de(partes[0])})
    return grupos


class Cartoes:
    """Olha os volumes montados; cartão novo vira um aviso para a interface (e começa sozinho)."""

    def __init__(self, estado, fila):
        self.estado, self.fila = estado, fila
        self._ligou = time.time()
        self.vistos = set()
        self.pendentes = {}      # id do cartão -> info do aviso
        self._timers = {}
        self._reservados = set()   # arquivos sendo importados agora (não duplica se soltar duas vezes)
        self._lock = threading.Lock()
        self.visor = None          # quem faz a prévia (posto pelo Nucleo): larga o cartão antes da ejeção
        self._a_ejetar = {}        # id do cartão -> {"cids", "entrou", "vezes", "agora"}: ver _conferir_ejecao
        self._ejetados = set()     # saíram agora: o vigia trata como cartão novo se voltarem, mesmo na mesma volta
        fila.vai_ejetar = lambda: any(self._vai_ejetar(v) or self._vai_entregar(v) for v in list(self._a_ejetar))
        threading.Thread(target=self._olhar, daemon=True, name="cartoes").start()

    def _olhar(self):
        while True:
            try:
                while self._ejetados:
                    v = self._ejetados.pop()
                    if v in self.vistos:
                        self.vistos.discard(v)
                        self._saiu(v)
                vols = P.mounted_volumes()
                vols = vols.values() if isinstance(vols, dict) else vols   # {nome: caminho}
                atuais = {str(v) for v in vols if (Path(v) / "DCIM").is_dir()}
                for v in sorted(atuais - self.vistos):
                    self._novo(Path(v))
                for v in self.vistos - atuais:
                    self._saiu(v)
                self.vistos = atuais
                self._conferir_ejecao()
            except Exception as e:
                log(f"Erro ao olhar os cartões: {e}", "erro")
            time.sleep(2)

    def lista(self, arquivos):
        """O que o app sabe de cada vídeo do cartão (vale mesmo para o que já foi excluído do app)."""
        out = []
        for f in arquivos:
            k = chave_arquivo(f)
            r = self.estado.feitos.get(k) or {}
            out.append({"nome": f.name, "situacao": self.estado.situacao_cartao(k), "quando": r.get("quando"),
                        "projeto": r.get("projeto")})
        return out

    def situacao(self, vid):
        """Lista atualizada do cartão que está na tela (os vídeos podem ter terminado depois que ele entrou)."""
        return {"arquivos": self.lista(achar_videos(Path(vid)))}

    def _novo(self, vol: Path):
        try:
            arquivos = achar_videos(vol)
            novos = [f for f in arquivos if chave_arquivo(f) not in self.estado.vistos]
            lista = self.lista(arquivos)
        except OSError:
            return
        self._retomar(str(vol), arquivos)
        conta = lambda s: sum(x["situacao"] == s for x in lista)
        cams = sorted({camera_do_nome(f.name) for f in arquivos}) or ["?"]
        aviso = {"id": str(vol), "nome": P.volume_label(vol), "camera": " + ".join(cams),
                 "total": len(arquivos), "novos": len(novos), "feitos": conta("feito"),
                 "faltam": conta("no_app") + conta("excluido"), "arquivos": lista,
                 "gb": round(sum(f.stat().st_size for f in novos) / 1e9, 1),
                 "projeto": self.estado.projeto(self.estado.ativo)}
        log(f"Cartão {aviso['nome']} ({aviso['camera']}): {len(arquivos)} vídeos, {len(novos)} novos, "
            f"{aviso['feitos']} já estabilizados"
            + (f", {aviso['faltam']} já vistos e ainda não estabilizados." if aviso["faltam"] else "."))
        auto = bool(novos and self.automatico() and self.estado.prefs.get("auto_iniciar"))
        seg = float(self.estado.prefs.get("segundos_auto", 10))
        # cartão já plugado quando o app abre: a contagem espera a animação de abertura
        espera = seg + (4 if time.time() - self._ligou < 5 else 0)
        aviso.update(comeca=time.time() + espera if auto else None, segundos=seg)
        with self._lock:
            self.pendentes[aviso["id"]] = aviso
        eventos.emitir("cartao", aviso)
        if auto:
            P.notify(P.NOME_APP, f"{len(novos)} vídeo(s) novo(s) no cartão: começo a estabilizar em {espera:.0f} segundos.")
            t = threading.Timer(espera, self.importar, args=(aviso["id"],))
            t.daemon = True
            with self._lock:
                self._timers[aviso["id"]] = t
            t.start()

    def _saiu(self, vid):
        with self._lock:
            self.pendentes.pop(vid, None)
            t = self._timers.pop(vid, None)
        if t:
            t.cancel()
        e = self._a_ejetar.pop(vid, None)
        if e and e.get("faltou_entregar"):
            log("O cartão saiu antes de eu copiar os estabilizados para ele. Quando ele voltar, eu termino.", "aviso")
            P.notify(P.NOME_APP, "O cartão saiu antes da cópia dos estabilizados. Quando ele voltar, eu termino.")
        eventos.emitir("cartao_saiu", {"id": vid})

    # ------------------------------------------------------------ ejetar sozinho
    def _retomar(self, vid, arquivos=()):
        """Cartão que acabou de aparecer: a prévia volta a poder ler dele e, se o app foi fechado no meio da
        estabilização direta, os vídeos que voltaram para a fila contam para a ejeção. Também voltam os
        estabilizados que faltou copiar para ele (o cartão saiu antes da hora)."""
        if getattr(self, "visor", None):
            self.visor.prender(vid)
        cids = {c["id"] for c in self._lendo(vid)}
        if self.estado.prefs.get("entregar_no_cartao"):
            donos = {self.estado.vistos.get(chave_arquivo(f)) for f in arquivos}
            vivos = {c["id"] for c in self._trabalhando()}
            cids |= {c["id"] for c in map(self.estado.clipe, donos - {None})
                     if c and c.get("entregar") and (c["estado"] == "pronto" or c["id"] in vivos)}
        if cids:
            self._a_ejetar[vid] = {"cids": cids, "entrou": True}

    def _trabalhando(self):
        """Clipes copiando, na fila ou estabilizando."""
        f = self.fila.foto()
        na_fila = set(f["ordem"]) | set(f["atuais"])
        return [c for c in self.estado.foto()["clipes"] if c["id"] in na_fila or c["estado"] in ESTADOS_ATIVOS]

    def _lendo(self, vid):
        """Os que ainda precisam do cartão: trabalhando com os arquivos dele."""
        return [c for c in self._trabalhando() if no_volume(c, vid)]

    def _tem_projeto(self, vid):
        """Alguma pasta do app fica neste disco? (a pessoa trabalha num HD que também tem DCIM: não se ejeta)"""
        pastas = [self.estado.prefs.get("pasta_destino")]
        pastas += [p.get(k) for p in self.estado.foto()["projetos"] for k in ("pasta", "exportar")]
        return any(Path(vid) == Path(p) or Path(vid) in Path(p).parents for p in pastas if p)

    def _vai_ejetar(self, vid):
        return bool(self.estado.prefs.get("ejetar_auto", True)) and self._e_da_camera(vid)

    def _vai_entregar(self, vid):
        return bool(self.estado.prefs.get("entregar_no_cartao")) and self._e_da_camera(vid)

    def _e_da_camera(self, vid):
        """Modo automático, e este disco é cartão mesmo, sem projeto nele: dá para copiar para a raiz e ejetar."""
        e = self._a_ejetar.get(vid)
        if not e or not self.automatico():
            return False
        if "pode" not in e:
            e["pode"] = not self._tem_projeto(vid) and P.e_cartao(Path(vid))
        return e["pode"]

    def _conferir_ejecao(self):
        """A cada volta do vigia: o cartão cujo trabalho acabou recebe os estabilizados (se pedido) e é ejetado.
        Copiando para o projeto: assim que a cópia termina. Direto do cartão, ou com os estabilizados voltando para
        ele: quando todos ficam prontos.
        Se algum vídeo que depende do cartão deu erro ou foi cancelado, ele fica: vai ser preciso para refazer."""
        for vid, e in list(self._a_ejetar.items()):
            if e.get("agora") or not e["entrou"] or self._lendo(vid):
                continue
            entrega = self._vai_entregar(vid)
            if not entrega and not self._vai_ejetar(vid):
                self._a_ejetar.pop(vid, None)
                continue
            if entrega:
                for cid in e["cids"]:          # fica anotado no clipe: vale mesmo se o cartão sair ou o app fechar
                    if "marcado" not in e and self.estado.clipe(cid):
                        self.estado.mudar(cid, entregar=True)
                e["marcado"] = e["faltou_entregar"] = True
                if any(c["id"] in e["cids"] for c in self._trabalhando()):
                    continue
            e["agora"] = True      # fora do vigia: copiar leva tempo e o sistema pode demorar para responder
            threading.Thread(target=self._fechar, args=(vid, e, entrega), daemon=True, name="ejetar").start()

    def _fechar(self, vid, e, entrega):
        """O trabalho com este cartão acabou: copia os estabilizados para a raiz dele e ejeta."""
        nome, copiados, problema = P.volume_label(Path(vid)), 0, None
        clipes = [c for c in map(self.estado.clipe, list(e["cids"])) if c]
        falta = [c for c in clipes if c["estado"] != "pronto" and (entrega or no_volume(c, vid))]
        if getattr(self, "visor", None):
            self.visor.soltar(vid)
        if entrega:
            try:
                copiados, problema = self._entregar(vid, e, nome, [c for c in clipes if c["estado"] == "pronto"])
            except Exception as x:
                problema = str(x)
            if self._a_ejetar.get(vid) is not e:      # tiraram o cartão, ou mandaram refazer os vídeos dele
                eventos.emitir("cartao_entregue", {"id": vid, "nome": nome, "ok": False, "saiu": True})
                return
            ejeta = not falta and not problema and self._vai_ejetar(vid)
            eventos.emitir("cartao_entregue", {"id": vid, "nome": nome, "ok": not problema, "copiados": copiados,
                                               "motivo": problema, "ejeta": ejeta})
            if problema:
                P.notify(P.NOME_APP, f"Cartão {nome}: {problema}.")
        if not falta and not problema and self._vai_ejetar(vid):
            return self._ejetar(vid, copiados)
        self._a_ejetar.pop(vid, None)
        if getattr(self, "visor", None):
            self.visor.prender(vid)
        if falta:
            log(f"Deixei o cartão {nome} conectado: {len(falta)} vídeo(s) dele não terminaram.", "aviso")
            eventos.emitir("cartao_ejetado", {"id": vid, "nome": nome, "ok": False, "faltam": len(falta)})
        elif copiados and not problema:
            P.notify(P.NOME_APP, f"{copiados} vídeo(s) copiado(s) para o cartão {nome}: já pode ejetar.")

    def _entregar(self, vid, e, nome, clipes):
        """Copia os vídeos prontos para a raiz do cartão. Devolve (quantos estão lá, o que deu errado ou None)."""
        raiz, feitos, erros = Path(vid), 0, []
        pares = [(c, Path(s)) for c in clipes for s in (c.get("saidas") or [c.get("saida")]) if s]
        # tiraram o cartão, refizeram os vídeos dele, ou desligaram a opção no meio
        parar = lambda: self._a_ejetar.get(vid) is not e or not self._vai_entregar(vid)
        t0, acordado = time.time(), 0
        if pares:
            log(f"Copiando {len(pares)} estabilizado(s) para a raiz do cartão {nome}.")
        for i, (c, src) in enumerate(pares, 1):
            def andou(pct):
                nonlocal acordado
                if time.time() - acordado > 60:
                    P.manter_acordado(90)
                    acordado = time.time()
                eventos.emitir("cartao_entregando", {"id": vid, "nome": nome, "n": i, "total": len(pares),
                                                     "arquivo": src.name, "pct": round(pct, 1)})
            andou(0)
            nossos = (self.estado.clipe(c["id"]) or {}).get("no_cartao") or {}
            try:
                alvo = entregar(src, raiz, nossos, andou, parar)
            except InterruptedError:
                if self._a_ejetar.get(vid) is e:      # desligaram a opção: não volta a copiar quando plugar de novo
                    for x in clipes:
                        self.estado.mudar(x["id"], entregar=False)
                    e["faltou_entregar"] = False
                return feitos, None
            except FileNotFoundError as x:
                if not (raiz / "DCIM").is_dir():
                    return feitos, SAIU
                erros.append(f"{src.name}: o arquivo não está mais na pasta do projeto")
                log(f"Não copiei {src.name} para o cartão: {x}.", "aviso")
            except OSError as x:
                if not (raiz / "DCIM").is_dir():
                    return feitos, SAIU
                motivo = {13: "o cartão está travado contra gravação", 30: "o cartão está travado contra gravação",
                          28: "não cabe no cartão"}.get(x.errno, str(x))
                erros.append(f"{src.name}: {motivo}")
                log(f"Não copiei {src.name} para o cartão: {motivo}.", "aviso")
            else:
                feitos += 1
                self.estado.mudar(c["id"], no_cartao={**nossos, alvo.name: alvo.stat().st_size})
        for c in clipes:
            if not any(x.startswith(Path(s).name + ":") for x in erros for s in (c.get("saidas") or [c.get("saida") or ""])):
                self.estado.mudar(c["id"], entregar=False)
        if feitos:
            log(f"{feitos} estabilizado(s) na raiz do cartão {nome}, em {time.time() - t0:.0f} s.")
        e["faltou_entregar"] = bool(erros)
        return feitos, (erros[0] + (f" (e mais {len(erros) - 1})" if len(erros) > 1 else "")) if erros else None

    def ejetar(self, vid):
        """Pedido da pessoa (botão Ejetar)."""
        if vid not in self.vistos:
            raise ValueError("esse cartão não está mais conectado")
        if self._lendo(vid):
            raise ValueError("ainda estou usando este cartão; ejete quando terminar")
        if (self._a_ejetar.get(vid) or {}).get("agora"):
            raise ValueError("já estou terminando com este cartão; espere um instante")
        with self._lock:
            t = self._timers.pop(vid, None)
        if t:
            t.cancel()
        self._a_ejetar[vid] = {"cids": set(), "entrou": True, "agora": True}
        threading.Thread(target=self._ejetar, args=(vid,), daemon=True, name="ejetar").start()

    def _ejetar(self, vid, copiados=0):
        nome, motivo = P.volume_label(Path(vid)), ""
        if getattr(self, "visor", None):
            self.visor.soltar(vid)
        for vez in range(TENTATIVAS_EJETAR):
            time.sleep(1 if vez == 0 else 2)      # o tempo de o vídeo leve largar o arquivo
            e = self._a_ejetar.get(vid)
            if not e:                             # a pessoa tirou o cartão antes
                return
            if self._lendo(vid):                  # mandaram refazer um vídeo dele bem agora: espera acabar
                e["agora"] = False
                if getattr(self, "visor", None):
                    self.visor.prender(vid)
                return
            ok, motivo = P.ejetar(Path(vid))
            if ok:
                self._ejetados.add(vid)
                e["faltou_entregar"] = False
                log(f"Cartão {nome} ejetado: pode tirar.")
                eventos.emitir("cartao_ejetado", {"id": vid, "nome": nome, "ok": True, "copiados": copiados})
                P.notify(P.NOME_APP, (f"{copiados} vídeo(s) copiado(s) para o cartão. " if copiados else "")
                         + f"Cartão {nome} ejetado: pode tirar.")
                return
        self._a_ejetar.pop(vid, None)
        if getattr(self, "visor", None):
            self.visor.prender(vid)
        log(f"Não consegui ejetar o cartão {nome}: {motivo}.", "aviso")
        eventos.emitir("cartao_ejetado", {"id": vid, "nome": nome, "ok": False, "motivo": motivo})
        P.notify(P.NOME_APP, f"Não consegui ejetar o cartão {nome}: {motivo}.")

    def copiando(self):
        """Copiando estabilizados para um cartão agora? (não é hora de fechar o app)"""
        return any(e.get("agora") and e.get("faltou_entregar") for e in list(self._a_ejetar.values()))

    def automatico(self):
        return self.estado.prefs.get("modo", "automatico") != "manual"

    def segurar(self, vid):
        """Cancelar na contagem: não começa sozinho, mas o cartão continua na tela para começar quando quiser."""
        with self._lock:
            t = self._timers.pop(vid, None)
            aviso = self.pendentes.get(vid)
            if aviso:
                aviso["comeca"] = None
        if t:
            t.cancel()
        if aviso:
            eventos.emitir("cartao", aviso)

    def ignorar(self, vid):
        """A pessoa clicou Agora não: não começa sozinho."""
        with self._lock:
            t = self._timers.pop(vid, None)
            self.pendentes.pop(vid, None)
        if t:
            t.cancel()
        eventos.emitir("cartao_ignorado", {"id": vid})

    def projeto_para(self, nome=None):
        """Projeto onde os vídeos entram: o escolhido, o ativo, ou um novo com a data de hoje."""
        if nome and nome in self.estado.projetos:   # id de um projeto que já existe
            self.estado.ativar(nome)
            return self.estado.projeto(nome)
        if nome:
            return self.estado.criar_projeto(nome)
        p = self.estado.projeto(self.estado.ativo) if self.estado.ativo else None
        return p or self.estado.criar_projeto(f"Projeto {datetime.now():%d-%m-%Y}")

    def refazer(self, vid):
        """Cartão já todo feito: estabiliza de novo com os ajustes atuais (como o Refazer da versão 2)."""
        with self._lock:
            self.pendentes.pop(vid, None)
        eventos.emitir("cartao_importando", {"id": vid})
        r = self._refazer_ou_importar(achar_videos(Path(vid)), None, True, True, cartao=vid)
        log(f"Refazendo o cartão: {len(r['existentes'])} vídeo(s) de volta na fila, {r['novos']} entrando de novo.")
        return r

    def importar(self, vid, nome_projeto=None):
        with self._lock:
            t = self._timers.pop(vid, None)
            self.pendentes.pop(vid, None)
        if t:
            t.cancel()
        eventos.emitir("cartao_importando", {"id": vid})
        self._a_ejetar[vid] = {"cids": set(), "entrou": False}
        # manual: copia para o projeto e espera você ajustar e exportar
        threading.Thread(target=self._importar, args=(Path(vid), nome_projeto, True, self.automatico()),
                         kwargs={"cartao": vid}, daemon=True).start()

    def importar_arquivos(self, caminhos, nome_projeto=None, copiar_brutos=False, iniciar=True):
        """Arrastar e soltar: arquivos/pastas do disco entram no projeto (sem copiar, por padrão)."""
        arquivos = []
        for c in map(Path, caminhos):
            if c.is_dir():
                arquivos += achar_videos(c)
            elif c.is_file() and camera_do_nome(c.name) != "Outra":
                arquivos.append(c)
        if not arquivos:
            return {"arquivos": 0, "novos": 0, "existentes": []}
        return self._refazer_ou_importar(arquivos, nome_projeto, copiar_brutos, iniciar)

    def _refazer_ou_importar(self, arquivos, nome_projeto, copiar_brutos, iniciar, cartao=None):
        """Pedido explícito (arrastar / Refazer mesmo assim): o que já é clipe da 3 volta para a fila;
        o resto (inclusive o que a versão 2 já tinha feito) entra como clipe novo. Nunca duplica."""
        existentes, novos = [], []
        with self._lock:
            for f in arquivos:
                k = chave_arquivo(f)
                cid = self.estado.vistos.get(k)
                if cid in self.estado.clipes:
                    if cid not in existentes:
                        existentes.append(cid)
                elif k not in self._reservados:
                    self._reservados.add(k)
                    novos.append(f)
        ATIVOS = ("copiando", "na_fila", "juntando", "analisando", "estabilizando", "aplicando_cor")
        for cid in existentes:
            c = self.estado.clipe(cid)
            self.estado.ativar(c["projeto"])
            if iniciar and c["estado"] not in ATIVOS:
                self.fila.enfileirar(cid)
        if cartao and (existentes or novos):
            self._a_ejetar[cartao] = {"cids": set(existentes), "entrou": not novos}
        if novos:
            threading.Thread(target=self._importar, args=(novos, nome_projeto, copiar_brutos, iniciar, True, cartao),
                             daemon=True).start()
        return {"arquivos": len(arquivos), "novos": len(novos), "existentes": existentes}

    def _importar(self, origem, nome_projeto, copiar_brutos, iniciar=True, forcar=False, cartao=None):
        ejecao = self._a_ejetar.get(cartao) if cartao else None      # o registro desta leva (None: não veio de cartão)
        try:
            arquivos = achar_videos(origem) if isinstance(origem, Path) else origem
            novos = arquivos if forcar else [f for f in arquivos if chave_arquivo(f) not in self.estado.vistos]
            if not novos:
                log("Nada novo: esses vídeos já estão no app.")
                if ejecao:
                    self._a_ejetar.pop(cartao, None)
                return
            proj = self.projeto_para(nome_projeto)
            grupos = agrupar(novos, self.estado.prefs)
            clipes = []
            for g in grupos:
                c = self.estado.adicionar_clipe(proj["id"], g["camera"], g["partes"], g["info"],
                                                chaves=[chave_arquivo(p) for p in g["partes"]])
                clipes.append((c, g))
            if ejecao:
                ejecao["cids"].update(c["id"] for c, _ in clipes)
            log(f"{len(grupos)} vídeo(s) entrando em {proj['nome']}.")
            guardar = copiar_brutos and self.estado.prefs.get("guardar_brutos", True)
            for c, g in clipes:
                sumiu = lambda cid=c["id"]: cid not in self.estado.clipes     # excluído durante a cópia
                if sumiu():
                    continue
                if guardar:
                    pasta = Path(proj["pasta"]) / "BRUTOS"
                    self.estado.mudar(c["id"], persistir=False, estado="copiando")
                    total = sum(p.stat().st_size for p in g["partes"])
                    feito = 0
                    brutos, feitas = [], []
                    for parte in g["partes"]:
                        if sumiu():
                            break
                        tam = parte.stat().st_size
                        destino = nome_livre(pasta, parte)
                        nova = not destino.exists()
                        try:
                            copiar(parte, destino, cancelado=sumiu, progresso=lambda pct, f=feito, t=tam: self.estado.progresso(
                                c["id"], "copiando", (f + t * pct / 100) / total * 100 if total else 100))
                        except InterruptedError:
                            break
                        if nova:
                            feitas.append((parte, destino))
                        feito += tam
                        brutos.append(str(destino))
                    if not self.estado.mudar(c["id"], brutos=brutos):
                        for parte, destino in feitas:   # a cópia que acabou de ser feita; o original segue no cartão
                            if parte.exists():
                                destino.unlink(missing_ok=True)
                        continue
                else:
                    self.estado.mudar(c["id"], brutos=[str(p) for p in g["partes"]], direto=bool(copiar_brutos))
                if iniciar:
                    self.fila.enfileirar(c["id"])
            ejeta = bool(ejecao) and self._vai_ejetar(cartao)     # então quem avisa que pode tirar é a ejeção
            entrega = bool(ejecao) and self._vai_entregar(cartao)
            fim = "no fim eu copio os estabilizados para ele" + (" e ejeto" if ejeta else "") if entrega else \
                "no fim eu ejeto" if ejeta else ""
            if guardar and entrega:
                log(f"Cópia terminada. Estabilizando {len(clipes)} vídeo(s). Deixe o cartão conectado: {fim}.")
                P.notify(P.NOME_APP, f"Cópia terminada. Deixe o cartão conectado: {fim}.")
            elif guardar and ejeta:
                log(f"Cópia terminada: vou ejetar o cartão. Estabilizando {len(clipes)} vídeo(s).")
            elif guardar:
                log(f"Cópia terminada: pode tirar o cartão. Estabilizando {len(clipes)} vídeo(s).")
                P.notify(P.NOME_APP, "Cópia terminada — pode tirar o cartão.")
            elif copiar_brutos:
                log(f"Direto do cartão: {len(clipes)} vídeo(s), sem copiar os originais para o computador. "
                    "Deixe o cartão conectado até terminar" + (f": {fim}." if fim else ".") + (
                        " (O Gyroflow da App Store só lê dentro da pasta dele: o app faz uma cópia passageira de um "
                        "vídeo por vez e apaga no fim. O Gyroflow do site gyroflow.xyz lê direto.)"
                        if P.IS_MAC and G.da_loja() else ""))
                P.notify(P.NOME_APP, "Direto do cartão: deixe o cartão conectado até terminar"
                         + (f": {fim}." if fim else "."))
            if ejecao:
                ejecao["entrou"] = True
        except Exception as e:
            log(f"Erro ao importar: {e}", "erro")
            if ejecao:                # a cópia não terminou: o cartão fica
                self._a_ejetar.pop(cartao, None)
        finally:
            with self._lock:
                for f in (origem if isinstance(origem, list) else []):
                    try:
                        self._reservados.discard(chave_arquivo(f))
                    except OSError:
                        pass

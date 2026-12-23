"""Cartões e arquivos soltos: achar vídeos novos, agrupar partes, copiar para BRUTOS e pôr na fila."""
import threading
import time
from datetime import datetime
from pathlib import Path

from . import gyro as G
from . import plataforma as P
from .base import eventos, log
from .estado import ESTADOS_ATIVOS
from .midia import (RE_DJI, RE_GOPRO, camera_do_nome, chave_arquivo, copiar, entregar, ja_estabilizado, ler_info,
                    no_volume, nome_livre)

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


def videos_do_cartao(vol: Path):
    """O que o app pega sozinho de um cartão: tudo, menos os vídeos de drone DJI comum, que já saem estabilizados
    da câmera. (Os que a pessoa escolhe à mão entram sempre: ver importar_arquivos.)"""
    return [f for f in achar_videos(vol) if not ja_estabilizado(f)]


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


ESPERA_EJETAR = 5      # segundos entre reconhecer um cartão já todo feito e ejetar (dá para cancelar)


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
        self._entregas = []        # o que a barra de baixo mostra da cópia para o cartão: ver entregas()
        self._levas = {}           # cartão -> {"cids": o que entrou dele, "falha": por que ele ainda fica}
        self._liberados = {}       # ejetados: o sinal verde fica na tela até entrar outro cartão (ou a pessoa dispensar)
        self._cameras = {}         # cartão -> é de câmera mesmo, sem projeto nele?
        self._sinais = []
        self._lock_sinais = threading.Lock()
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
                self._avisar_entregas()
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
        return {"arquivos": self.lista(videos_do_cartao(Path(vid)))}

    def _novo(self, vol: Path):
        self._liberados.clear()
        abrindo = time.time() - self._ligou < 5      # já estava plugado quando o app abriu
        try:
            todos = achar_videos(vol)
            arquivos = [f for f in todos if not ja_estabilizado(f)]
            novos = [f for f in arquivos if chave_arquivo(f) not in self.estado.vistos]
            lista = self.lista(arquivos)
        except OSError:
            return
        self._retomar(str(vol), todos)      # todos: um vídeo de drone que já estava no app termina o que faltou
        fora = len(todos) - len(arquivos)
        conta = lambda s: sum(x["situacao"] == s for x in lista)
        cams = sorted({camera_do_nome(f.name) for f in arquivos or todos}) or ["?"]
        aviso = {"id": str(vol), "nome": P.volume_label(vol), "camera": " + ".join(cams),
                 "total": len(arquivos), "novos": len(novos), "feitos": conta("feito"),
                 "faltam": conta("no_app") + conta("excluido"), "arquivos": lista,
                 "gb": round(sum(f.stat().st_size for f in novos) / 1e9, 1),
                 "projeto": self.estado.projeto(self.estado.ativo)}
        log(f"Cartão {aviso['nome']} ({aviso['camera']}): {len(arquivos)} vídeos, {len(novos)} novos, "
            f"{aviso['feitos']} já estabilizados"
            + (f", {aviso['faltam']} já vistos e ainda não estabilizados." if aviso["faltam"] else ".")
            + (f" Deixei de fora {fora} de drone comum: já saem estabilizados da câmera." if fora else ""))
        auto = bool(novos and self.automatico() and self.estado.prefs.get("auto_iniciar"))
        seg = float(self.estado.prefs.get("segundos_auto", 10))
        espera = seg + (4 if abrindo else 0)         # a contagem espera a animação de abertura
        aviso.update(comeca=time.time() + espera if auto else None, segundos=seg)
        camera = self._cameras[aviso["id"]] = not self._tem_projeto(str(vol)) and P.e_cartao(vol)
        # cartão já todo estabilizado: não há nada a fazer com ele, vai direto para o fim (e sai sozinho, se for o ajuste)
        aviso["completo"] = bool(arquivos) and aviso["feitos"] == len(arquivos)
        aviso["no_cartao"] = self._estabilizados_na_raiz(vol, arquivos) if aviso["completo"] else 0
        # só o que acabou de ser plugado: abrir o app não pode tirar um cartão que a pessoa já estava usando
        sai = (camera and aviso["completo"] and not abrindo and aviso["id"] not in self._a_ejetar
               and self._ejeta_sozinho())
        aviso["ejeta"] = time.time() + ESPERA_EJETAR if sai else None
        with self._lock:
            self.pendentes[aviso["id"]] = aviso
        eventos.emitir("cartao", aviso)
        if sai:
            t = threading.Timer(ESPERA_EJETAR, self._ejetar_completo, args=(aviso,))
            t.daemon = True
            with self._lock:
                self._timers[aviso["id"]] = t
            t.start()
        if auto:
            P.notify(P.NOME_APP, f"{len(novos)} vídeo(s) novo(s) no cartão: começo a estabilizar em {espera:.0f} segundos."
                     + (f" Deixei de fora {fora} de drone comum: sem cópia no computador, só no cartão." if fora else ""))
            t = threading.Timer(espera, self.importar, args=(aviso["id"],))
            t.daemon = True
            with self._lock:
                self._timers[aviso["id"]] = t
            t.start()

    @staticmethod
    def _estabilizados_na_raiz(vol, arquivos):
        """Quantos estabilizados destes vídeos já estão na raiz do cartão."""
        nomes = {f.stem for f in arquivos}
        try:
            return sum(p.is_file() and p.suffix.lower() in (".mp4", ".mov") and any(p.name.startswith(n + "_") for n in nomes)
                       for p in vol.iterdir())
        except OSError:
            return 0

    def _ejeta_sozinho(self):
        return self.automatico() and bool(self.estado.prefs.get("ejetar_auto", True))

    def _ejetar_completo(self, aviso):
        """Fim da contagem do cartão que já estava todo feito."""
        vid = aviso["id"]
        if self.pendentes.get(vid) is not aviso or not aviso.get("ejeta"):
            return                                  # saiu, mandaram refazer, ou pediram para manter conectado
        aviso["ejeta"] = None
        if self._ejeta_sozinho() and vid not in self._a_ejetar:
            try:
                return self.ejetar(vid)
            except ValueError as x:
                log(f"Não ejetei o cartão {aviso['nome']}: {x}.", "aviso")
        eventos.emitir("cartao", aviso)
        self._avisar_entregas()

    def _saiu(self, vid):
        with self._lock:
            self.pendentes.pop(vid, None)
            t = self._timers.pop(vid, None)
        if t:
            t.cancel()
        self._levas.pop(vid, None)
        self._cameras.pop(vid, None)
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
                     if c and c.get("entregar") and self._direto(c, vid) and (c["estado"] == "pronto" or c["id"] in vivos)}
        if cids:
            self._nova_leva(vid, cids, True)

    def _nova_leva(self, vid, cids, entrou):
        """Começou o trabalho com este cartão: o registro da ejeção e o do sinal olham para os mesmos clipes."""
        self._a_ejetar[vid] = {"cids": cids, "entrou": entrou}
        self._levas[vid] = {"cids": cids}
        self._avisar_entregas()

    def _falhou(self, vid, tipo, motivo=None):
        """O cartão fica conectado, e o sinal diz por quê."""
        if vid in self._levas or vid in self.vistos:
            self._levas.setdefault(vid, {"cids": set()})["falha"] = {"tipo": tipo, "motivo": motivo}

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
        """Levar os prontos para o cartão só vale estabilizando direto dele. Copiando para o projeto, o cartão sai
        assim que a cópia termina: não fica preso esperando os prontos."""
        return bool(self.estado.prefs.get("entregar_no_cartao")) and self._leva_direta(vid) and self._e_da_camera(vid)

    @staticmethod
    def _direto(c, vid):
        return bool(c.get("direto")) or no_volume(c, vid)

    def _leva_direta(self, vid):
        """Os vídeos deste trabalho são lidos do próprio cartão? Vale o que foi feito com eles, mesmo se a pessoa trocar
        o modo no meio; antes de o primeiro entrar, vale o ajuste."""
        e = self._a_ejetar.get(vid) or {}
        entraram = [c for c in map(self.estado.clipe, list(e.get("cids") or ())) if c and c.get("brutos")]
        if entraram:
            return any(self._direto(c, vid) for c in entraram)
        return not self.estado.prefs.get("guardar_brutos", True)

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
        Copiando para o projeto: assim que a cópia termina. Direto do cartão: quando todos ficam prontos (e, se pedido,
        depois de copiar os estabilizados para ele).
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
            if entrega:
                e["barra"] = {"id": vid, "nome": P.volume_label(Path(vid)), "fase": "copiando", "pct": 0, "n": 1,
                              "total": max(1, len(e["cids"]))}
            e["agora"] = True      # fora do vigia: copiar leva tempo e o sistema pode demorar para responder
            threading.Thread(target=self._fechar, args=(vid, e, entrega), daemon=True, name="ejetar").start()

    def _fechar(self, vid, e, entrega):
        """O trabalho com este cartão acabou: copia os estabilizados para a raiz dele e ejeta."""
        try:
            self._fechar_de_verdade(vid, e, entrega)
        finally:
            e.pop("barra", None)
            self._avisar_entregas()

    def _fechar_de_verdade(self, vid, e, entrega):
        nome, copiados, problema = P.volume_label(Path(vid)), 0, None
        clipes = [c for c in map(self.estado.clipe, list(e["cids"])) if c]
        falta = [c for c in clipes if c["estado"] != "pronto" and (entrega or no_volume(c, vid))]
        self._largar_previa(vid)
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
            if ejeta:
                self._barra(e, fase="ejetando", pct=100)
        if not falta and not problema and self._vai_ejetar(vid):
            return self._ejetar(vid, copiados)
        if problema:
            self._falhou(vid, "levar", problema)
        elif falta:
            self._falhou(vid, "faltou")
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
        tams = [s.stat().st_size if s.exists() else 0 for _, s in pares]
        soma = sum(tams) or 1
        if pares:
            log(f"Copiando {len(pares)} estabilizado(s) para a raiz do cartão {nome}.")
        for i, (c, src) in enumerate(pares, 1):
            def andou(pct):
                nonlocal acordado
                if time.time() - acordado > 60:
                    P.manter_acordado(90)
                    acordado = time.time()
                feito, gasto = sum(tams[:i - 1]) + tams[i - 1] * pct / 100, time.time() - t0
                self._barra(e, n=i, total=len(pares), arquivo=src.name, pct=round(feito / soma * 100, 1),
                            falta=round(gasto / feito * (soma - feito)) if feito and gasto > 2 else None)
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
        (self._levas.get(vid) or {}).pop("falha", None)
        self._a_ejetar[vid] = {"cids": set(), "entrou": True, "agora": True, "ejetando": True}
        self._avisar_entregas()
        threading.Thread(target=self._ejetar, args=(vid,), daemon=True, name="ejetar").start()

    def _largar_previa(self, vid):
        """O cartão vai sair: a prévia guarda o giro dos vídeos dele no computador e para de ler dele."""
        if getattr(self, "visor", None):
            self.visor.guardar_giros(vid)
            self.visor.soltar(vid)

    def _ejetar(self, vid, copiados=0):
        nome, motivo = P.volume_label(Path(vid)), ""
        if self._a_ejetar.get(vid):
            self._a_ejetar[vid]["ejetando"] = True
            self._avisar_entregas()
        self._largar_previa(vid)
        for vez in range(TENTATIVAS_EJETAR):
            time.sleep(1 if vez == 0 else 2)      # o tempo de o vídeo leve largar o arquivo
            e = self._a_ejetar.get(vid)
            if not e:                             # a pessoa tirou o cartão antes
                return
            if self._lendo(vid):                  # mandaram refazer um vídeo dele bem agora: espera acabar
                e["agora"] = e["ejetando"] = False
                if getattr(self, "visor", None):
                    self.visor.prender(vid)
                return
            ok, motivo = P.ejetar(Path(vid))
            if ok:
                self._liberados[vid] = {"id": vid, "nome": nome, "tom": "pode", "fase": "fora", "copiados": copiados,
                                        "cids": sorted((self._levas.get(vid) or {}).get("cids") or ()),
                                        **self._ja_feito(vid)}
                self._ejetados.add(vid)
                e["faltou_entregar"] = False
                self._avisar_entregas()
                log(f"Cartão {nome} ejetado: pode tirar.")
                eventos.emitir("cartao_ejetado", {"id": vid, "nome": nome, "ok": True, "copiados": copiados})
                P.notify(P.NOME_APP, (f"{copiados} vídeo(s) copiado(s) para o cartão. " if copiados else "")
                         + f"Cartão {nome} ejetado: pode tirar.")
                return
        self._falhou(vid, "preso", motivo)
        self._a_ejetar.pop(vid, None)
        self._avisar_entregas()
        if getattr(self, "visor", None):
            self.visor.prender(vid)
        log(f"Não consegui ejetar o cartão {nome}: {motivo}.", "aviso")
        eventos.emitir("cartao_ejetado", {"id": vid, "nome": nome, "ok": False, "motivo": motivo})
        P.notify(P.NOME_APP, f"Não consegui ejetar o cartão {nome}: {motivo}.")

    def entregas(self):
        """A cópia dos estabilizados para cada cartão, do começo ao fim, para a barra de baixo não sumir antes da hora:
        'depois' (ainda estabilizando), 'copiando' (com o andamento) e 'ejetando'."""
        out = []
        for vid, e in list(self._a_ejetar.items()):
            if e.get("barra"):
                out.append(e["barra"])
            elif not e.get("agora") and self._vai_entregar(vid):
                out.append({"id": vid, "nome": P.volume_label(Path(vid)), "fase": "depois"})
        return out

    def _avisar_entregas(self):
        agora = self.entregas()
        if agora != self._entregas:
            self._entregas = agora
            eventos.emitir("entregas", agora)
        with self._lock_sinais:
            agora = self.sinais()
            if agora != self._sinais:
                self._sinais = agora
                eventos.emitir("sinais", agora)

    def sinais(self):
        """O sinal de cada cartão na tela Início. tom:
        'nao'   o app está usando, vai usar daqui a pouco, ou não conseguiu soltar: não tirar (borda vermelha)
        'livre' conectado e parado: falta ejetar
        'pode'  já ejetado: pode tirar (borda verde). Só sai daqui depois de o sistema confirmar a ejeção."""
        out, trab = [], []
        for vid in sorted(self.vistos | set(self.pendentes) | set(self._a_ejetar) | set(self._liberados)):
            fora = self._liberados.get(vid)
            if fora:
                out.append(fora)
                continue
            e, leva, aviso = self._a_ejetar.get(vid), self._levas.get(vid) or {}, self.pendentes.get(vid)
            barra = (e or {}).get("barra") or {}
            falha, fase = leva.get("falha"), None
            if barra:
                fase = "levando" if barra["fase"] == "copiando" else "ejetando"
            elif e and e.get("ejetando"):
                fase = "ejetando"
            elif e and not e["entrou"]:
                fase = "entrando"                       # copiando os originais (ou preparando, quando é direto do cartão)
            else:
                trab = trab or [self._trabalhando()]    # uma leitura só por volta, e só quando precisa
                if any(no_volume(c, vid) for c in trab[0]):
                    fase = "estabilizando"              # lendo do próprio cartão
                elif e and self._vai_entregar(vid):
                    fase = "esperando"                  # estabiliza no computador e no fim copia para ele
                elif e and self._vai_ejetar(vid):
                    fase = "ejetando"
                elif aviso and aviso.get("comeca"):
                    fase = "contagem"
                elif aviso and aviso.get("ejeta") and self._ejeta_sozinho():
                    fase = "completo"                   # já estava todo feito: ejeta em instantes
                elif falha:
                    presos = [c for c in map(self.estado.clipe, list(leva["cids"])) if c and c["estado"] in ("erro", "cancelado")]
                    if falha["tipo"] != "faltou" or presos:      # refizeram os que faltavam: não há mais falha
                        fase = falha["tipo"]
            s = {"id": vid, "nome": P.volume_label(Path(vid)), "cids": sorted(leva.get("cids") or ()), **self._ja_feito(vid)}
            if fase:
                out.append({**s, "tom": "nao", "fase": fase, "motivo": falha["motivo"] if falha and fase == falha["tipo"] else None})
            elif aviso or leva or self._cameras.get(vid):
                out.append({**s, "tom": "livre", "fase": "acabou" if leva else "completo" if "feitos" in s else "parado"})
        return out

    def _ja_feito(self, vid):
        """Cartão que entrou já todo estabilizado: quantos vídeos, e quantos estabilizados estão na raiz dele."""
        a = self.pendentes.get(vid)
        if not a or not a.get("completo") or (self._levas.get(vid) or {}).get("cids"):
            return {}
        return {"feitos": a["feitos"], "no_cartao": a["no_cartao"]}

    def dispensar(self, vid):
        """A pessoa já tirou o cartão: volta a esperar o próximo."""
        self._liberados.pop(vid, None)
        self._avisar_entregas()

    def _barra(self, e, **novo):
        e["barra"] = {**e["barra"], **novo}
        self._avisar_entregas()

    def ocupado(self):
        """Algum cartão ainda em uso (copiando, estabilizando, esperando para ejetar) ou prestes a começar sozinho?"""
        return bool(self._a_ejetar or self._reservados) or any(a.get("comeca") or a.get("ejeta") for a in list(self.pendentes.values()))

    def copiando(self):
        """Copiando estabilizados para um cartão agora? (não é hora de fechar o app)"""
        return any(e.get("agora") and e.get("faltou_entregar") for e in list(self._a_ejetar.values()))

    def automatico(self):
        return self.estado.prefs.get("modo", "automatico") != "manual"

    def segurar(self, vid):
        """Cancelar na contagem: não começa (nem ejeta) sozinho, mas o cartão continua na tela."""
        with self._lock:
            t = self._timers.pop(vid, None)
            aviso = self.pendentes.get(vid)
            if aviso:
                aviso["comeca"] = aviso["ejeta"] = None
        if t:
            t.cancel()
        self._avisar_entregas()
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
        self._avisar_entregas()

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
            t = self._timers.pop(vid, None)
        if t:
            t.cancel()
        eventos.emitir("cartao_importando", {"id": vid})
        r = self._refazer_ou_importar(videos_do_cartao(Path(vid)), None, True, True, cartao=vid)
        log(f"Refazendo o cartão: {len(r['existentes'])} vídeo(s) de volta na fila, {r['novos']} entrando de novo.")
        return r

    def importar(self, vid, nome_projeto=None):
        with self._lock:
            t = self._timers.pop(vid, None)
            self.pendentes.pop(vid, None)
        if t:
            t.cancel()
        eventos.emitir("cartao_importando", {"id": vid})
        self._nova_leva(vid, set(), False)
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
            self._nova_leva(cartao, set(existentes), not novos)
        if novos:
            threading.Thread(target=self._importar, args=(novos, nome_projeto, copiar_brutos, iniciar, True, cartao),
                             daemon=True).start()
        return {"arquivos": len(arquivos), "novos": len(novos), "existentes": existentes}

    def _importar(self, origem, nome_projeto, copiar_brutos, iniciar=True, forcar=False, cartao=None):
        ejecao = self._a_ejetar.get(cartao) if cartao else None      # o registro desta leva (None: não veio de cartão)
        try:
            arquivos = videos_do_cartao(origem) if isinstance(origem, Path) else origem
            novos = arquivos if forcar else [f for f in arquivos if chave_arquivo(f) not in self.estado.vistos]
            if not novos:
                log("Nada novo: esses vídeos já estão no app.")
                if ejecao:
                    self._a_ejetar.pop(cartao, None)
                    self._levas.pop(cartao, None)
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
                self._avisar_entregas()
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
            if guardar and ejeta:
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
                self._avisar_entregas()
        except Exception as e:
            log(f"Erro ao importar: {e}", "erro")
            if ejecao:                # a cópia não terminou: o cartão fica
                self._falhou(cartao, "importar", str(e))
                self._a_ejetar.pop(cartao, None)
        finally:
            with self._lock:
                for f in (origem if isinstance(origem, list) else []):
                    try:
                        self._reservados.discard(chave_arquivo(f))
                    except OSError:
                        pass

"""Cartões e arquivos soltos: achar vídeos novos, agrupar partes, copiar para BRUTOS e pôr na fila."""
import threading
import time
from datetime import datetime
from pathlib import Path

from . import gyro as G
from . import plataforma as P
from .base import eventos, log
from .midia import RE_DJI, RE_GOPRO, camera_do_nome, chave_arquivo, copiar, ler_info, nome_livre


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
        threading.Thread(target=self._olhar, daemon=True, name="cartoes").start()

    def _olhar(self):
        while True:
            try:
                vols = P.mounted_volumes()
                vols = vols.values() if isinstance(vols, dict) else vols   # {nome: caminho}
                atuais = {str(v) for v in vols if (Path(v) / "DCIM").is_dir()}
                for v in sorted(atuais - self.vistos):
                    self._novo(Path(v))
                for v in self.vistos - atuais:
                    self._saiu(v)
                self.vistos = atuais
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
        eventos.emitir("cartao_saiu", {"id": vid})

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
        r = self._refazer_ou_importar(achar_videos(Path(vid)), None, True, True)
        log(f"Refazendo o cartão: {len(r['existentes'])} vídeo(s) de volta na fila, {r['novos']} entrando de novo.")
        return r

    def importar(self, vid, nome_projeto=None):
        with self._lock:
            t = self._timers.pop(vid, None)
            self.pendentes.pop(vid, None)
        if t:
            t.cancel()
        eventos.emitir("cartao_importando", {"id": vid})
        # manual: copia para o projeto e espera você ajustar e exportar
        threading.Thread(target=self._importar, args=(Path(vid), nome_projeto, True, self.automatico()),
                         daemon=True).start()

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

    def _refazer_ou_importar(self, arquivos, nome_projeto, copiar_brutos, iniciar):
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
        if novos:
            threading.Thread(target=self._importar, args=(novos, nome_projeto, copiar_brutos, iniciar, True),
                             daemon=True).start()
        return {"arquivos": len(arquivos), "novos": len(novos), "existentes": existentes}

    def _importar(self, origem, nome_projeto, copiar_brutos, iniciar=True, forcar=False):
        try:
            arquivos = achar_videos(origem) if isinstance(origem, Path) else origem
            novos = arquivos if forcar else [f for f in arquivos if chave_arquivo(f) not in self.estado.vistos]
            if not novos:
                log("Nada novo: esses vídeos já estão no app.")
                return
            proj = self.projeto_para(nome_projeto)
            grupos = agrupar(novos, self.estado.prefs)
            clipes = []
            for g in grupos:
                c = self.estado.adicionar_clipe(proj["id"], g["camera"], g["partes"], g["info"],
                                                chaves=[chave_arquivo(p) for p in g["partes"]])
                clipes.append((c, g))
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
            if guardar:
                log(f"Cópia terminada: pode tirar o cartão. Estabilizando {len(clipes)} vídeo(s).")
                P.notify(P.NOME_APP, "Cópia terminada — pode tirar o cartão.")
            elif copiar_brutos:
                log(f"Direto do cartão: {len(clipes)} vídeo(s), sem copiar os originais para o computador. "
                    "Deixe o cartão conectado até terminar." + (
                        " (O Gyroflow da App Store só lê dentro da pasta dele: o app faz uma cópia passageira de um "
                        "vídeo por vez e apaga no fim. O Gyroflow do site gyroflow.xyz lê direto.)"
                        if P.IS_MAC and G.da_loja() else ""))
                P.notify(P.NOME_APP, "Direto do cartão: deixe o cartão conectado até terminar.")
        except Exception as e:
            log(f"Erro ao importar: {e}", "erro")
        finally:
            with self._lock:
                for f in (origem if isinstance(origem, list) else []):
                    try:
                        self._reservados.discard(chave_arquivo(f))
                    except OSError:
                        pass

"""Excluir vídeos e projetos. Por padrão só saem do app; com `arquivos` o que o app criou (o estabilizado e a cópia em
BRUTOS) vai para o Lixo. Nunca toca no cartão, em vídeo arrastado de outra pasta nem em arquivo que o app não criou."""
import shutil
from pathlib import Path

from . import plataforma as P
from .base import DADOS, log
from .estado import ARQ_PROJETO
from .leitor import largar


def _do_app(c, projeto):
    """Arquivos que o app criou para este clipe."""
    out = [Path(x) for x in dict.fromkeys([c.get("saida"), *(c.get("saidas") or [])]) if x]
    if projeto:
        pasta = Path(projeto["pasta"]) / "BRUTOS"
        # vídeo que já morava nessa pasta e foi arrastado é original da pessoa, não cópia do app
        out += [Path(b) for b in c.get("brutos") or [] if Path(b).parent == pasta and b not in (c.get("partes") or [])]
    return out


def _em_uso(estado):
    usados = set()
    for c in estado.foto()["clipes"]:
        usados.update(str(x) for x in [c.get("saida"), *(c.get("saidas") or []), *(c.get("brutos") or []), *(c.get("partes") or [])] if x)
    return usados


def _limpar(estado, clipes, projetos, arquivos):
    """Depois que os clipes saíram do estado. Devolve quantos foram para o Lixo e os que não deu."""
    usados = _em_uso(estado)
    sobram = estado.foto()["clipes"]
    leves = {c.get(k) for c in sobram for k in ("proxy", "miniatura", "tira")} | {g for c in sobram for g in c.get("giro") or []}
    foram, falhas = 0, []
    for c in clipes:
        for k in ("proxy", "miniatura", "tira"):   # vídeo leve da prévia: é só cache do app
            f = c.get(k)
            if f and f not in leves and Path(f).parent == DADOS / "proxies":
                try:
                    Path(f).unlink(missing_ok=True)
                    shutil.rmtree(Path(f).with_name(Path(f).name.split(".")[0] + ".leitor"), ignore_errors=True)
                    if k == "proxy":                   # e o que a câmera gravou, se já foi trocado pelo mais nítido
                        Path(f).with_name(Path(f).name.split(".")[0] + ".camera.mp4").unlink(missing_ok=True)
                except OSError:
                    pass
        for g in c.get("giro") or []:              # o giro guardado para mudar os ajustes sem o cartão
            if g not in leves and Path(g).parent == DADOS / "proxies":
                try:
                    Path(g).unlink(missing_ok=True)
                except OSError:
                    pass
        for f in _do_app(c, projetos.get(c["projeto"])) if arquivos else []:
            if str(f) in usados or not f.exists():
                continue
            try:
                largar(f)
                P.para_lixo(f)
                foram += 1
            except Exception as e:
                falhas.append(f.name)
                log(f"Não consegui mandar {f.name} para o Lixo ({e}). O arquivo continua em {f.parent}.", "aviso")
    return foram, falhas


def _hd_desconectado(pasta):
    """A pasta está num HD/cartão que não está conectado agora (e não numa pasta que a pessoa apagou)."""
    pasta = Path(pasta)
    if pasta.exists():
        return False
    partes = pasta.parts
    if P.IS_MAC and len(partes) > 2 and partes[1] == "Volumes":
        return not Path("/", "Volumes", partes[2]).exists()
    if not P.IS_MAC and pasta.anchor:
        return not Path(pasta.anchor).exists()
    return False


def clipes(estado, fila, ids, arquivos=False):
    alvos = [c for c in (estado.clipe(i) for i in ids) if c]
    projetos = {c["projeto"]: estado.projeto(c["projeto"]) for c in alvos}
    for p in projetos.values():
        # a lista de vídeos mora na pasta: com o HD desligado, o vídeo voltaria quando ele fosse conectado. Pasta
        # apagada com o HD ligado não volta mais: aí o vídeo sai do app normalmente
        if p and _hd_desconectado(p["pasta"]):
            raise ValueError(f"não achei a pasta do projeto {p['nome']} (o HD está conectado?)")
    for c in alvos:
        fila.cancelar(c["id"])
    alvos = [estado.remover_clipe(c["id"]) or c for c in alvos]
    foram, falhas = _limpar(estado, alvos, projetos, arquivos)
    if alvos:
        nomes = alvos[0]["nome"] if len(alvos) == 1 else f"{len(alvos)} vídeos"
        log(f"{nomes}: excluído do projeto" + (f", {foram} arquivo(s) no Lixo." if arquivos else " (os arquivos continuam na pasta)."))
    return {"excluidos": len(alvos), "lixo": foram, "falhas": falhas}


def projeto(estado, fila, pid, arquivos=False):
    p = estado.projeto(pid)
    if not p:
        raise KeyError("projeto")
    for c in estado.clipes_do_projeto(pid):
        fila.cancelar(c["id"])
    alvos = estado.remover_projeto(pid)
    foram, falhas = _limpar(estado, alvos, {pid: p}, arquivos)
    pasta = Path(p["pasta"])
    try:
        (pasta / ARQ_PROJETO).unlink(missing_ok=True)   # senão um projeto novo com o mesmo nome traria os vídeos de volta
        if arquivos:
            for d in (pasta / "BRUTOS", pasta):         # só pasta que ficou vazia
                if d.is_dir() and all(f.name == ".DS_Store" for f in d.iterdir()):
                    (d / ".DS_Store").unlink(missing_ok=True)
                    d.rmdir()
    except OSError as e:
        log(f"{p['nome']}: não consegui limpar a pasta do projeto ({e}).", "aviso")
    log(f"Projeto {p['nome']} excluído" + (f", {foram} arquivo(s) no Lixo." if arquivos else " do app (os arquivos continuam na pasta)."))
    return {"excluidos": len(alvos), "lixo": foram, "falhas": falhas}

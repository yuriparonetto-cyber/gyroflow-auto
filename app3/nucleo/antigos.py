"""Depois que o app virou FlowFPV: tira da pasta Aplicativos (Mac) as cópias com o nome antigo,
para não ficar um ícone repetido de cada versão. Vão para o Lixo, de onde dá para recuperar.
No Windows quem troca os atalhos é o instalador."""
import plistlib
import shutil
from pathlib import Path

from . import plataforma as P
from .base import log

# nome da pasta do app → identificador que ele precisa ter para ser mesmo o nosso
ANTIGOS = {
    "Gyroflow Auto 3.app": "com.paroneto.gyroflowauto3",
    "Gyroflow Auto.app": "com.paroneto.gyroflowauto",
}


def meu_app(aqui):
    """O .app de onde este código está rodando (ou None, se não for um app instalado)."""
    for p in Path(aqui).resolve().parents:
        if p.suffix == ".app":
            return p
    return None


def _id(app):
    try:
        with open(app / "Contents" / "Info.plist", "rb") as f:
            return plistlib.load(f).get("CFBundleIdentifier")
    except Exception:
        return None


def tirar(aqui, pastas=None, lixo=None, v2_rodando=False):
    """Manda para o Lixo os apps antigos. Devolve os nomes que saíram.
    Só age quando este app está instalado numa pasta de aplicativos (não direto do instalador aberto),
    confere o identificador antes de mexer e deixa a versão 2 em paz enquanto ela estiver rodando."""
    if not P.IS_MAC:
        return []
    eu = meu_app(aqui)
    pastas = [Path(p).resolve() for p in (pastas or [Path("/Applications"), P.HOME / "Applications"])]
    if not eu or eu.name in ANTIGOS or eu.parent not in pastas:
        return []
    lixo = Path(lixo or P.HOME / ".Trash")
    saiu = []
    for pasta in pastas:
        for nome, ident in ANTIGOS.items():
            velho = pasta / nome
            if velho == eu or not velho.is_dir() or velho.is_symlink() or _id(velho) != ident:
                continue
            if ident.endswith("gyroflowauto") and v2_rodando:
                continue
            try:
                lixo.mkdir(parents=True, exist_ok=True)
                destino, n = lixo / nome, 1
                while destino.exists():
                    n += 1
                    destino = lixo / f"{velho.stem} {n}.app"
                shutil.move(str(velho), str(destino))
                saiu.append(nome)
            except Exception as e:
                log(f"Não consegui tirar o {velho.stem} antigo da pasta Aplicativos ({e}); pode apagar à mão.", "aviso")
    if saiu:
        nomes = " e ".join(Path(n).stem for n in saiu)
        log(f"O app com o nome antigo ({nomes}) foi para o Lixo: agora é só o {P.NOME_APP}.")
    return saiu

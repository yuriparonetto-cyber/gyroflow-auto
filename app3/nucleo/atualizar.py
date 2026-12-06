"""Aviso de versão nova: olha a última publicação no GitHub e aponta o instalador certo deste computador."""
import json
import platform
import re
import threading
import time
import urllib.request
import webbrowser

from . import plataforma as P
from .base import eventos

REPO = "yuriparonetto-cyber/gyroflow-auto"
PAGINA = f"https://github.com/{REPO}/releases/latest"
INTERVALO = 6 * 3600


def _v(txt):
    return tuple(int(x) for x in re.findall(r"\d+", str(txt))[:3]) or (0,)


def _marca():
    if P.IS_WIN:
        return "Windows"
    return "Mac-AppleSilicon" if platform.machine() == "arm64" else "Mac-Intel"


def escolher(release, atual):
    """{'v', 'url'} se a publicação for mais nova que a versão atual; senão None."""
    v = (release.get("tag_name") or "").lstrip("vV")
    if not v or _v(v) <= _v(atual):
        return None
    marca = _marca()
    url = next((a["browser_download_url"] for a in release.get("assets") or []
                if marca in a.get("name", "") and a["name"].lower().endswith((".dmg", ".exe"))), None)
    return {"v": v, "url": url or release.get("html_url") or PAGINA}


class Atualizacao:
    def __init__(self, atual):
        self.atual = atual
        self.nova = None
        threading.Thread(target=self._laco, daemon=True, name="atualizar").start()

    def _laco(self):
        time.sleep(20)   # deixa o app abrir primeiro
        while True:
            try:
                req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                             headers={"Accept": "application/vnd.github+json",
                                                      "User-Agent": "GyroflowAuto"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    nova = escolher(json.load(r), self.atual)
                if nova and nova != self.nova:
                    self.nova = nova
                    eventos.emitir("atualizacao", nova)
            except Exception:
                pass   # sem internet: tenta de novo depois
            time.sleep(INTERVALO)

    def baixar(self):
        webbrowser.open((self.nova or {}).get("url") or PAGINA)
        return {"ok": True}

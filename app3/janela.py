"""Janela nativa do Gyroflow Auto 3 (pywebview: WKWebView no Mac, WebView2 no Windows)."""
import json
import os
import sys

import webview
from webview.dom import DOMEventHandler

ESTADO = {"janela": None, "saindo": False, "ocupado": lambda: False}


class Api:
    """Recursos nativos que a interface chama (window.pywebview.api.*)."""

    def escolher_pasta(self, titulo=""):
        r = ESTADO["janela"].create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None

    def escolher_videos(self):
        r = ESTADO["janela"].create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                file_types=("Vídeos (*.mp4;*.MP4;*.mov;*.MOV)", "Todos (*.*)"))
        return list(r or [])

    def escolher_app(self):
        r = ESTADO["janela"].create_file_dialog(webview.FileDialog.OPEN)
        return r[0] if r else None

    def sair(self):
        ESTADO["saindo"] = True
        ESTADO["janela"].destroy()


def mostrar():
    j = ESTADO["janela"]
    if j:
        j.show()
        j.restore()


def _tamanho():
    """Janela confortável para a tela onde abre (o CSS se adapta ao resto)."""
    try:
        t = webview.screens[0]
        w, h = t.width, t.height
    except Exception:
        w, h = 1440, 900
    return int(min(1480, w * 0.86)), int(min(960, h * 0.88))


def _icone_windows(j):
    """Ícone do app na janela e na barra de tarefas (senão aparece o do Python)."""
    try:
        from pathlib import Path
        ico = Path(__file__).resolve().parents[1] / "icone.ico"
        if ico.exists():
            import clr  # noqa: F401  (pythonnet, que o pywebview já usa no Windows)
            from System.Drawing import Icon
            j.native.Invoke(__import__("System").Action(lambda: setattr(j.native, "Icon", Icon(str(ico)))))
    except Exception:
        pass


def abrir(url):
    largura, altura = _tamanho()
    j = webview.create_window("Gyroflow Auto", url, width=largura, height=altura, min_size=(980, 640),
                              background_color="#090c12", js_api=Api(), text_select=False)
    ESTADO["janela"] = j

    def soltou(e):
        """Arquivos soltos na janela: a interface decide pela zona onde caíram."""
        arquivos = (e.get("dataTransfer") or {}).get("files") or []
        caminhos = [f.get("pywebviewFullPath") for f in arquivos if f.get("pywebviewFullPath")]
        if caminhos:
            j.evaluate_js(f"window.gfaSoltou && window.gfaSoltou({json.dumps(caminhos)})")

    def carregou():
        if sys.platform.startswith("win"):
            _icone_windows(j)
        j.dom.document.events.drop += DOMEventHandler(soltou, prevent_default=True, stop_propagation=False)

    def fechando():
        if ESTADO["saindo"] or os.environ.get("GFA3_FECHAR"):
            return True
        if sys.platform.startswith("win"):
            # Windows não tem Dock nem ⌘Q: fechar sai do app; com vídeo estabilizando, só minimiza
            if not ESTADO["ocupado"]():
                return True
            j.minimize()
            j.evaluate_js("window.gfaAviso && window.gfaAviso('Ainda estabilizando: o app ficou minimizado na barra de tarefas. "
                          "Para fechar de vez, cancele a fila antes.')")
            return False
        # Mac: fechar a janela só esconde, os vídeos continuam estabilizando (sair = menu Sair / ⌘Q)
        j.hide()
        return False

    j.events.loaded += carregou
    j.events.closing += fechando
    webview.start(debug=bool(os.environ.get("GFA3_DEBUG")))

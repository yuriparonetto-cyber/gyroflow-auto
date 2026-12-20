"""Janela nativa do Gyroflow Auto 3 (pywebview: WKWebView no Mac, WebView2 no Windows)."""
import json
import os
import sys
import threading

import webview
from webview.dom import DOMEventHandler

ESTADO = {"janela": None, "saindo": False, "ocupado": lambda: False, "ao_sair": None}

# Textos do menu e do aviso de saída no Mac (o padrão do pywebview é em inglês)
TEXTOS = {
    "global.quit": "Sair",
    "global.cancel": "Continuar estabilizando",
    "global.quitConfirmation": "Ainda há vídeos sendo estabilizados. Se sair agora, o que está em andamento para "
                               "e recomeça do início quando você abrir o FlowFPV de novo.",
    "cocoa.menu.about": "Sobre o",
    "cocoa.menu.services": "Serviços",
    "cocoa.menu.view": "Visualizar",
    "cocoa.menu.edit": "Editar",
    "cocoa.menu.hide": "Ocultar",
    "cocoa.menu.hideOthers": "Ocultar Outros",
    "cocoa.menu.showAll": "Mostrar Tudo",
    "cocoa.menu.quit": "Sair do",
    "cocoa.menu.fullscreen": "Tela Cheia",
    "cocoa.menu.cut": "Recortar",
    "cocoa.menu.copy": "Copiar",
    "cocoa.menu.paste": "Colar",
    "cocoa.menu.selectAll": "Selecionar Tudo",
}


class Api:
    """Recursos nativos que a interface chama (window.pywebview.api.*)."""

    def escolher_pasta(self, titulo=""):
        r = ESTADO["janela"].create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None

    def escolher_videos(self):
        r = ESTADO["janela"].create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                                file_types=("Vídeos (*.mp4;*.MP4;*.mov;*.MOV)", "Todos (*.*)"))
        return list(r or [])

    def escolher_lut(self):
        r = ESTADO["janela"].create_file_dialog(webview.FileDialog.OPEN,
                                                file_types=("LUT (*.cube;*.CUBE)", "Todos (*.*)"))
        return r[0] if r else None

    def escolher_app(self):
        r = ESTADO["janela"].create_file_dialog(webview.FileDialog.OPEN)
        return r[0] if r else None

    def sair(self):
        ESTADO["saindo"] = True
        ESTADO["janela"].destroy()


def sair_para_atualizar():
    """A versão nova já está no lugar: fecha este app sem perguntar nada (quem abre o novo espera este acabar)."""
    t = threading.Timer(6, os._exit, args=(0,))      # se a janela demorar a fechar
    t.daemon = True
    t.start()
    if ESTADO["ao_sair"]:
        ESTADO["ao_sair"]()
    ESTADO["saindo"] = True
    ESTADO["janela"].destroy()


def mostrar():
    j = ESTADO["janela"]
    if j:
        j.show()
        j.restore()


def _pediu_para_sair():
    """Mac: o fechamento veio do Sair (menu, ⌘Q, Dock, desligar o Mac) e não do botão vermelho da janela?
    O pywebview chama o mesmo aviso nos dois casos; quem chamou aparece na pilha."""
    f = sys._getframe(1)
    while f:
        if f.f_code.co_name == "applicationShouldTerminate_":
            return True
        f = f.f_back
    return False


def _preparar_mac():
    """Mac: clicar no ícone do Dock traz de volta a janela escondida, e ao sair de verdade o app desliga o que
    abriu (Gyroflow, ffmpeg), em vez de deixar rodando sem dono."""
    try:
        import objc
        from Foundation import NSNotificationCenter
        from webview.platforms import cocoa

        def reabrir(self, app, tem_janela):
            mostrar()
            return True

        tipo = objc._C_NSBOOL + b"@:@" + objc._C_NSBOOL
        objc.classAddMethods(cocoa.BrowserView.AppDelegate, [
            objc.selector(reabrir, selector=b"applicationShouldHandleReopen:hasVisibleWindows:", signature=tipo)])

        def terminando(_nota):
            if ESTADO["ao_sair"]:
                try:
                    ESTADO["ao_sair"]()
                except Exception:
                    pass

        ESTADO["_obs"] = NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            "NSApplicationWillTerminateNotification", None, None, terminando)
    except Exception:
        pass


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
    j = webview.create_window("FlowFPV", url, width=largura, height=altura, min_size=(980, 640),
                              background_color="#090c12", js_api=Api(), text_select=False, localization=TEXTOS)
    ESTADO["janela"] = j
    if sys.platform == "darwin":
        _preparar_mac()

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
        if _pediu_para_sair():
            # Mac: Sair (menu, ⌘Q, Dock) fecha de verdade; com vídeo estabilizando, pergunta antes
            j.confirm_close = bool(ESTADO["ocupado"]())
            return True
        # Mac: o botão vermelho só esconde a janela, os vídeos continuam estabilizando (o Dock traz de volta)
        j.hide()
        return False

    j.events.loaded += carregou
    j.events.closing += fechando
    webview.start(debug=bool(os.environ.get("GFA3_DEBUG")))

"""
Gyroflow Auto — Painel (Mac e Windows).
Painel aberto = ligado. Liga o motor (gyroflow_auto.py) por baixo e mostra tudo ao vivo.
Mac: fechar a janela só esconde (fica no Dock); ⌘Q ou "Desligar" desliga.
Windows: fechar a janela desliga.
"""
import json, os, re, shutil, subprocess, sys, threading, time
import tkinter as tk
from tkinter import filedialog
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
import plataforma as P
import visual as V
from visual import BG, SURF, SURF2, LINE, TEXT, MUTED, DIM, ACC1, ACC2, OK, WARN, ERR, BLUE

try:
    VERSAO = (AQUI / "versao.txt").read_text(encoding="utf-8").strip() or "2.0"
except Exception:
    VERSAO = "2.0"
REPO = "yuriparonetto-cyber/gyroflow-auto"
PY = sys.executable
if PY.lower().endswith("pythonw.exe"):
    PY = PY[:-11] + "python.exe"  # motor e cor rodam sem janela, mas com saída
CONFIG = P.APP_DIR / "config.json"
REGISTRY = P.APP_DIR / "estabilizados.json"
ERR_LOG = P.LOG_FILE.with_suffix(".err")
_ERR_FH = {"f": None}


def err_log():
    """Um só arquivo aberto para o stderr do motor e da cor (não vaza um por processo)."""
    if _ERR_FH["f"] is None or _ERR_FH["f"].closed:
        _ERR_FH["f"] = open(ERR_LOG, "a")
    return _ERR_FH["f"]
SEM_MOTOR = bool(os.environ.get("GFA_NO_ENGINE"))  # só para testes do visual
motor = None
pergunta_atual = {"id": None}


# ---------------------------------------------------------------- dados
def cfg_get(k, d=None):
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8")).get(k, d)
    except Exception:
        return d


def cfg_set(k, v):
    try:
        c = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        c = {}
    c[k] = v
    tmp = CONFIG.with_name(f"config.painel.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(c, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, CONFIG)


def status():
    try:
        st = json.loads((P.APP_DIR / "status.json").read_text(encoding="utf-8"))
    except Exception:
        st = {"estado": "iniciando"}
    if st.get("estado") not in ("erro",) and not motor_vivo():
        st["estado"] = "desligado"
    return st


def motor_vivo():
    try:
        return P.pid_alive((P.APP_DIR / "gyroflow_auto.pid").read_text().strip())
    except Exception:
        return False


def total_estabilizados():
    try:
        reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
        return len({v.get("saida") for v in reg.values() if isinstance(v, dict)})
    except Exception:
        return 0


def projeto_atual():
    """(nome, pasta) do projeto em uso: o fixado em "Próximos cartões" ou o último evento."""
    fixo = cfg_get("evento_fixo")
    if isinstance(fixo, dict) and fixo.get("nome"):
        return fixo["nome"], Path(fixo.get("pasta") or pasta_do_evento(fixo["nome"]))
    nome = cfg_get("ultimo_evento")
    return (nome, pasta_do_evento(nome)) if nome else (None, None)


def contar_estabilizados():
    """(vídeos do projeto atual desde o último "Limpar", total geral, nome do projeto)."""
    try:
        reg = json.loads(REGISTRY.read_text(encoding="utf-8"))
    except Exception:
        reg = {}
    nome, pasta = projeto_atual()
    desde = (cfg_get("contador_zerado") or {}).get(nome or "", "")
    total, proj = set(), set()
    for v in reg.values():
        if not isinstance(v, dict) or not v.get("saida"):
            continue
        total.add(v["saida"])
        saida = Path(v["saida"])
        # do projeto: salvo na pasta dele (mesmo que a pasta tenha mudado de lugar, ex.: Mesa -> Filmes)
        if nome and (saida.parent == pasta or saida.parent.name == nome) and str(v.get("data", "")) >= desde:
            proj.add(v["saida"])
    return len(proj), len(total), nome


def limpar_contador():
    nome, _ = projeto_atual()
    if not nome:
        return
    if not confirmar("Limpar o contador?", f"Zera a contagem de {nome}.\n\nNão apaga nenhum vídeo e não muda o que "
                     "já foi estabilizado — é só o número do painel.", "Limpar"):
        return
    z = dict(cfg_get("contador_zerado") or {})
    z[nome] = time.strftime("%Y-%m-%dT%H:%M:%S")
    cfg_set("contador_zerado", z)
    atualizar()
    toast("Contador zerado")


def ligar_motor():
    global motor
    if SEM_MOTOR or motor_vivo():
        return
    if motor is not None and motor.poll() is None:
        return
    motor = subprocess.Popen([PY, "-u", str(AQUI / "gyroflow_auto.py")], cwd=str(AQUI),
                             stdout=subprocess.DEVNULL, stderr=err_log(),
                             **({} if P.IS_WIN else {"start_new_session": True}))


def matar_motor():
    try:
        pid = int((P.APP_DIR / "gyroflow_auto.pid").read_text().strip())
    except Exception:
        pid = None
    if motor is not None and motor.poll() is None:
        P.kill_tree(motor)
    elif pid and P.pid_alive(pid):
        if P.IS_WIN:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        else:
            try:
                os.kill(pid, 15)
            except Exception:
                pass
    if not P.IS_WIN:
        # solta (se estava pausado) e mata qualquer render que sobrou
        subprocess.run(["pkill", "-CONT", "-f", "MacOS/gyroflow .*GyroflowAuto_cache"], capture_output=True)
        subprocess.run(["pkill", "-9", "-f", "MacOS/gyroflow .*GyroflowAuto_cache"], capture_output=True)
    P.write_status("desligado")


def tempo(s):
    s = int(max(0, s or 0))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {s % 3600 // 60:02d} min"


# ---------------------------------------------------------------- janela
root = tk.Tk()
root.withdraw()
root.title("Gyroflow Auto")
root.configure(bg=BG)
root.minsize(860, 700)
try:
    ICON = tk.PhotoImage(file=str(AQUI / "icone.png"))
    root.iconphoto(True, ICON)
    LOGO = ICON.subsample(max(1, ICON.width() // 52))
except Exception:
    ICON = LOGO = None
if P.IS_WIN:
    try:
        root.iconbitmap(str(AQUI / "icone.ico"))
    except Exception:
        pass


def trazer_pra_frente():
    root.deiconify()
    root.lift()
    if P.IS_MAC and os.environ.get("GFA_BUNDLE"):
        subprocess.Popen(["open", os.environ["GFA_BUNDLE"]])  # ativa o app (sem pedir permissão)
    root.attributes("-topmost", True)
    root.after(400, lambda: root.attributes("-topmost", False))
    root.focus_force()


def confirmar(titulo, msg, ok_txt, cancel_txt="Cancelar", perigo=False):
    res = {"v": False}
    top = tk.Toplevel(root, bg=BG)
    top.title("Gyroflow Auto")
    top.resizable(False, False)
    top.transient(root)
    c = V.Card(top, pad=26, radius=20, width=500)
    c.pack(padx=16, pady=16)
    V.label(c.body, titulo, 19, TEXT, "bold").pack(anchor="w")
    V.label(c.body, msg, 13, MUTED, wraplength=440).pack(anchor="w", pady=(8, 20))
    row = tk.Frame(c.body, bg=SURF)
    row.pack(fill="x")

    def fim(v):
        res["v"] = v
        top.destroy()

    V.Button(row, cancel_txt, lambda: fim(False), "ghost").pack(side="left")
    V.Button(row, ok_txt, lambda: fim(True), "danger" if perigo else "primary").pack(side="right")
    top.protocol("WM_DELETE_WINDOW", lambda: fim(False))
    top.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - top.winfo_reqwidth()) // 2
    y = root.winfo_rooty() + (root.winfo_height() - top.winfo_reqheight()) // 3
    top.geometry(f"+{max(0, x)}+{max(0, y)}")
    top.grab_set()
    top.focus_force()
    root.wait_window(top)
    return res["v"]


def desligar():
    st = status()
    if st.get("estado") == "renderizando":
        if not confirmar("Desligar agora?",
                         f"Tem um vídeo sendo estabilizado:\n{st.get('detalhe', '')}\n\n"
                         "Se desligar, esse render é perdido (recomeça quando ligar de novo com o cartão plugado).",
                         "Desligar mesmo assim", "Continuar rodando", perigo=True):
            return
    if not SEM_MOTOR:
        matar_motor()
    try:
        (P.APP_DIR / "painel.alive").unlink()
    except Exception:
        pass
    root.destroy()


def fechar_janela():
    if P.IS_MAC:
        root.withdraw()  # continua ligado no Dock
    else:
        desligar()


root.protocol("WM_DELETE_WINDOW", fechar_janela)
if P.IS_MAC:
    root.createcommand("tk::mac::Quit", desligar)
    root.createcommand("tk::mac::ReopenApplication", lambda: (root.deiconify(), root.lift()))
    root.bind_all("<Command-w>", lambda e: fechar_janela())

wrap = tk.Frame(root, bg=BG)
wrap.pack(fill="both", expand=True, padx=26, pady=(22, 16))

# ---- topo ----
top = tk.Frame(wrap, bg=BG)
top.pack(fill="x")
if LOGO:
    tk.Label(top, image=LOGO, bg=BG).pack(side="left", padx=(0, 14))
tit = tk.Frame(top, bg=BG)
tit.pack(side="left")
V.label(tit, "Gyroflow Auto", 22, TEXT, "bold", bg=BG).pack(anchor="w")
V.label(tit, "by Paroneto  ·  estabilização automática de cartão", 12, MUTED, bg=BG).pack(anchor="w")
btn_off = V.Button(top, "Desligar", desligar, "danger", size=12, height=34, padx=16, bg=BG)
btn_off.pack(side="right")
pill = V.Pill(top, bg=BG)
pill.pack(side="right", padx=12)

linha = tk.Canvas(wrap, height=2, bg=BG, highlightthickness=0)
linha.pack(fill="x", pady=(18, 18))
linha.bind("<Configure>", lambda e: (linha.delete("all"), V.hgrad(linha, 0, 0, e.width, 2, ACC1, ACC2)))

# ---- AGORA ----
hero = V.Card(wrap, pad=24, radius=22)
hero.pack(fill="x")
# ---- aviso de versão nova (só aparece quando tem atualização no GitHub) ----
upd = tk.Frame(wrap, bg=SURF2, highlightthickness=1, highlightbackground=ACC1)
upd_in = tk.Frame(upd, bg=SURF2)
upd_in.pack(fill="x", padx=18, pady=12)
lbl_upd = V.label(upd_in, "", 13, TEXT, "bold", bg=SURF2)
lbl_upd.pack(side="left")
hb = hero.body
hrow = tk.Frame(hb, bg=SURF)
hrow.pack(fill="x")
V.caps(hrow, "Agora").pack(side="left")
lbl_fila = V.label(hrow, "", 11, ACC2, cursor="hand2")
lbl_fila.pack(side="right")
lbl_titulo = V.label(hb, "Ligando…", 26, TEXT, "bold")
lbl_titulo.pack(anchor="w", pady=(10, 2))
lbl_sub = V.label(hb, "", 13, MUTED)
lbl_sub.pack(anchor="w")
prog_box = tk.Frame(hb, bg=SURF)
prog = V.Progress(prog_box, height=10)
prog.pack(fill="x", pady=(18, 8))
prow = tk.Frame(prog_box, bg=SURF)
prow.pack(fill="x")
lbl_pct = V.label(prow, "", 15, TEXT, "bold")
lbl_pct.pack(side="left")
lbl_eta = V.label(prow, "", 12, MUTED)
lbl_eta.pack(side="right")
ctrl_box = tk.Frame(hb, bg=SURF)  # aparece só enquanto tem trabalho rodando
gyro_box = tk.Frame(hb, bg=SURF)  # aparece só se não achou o Gyroflow

# ---- COR (só aparece enquanto está aplicando cor) ----
cor_card = V.Card(wrap, pad=20, radius=20)
cb = cor_card.body
crow = tk.Frame(cb, bg=SURF)
crow.pack(fill="x")
cor_pill = tk.Canvas(crow, width=12, height=12, bg=SURF, highlightthickness=0)
cor_pill.pack(side="left", padx=(0, 8))
cor_pill.create_oval(2, 2, 11, 11, fill=WARN, outline="")
V.caps(crow, "Aplicando cor", color=WARN).pack(side="left")
lbl_cor_n = V.label(crow, "", 11, DIM)
lbl_cor_n.pack(side="right")
lbl_cor_arq = V.label(cb, "", 15, TEXT, "bold")
lbl_cor_arq.pack(anchor="w", pady=(10, 0))
cor_prog = V.Progress(cb, height=8)
cor_prog.pack(fill="x", pady=(12, 6))
crow2 = tk.Frame(cb, bg=SURF)
crow2.pack(fill="x")
lbl_cor_pct = V.label(crow2, "", 13, TEXT, "bold")
lbl_cor_pct.pack(side="left")
lbl_cor_eta = V.label(crow2, "", 12, MUTED)
lbl_cor_eta.pack(side="right")
cor_visivel = {"v": False}


def crescer(dh):
    """(antigo) o tamanho da janela agora é ajustado por ajustar_altura()."""
    return 0


def cor_info():
    try:
        d = json.loads((P.APP_DIR / "cor_status.json").read_text(encoding="utf-8"))
    except Exception:
        return None
    return d if d.get("ativo") and P.pid_alive(d.get("pid")) else None


def atualizar_cor():
    d = cor_info()
    if not d:
        if cor_visivel["v"]:
            cor_card.pack_forget()
            cor_visivel["v"] = False
            crescer(-cor_visivel.get("extra", 0))
        return
    if not cor_visivel["v"]:
        cor_card.pack(fill="x", pady=(16, 0), before=grid)
        cor_visivel["v"] = True
        root.update_idletasks()
        cor_visivel["extra"] = crescer(cor_card.winfo_reqheight() + 16)
    pct = float(d.get("pct") or 0)
    lbl_cor_n.config(text=f"{d.get('i', 1)} de {d.get('n', 1)}  ·  {d.get('pasta', '')}")
    lbl_cor_arq.config(text=d.get("arquivo", ""))
    cor_prog.set(pct)
    lbl_cor_pct.config(text=f"{pct:.0f}%")
    eta = d.get("eta") or 0
    lbl_cor_eta.config(text=(f"faltam {tempo(eta)}" if eta else "calculando…") + f"   ·   rodando há {tempo(d.get('decorrido'))}")


# ---- cards de info ----
grid = tk.Frame(wrap, bg=BG)
grid.pack(fill="x", pady=16)
for i in range(3):
    grid.columnconfigure(i, weight=1, uniform="c")

c_ev = V.Card(grid, pad=20)
c_ev.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
cap_ev = V.caps(c_ev.body, "Último evento")
cap_ev.pack(anchor="w")
lbl_ev = V.label(c_ev.body, "—", 17, TEXT, "bold", wraplength=230)
lbl_ev.pack(anchor="w", pady=(8, 2))
ev_links = tk.Frame(c_ev.body, bg=SURF)
ev_links.pack(anchor="w", pady=(0, 10))
lnk_ev = V.label(ev_links, "Abrir pasta  →", 12, ACC2, cursor="hand2")
lnk_ev.pack(side="left")
lnk_auto = V.label(ev_links, "", 12, WARN, cursor="hand2")
lnk_auto.pack(side="left", padx=(12, 0))
ev_btns = tk.Frame(c_ev.body, bg=SURF)
ev_btns.pack(anchor="w")
V.caps(c_ev.body, "Salva em").pack(anchor="w", pady=(14, 0))
dest_row = tk.Frame(c_ev.body, bg=SURF)
dest_row.pack(anchor="w", pady=(4, 0))
lbl_dest = V.label(dest_row, "—", 12, TEXT, cursor="hand2")
lbl_dest.pack(side="left")
lnk_dest = V.label(dest_row, "Trocar", 12, ACC2, cursor="hand2")
lnk_dest.pack(side="left", padx=(10, 0))

c_n = V.Card(grid, pad=20)
c_n.grid(row=0, column=1, sticky="nsew", padx=8)
V.caps(c_n.body, "Estabilizados").pack(anchor="w")
lbl_n = V.label(c_n.body, "0", 30, TEXT, "bold")
lbl_n.pack(anchor="w", pady=(4, 0))
lbl_n_proj = V.label(c_n.body, "neste projeto", 12, MUTED, wraplength=230)
lbl_n_proj.pack(anchor="w")
n_row = tk.Frame(c_n.body, bg=SURF)
n_row.pack(anchor="w", pady=(12, 0))
lbl_n_tot = V.label(n_row, "", 12, DIM)
lbl_n_tot.pack(side="left")
lnk_limpar = V.label(n_row, "Limpar", 12, WARN, cursor="hand2")
lnk_limpar.pack(side="left", padx=(12, 0))
lnk_limpar.bind("<Button-1>", lambda e: limpar_contador())

c_s = V.Card(grid, pad=20)
c_s.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
V.caps(c_s.body, "Estabilização").pack(anchor="w")
AJ_PADRAO = {"suavidade_pct": 60, "corte_vel": 50, "corte_estatico": False, "correcao_lente": 100,
             "horizonte": False, "proporcao": "original", "cortar_parado": True}
PROPORCOES = ["original", "16:9", "4:3", "9:16", "1:1"]


def aj_get():
    return {k: cfg_get(k, v) for k, v in AJ_PADRAO.items()}


def aj_resumo():
    a = aj_get()
    corte = "estático" if a["corte_estatico"] else str(a["corte_vel"])
    l1 = f"Uniformidade {a['suavidade_pct']}  ·  Corte {corte}"
    l2 = f"Lente {a['correcao_lente']}  ·  Horizonte {'on' if a['horizonte'] else 'off'}  ·  " + \
         ("Original" if a["proporcao"] == "original" else a["proporcao"]) + \
         ("  ·  Corta chão" if a["cortar_parado"] else "")
    if len(l1) > 30:
        l1 = l1.replace("Uniformidade", "Unif.")
    return l1, l2


lbl_aj1 = V.label(c_s.body, "", 13, TEXT, "bold")
lbl_aj1.pack(anchor="w", pady=(10, 0))
lbl_aj2 = V.label(c_s.body, "", 11, MUTED, wraplength=230)
lbl_aj2.pack(anchor="w", pady=(2, 8))


def abrir_ajustes():
    a = aj_get()
    top = tk.Toplevel(root, bg=BG)
    top.title("Estabilização")
    top.resizable(False, False)
    top.transient(root)
    card = V.Card(top, pad=24, radius=20, width=470)
    card.pack(padx=14, pady=14)
    b = card.body
    V.label(b, "Estabilização", 19, TEXT, "bold").pack(anchor="w")
    V.label(b, "Vale para os próximos vídeos. Para refazer um cartão: \"Refazer cartão plugado\".", 11, DIM,
            wraplength=420).pack(anchor="w", pady=(2, 14))

    def linha_toggle(txt, val):
        r = tk.Frame(b, bg=SURF)
        r.pack(fill="x", pady=6)
        V.label(r, txt, 14, TEXT).pack(side="left")
        t = V.Toggle(r, val)
        t.pack(side="right")
        return t

    def linha_slider(txt, val):
        r = tk.Frame(b, bg=SURF)
        r.pack(fill="x", pady=(10, 0))
        V.label(r, txt, 14, TEXT).pack(side="left")
        box = tk.Label(r, text=str(val), width=4, font=V.font(13, "bold"), fg=TEXT, bg=SURF2,
                       highlightthickness=1, highlightbackground=LINE)
        box.pack(side="right")
        sl = V.Slider(b, val, lambda v: box.config(text=str(v)), width=420)
        sl.pack(fill="x", pady=(4, 0))
        return sl, box

    t_hor = linha_toggle("Nivelamento de horizonte", a["horizonte"])
    s_uni, b_uni = linha_slider("Uniformidade", a["suavidade_pct"])
    s_cor, b_cor = linha_slider("Velocidade de corte", a["corte_vel"])
    t_est = linha_toggle("Corte estático", a["corte_estatico"])
    s_len, b_len = linha_slider("Correção de lente", a["correcao_lente"])

    def estatico(on):
        s_cor.set_enabled(not on)
        b_cor.config(fg=DIM if on else TEXT)

    t_est.command = estatico
    estatico(a["corte_estatico"])
    r = tk.Frame(b, bg=SURF)
    r.pack(fill="x", pady=(16, 0))
    V.label(r, "Proporção de imagem", 14, TEXT).pack(anchor="w")
    seg_p = V.Segmented(b, PROPORCOES, a["proporcao"] if a["proporcao"] in PROPORCOES else "original", seg_w=80, suffix="")
    seg_p.pack(anchor="w", pady=(8, 0))
    V.label(b, "Original = sem corte (8:7 da GoPro, 4:3 da O4). As outras cortam o centro.", 11, DIM,
            wraplength=420).pack(anchor="w", pady=(6, 0))
    tk.Frame(b, bg=LINE, height=1).pack(fill="x", pady=(16, 4))
    t_chao = linha_toggle("Cortar o chão (antes de decolar e depois de pousar)", a["cortar_parado"])
    V.label(b, "Pelo giro: tira o começo e o fim com a câmera parada. Estabiliza mais rápido. "
               "Dá para ajustar o corte de cada vídeo na Fila (▶ Ver / cortar).", 11, DIM,
            wraplength=420).pack(anchor="w")

    bot = tk.Frame(b, bg=SURF)
    bot.pack(fill="x", pady=(22, 0))

    def redefinir():
        t_hor.set(AJ_PADRAO["horizonte"])
        s_uni.set(AJ_PADRAO["suavidade_pct"]); b_uni.config(text=str(AJ_PADRAO["suavidade_pct"]))
        s_cor.set(AJ_PADRAO["corte_vel"]); b_cor.config(text=str(AJ_PADRAO["corte_vel"]))
        t_est.set(AJ_PADRAO["corte_estatico"]); estatico(AJ_PADRAO["corte_estatico"])
        s_len.set(AJ_PADRAO["correcao_lente"]); b_len.config(text=str(AJ_PADRAO["correcao_lente"]))
        seg_p.set("original")
        t_chao.set(AJ_PADRAO["cortar_parado"])

    def aplicar():
        novo = {"horizonte": t_hor.value, "suavidade_pct": s_uni.value, "corte_vel": s_cor.value,
                "corte_estatico": t_est.value, "correcao_lente": s_len.value, "proporcao": seg_p.value,
                "cortar_parado": t_chao.value}
        for k, v in novo.items():
            cfg_set(k, v)
        top.destroy()
        atualizar()
        toast("Ajustes salvos — valem para os próximos vídeos")

    V.Button(bot, "Redefinir", redefinir, "ghost").pack(side="left")
    V.Button(bot, "Aplicar", aplicar, "primary", padx=30).pack(side="right")
    top.protocol("WM_DELETE_WINDOW", top.destroy)
    top.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - top.winfo_reqwidth()) // 2
    y = root.winfo_rooty() + 60
    top.geometry(f"+{max(0, x)}+{max(0, y)}")
    top.grab_set()
    top.focus_force()


V.Button(c_s.body, "Ajustar…", abrir_ajustes, "ghost", size=12, height=32, padx=16).pack(anchor="w")

# ---- ações ----
acts = tk.Frame(wrap, bg=BG)
acts.pack(fill="x")


def refazer():
    l1, l2 = aj_resumo()
    if confirmar("Refazer o cartão plugado?",
                 f"Refaz os vídeos do cartão plugado que foram feitos com outros ajustes, usando os atuais:\n"
                 f"{l1}\n{l2}\n\nOs novos saem ao lado dos antigos (ex.: *_stabilized_60.mp4).", "Refazer"):
        (P.APP_DIR / "refazer.flag").write_text("1")
        toast("Refazendo o cartão com os ajustes atuais…")


def refazer_pasta():
    pasta = filedialog.askdirectory(parent=root, title="Pasta com os vídeos brutos para estabilizar",
                                    initialdir=str(cfg_get("pasta_destino", P.saida_dir())))
    if not pasta:
        return
    l1, l2 = aj_resumo()
    if confirmar("Refazer a partir desta pasta?",
                 f"{Path(pasta).name}\n\nEstabiliza TODOS os vídeos desta pasta (mesmo os já feitos) com os ajustes atuais:\n"
                 f"{l1}\n{l2}\n\nOs vídeos saem nesta mesma pasta (ou no evento, se for a pasta BRUTOS).", "Estabilizar"):
        (P.APP_DIR / "refazer.flag").write_text(json.dumps({"pasta": pasta}, ensure_ascii=False), encoding="utf-8")
        toast("Refazendo a partir da pasta…")


def ler_fila():
    """Itens da fila do motor (ignora restos sem nome)."""
    try:
        itens = json.loads((P.APP_DIR / "fila.json").read_text(encoding="utf-8")) if motor_vivo() else []
    except Exception:
        return []
    return [i for i in itens if i.get("nome")]


REMOVENDO = set()  # pedidos já feitos (mostra "removendo" na hora, sem esperar o motor)


def pedir_remocao(jid):
    REMOVENDO.add(jid)
    f = P.APP_DIR / "remover.json"
    try:
        ids = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        ids = []
    if jid not in ids:
        ids.append(jid)
    tmp = P.APP_DIR / "remover.tmp"
    tmp.write_text(json.dumps(ids), encoding="utf-8")
    os.replace(tmp, f)


PAUSA = P.APP_DIR / "pausa.flag"


def esta_pausado():
    return PAUSA.exists()


def alternar_pausa():
    if esta_pausado():
        PAUSA.unlink(missing_ok=True)
        toast("Retomando…")
    else:
        PAUSA.write_text("1", encoding="utf-8")
        toast("Pausado — o render congela e continua de onde parou quando retomar")
    atualizar_controles()


def cancelar_tudo():
    itens = ler_fila()
    if not itens:
        toast("Nada na fila")
        return
    if not confirmar("Cancelar tudo?",
                     f"Para o que está estabilizando e tira os {len(itens)} vídeo(s) da fila.\n\n"
                     "Eles não voltam ao plugar o cartão de novo (dá para refazer depois com \"Estabilizar pasta…\").",
                     "Cancelar tudo", "Voltar", perigo=True):
        return
    for it in itens:
        REMOVENDO.add(it["id"])
    pedir_remocao("*")
    PAUSA.unlink(missing_ok=True)
    toast("Cancelando a fila…")
    atualizar_controles()


CONTROLES = []  # pares (botão pausar, botão cancelar) do painel e da janela da fila


def atualizar_controles():
    for bp, _bc in list(CONTROLES):
        try:
            bp.set_text("▶  Retomar" if esta_pausado() else "❚❚  Pausar")
        except Exception:
            CONTROLES.remove((bp, _bc))


def criar_controles(pai, bg):
    bp = V.Button(pai, "❚❚  Pausar", alternar_pausa, "ghost", size=12, height=32, padx=14, bg=bg, width=118)
    bc = V.Button(pai, "Cancelar tudo", cancelar_tudo, "danger", size=12, height=32, padx=14, bg=bg)
    CONTROLES.append((bp, bc))
    atualizar_controles()
    return bp, bc


COR_ESTADO = {"estabilizando": BLUE, "juntando": ACC2, "copiando": ACC2, "na fila": MUTED,
              "aguardando cópia": DIM, "removendo": ERR, "pausado": WARN, "analisando": ACC1}
janela_fila = {"top": None}


# ---------- ver / cortar um vídeo da fila (play + in/out) ----------
CORTES = P.APP_DIR / "cortes.json"


def ler_cortes():
    try:
        return json.loads(CORTES.read_text(encoding="utf-8"))
    except Exception:
        return {}


def salvar_cortes(d):
    tmp = P.APP_DIR / f"cortes.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, CORTES)


def mmss(ms):
    s_ = int(round((ms or 0) / 1000))
    return f"{s_ // 60}:{s_ % 60:02d}"


def corte_do_item(it):
    m = ler_cortes().get(it.get("id"))
    if m and m.get("sem_corte"):
        return "sem corte"
    if m:
        return f"✂ {mmss(m['in_ms'])}–{mmss(m['out_ms'])} (seu)"
    a = it.get("corte_auto")
    if a:
        return f"✂ {mmss(a['in_ms'])}–{mmss(a['out_ms'])} (auto)"
    return ""


def _duracao(f):
    try:
        r = subprocess.run([P.tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(f)],
                           capture_output=True, text=True, timeout=30)
        return float(r.stdout.strip()) * 1000
    except Exception:
        return 0.0


def abrir_corte(item):
    arquivos = [Path(a) for a in item.get("arquivos") or [] if Path(a).exists()]
    if not arquivos:
        toast("O vídeo ainda não foi copiado")
        return
    jid = item["id"]
    # vários pedaços (O4 cortada): toca em sequência, como se fosse um vídeo só
    if len(arquivos) > 1:
        lista = P.APP_DIR / f"corte_{abs(hash(jid))}.txt"
        lista.write_text("".join(f"file '{str(a)}'\n" for a in arquivos), encoding="utf-8")
        entrada = ["-f", "concat", "-safe", "0", "-i", str(lista)]
    else:
        entrada = ["-i", str(arquivos[0])]
    dur = sum(_duracao(a) for a in arquivos) or 1.0
    auto = item.get("corte_auto")
    m = ler_cortes().get(jid)
    if m and not m.get("sem_corte"):
        ini, fim = m["in_ms"], m["out_ms"]
    elif m:
        ini, fim = 0.0, dur
    elif auto:
        ini, fim = auto["in_ms"], auto["out_ms"]
    else:
        ini, fim = 0.0, dur
    st = {"pos": ini, "in": ini, "out": fim, "proc": None, "tocando": False, "img": None, "gen": 0}
    W, H = 640, 360
    hw = ["-hwaccel", "videotoolbox"] if P.IS_MAC else ["-hwaccel", "auto"]

    top = tk.Toplevel(root, bg=BG)
    top.title(f"Ver / cortar — {item.get('nome', '')}")
    top.resizable(False, False)
    top.transient(root)
    card = V.Card(top, pad=20, radius=20, width=W + 40)
    card.pack(padx=14, pady=14)
    b = card.body
    V.label(b, item.get("nome", ""), 16, TEXT, "bold").pack(anchor="w")
    V.label(b, "Marque onde começa e onde termina. Só esse trecho é estabilizado (o bruto fica inteiro em BRUTOS).",
            11, DIM, wraplength=W).pack(anchor="w", pady=(2, 10))
    tela = tk.Label(b, bg="#000000", width=W, height=H)
    tela.pack()
    lin = tk.Canvas(b, width=W, height=44, bg=SURF, highlightthickness=0, cursor="hand2")
    lin.pack(pady=(10, 0))
    info = V.label(b, "", 12, MUTED)
    info.pack(anchor="w", pady=(6, 0))

    def x_de(ms):
        return 4 + (W - 8) * max(0.0, min(1.0, ms / dur))

    def desenha():
        lin.delete("all")
        lin.create_rectangle(4, 14, W - 4, 30, fill=SURF2, outline=LINE)
        if auto:
            lin.create_rectangle(x_de(auto["in_ms"]), 32, x_de(auto["out_ms"]), 35, fill=ACC2, outline="")
        lin.create_rectangle(x_de(st["in"]), 14, x_de(st["out"]), 30, fill=ACC1, outline="")
        for ms in (st["in"], st["out"]):
            lin.create_line(x_de(ms), 8, x_de(ms), 36, fill=TEXT, width=2)
        xp = x_de(st["pos"])
        lin.create_line(xp, 4, xp, 40, fill=WARN, width=2)
        info.config(text=f"Agora {mmss(st['pos'])} / {mmss(dur)}      Início {mmss(st['in'])}   ·   Fim {mmss(st['out'])}"
                         f"   ·   fica {mmss(st['out'] - st['in'])}"
                         + (f"      (automático: {mmss(auto['in_ms'])}–{mmss(auto['out_ms'])})" if auto else ""))

    def mostra_ppm(dados):
        try:
            st["img"] = tk.PhotoImage(data=dados, format="ppm")
            tela.config(image=st["img"])
        except Exception:
            pass

    def para():
        st["tocando"] = False
        st["gen"] += 1
        p = st["proc"]
        st["proc"] = None
        if p and p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass
        btn_play.set_text("▶  Tocar")

    def quadro(ms):
        """Mostra um quadro parado na posição ms."""
        def tarefa(g=st["gen"]):
            try:
                r = subprocess.run([P.tool("ffmpeg"), "-v", "error", *hw, "-ss", f"{ms / 1000:.3f}", *entrada,
                                    "-frames:v", "1", "-vf", f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
                                    f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2", "-f", "image2pipe", "-vcodec", "ppm", "-"],
                                   capture_output=True, timeout=30)
                if r.stdout and g == st["gen"]:
                    root.after(0, lambda: mostra_ppm(r.stdout))
            except Exception:
                pass
        threading.Thread(target=tarefa, daemon=True).start()

    def tocar():
        if st["tocando"]:
            para()
            quadro(st["pos"])
            return
        para()
        st["tocando"] = True
        g = st["gen"]
        btn_play.set_text("❚❚  Pausar")
        fps = 15
        p = subprocess.Popen([P.tool("ffmpeg"), "-v", "error", *hw, "-ss", f"{st['pos'] / 1000:.3f}", *entrada,
                              "-vf", f"fps={fps},scale={W}:{H}:force_original_aspect_ratio=decrease,"
                              f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2", "-f", "image2pipe", "-vcodec", "ppm", "-"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        st["proc"] = p
        quadros = []
        tam = W * H * 3

        def le():
            cab = b"P6\n%d %d\n255\n" % (W, H)
            while st["gen"] == g:
                h = p.stdout.read(len(cab))
                if len(h) < len(cab):
                    break
                px = p.stdout.read(tam)
                if len(px) < tam:
                    break
                while len(quadros) > 30 and st["gen"] == g:
                    time.sleep(0.01)
                quadros.append(h + px)
        threading.Thread(target=le, daemon=True).start()
        t0 = {"t": time.time(), "pos": st["pos"], "n": 0}

        def mostra():
            if st["gen"] != g:
                return
            if quadros:
                mostra_ppm(quadros.pop(0))
                t0["n"] += 1
                st["pos"] = min(dur, t0["pos"] + t0["n"] * 1000 / fps)
                desenha()
            elif p.poll() is not None:
                para()
                return
            top.after(int(1000 / fps), mostra)
        mostra()

    def ir(ms):
        st["pos"] = max(0.0, min(dur, ms))
        estava = st["tocando"]
        para()
        desenha()
        if estava:
            tocar()
        else:
            quadro(st["pos"])

    def clique(e):
        ir((e.x - 4) / (W - 8) * dur)

    lin.bind("<Button-1>", clique)
    lin.bind("<B1-Motion>", lambda e: (st.__setitem__("pos", max(0.0, min(dur, (e.x - 4) / (W - 8) * dur))), desenha()))
    lin.bind("<ButtonRelease-1>", clique)

    def marca_in():
        st["in"] = min(st["pos"], st["out"] - 1000)
        desenha()

    def marca_out():
        st["out"] = max(st["pos"], st["in"] + 1000)
        desenha()

    def usa_auto():
        if auto:
            st["in"], st["out"] = auto["in_ms"], auto["out_ms"]
        else:
            st["in"], st["out"] = 0.0, dur
        desenha()

    def sem_corte():
        st["in"], st["out"] = 0.0, dur
        desenha()

    def salvar():
        d = ler_cortes()
        if st["in"] <= 500 and st["out"] >= dur - 500:
            d[jid] = {"sem_corte": True}
        elif auto and abs(st["in"] - auto["in_ms"]) < 500 and abs(st["out"] - auto["out_ms"]) < 500:
            d.pop(jid, None)  # igual ao automático
        else:
            d[jid] = {"in_ms": round(st["in"]), "out_ms": round(st["out"])}
        salvar_cortes(d)
        fechar()
        toast(f"Corte salvo: {mmss(st['in'])}–{mmss(st['out'])}")

    def fechar():
        para()
        top.destroy()

    r1 = tk.Frame(b, bg=SURF)
    r1.pack(fill="x", pady=(12, 0))
    btn_play = V.Button(r1, "▶  Tocar", tocar, "primary", size=12, height=32, padx=14, width=110)
    btn_play.pack(side="left")
    V.Button(r1, "−5 s", lambda: ir(st["pos"] - 5000), "ghost", size=12, height=32, padx=10).pack(side="left", padx=(8, 0))
    V.Button(r1, "+5 s", lambda: ir(st["pos"] + 5000), "ghost", size=12, height=32, padx=10).pack(side="left", padx=(6, 0))
    V.Button(r1, "Fim ]  (O)", marca_out, "ghost", size=12, height=32, padx=12).pack(side="right")
    V.Button(r1, "[  Início  (I)", marca_in, "ghost", size=12, height=32, padx=12).pack(side="right", padx=(0, 8))
    r2 = tk.Frame(b, bg=SURF)
    r2.pack(fill="x", pady=(14, 0))
    V.Button(r2, "Automático", usa_auto, "ghost", size=12, height=32, padx=12).pack(side="left")
    V.Button(r2, "Sem corte", sem_corte, "ghost", size=12, height=32, padx=12).pack(side="left", padx=(8, 0))
    V.Button(r2, "Salvar", salvar, "primary", size=12, height=32, padx=24).pack(side="right")
    V.Button(r2, "Cancelar", fechar, "ghost", size=12, height=32, padx=14).pack(side="right", padx=(0, 8))
    top.bind("<space>", lambda e: tocar())
    for k in ("i", "I"):
        top.bind(k, lambda e: marca_in())
    for k in ("o", "O"):
        top.bind(k, lambda e: marca_out())
    top.bind("<Left>", lambda e: ir(st["pos"] - 1000))
    top.bind("<Right>", lambda e: ir(st["pos"] + 1000))
    top.protocol("WM_DELETE_WINDOW", fechar)
    desenha()
    quadro(st["pos"])
    top.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - top.winfo_reqwidth()) // 2
    top.geometry(f"+{max(0, x)}+{root.winfo_rooty() + 40}")
    top.focus_force()


def abrir_fila():
    if janela_fila["top"] is not None and janela_fila["top"].winfo_exists():
        janela_fila["top"].deiconify()
        janela_fila["top"].lift()
        return
    top = tk.Toplevel(root, bg=BG)
    janela_fila["top"] = top
    top.title("Fila")
    top.transient(root)
    top.minsize(560, 360)
    card = V.Card(top, pad=22, radius=20, width=600, stretch=True, height=460)
    card.pack(fill="both", expand=True, padx=14, pady=14)
    b = card.body
    cab = tk.Frame(b, bg=SURF)
    cab.pack(fill="x")
    V.label(cab, "Fila", 19, TEXT, "bold").pack(side="left")
    lbl_qtd = V.label(cab, "", 12, MUTED)
    lbl_qtd.pack(side="left", padx=(12, 0), pady=(6, 0))
    bp, bc = criar_controles(cab, SURF)
    bc.pack(side="right")
    bp.pack(side="right", padx=(0, 8))
    V.label(b, "Remover tira o vídeo da fila (e para o render, se for o atual). Ele não volta ao plugar o cartão de novo. "
               "Pausar congela o render e continua de onde parou.", 11, DIM, wraplength=540
            ).pack(anchor="w", pady=(6, 12))

    # lista com rolagem
    area = tk.Frame(b, bg=SURF)
    area.pack(fill="both", expand=True)
    cv = tk.Canvas(area, bg=SURF, highlightthickness=0, bd=0)
    sb = tk.Scrollbar(area, orient="vertical", command=cv.yview)
    cv.configure(yscrollcommand=sb.set)
    cv.pack(side="left", fill="both", expand=True)
    lista = tk.Frame(cv, bg=SURF)
    win = cv.create_window(0, 0, window=lista, anchor="nw")

    def ajusta(_=None):
        cv.configure(scrollregion=cv.bbox("all"))
        precisa = lista.winfo_reqheight() > cv.winfo_height() > 1
        if precisa and not sb.winfo_ismapped():
            sb.pack(side="right", fill="y")
        elif not precisa and sb.winfo_ismapped():
            sb.pack_forget()
            cv.yview_moveto(0)

    lista.bind("<Configure>", ajusta)
    cv.bind("<Configure>", lambda e: (cv.itemconfigure(win, width=e.width), ajusta()))

    def roda(e):
        if lista.winfo_reqheight() <= cv.winfo_height():
            return
        if e.num == 4:
            d = -1
        elif e.num == 5:
            d = 1
        else:
            d = -1 if e.delta > 0 else 1
            if not P.IS_MAC:
                d *= max(1, abs(e.delta) // 120)
        cv.yview_scroll(d, "units")

    def roda_aqui(e):
        w = top.winfo_containing(e.x_root, e.y_root)
        if w is not None and str(w).startswith(str(area)):
            roda(e)

    for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        top.bind_all(ev, roda_aqui)

    def desliga_roda(_):
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            top.unbind_all(ev)
    estado = {"sig": None}

    def remover(item):
        if item.get("estado") == "estabilizando" and not confirmar(
                "Parar este render?", f"{item.get('nome')}\n\nEle está sendo estabilizado agora. Parar e tirar da fila?",
                "Parar e remover", "Continuar", perigo=True):
            return
        pedir_remocao(item["id"])
        estado["sig"] = None  # redesenha já, com "removendo"
        redesenha(agendar=False)

    def redesenha(agendar=True):
        if not top.winfo_exists():
            return
        itens = ler_fila()
        vivos = {i["id"] for i in itens}
        REMOVENDO.intersection_update(vivos)
        for i in itens:
            if i["id"] in REMOVENDO:
                i["estado"] = "removendo"
        sig = json.dumps([(i["id"], i.get("estado"), corte_do_item(i), bool(i.get("arquivos"))) for i in itens])
        if sig != estado["sig"]:
            estado["sig"] = sig
            for w in lista.winfo_children():
                w.destroy()
            lbl_qtd.config(text=f"{len(itens)} vídeo(s)" if itens else "")
            if not itens:
                V.label(lista, "Nada na fila agora.", 14, MUTED).pack(anchor="w", pady=20)
            for it in itens:
                row = tk.Frame(lista, bg=SURF2, highlightthickness=1, highlightbackground=LINE)
                row.pack(fill="x", pady=4, padx=(0, 4))
                inner = tk.Frame(row, bg=SURF2)
                inner.pack(fill="x", padx=14, pady=10)
                if it.get("estado") != "removendo":
                    V.Button(inner, "Remover", lambda i=it: remover(i), "danger", size=11, height=30, padx=14,
                             bg=SURF2).pack(side="right")
                    if it.get("arquivos") and it.get("estado") in ("na fila", "pausado", "analisando"):
                        V.Button(inner, "▶  Ver / cortar", lambda i=it: abrir_corte(i), "ghost", size=11, height=30,
                                 padx=12, bg=SURF2).pack(side="right", padx=(0, 8))
                esq = tk.Frame(inner, bg=SURF2)
                esq.pack(side="left", fill="x", expand=True)
                V.label(esq, it.get("nome", ""), 13, TEXT, "bold", bg=SURF2).pack(anchor="w")
                cor = COR_ESTADO.get(it.get("estado"), MUTED)
                sub = tk.Frame(esq, bg=SURF2)
                sub.pack(anchor="w")
                V.label(sub, "● " + (it.get("estado") or ""), 11, cor, bg=SURF2).pack(side="left")
                ct = corte_do_item(it)
                info = "  ·  ".join(x for x in [it.get("evento", ""), f"{it['gb']} GB" if it.get("gb") else "",
                                                ct] if x)
                V.label(sub, f"   {info}", 11, MUTED, bg=SURF2).pack(side="left")
            top.after_idle(ajusta)
        atualizar_controles()
        if agendar:
            top.after(1000, redesenha)

    def fechar():
        desliga_roda(None)
        top.destroy()

    top.protocol("WM_DELETE_WINDOW", fechar)
    redesenha()
    top.update_idletasks()
    x = root.winfo_rootx() + (root.winfo_width() - 640) // 2
    top.geometry(f"640x520+{max(0, x)}+{root.winfo_rooty() + 80}")


def aplicar_cor():
    pasta = filedialog.askdirectory(parent=root, title="Escolha a pasta do evento (vídeos *_stabilized.mp4)",
                                    initialdir=str(cfg_get("pasta_destino", P.saida_dir())))
    if pasta:
        subprocess.Popen([PY, "-u", str(AQUI / "cor.py"), pasta], cwd=str(AQUI),
                         stdout=subprocess.DEVNULL, stderr=err_log())
        toast("Aplicando cor em segundo plano…")


def pasta_do_evento(nome):
    for e in cfg_get("eventos", []) or []:
        if e.get("nome") == nome and e.get("pasta"):
            return Path(e["pasta"])
    return Path(cfg_get("pasta_destino", str(P.saida_dir()))) / nome


def abrir_evento():
    fixo = cfg_get("evento_fixo")
    nome = fixo.get("nome") if isinstance(fixo, dict) else cfg_get("ultimo_evento")
    if isinstance(fixo, dict) and fixo.get("pasta"):
        alvo = Path(fixo["pasta"])
    elif nome:
        alvo = pasta_do_evento(nome)
    else:
        alvo = Path(cfg_get("pasta_destino", str(P.saida_dir())))
    P.open_path(alvo if alvo.is_dir() else alvo.parent)


def fixar_destino(nome, pasta):
    cfg_set("evento_fixo", {"nome": nome, "pasta": str(pasta)})
    Path(pasta).mkdir(parents=True, exist_ok=True)
    atualizar()
    toast(f"Próximos cartões vão para: {nome}")


def novo_evento():
    res = {"v": None}
    top = tk.Toplevel(root, bg=BG)
    top.title("Novo evento")
    top.resizable(False, False)
    top.transient(root)
    c = V.Card(top, pad=26, radius=20, width=500)
    c.pack(padx=14, pady=14)
    V.label(c.body, "Novo evento", 19, TEXT, "bold").pack(anchor="w")
    V.label(c.body, f"Cria a pasta em {nome_curto(base_destino())}. Os próximos cartões vão direto para ela, sem perguntar.",
            12, MUTED, wraplength=440).pack(anchor="w", pady=(4, 14))
    box, e = V.entry(c.body, "", 16)
    box.pack(fill="x")
    row = tk.Frame(c.body, bg=SURF)
    row.pack(fill="x", pady=(18, 0))

    def ok(*_):
        nome = re.sub(r'[/:\\*?"<>|]', "-", e.get()).strip()
        if nome:
            res["v"] = nome
            top.destroy()

    V.Button(row, "Cancelar", top.destroy, "ghost").pack(side="left")
    V.Button(row, "Criar evento", ok, "primary", padx=24).pack(side="right")
    e.bind("<Return>", ok)
    top.update_idletasks()
    top.geometry(f"+{root.winfo_rootx() + (root.winfo_width() - top.winfo_reqwidth()) // 2}+{root.winfo_rooty() + 120}")
    top.grab_set()
    top.after(100, e.focus_set)
    root.wait_window(top)
    if res["v"]:
        fixar_destino(res["v"], Path(cfg_get("pasta_destino", str(P.saida_dir()))) / res["v"])


def pasta_antiga():
    pasta = filedialog.askdirectory(parent=root, title="Escolha a pasta do evento (os próximos cartões vão para ela)",
                                    initialdir=str(cfg_get("pasta_destino", P.saida_dir())))
    if pasta:
        p = Path(pasta)
        if p.name.upper() == str(cfg_get("pasta_brutos", "BRUTOS")).upper():
            p = p.parent  # escolheu a BRUTOS: usa o evento
        fixar_destino(p.name, p)


def base_destino():
    return Path(cfg_get("pasta_destino") or str(P.saida_dir()))


def nome_curto(p: Path):
    """'Filmes › Gyroflow Auto', 'PIX_4TB › EVENTOS'… — só as 2 últimas partes, para caber no card."""
    partes = [x for x in p.parts if x not in ("/", "Users", "Volumes")]
    traduz = {"Movies": "Filmes", "Videos": "Vídeos", "Desktop": "Mesa", "Documents": "Documentos"}
    partes = [traduz.get(x, x) for x in partes][-2:]
    return " › ".join(partes) or str(p)


def na_nuvem(p: Path):
    s = str(p)
    if "Mobile Documents" in s or "OneDrive" in s or "Dropbox" in s or "Google Drive" in s or "GoogleDrive" in s:
        return True
    if P.IS_MAC:
        h = str(Path.home())
        return s == h + "/Desktop" or s.startswith((h + "/Desktop/", h + "/Documents"))
    return False


def atualizar_destino():
    b = base_destino()
    lbl_dest.config(text=nome_curto(b), fg=TEXT if b.exists() else WARN)


def trocar_destino():
    antiga = base_destino()
    pasta = filedialog.askdirectory(parent=root, title="Onde salvar os vídeos estabilizados?",
                                    initialdir=str(antiga if antiga.exists() else P.saida_dir()))
    if not pasta:
        return
    nova = Path(pasta)
    if na_nuvem(nova) and not confirmar(
            "Pasta na nuvem",
            f"{nome_curto(nova)} sincroniza com a nuvem (iCloud, OneDrive…).\n\n"
            "Cada evento tem vários GB de vídeo: vai subir tudo e pode lotar o seu plano.\n\nUsar mesmo assim?",
            "Usar esta pasta", perigo=True):
        return
    try:
        os.listdir(nova)  # pede a permissão do macOS agora, com o painel na frente
    except Exception:
        pass
    cfg_set("pasta_destino", str(nova))
    fixo = cfg_get("evento_fixo")
    if isinstance(fixo, dict) and fixo.get("pasta") and Path(fixo["pasta"]).parent == antiga:
        novo = nova / fixo["nome"]
        if not Path(fixo["pasta"]).exists() or not any(Path(fixo["pasta"]).iterdir()):
            cfg_set("evento_fixo", {"nome": fixo["nome"], "pasta": str(novo)})
    atualizar_destino()
    toast(f"Os próximos eventos vão para: {nome_curto(nova)}")


def voltar_automatico():
    cfg_set("evento_fixo", None)
    atualizar()
    toast("Destino automático: pela data das gravações")


# ---------- atualização pelo próprio app (GitHub) ----------
NOVA = {"v": None, "baixando": False}


def _v(t):
    return tuple(int(x) for x in re.findall(r"\d+", t or "0")) or (0,)


def _baixar(url, destino, tempo=600):
    """curl existe no Mac e no Windows 10+; se faltar, usa o urllib."""
    try:
        r = subprocess.run(["curl", "-fsSL", "--max-time", str(tempo), "-o", str(destino), url],
                           capture_output=True, **({"creationflags": 0x08000000} if P.IS_WIN else {}))
        if r.returncode == 0 and Path(destino).exists():
            return True
    except Exception:
        pass
    try:
        import urllib.request
        with urllib.request.urlopen(url, timeout=tempo) as resp, open(destino, "wb") as f:
            shutil.copyfileobj(resp, f)
        return True
    except Exception:
        return False


def checar_atualizacao():
    """Roda em segundo plano: olha a versão publicada no GitHub."""
    def tarefa():
        tmp = P.APP_DIR / "versao_nova.txt"
        if _baixar(f"https://raw.githubusercontent.com/{REPO}/main/arquivos/versao.txt", tmp, 20):
            try:
                v = tmp.read_text(encoding="utf-8").strip()
                if _v(v) > _v(VERSAO):
                    NOVA["v"] = v
            except Exception:
                pass
            tmp.unlink(missing_ok=True)
        root.after(0, mostrar_atualizacao)
    threading.Thread(target=tarefa, daemon=True).start()
    root.after(6 * 3600 * 1000, checar_atualizacao)  # confere de novo a cada 6 h


def mostrar_atualizacao():
    if NOVA["v"] and not upd.winfo_ismapped():
        lbl_upd.config(text=f"Nova versão {NOVA['v']} disponível   ·   você está na {VERSAO}")
        upd.pack(fill="x", pady=(0, 12), before=hero)


def ocupado():
    st = status()
    return st.get("estado") in ("renderizando", "copiando", "pausado") or bool(ler_fila())


def atualizar_app():
    if NOVA["baixando"]:
        return
    if NOVA.get("pendente"):
        if ocupado():
            toast("Espera a fila terminar")
        else:
            fim_atualizacao(None)
        return
    if ocupado():
        confirmar("Espera a fila terminar", "Ele está copiando ou estabilizando agora.\n\n"
                  "Atualize quando a fila estiver vazia (ou use Cancelar tudo).", "Ok", "Fechar")
        return
    if not confirmar(f"Atualizar para a versão {NOVA['v']}?",
                     "Baixa a versão nova do GitHub e reabre o painel.\n\n"
                     "Seus ajustes, eventos, pasta de destino e a lista do que já foi estabilizado continuam iguais.",
                     "Atualizar"):
        return
    NOVA["baixando"] = True
    btn_upd.set_text("Baixando…")

    def tarefa():
        import zipfile
        erro = None
        pasta = P.APP_DIR / "atualizacao"
        shutil.rmtree(pasta, ignore_errors=True)
        pasta.mkdir(parents=True, exist_ok=True)
        z = pasta / "pacote.zip"
        try:
            if not _baixar(f"https://github.com/{REPO}/releases/latest/download/GyroflowAuto_by_Paroneto.zip", z):
                raise RuntimeError("não consegui baixar (sem internet?)")
            with zipfile.ZipFile(z) as zf:
                zf.extractall(pasta)
            src = next((p for p in pasta.rglob("arquivos") if (p / "painel.pyw").exists()), None)
            if not src:
                raise RuntimeError("pacote baixado está incompleto")
            for nome in ("gyroflow_auto.py", "painel.pyw", "plataforma.py", "visual.py"):
                if not (src / nome).exists():
                    raise RuntimeError(f"pacote baixado está incompleto ({nome})")
            novos = [f for f in src.iterdir() if f.suffix in (".py", ".pyw", ".txt", ".png", ".icns", ".ico")]
            for f in novos:
                if f.suffix in (".py", ".pyw"):
                    compile(f.read_text(encoding="utf-8"), f.name, "exec")  # não instala arquivo quebrado
            # guarda os atuais; se algo falhar no meio, volta tudo como estava
            bak = pasta / "antigos"
            bak.mkdir()
            for f in novos:
                if (AQUI / f.name).exists():
                    shutil.copy2(AQUI / f.name, bak / f.name)
            try:
                for f in novos:
                    shutil.copy2(f, AQUI / f.name)
                if (src / "luts").is_dir():
                    (AQUI / "luts").mkdir(exist_ok=True)
                    for f in (src / "luts").glob("*.cube"):
                        shutil.copy2(f, AQUI / "luts" / f.name)
            except Exception:
                for f in bak.iterdir():
                    shutil.copy2(f, AQUI / f.name)
                raise
        except Exception as e:
            erro = str(e)
        finally:
            shutil.rmtree(pasta, ignore_errors=True)
        root.after(0, lambda: fim_atualizacao(erro))

    threading.Thread(target=tarefa, daemon=True).start()


def fim_atualizacao(erro):
    NOVA["baixando"] = False
    if not erro and ocupado():  # plugou um cartão enquanto baixava: reinicia depois
        btn_upd.set_text("Reiniciar")
        NOVA["pendente"] = True
        toast("Versão nova instalada — reinicia sozinho quando a fila terminar")
        return
    if erro:
        btn_upd.set_text("Atualizar")
        confirmar("Não deu para atualizar", f"{erro}\n\nNada foi alterado. Tente de novo mais tarde.", "Ok", "Fechar")
        return
    matar_motor()
    log_painel = f"atualizado {VERSAO} -> {NOVA['v']}"
    try:
        with open(P.LOG_FILE, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  [painel] {log_painel}\n")
    except Exception:
        pass
    # reabre o painel já na versão nova (ele religa o motor)
    if P.IS_MAC and os.environ.get("GFA_BUNDLE"):
        subprocess.Popen(["/bin/sh", "-c", f'sleep 2; open "{os.environ["GFA_BUNDLE"]}"'], start_new_session=True)
    elif P.IS_WIN:
        subprocess.Popen([PY, str(AQUI / "painel.pyw")], creationflags=0x00000008 | 0x00000200)
    else:
        subprocess.Popen(["/bin/sh", "-c", f'sleep 2; "{PY}" "{AQUI / "painel.pyw"}"'], start_new_session=True)
    root.destroy()
    os._exit(0)


def escolher_gyroflow():
    if P.IS_MAC:
        f = filedialog.askopenfilename(parent=root, title="Onde está o Gyroflow?", initialdir="/Applications",
                                       filetypes=[("Aplicativo", "*.app")])
        exe = Path(f) / "Contents/MacOS/gyroflow" if f else None
    else:
        f = filedialog.askopenfilename(parent=root, title="Onde está o Gyroflow.exe?",
                                       filetypes=[("Gyroflow", "*.exe")])
        exe = Path(f) if f else None
    if not exe:
        return
    if not exe.exists():
        confirmar("Não é o Gyroflow", f"Não achei o Gyroflow em:\n{f}", "Ok", "Fechar")
        return
    cfg_set("gyroflow_path", str(exe))
    P.write_status("iniciando")
    ligar_motor()
    toast("Gyroflow encontrado — ligando…")


def ver_log():
    if P.IS_MAC:
        subprocess.Popen(["open", "-a", "Console", str(P.LOG_FILE)])
    else:
        P.open_path(P.LOG_FILE)


V.Button(gyro_box, "Escolher Gyroflow…", escolher_gyroflow, "primary", size=12, height=32, padx=16).pack(side="left")
V.label(gyro_box, "   Baixe em gyroflow.xyz se ainda não tiver", 12, MUTED).pack(side="left")
btn_upd = V.Button(upd_in, "Atualizar", atualizar_app, "primary", size=12, height=32, padx=18, bg=SURF2)
btn_upd.pack(side="right")
h_pausa, h_cancel = criar_controles(ctrl_box, SURF)
h_pausa.pack(side="left")
h_cancel.pack(side="left", padx=(8, 0))
lnk_ev.bind("<Button-1>", lambda e: abrir_evento())
lnk_auto.bind("<Button-1>", lambda e: voltar_automatico())
lnk_dest.bind("<Button-1>", lambda e: trocar_destino())
lbl_dest.bind("<Button-1>", lambda e: P.open_path(base_destino()) if base_destino().exists() else trocar_destino())
V.Button(ev_btns, "Novo evento", novo_evento, "primary", size=12, height=32, padx=14).pack(side="left")
V.Button(ev_btns, "Pasta antiga…", pasta_antiga, "ghost", size=12, height=32, padx=12).pack(side="left", padx=(8, 0))
V.Button(acts, "Refazer cartão plugado", refazer, "primary", bg=BG).pack(side="left")
V.Button(acts, "Estabilizar pasta…", refazer_pasta, "ghost", bg=BG).pack(side="left", padx=(10, 0))
V.Button(acts, "Aplicar cor…", aplicar_cor, "ghost", bg=BG).pack(side="left", padx=10)
btn_fila = V.Button(acts, "Fila", abrir_fila, "ghost", bg=BG, width=96)
btn_fila.pack(side="left")
V.Button(acts, "Log", ver_log, "ghost", bg=BG).pack(side="left", padx=(10, 0))
lbl_toast = V.label(wrap, "", 12, OK, bg=BG)
lbl_toast.pack(anchor="e", pady=(6, 0))
lbl_fila.bind("<Button-1>", lambda e: abrir_fila())


def toast(msg):
    lbl_toast.config(text="✓  " + msg)
    root.after(4500, lambda: lbl_toast.config(text="") if lbl_toast.cget("text").endswith(msg) else None)


rod = V.label(wrap, "", 11, DIM, bg=BG)
rod.pack(side="bottom", anchor="w", pady=(12, 0))

# ---- atividade ----
act = V.Card(wrap, pad=20, stretch=True, height=230)
act.pack(fill="both", expand=True, pady=(16, 0))
V.caps(act.body, "Atividade").pack(anchor="w", pady=(0, 8))
txt = tk.Text(act.body, height=9, bg=SURF, fg=MUTED, relief="flat", bd=0, highlightthickness=0,
              font=V.font(12), wrap="none", cursor="arrow", padx=0, pady=0, spacing1=3, spacing3=3)
txt.pack(fill="both", expand=True)
for tag, cor in (("ok", OK), ("erro", ERR), ("aviso", ACC1), ("info", ACC2), ("dim", DIM), ("txt", TEXT), ("hora", DIM)):
    txt.tag_configure(tag, foreground=cor)
txt.tag_configure("hora", font=V.font(11, mono=True))
txt.config(state="disabled")

rod.config(text=("Fechar a janela deixa ligado no Dock  ·  ⌘Q ou Desligar desliga" if P.IS_MAC
                 else "Fechar a janela desliga o Gyroflow Auto  ·  pode minimizar") + f"  ·  v{VERSAO}")


def classifica(msg):
    m = msg.strip()
    if m.startswith("ERRO") or "ERRO" in m[:12] or "falh" in m.lower():
        return "erro", "●", m
    if m.startswith("[notificação]"):
        return "aviso", "◆", m[len("[notificação]"):].strip()
    if m.startswith("OK ->"):
        return "ok", "✓", "Salvo: " + Path(m[5:].strip()).name
    r = re.match(r"render ok \(suavidade (\d+)%(?: · [^)]*)?\): (\S+) em (\d+)s \((\d+)s de vídeo\)", m)
    if r:
        return "ok", "✓", f"Estabilizado em {r.group(1)}%: {r.group(2)}  ·  {tempo(int(r.group(3)))}"
    r = re.match(r"cor ok: (\S+) em (\d+)s", m)
    if r:
        return "ok", "✓", f"Cor pronta: {r.group(1)}  ·  {tempo(int(r.group(2)))}"
    r = re.match(r"copiado \[(\d+/\d+)\] (.*?) -> (.*)", m)
    if r:
        return "info", "›", f"Copiado {r.group(1)}: {r.group(2).replace(', ', ' + ')}"
    if m.startswith(("copiado", "juntando", "corte detectado", "assando", "sessão", "Cartão")):
        return "info", "›", m
    if m.startswith("===") and "iniciado" in m:
        return "dim", "•", "Motor ligado"
    if m.startswith("==="):
        return "dim", "•", m.strip("= ").replace("===", "").strip()
    return "dim", "·", m


_ultimo_log = {"sig": None}


def atualizar_log():
    try:
        with open(P.LOG_FILE, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 12000))
            linhas = f.read().decode("utf-8", "replace").splitlines()
    except Exception:
        linhas = []
    cabe = max(3, int(txt.winfo_height() / (V.font(12).metrics("linespace") + 6)))  # só as linhas que cabem inteiras
    ok = [l for l in linhas if re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", l)][-cabe:]
    sig = f"{cabe}|" + "\n".join(ok)
    if sig == _ultimo_log["sig"]:
        return
    _ultimo_log["sig"] = sig
    txt.config(state="normal")
    txt.delete("1.0", "end")
    for l in ok:
        hora, msg = l[11:16], l[21:]
        tag, ic, m = classifica(msg)
        if len(m) > 96:
            m = m[:93] + "…"
        txt.insert("end", hora + "   ", "hora")
        txt.insert("end", ic + "  ", tag)
        txt.insert("end", m + ("\n" if l is not ok[-1] else ""), "txt" if tag in ("ok", "aviso", "erro") else "dim")
    txt.yview_moveto(0)
    txt.config(state="disabled")


ALTURA = {"req": 0}


def ajustar_altura():
    """Quando aparece algo novo (aviso de versão, botões de pausa, cor…), a janela cresce para a
    atividade não sumir; quando some, volta ao tamanho de antes. Não briga com quem redimensionou."""
    try:
        if root.state() != "normal":
            return
        root.update_idletasks()
        req = root.winfo_reqheight()
        if abs(req - ALTURA["req"]) < 6:
            return
        dif = req - ALTURA["req"] if ALTURA["req"] else 0
        ALTURA["req"] = req
        if dif:
            h, y = root.winfo_height(), root.winfo_y()
            novo = max(700, min(h + dif, root.winfo_screenheight() - y - 40))
            root.geometry(f"{root.winfo_width()}x{novo}")
    except Exception:
        pass


def atualizar():
    atualizar_destino()
    if NOVA.get("pendente") and not NOVA["baixando"] and not ocupado():
        NOVA["pendente"] = False
        root.after(500, lambda: fim_atualizacao(None))
    st = status()
    e = st.get("estado")
    fila = int(st.get("fila") or 0)
    if e == "renderizando":
        pill.set("ESTABILIZANDO", BLUE, pulse=True)
        lbl_titulo.config(text="Estabilizando")
        sub = st.get("detalhe", "")
        if st.get("evento"):
            sub += f"   ·   {st['evento']}"
        lbl_sub.config(text=sub)
        pct = float(st.get("pct") or 0)
        prog_box.pack(fill="x")
        prog.set(pct)
        lbl_pct.config(text=f"{pct:.0f}%")
        eta = st.get("eta") or 0
        partes = [f"faltam {tempo(eta)}" if eta else "calculando…", f"rodando há {tempo(st.get('decorrido'))}"]
        if st.get("suavidade"):
            partes.append(f"uniformidade {st['suavidade']}")
        lbl_eta.config(text="   ·   ".join(partes))
        lbl_fila.config(text=f"{fila} na fila" if fila > 1 else "último da fila" if fila == 1 else "")
    elif e == "pausado":
        pill.set("PAUSADO", WARN)
        lbl_titulo.config(text="Pausado")
        lbl_sub.config(text=f"{st.get('detalhe', '')}   ·   clique em Retomar para continuar")
        pct = st.get("pct")
        if pct:
            prog_box.pack(fill="x")
            prog.set(float(pct))
            lbl_pct.config(text=f"{float(pct):.0f}%")
            lbl_eta.config(text="congelado — continua de onde parou")
        else:
            prog_box.pack_forget()
        lbl_fila.config(text=f"{fila} na fila" if fila else "")
    elif e == "copiando":
        pill.set("COPIANDO", ACC2, pulse=True)
        lbl_titulo.config(text="Copiando do cartão")
        lbl_sub.config(text=f"{st.get('detalhe', '')}   ·   {st.get('evento', '')}")
        prog_box.pack(fill="x")
        if prog.pct is not None:
            prog.set(None)
        lbl_pct.config(text="")
        lbl_eta.config(text="não tire o cartão ainda")
        lbl_fila.config(text="")
    else:
        prog_box.pack_forget()
        lbl_fila.config(text="")
        sem_gyro = e == "erro" and "Gyroflow" in (st.get("detalhe") or "")
        if sem_gyro and not gyro_box.winfo_ismapped():
            gyro_box.pack(anchor="w", pady=(16, 0))
        elif not sem_gyro and gyro_box.winfo_ismapped():
            gyro_box.pack_forget()
        if e == "erro":
            pill.set("ERRO", ERR)
            lbl_titulo.config(text="Precisa de atenção")
            lbl_sub.config(text=st.get("detalhe", "") or "Veja o log.")
        elif e == "desligado":
            pill.set("DESLIGADO", DIM)
            lbl_titulo.config(text="Desligado")
            lbl_sub.config(text="Religando o motor…" if not SEM_MOTOR else "Motor desligado.")
        elif e == "iniciando":
            pill.set("LIGANDO", WARN, pulse=True)
            lbl_titulo.config(text="Ligando…")
            lbl_sub.config(text="")
        else:
            pill.set("LIGADO", OK, pulse=True)
            lbl_titulo.config(text="Esperando cartão")
            lbl_sub.config(text="Plugue o cartão da GoPro ou da DJI O4 Pro — o resto é automático.")
    fixo = cfg_get("evento_fixo")
    if isinstance(fixo, dict) and fixo.get("nome"):
        cap_ev.config(text=" ".join("PRÓXIMOS CARTÕES →"), fg=ACC2)
        lbl_ev.config(text=fixo["nome"])
        lnk_auto.config(text="↺ Automático")
    else:
        cap_ev.config(text=" ".join("ÚLTIMO EVENTO"), fg=DIM)
        lbl_ev.config(text=cfg_get("ultimo_evento") or "—")
        lnk_auto.config(text="")
    n_proj, n_tot, n_nome = contar_estabilizados()
    lbl_n.config(text=str(n_proj if n_nome else n_tot))
    lbl_n_proj.config(text="vídeos neste projeto" if n_nome else "vídeos no total")
    lbl_n_tot.config(text=f"{n_tot} no total" if n_nome else "")
    if n_nome and not lnk_limpar.winfo_ismapped():
        lnk_limpar.pack(side="left", padx=(12, 0))
    elif not n_nome and lnk_limpar.winfo_ismapped():
        lnk_limpar.pack_forget()
    nfila = len(ler_fila())
    trabalhando = e in ("renderizando", "copiando", "pausado") or nfila > 0 or esta_pausado()
    if trabalhando and not ctrl_box.winfo_ismapped():
        ctrl_box.pack(anchor="w", pady=(16, 0))
    elif not trabalhando and ctrl_box.winfo_ismapped():
        ctrl_box.pack_forget()
    atualizar_controles()
    btn_fila.set_text(f"Fila ({nfila})" if nfila else "Fila")
    l1, l2 = aj_resumo()
    lbl_aj1.config(text=l1)
    lbl_aj2.config(text=l2)
    atualizar_cor()
    atualizar_log()
    ajustar_altura()


def ver_pergunta():
    q = P.APP_DIR / "pergunta.json"
    try:
        d = json.loads(q.read_text(encoding="utf-8"))
    except Exception:
        return
    if d.get("id") == pergunta_atual["id"]:
        return
    pergunta_atual["id"] = d.get("id")

    def resp(nome, qid=d.get("id")):
        tmp = P.APP_DIR / "resposta.tmp"
        tmp.write_text(json.dumps({"id": qid, "nome": nome}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, P.APP_DIR / "resposta.json")

    trazer_pra_frente()
    V.ask_event(root, d.get("padrao", "Evento"), d.get("desc", ""), int(d.get("segundos", 90)),
                on_answer=resp, bring_front=None)


def anima():
    pill.tick()
    prog.tick()
    root.after(70, anima)


def loop():
    try:
        (P.APP_DIR / "painel.alive").write_text(str(os.getpid()))
    except Exception:
        pass
    if not SEM_MOTOR and status().get("estado") != "erro":
        ligar_motor()  # se o motor cair, religa sozinho
    ver_pergunta()
    atualizar()
    root.after(1000, loop)


P.APP_DIR.mkdir(parents=True, exist_ok=True)
# cria a pasta de destino e pede já a permissão do macOS para ela (se for Mesa/Documentos), com o app na frente —
# senão o motor trava esperando essa permissão na hora de ler/salvar os vídeos
try:
    Path(cfg_get("pasta_destino", str(P.saida_dir()))).mkdir(parents=True, exist_ok=True)
    os.listdir(cfg_get("pasta_destino", str(P.saida_dir())))
except Exception:
    pass
ligar_motor()
root.update_idletasks()
W, H = 940, max(700, min(max(860, root.winfo_reqheight()), root.winfo_screenheight() - 80))
root.geometry(f"{W}x{H}+{(root.winfo_screenwidth() - W) // 2}+{max(30, (root.winfo_screenheight() - H) // 3)}")
root.deiconify()
atualizar()
root.after(300, loop)
root.after(50, anima)
root.after(4000, checar_atualizacao)
_demo = {"ajustes": lambda: abrir_ajustes(), "fila": lambda: abrir_fila(), "evento": lambda: novo_evento(),
         "corte": lambda: abrir_corte(ler_fila()[0])}
if os.environ.get("GFA_DEMO") in _demo:  # só para conferir o visual
    root.after(1200, _demo[os.environ["GFA_DEMO"]])
root.mainloop()

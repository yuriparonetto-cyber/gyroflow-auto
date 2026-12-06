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
import previa as PV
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
SEM_MOTOR = bool(os.environ.get("GFA_NO_ENGINE"))
DEPURA = bool(os.environ.get("GFA_DEPURA"))  # só para testes do visual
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
_ARGS = [a for a in sys.argv[1:] if Path(a).exists()]
if _ARGS:
    try:
        _pid = int((P.APP_DIR / "painel.alive").read_text().strip())
    except Exception:
        _pid = None
    if _pid and _pid != os.getpid() and P.pid_alive(_pid):
        (P.APP_DIR / "abrir.json").write_text(json.dumps(_ARGS, ensure_ascii=False), encoding="utf-8")
        sys.exit(0)
root = tk.Tk()
root.withdraw()
root.title("Gyroflow Auto")
root.configure(bg=BG)
V.definir_escala(root)   # telas menores (1920×1080, notebook): tudo diminui junto
px = V.px
root.minsize(px(1180), px(760))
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
    """Pergunta dentro da própria janela (sem abrir janela nova). Enter confirma, Esc cancela."""
    res = {"v": False}
    fim_var = tk.IntVar(value=0)
    c = V.Card(root, pad=26, radius=20, width=520, outline=ACC1 if not perigo else ERR, bg=BG)
    V.label(c.body, titulo, 19, TEXT, "bold").pack(anchor="w")
    V.label(c.body, msg, 13, MUTED, wraplength=460).pack(anchor="w", pady=(8, 20))
    row = tk.Frame(c.body, bg=SURF)
    row.pack(fill="x")

    def fim(v):
        res["v"] = v
        fim_var.set(1)

    V.Button(row, cancel_txt, lambda: fim(False), "ghost").pack(side="left")
    V.Button(row, ok_txt, lambda: fim(True), "danger" if perigo else "primary").pack(side="right")
    c.place(relx=0.5, rely=0.42, anchor="center")
    root.tk.call("raise", c._w)   # traz o card para a frente
    c.update_idletasks()
    try:
        c.grab_set()
    except Exception:
        pass
    c.bind("<Escape>", lambda e: fim(False))
    c.bind("<Return>", lambda e: fim(True))
    c.focus_set()
    root.wait_variable(fim_var)
    try:
        c.grab_release()
    except Exception:
        pass
    c.destroy()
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
wrap.pack(fill="both", expand=True, padx=px(26), pady=(px(22), px(16)))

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


MODO = {"m": "com prévia" if (os.environ.get("GFA_MODO") or cfg_get("modo_layout")) == "com prévia" else "automático"}


def trocar_modo(m):
    """Automático = jeito simples (sem visor). Com prévia = visor com play, in/out e prévia estabilizada."""
    MODO["m"] = m
    cfg_set("modo_layout", m)
    if m == "com prévia":
        visor.pack(fill="x", before=hero)
        ped = VIS.get("pedido")
        if ped:
            visor_carregar(*ped)
        root.after(60, ajustar_visor)
    else:
        v_para()
        visor.pack_forget()


seg_layout = V.Segmented(top, ["automático", "com prévia"], MODO["m"], trocar_modo, bg=BG, seg_w=112, height=34)
seg_layout.pack(side="right", padx=(0, 4))

linha = tk.Canvas(wrap, height=2, bg=BG, highlightthickness=0)
linha.pack(fill="x", pady=(16, 16))
_LARG_LINHA = {"w": 0}


def _linha_cfg(e):
    if e.width != _LARG_LINHA["w"]:   # só redesenha o degradê quando a largura muda
        _LARG_LINHA["w"] = e.width
        linha.delete("all")
        V.hgrad(linha, 0, 0, e.width, 2, ACC1, ACC2)


linha.bind("<Configure>", _linha_cfg)
# ---- corpo: 3 colunas (projeto e vídeos | visor e status | ajustes e atividade) ----
body = tk.Frame(wrap, bg=BG)
body.pack(fill="both", expand=True)
body.columnconfigure(1, weight=1)
body.rowconfigure(0, weight=1)
colE = tk.Frame(body, bg=BG, width=px(300))
colE.grid(row=0, column=0, sticky="nsew", padx=(0, px(16)))
colE.pack_propagate(False)  # largura fixa: o visor fica com o resto
colC = tk.Frame(body, bg=BG)
colC.grid(row=0, column=1, sticky="nsew")
colD = tk.Frame(body, bg=BG, width=px(320))
colD.grid(row=0, column=2, sticky="nsew", padx=(px(16), 0))
colD.pack_propagate(False)

# ---- AGORA ----
hero = V.Card(colC, pad=18, radius=18, stretch=True, height=230)   # "Agora" + histórico num card só
hero.pack(fill="both", expand=True, pady=(12, 0))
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
lbl_fila = V.label(hrow, "", 11, ACC2)
lbl_fila.pack(side="right")
lbl_titulo = V.label(hb, "Ligando…", 20, TEXT, "bold")
lbl_titulo.pack(anchor="w", pady=(10, 2))
lbl_sub = V.label(hb, "", 13, MUTED)
lbl_sub.pack(anchor="w")
prog_box = tk.Frame(hb, bg=SURF)
prog = V.Progress(prog_box, height=10)
prog.pack(fill="x", pady=(12, 6))
prow = tk.Frame(prog_box, bg=SURF)
prow.pack(fill="x")
lbl_pct = V.label(prow, "", 15, TEXT, "bold")
lbl_pct.pack(side="left")
lbl_eta = V.label(prow, "", 12, MUTED)
lbl_eta.pack(side="right")
ctrl_box = tk.Frame(hb, bg=SURF)  # aparece só enquanto tem trabalho rodando
gyro_box = tk.Frame(hb, bg=SURF)  # aparece só se não achou o Gyroflow

# ---- COR (só aparece enquanto está aplicando cor) ----
cor_card = V.Card(colC, pad=18, radius=18)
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
        cor_card.pack(fill="x", pady=(12, 0))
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
grid = tk.Frame(colE, bg=BG)
grid.pack(fill="x")
for i in range(3):
    grid.columnconfigure(i, weight=1, uniform="c")

c_ev = V.Card(grid, pad=20)
c_ev.pack(fill="x")
cap_ev = V.caps(c_ev.body, "Último evento")
cap_ev.pack(anchor="w")
lbl_ev = V.label(c_ev.body, "—", 17, TEXT, "bold", wraplength=250)
lbl_ev.pack(anchor="w", pady=(8, 2))
ev_links = tk.Frame(c_ev.body, bg=SURF)
ev_links.pack(anchor="w", pady=(0, 10))
lnk_ev = V.label(ev_links, "Abrir pasta  →", 12, ACC2)
lnk_ev.pack(side="left")
lnk_auto = V.label(ev_links, "", 12, WARN)
lnk_auto.pack(side="left", padx=(12, 0))
ev_btns = tk.Frame(c_ev.body, bg=SURF)
ev_btns.pack(anchor="w")
dest_cab = tk.Frame(c_ev.body, bg=SURF)
dest_cab.pack(fill="x", pady=(14, 0))
V.caps(dest_cab, "Salva em").pack(side="left")
lnk_dest = V.label(dest_cab, "Trocar", 12, ACC2)
lnk_dest.pack(side="right")
dest_row = tk.Frame(c_ev.body, bg=SURF)
dest_row.pack(anchor="w", pady=(4, 0))
lbl_dest = V.label(dest_row, "—", 12, TEXT, wraplength=250)
lbl_dest.pack(side="left")

c_n = V.Card(grid, pad=20)
c_n.pack(fill="x", pady=(12, 0))
V.caps(c_n.body, "Estabilizados").pack(anchor="w")
lbl_n = V.label(c_n.body, "0", 30, TEXT, "bold")
lbl_n.pack(anchor="w", pady=(4, 0))
lbl_n_proj = V.label(c_n.body, "neste projeto", 12, MUTED, wraplength=230)
lbl_n_proj.pack(anchor="w")
n_row = tk.Frame(c_n.body, bg=SURF)
n_row.pack(anchor="w", pady=(12, 0))
lbl_n_tot = V.label(n_row, "", 12, DIM)
lbl_n_tot.pack(side="left")
lnk_limpar = V.label(n_row, "Limpar", 12, WARN)
lnk_limpar.pack(side="left", padx=(12, 0))
lnk_limpar.bind("<Button-1>", lambda e: limpar_contador())

c_s = V.Card(colD, pad=20)
c_s.pack(fill="x")
cap_s = V.caps(c_s.body, "Estabilização  ▾", color=ACC2)
cap_s.pack(anchor="w")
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
         ("  ·  Remove início/fim parados" if a["cortar_parado"] else "")
    if len(l1) > 30:
        l1 = l1.replace("Uniformidade", "Unif.")
    return l1, l2


lbl_aj1 = V.label(c_s.body, "", 13, TEXT, "bold")   # (resumo antigo; os controles agora ficam no próprio card)
lbl_aj2 = V.label(c_s.body, "", 11, MUTED, wraplength=230)


def montar_ajustes_inline():
    """Controles do HyperSmooth direto na coluna da direita. Aplicar grava; vale para os próximos vídeos."""
    b = c_s.body
    a = aj_get()
    est = {"mudou": False}
    corpo = tk.Frame(b, bg=SURF)
    corpo.pack(fill="x", pady=(6, 0))
    SECOES["estab"] = corpo

    def marca(*_):
        est["mudou"] = True
        btn_apl.set_text("Aplicar  •")
        agendar_previa()

    def toggle(txt, val):
        r = tk.Frame(corpo, bg=SURF)
        r.pack(fill="x", pady=(6, 0))
        t = V.Toggle(r, val, lambda v: marca())
        t.pack(side="right")
        V.label(r, txt, 12, TEXT).pack(side="left")
        return t

    def slider(txt, val):
        r = tk.Frame(corpo, bg=SURF)
        r.pack(fill="x", pady=(6, 0))
        V.label(r, txt, 12, TEXT).pack(side="left")
        lb = V.label(r, str(val), 12, ACC2, "bold")
        lb.pack(side="right")
        sl = V.Slider(corpo, val, lambda v: (lb.config(text=str(v)), marca()), width=280, height=22)
        sl.pack(fill="x")
        return sl, lb

    s_uni, b_uni = slider("Uniformidade", a["suavidade_pct"])
    s_cor, b_cor = slider("Velocidade de corte", a["corte_vel"])
    s_len, b_len = slider("Correção de lente", a["correcao_lente"])
    t_hor = toggle("Nivelar horizonte", a["horizonte"])
    t_est = toggle("Corte estático", a["corte_estatico"])
    t_chao = toggle("Remover início e fim parados", a["cortar_parado"])

    def estatico(on):
        s_cor.set_enabled(not on)
        b_cor.config(fg=DIM if on else ACC2)
        marca()
    t_est.command = estatico
    s_cor.set_enabled(not a["corte_estatico"])
    V.label(corpo, "Proporção", 12, TEXT).pack(anchor="w", pady=(10, 4))
    PROP_TXT = {"original": "Orig.", "16:9": "16:9", "4:3": "4:3", "9:16": "9:16", "1:1": "1:1"}
    _seg = V.Segmented(corpo, list(PROP_TXT.values()), PROP_TXT.get(a["proporcao"], "Orig."),
                       lambda v: marca(), seg_w=55, height=30, suffix="")

    class _Prop:  # devolve o valor certo ("original", "16:9"…) a partir do texto curto
        value = property(lambda self: next(k for k, t in PROP_TXT.items() if t == _seg.value))
        def set(self, v): _seg.set(PROP_TXT.get(v, "Orig."))
        def pack(self, **k): _seg.pack(**k)
    seg_p = _Prop()
    seg_p.pack(anchor="w")
    bot = tk.Frame(corpo, bg=SURF)
    bot.pack(fill="x", pady=(14, 0))

    AJ_ATUAL["f"] = lambda: {"horizonte": t_hor.value, "suavidade_pct": s_uni.value, "corte_vel": s_cor.value,
                             "corte_estatico": t_est.value, "correcao_lente": s_len.value, "proporcao": seg_p.value}

    def redefinir():
        p = AJ_PADRAO
        s_uni.set(p["suavidade_pct"]); b_uni.config(text=str(p["suavidade_pct"]))
        s_cor.set(p["corte_vel"]); b_cor.config(text=str(p["corte_vel"]))
        s_len.set(p["correcao_lente"]); b_len.config(text=str(p["correcao_lente"]))
        t_hor.set(p["horizonte"]); t_est.set(p["corte_estatico"]); t_chao.set(p["cortar_parado"])
        s_cor.set_enabled(True)
        seg_p.set("original")
        marca()

    def aplicar():
        novo = {"horizonte": t_hor.value, "suavidade_pct": s_uni.value, "corte_vel": s_cor.value,
                "corte_estatico": t_est.value, "correcao_lente": s_len.value, "proporcao": seg_p.value,
                "cortar_parado": t_chao.value}
        for k, v in novo.items():
            cfg_set(k, v)
        est["mudou"] = False
        btn_apl.set_text("Aplicar")
        toast("Ajustes salvos — valem para os próximos vídeos")

    V.Button(bot, "Redefinir", redefinir, "ghost", size=12, height=32, padx=14).pack(side="left")
    btn_apl = V.Button(bot, "Aplicar", aplicar, "primary", size=12, height=32, padx=22, width=120)
    btn_apl.pack(side="right")


SECOES = {}
AJ_ATUAL = {"f": None}


def ajustes_atuais():
    """Ajustes de estabilização como estão na tela agora (mesmo sem clicar em Aplicar)."""
    f = AJ_ATUAL.get("f")
    try:
        return f() if f else aj_get()
    except Exception:
        return aj_get()


PREVIA_AG = {"id": None}


def agendar_previa():
    """Mexeu num ajuste: refaz a prévia estabilizada com os valores novos (espera 0,7 s parar de mexer)."""
    if PREVIA_AG["id"]:
        root.after_cancel(PREVIA_AG["id"])

    def faz():
        PREVIA_AG["id"] = None
        if not VIS["fontes"] or len(VIS["fontes"]) != 1 or not ESTAB["ligada"]:
            return
        f0, ch0 = VIS["fontes"][0], VIS.get("chave")
        if VIS.get("par") and VIS["par"][0] and str(VIS["par"][0]) == f0:
            return
        lbl_estab.config(text="atualizando prévia…", fg=MUTED)

        def pronto():
            if VIS.get("chave") == ch0:
                lbl_estab.config(text="Prévia estabilizada", fg=TEXT)
                v_ir(VIS["pos"])
        calcular_estab(f0, pronto, ajustes_atuais(), forcar=True)
        if not VIS["tocando"]:
            v_quadro()   # a proporção muda na hora
    PREVIA_AG["id"] = root.after(700, faz)


montar_ajustes_inline()

# ---- COR (seção simples: converte os clipes do projeto) ----
c_cor = V.Card(colD, pad=20)
c_cor.pack(fill="x", pady=(12, 0))
cap_cor = V.caps(c_cor.body, "Cor  ▸", color=DIM)
cap_cor.pack(anchor="w")
COR_UI = {"p": None, "ver": False}
COR_CTL = [("exposicao", "Exposição", -2.0, 2.0, "{:+.1f} stops"),
           ("temperatura", "Balanço de branco", 2500, 10000, "{:.0f} K"),
           ("tint", "Tint", -50, 50, "{:+.0f}"),
           ("contraste", "Contraste", 0.5, 2.0, "{:.2f}"),
           ("altas", "Altas (ombro)", 0.0, 1.0, "{:.2f}"),
           ("fade", "Fade (preto lavado)", 0.0, 1.0, "{:.2f}"),
           ("saturacao", "Saturação", 0.0, 2.0, "{:.2f}"),
           ("look_pct", "Look Fuji Clássico", 0, 100, "{:.0f}%")]


def cor_luts_em_fundo():
    """Refaz (em segundo plano, com pausa de 0,35 s) o LUT de cor do visor. Nunca trava a tela."""
    COR_UI["gen"] = COR_UI.get("gen", 0) + 1
    g = COR_UI["gen"]

    def tarefa():
        time.sleep(0.35)
        if g != COR_UI["gen"] or not COR_UI.get("ativa"):
            return
        import look as LK
        luts = {}
        for nome in ("lut_o4", "lut_gopro"):
            base = P.LUT_DIR / (cfg_get(nome) or ("dlogm_rec709.cube" if nome == "lut_o4" else "gplog_rec709.cube"))
            if base.exists():
                luts[str(base)] = str(LK.assar_lut(base, COR_UI["p"], P.LUT_DIR))
        if g == COR_UI["gen"]:
            COR_UI["luts"] = luts
            root.after(0, lambda: VIS["fontes"] and not VIS["tocando"] and v_quadro())
    threading.Thread(target=tarefa, daemon=True).start()


def montar_cor():
    import look as LK
    salvos = cfg_get("cor_params")
    if not isinstance(salvos, dict):
        salvos = {"look": cfg_get("lut_look") or "", "look_pct": cfg_get("look_pct", 50)}
    COR_UI["p"] = LK.completar(salvos)
    for k in ("bleach", "split", "halation", "bloom", "grao", "vinheta"):  # versão simples: só conversão
        COR_UI["p"][k] = 0.0
    COR_UI["ativa"] = bool(cfg_get("cor_ativa", False))
    # cabeçalho: COR + chave "Exportar com cor"
    cab = tk.Frame(c_cor.body, bg=SURF)
    cab.pack(fill="x", pady=(10, 0), before=None)
    V.label(cab, "Exportar com cor", 12, TEXT).pack(side="left")
    corpo = tk.Frame(c_cor.body, bg=SURF)
    SECOES["cor"] = corpo
    sl = {}

    def salva():
        cfg_set("cor_params", COR_UI["p"])

    def muda(k, u, mn, mx, fmt):
        v = mn + (mx - mn) * u / 100
        if k in ("temperatura", "tint", "look_pct"):
            v = int(round(v))
        COR_UI["p"][k] = v
        if k == "look_pct":
            COR_UI["p"]["look"] = "fuji_classico.cube" if v > 0 else ""
        sl[k][1].config(text=fmt.format(v))
        COR_UI["salvar"] = True
        cor_luts_em_fundo()

    for k, nome, mn, mx, fmt in COR_CTL:
        r = tk.Frame(corpo, bg=SURF)
        r.pack(fill="x", pady=(6, 0))
        V.label(r, nome, 12, TEXT).pack(side="left")
        lb = V.label(r, fmt.format(COR_UI["p"][k]), 12, ACC2, "bold")
        lb.pack(side="right")
        w = V.Slider(corpo, (COR_UI["p"][k] - mn) / (mx - mn) * 100,
                     lambda u, k=k, mn=mn, mx=mx, fmt=fmt: muda(k, u, mn, mx, fmt), width=280, height=22)
        w.pack(fill="x")
        sl[k] = (w, lb, mn, mx, fmt)

    def neutro():
        COR_UI["p"].update(LK.completar({"look": ""}))
        for k, (w, lb, mn, mx, fmt) in sl.items():
            w.set((COR_UI["p"][k] - mn) / (mx - mn) * 100)
            lb.config(text=fmt.format(COR_UI["p"][k]))
        COR_UI["salvar"] = True
        cor_luts_em_fundo()

    def nos_prontos():
        salva()
        nome, pasta = projeto_atual()
        if not pasta or not Path(pasta).is_dir():
            toast("Escolha um projeto com vídeos estabilizados")
            return
        n = len(videos_estabilizados(pasta))
        if not n or not confirmar("Aplicar cor nos vídeos prontos?",
                                  f"{nome}\n\n{n} vídeo(s) ganham um *_COR.mp4 ao lado. Os originais ficam intactos.",
                                  "Aplicar"):
            return
        subprocess.Popen([PY, "-u", str(AQUI / "cor.py"), str(pasta)], cwd=str(AQUI),
                         stdout=subprocess.DEVNULL, stderr=err_log())
        toast("Aplicando cor — o progresso aparece no centro")

    bot = tk.Frame(corpo, bg=SURF)
    bot.pack(fill="x", pady=(14, 0))
    V.Button(bot, "Neutro", neutro, "ghost", size=12, height=32, padx=14).pack(side="left")
    V.Button(bot, "Aplicar nos prontos", nos_prontos, "ghost", size=12, height=32, padx=12).pack(side="right")
    V.label(corpo, "Ligado: cada vídeo estabilizado também sai com cor (*_COR.mp4).", 11, DIM,
            wraplength=280).pack(anchor="w", pady=(10, 0))

    def liga(on):
        COR_UI["ativa"] = on
        cfg_set("cor_ativa", on)
        salva()
        if on:
            abrir_secao("cor")
            cor_luts_em_fundo()
        else:
            abrir_secao("estab")
        if VIS["fontes"] and not VIS["tocando"]:
            v_quadro()
    tg = V.Toggle(cab, COR_UI["ativa"], liga)
    tg.pack(side="right")
    COR_UI["toggle"] = tg
    if COR_UI["ativa"]:
        cor_luts_em_fundo()

    def salvar_periodico():  # grava os ajustes uma vez a cada 2 s se mudaram (não a cada movimento)
        if COR_UI.pop("salvar", False):
            salva()
        root.after(2000, salvar_periodico)
    root.after(2000, salvar_periodico)


def abrir_secao(qual):
    if qual == "cor" and not COR_UI.get("ativa"):
        qual = "estab"
    for nome, cap in (("estab", cap_s), ("cor", cap_cor)):
        f = SECOES.get(nome)
        if not f:
            continue
        aberto = nome == qual
        if aberto and not f.winfo_ismapped():
            f.pack(fill="x", pady=(6, 0))
        elif not aberto and f.winfo_ismapped():
            f.pack_forget()
        txt = "Estabilização" if nome == "estab" else "Cor"
        cap.config(text=" ".join((txt + ("  ▾" if aberto else "  ▸")).upper()), fg=ACC2 if aberto else DIM)


montar_cor()
cap_s.bind("<Button-1>", lambda e: abrir_secao("estab"))
cap_cor.bind("<Button-1>", lambda e: abrir_secao("cor"))

# ---- ações ----
acts = tk.Frame(colD, bg=BG)
acts.pack(fill="x", pady=(12, 0))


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
              "aguardando cópia": DIM, "removendo": ERR, "pausado": WARN, "analisando": ACC1, "aplicando cor": ACC1}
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


COR_CONTROLES = [  # (chave, nome, mínimo, máximo, formato)
    ("exposicao", "Exposição", -2.0, 2.0, "{:+.1f} EV"),
    ("temperatura", "Temperatura da cena", 2500, 10000, "{:.0f} K"),
    ("tint", "Tint (verde ↔ magenta)", -50, 50, "{:+.0f}"),
    ("contraste", "Contraste", 0.5, 2.0, "{:.2f}"),
    ("saturacao", "Saturação", 0.0, 2.0, "{:.2f}"),
    ("fade", "Fade (pretos lavados)", 0.0, 1.0, "{:.0%}"),
    ("bleach", "Bleach bypass", 0.0, 1.0, "{:.0%}"),
    ("split", "Split tone", 0.0, 1.0, "{:.0%}"),
    ("split_cor", "Cor das altas (split)", 0, 360, "{:.0f}°"),
    ("halation", "Halation", 0.0, 1.0, "{:.0%}"),
    ("halation_raio", "Raio da halation", 0.0, 1.0, "{:.0%}"),
    ("bloom", "Bloom", 0.0, 1.0, "{:.0%}"),
    ("grao", "Grão", 0.0, 1.0, "{:.0%}"),
    ("vinheta", "Vinheta", 0.0, 1.0, "{:.0%}"),
    ("look_pct", "Look Fuji Clássico", 0, 100, "{:.0f}%"),
]


def videos_estabilizados(pasta):
    pat = re.compile(r"_stabilized(_\d+)?(_[A-Z0-9]+)?\.mp4$", re.I)
    return sorted(f for f in Path(pasta).iterdir()
                  if pat.search(f.name) and not f.name.startswith(".") and "_COR" not in f.name.upper())


def lut_da_camera(nome):
    if re.match(r"^DJI_", nome, re.I):
        return P.LUT_DIR / (cfg_get("lut_o4") or "dlogm_rec709.cube")
    if re.match(r"^G[XHLP]", nome, re.I) or nome.upper().startswith("GOPR"):
        return P.LUT_DIR / (cfg_get("lut_gopro") or "gplog_rec709.cube")
    return None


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
    """Nome do evento num painel dentro da própria janela (sem janela nova)."""
    res = {"v": None}
    fim_var = tk.IntVar(value=0)
    c = V.Card(root, pad=26, radius=20, width=520, outline=ACC1, bg=BG)
    V.label(c.body, "Novo evento", 19, TEXT, "bold").pack(anchor="w")
    V.label(c.body, f"Cria a pasta em {nome_curto(base_destino())}. Os próximos cartões vão direto para ela, sem perguntar.",
            12, MUTED, wraplength=460).pack(anchor="w", pady=(4, 14))
    box, e = V.entry(c.body, "", 16)
    box.pack(fill="x")
    row = tk.Frame(c.body, bg=SURF)
    row.pack(fill="x", pady=(18, 0))

    def ok(*_):
        nome = re.sub(r'[/:\\*?"<>|]', "-", e.get()).strip()
        if nome:
            res["v"] = nome
            fim_var.set(1)

    V.Button(row, "Cancelar", lambda: fim_var.set(1), "ghost").pack(side="left")
    V.Button(row, "Criar evento", ok, "primary", padx=24).pack(side="right")
    e.bind("<Return>", ok)
    e.bind("<Escape>", lambda ev: fim_var.set(1))
    c.place(relx=0.5, rely=0.38, anchor="center")
    root.tk.call("raise", c._w)   # traz o card para a frente
    c.update_idletasks()
    try:
        c.grab_set()
    except Exception:
        pass
    e.focus_set()
    root.wait_variable(fim_var)
    try:
        c.grab_release()
    except Exception:
        pass
    c.destroy()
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
    if PONTE:
        return mostrar_ponte()
    if NOVA["v"] and not upd.winfo_ismapped():
        lbl_upd.config(text=f"Nova versão {NOVA['v']} disponível   ·   você está na {VERSAO}")
        upd.pack(fill="x", pady=(0, 12), before=body)


# 2.3 = ponte para a 3.0 (app novo): a 2.x não se atualiza sozinha para ela, então mostra onde baixar
PONTE = _v(VERSAO) >= (2, 3)


def _url_v3():
    import platform
    marca = ("Windows-Instalador.exe" if P.IS_WIN else
             "Mac-AppleSilicon.dmg" if platform.machine() == "arm64" else "Mac-Intel.dmg")
    try:
        import urllib.request
        req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                     headers={"User-Agent": "GyroflowAuto"})
        with urllib.request.urlopen(req, timeout=15) as r:
            for a in json.load(r).get("assets") or []:
                if a.get("name", "").endswith(marca):
                    return a["browser_download_url"]
    except Exception:
        pass
    return f"https://github.com/{REPO}/releases/latest"


def mostrar_ponte():
    if not PONTE:
        return
    lbl_upd.config(text="Chegou o Gyroflow Auto 3.0 (app novo).  Baixe e instale: seus eventos e ajustes vêm junto.")
    btn_upd.set_text("Baixar a 3.0")
    if not upd.winfo_ismapped():
        upd.pack(fill="x", pady=(0, 12), before=body)


def ocupado():
    st = status()
    return st.get("estado") in ("renderizando", "copiando", "pausado") or bool(ler_fila())


def atualizar_app():
    if PONTE:
        import webbrowser
        threading.Thread(target=lambda: webbrowser.open(_url_v3()), daemon=True).start()
        toast("Abrindo o download da 3.0 no navegador…")
        return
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
                if (src / "tkdnd").is_dir():
                    shutil.copytree(src / "tkdnd", AQUI / "tkdnd", dirs_exist_ok=True)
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
acts.columnconfigure(0, weight=1)
acts.columnconfigure(1, weight=1)
V.Button(acts, "Refazer cartão plugado", refazer, "primary", bg=BG, width=320).grid(row=0, column=0, columnspan=2, sticky="w")
_linha2 = tk.Frame(acts, bg=BG)
_linha2.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
V.Button(_linha2, "Estabilizar pasta…", refazer_pasta, "ghost", bg=BG, width=200, size=12).pack(side="left")
btn_fila = V.Button(_linha2, "", None, "ghost", bg=BG, width=1, size=1)   # (a fila agora fica na lista de vídeos)
V.Button(_linha2, "Log completo", ver_log, "ghost", bg=BG, width=112, size=12).pack(side="right")
lbl_toast = V.label(wrap, "", 12, OK, bg=BG)
lbl_toast.pack(anchor="e", pady=(6, 0))
lbl_fila.bind("<Button-1>", lambda e: None)


def toast(msg):
    lbl_toast.config(text="✓  " + msg)
    root.after(4500, lambda: lbl_toast.config(text="") if lbl_toast.cget("text").endswith(msg) else None)


rod = V.label(wrap, "", 11, DIM, bg=BG)
rod.pack(side="bottom", anchor="w", pady=(12, 0))

# ---- VISOR (centro) e VÍDEOS DO PROJETO (esquerda) ----
VW, VH = 608, 342
VIS = {"fontes": [], "item": None, "nome": "", "dur": 1.0, "pos": 0.0, "in": 0.0, "out": 1.0, "proc": None,
       "tocando": False, "gen": 0, "img": None, "modo": "estab", "par": None, "auto": None, "chave": None}
visor = V.Card(colC, pad=16, radius=18)
if MODO["m"] == "com prévia":
    visor.pack(fill="x", before=hero)
vb = visor.body
vcab = tk.Frame(vb, bg=SURF)
vcab.pack(fill="x")
lbl_vnome = V.label(vcab, "Nenhum vídeo selecionado", 14, TEXT, "bold")
lbl_vnome.pack(side="left")


def nome_visor(txt=None):
    """Nome do vídeo no topo do visor: encurta com … quando não cabe (telas menores)."""
    if txt is not None:
        VIS["nome_cheio"] = txt
    t = VIS.get("nome_cheio") or lbl_vnome.cget("text")
    livre = vcab.winfo_width() - sum(w.winfo_reqwidth() + px(12) for w in (estab_box, btn_vestab)
                                     if w.winfo_manager()) - px(28)
    f = V.font(14, "bold")
    if vcab.winfo_width() > 50 and f.measure(t) > livre:
        while len(t) > 4 and f.measure(t + "…") > livre:
            t = t[:-1]
        t += "…"
    lbl_vnome.config(text=t)


vcab.bind("<Configure>", lambda e: nome_visor())
lbl_vtag = V.label(vcab, "", 11, ACC2)
lbl_vtag.pack(side="left", padx=(10, 0))
def estabilizar_do_visor():
    ch = VIS.get("chave") or ""
    arq = ch[5:] if ch.startswith("pend:") else (ch[6:] if ch.startswith("solto:") else None)
    if not arq:
        return
    f = Path(arq)
    pedido = {"pasta": str(f.parent), "so": [f.name]}
    if corte_ligado() and VIS.get("dur_ok") and (VIS["in"] > 500 or VIS["out"] < VIS["dur"] - 500):
        pedido["cortes"] = {f.name: [round(VIS["in"]), round(VIS["out"])]}   # estabiliza só o trecho marcado
    if ch.startswith("pend:"):
        gravar_pendentes([x for x in ler_pendentes() if x != arq])
    ENTREGA["fila"].append(pedido)
    entregar_proximo()
    btn_vestab.pack_forget()
    VL["sig"] = None
    toast("Estabilizando " + f.name + (" (só o trecho marcado)" if pedido.get("cortes") else ""))


btn_vestab = V.Button(vcab, "▶  Estabilizar este", estabilizar_do_visor, "primary", size=11, height=28, padx=12)

estab_box = tk.Frame(vcab, bg=SURF)   # chave "Prévia estabilizada" (só para vídeo ainda não estabilizado)


def _troca_estab(on):
    ESTAB["ligada"] = on
    if VIS["fontes"]:
        v_ir(VIS["pos"])


tg_estab = V.Toggle(estab_box, True, _troca_estab)
tg_estab.pack(side="right")
lbl_estab = V.label(estab_box, "Prévia estabilizada", 11, TEXT)
lbl_estab.pack(side="right", padx=(0, 6))
seg_modo = V.Segmented(vcab, ["estabilizado", "original"], "estabilizado", lambda v: visor_modo(v),
                       seg_w=96, height=28, suffix="")
VIS["vazio"] = tk.PhotoImage(width=VW, height=VH)
tela_v = tk.Label(vb, bg="#05070B", image=VIS["vazio"], text="Escolha um vídeo na lista ao lado",
                  compound="center", fg=DIM, font=V.font(13), bd=0)
tela_v.pack(pady=(10, 0))
lin_v = tk.Canvas(vb, width=VW, height=46, bg=SURF, highlightthickness=0)
lin_v.pack(pady=(8, 0))
vctl = tk.Frame(vb, bg=SURF)
vctl.pack(fill="x", pady=(8, 0))
lbl_vtempo = V.label(vctl, "", 12, MUTED, mono=True)
vcorte = tk.Frame(vb, bg=SURF)  # linha própria: marcar início/fim (aparece com a opção ligada)


def v_x(ms):
    return 10 + (VW - 20) * max(0.0, min(1.0, ms / max(1.0, VIS["dur"])))


def v_ms(x):
    return max(0.0, min(VIS["dur"], (x - 10) / max(1, VW - 20) * VIS["dur"]))


def v_anima():
    """Desliza as alças de início/fim até a posição marcada (animação curta, ~150 ms)."""
    mexeu = False
    for k in ("in", "out"):
        alvo, atual = VIS[k], VIS.get(k + "_d", VIS[k])
        if abs(alvo - atual) > VIS["dur"] * 0.002:
            VIS[k + "_d"] = atual + (alvo - atual) * 0.35
            mexeu = True
        else:
            VIS[k + "_d"] = alvo
    v_desenha()
    if mexeu:
        VIS["anim"] = root.after(16, v_anima)
    else:
        VIS["anim"] = None


def v_animar():
    if not VIS.get("anim"):
        VIS["anim"] = root.after(16, v_anima)


def v_desenha():
    c = lin_v
    c.delete("all")
    y0, y1 = 16, 32
    c.create_rectangle(10, y0, VW - 10, y1, fill=SURF2, outline=LINE)
    if not VIS["fontes"]:
        return
    if not VIS.get("dur_ok"):  # ainda medindo a duração: trilho "carregando"
        c.create_text(VW / 2, 24, text="carregando…", fill=DIM, font=V.font(10))
        return
    if corte_ligado():
        a, b = v_x(VIS.get("in_d", VIS["in"])), v_x(VIS.get("out_d", VIS["out"]))
        if VIS["auto"]:   # sugestão automática (fina, embaixo)
            c.create_rectangle(v_x(VIS["auto"]["in_ms"]), y1 + 3, v_x(VIS["auto"]["out_ms"]), y1 + 5, fill=ACC2, outline="")
        c.create_rectangle(a, y0, b, y1, fill=ACC1, outline="")             # trecho que fica
        c.create_rectangle(10, y0, a, y1, fill=mix_cor(SURF2, BG), outline="")  # fora do corte, escurecido
        c.create_rectangle(b, y0, VW - 10, y1, fill=mix_cor(SURF2, BG), outline="")
        for x, txt in ((a, "I"), (b, "O")):                                     # alças arrastáveis
            V.rrect(c, x - 6, y0 - 9, x + 6, y1 + 3, 4, fill=TEXT, outline="")
            c.create_text(x, y0 - 3, text=txt, fill=BG, font=V.font(8, "bold"))
    x = v_x(VIS["pos"])
    c.create_line(x, 6, x, 44, fill=WARN, width=2)
    c.create_polygon(x - 5, 4, x + 5, 4, x, 10, fill=WARN, outline="")
    lbl_vtempo.config(text=f"{mmss(VIS['pos'])} / {mmss(VIS['dur'])}")
    if corte_ligado():
        lbl_corte.config(text=f"{mmss(VIS['in'])} → {mmss(VIS['out'])}  ({mmss(VIS['out'] - VIS['in'])})")


def mix_cor(a, b):
    return V.mix(a, b, 0.6)


# ---- reprodutor próprio: proxy leve (gerado uma vez, em segundo plano) + relógio que não engasga ----
PROXY_DIR = P.APP_DIR / "proxies"
PROXY_W = 960
HW = ["-hwaccel", "videotoolbox"] if P.IS_MAC else ["-hwaccel", "auto"]
PROXY_JOBS = {}


def _proxy_path(fontes):
    import hashlib
    try:
        chave = "|".join(f"{a}:{Path(a).stat().st_size}:{Path(a).stat().st_mtime}" for a in fontes)
    except OSError:
        return None
    return PROXY_DIR / (hashlib.md5(chave.encode()).hexdigest()[:16] + ".mp4")


def _entrada_de(fontes):
    if len(fontes) > 1:
        lista = P.APP_DIR / f"visor_{abs(hash(tuple(fontes)))}.txt"
        lista.write_text("".join(f"file '{a}'\n" for a in fontes), encoding="utf-8")
        return ["-f", "concat", "-safe", "0", "-i", str(lista)]
    return ["-i", str(fontes[0])]


def gerar_proxy(fontes, ao_terminar=None):
    """Cópia leve (960 px, H.264, 30 qps, sem áudio) só para assistir. Rápida e uma vez por vídeo."""
    alvo = _proxy_path(fontes)
    if not alvo or alvo.exists() or str(alvo) in PROXY_JOBS:
        return alvo
    PROXY_DIR.mkdir(parents=True, exist_ok=True)
    tmp = alvo.with_suffix(".part.mp4")
    enc = (["-c:v", "h264_videotoolbox", "-b:v", "6M"] if P.IS_MAC else
           ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "23"])

    def tarefa():
        try:
            r = subprocess.run([P.tool("ffmpeg"), "-v", "error", "-y", *HW, *_entrada_de(fontes),
                                "-vf", f"scale={PROXY_W}:-2:flags=fast_bilinear,fps=30,format=yuv420p",
                                "-an", *enc, "-g", "15", "-movflags", "+faststart", str(tmp)],
                               capture_output=True, timeout=3600)
            if r.returncode == 0 and tmp.exists():
                os.replace(tmp, alvo)
                limpar_proxies()
            else:
                tmp.unlink(missing_ok=True)
        except Exception:
            tmp.unlink(missing_ok=True)
        PROXY_JOBS.pop(str(alvo), None)
        if ao_terminar:
            root.after(0, ao_terminar)
    PROXY_JOBS[str(alvo)] = True
    threading.Thread(target=tarefa, daemon=True).start()
    return alvo


def limpar_proxies(manter=60):
    try:
        velhos = sorted(PROXY_DIR.glob("*.mp4"), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in velhos[manter:]:
            if not f.name.endswith(".part.mp4"):
                f.unlink(missing_ok=True)
        for f in PROXY_DIR.glob("*.part.mp4"):   # restos de prévia interrompida
            if time.time() - f.stat().st_mtime > 1800:
                f.unlink(missing_ok=True)
    except Exception:
        pass


# ---- prévia estabilizada ao vivo (como a tela do Gyroflow, sem exportar) ----
# O Gyroflow calcula a correção de cada quadro (rápido, sem renderizar) com os ajustes atuais; o visor aplica
# essa rotação quadro a quadro (lente olho de peixe -> plana) com o filtro v360 do ffmpeg.
# Eixos e lente medidos com fluxo óptico contra o export do Gyroflow (tira ~3/4 do tremido na prévia).
ESTAB = {"ligada": True, "dados": {}, "calc": set(), "lente": {}}


AREA_PREVIA = P.GYRO_DATA / "GyroflowAuto_previa"
GF_LINKS = {}


def _no_gyroflow(f):
    """O vídeo dentro da pasta do Gyroflow (o da App Store só lê lá): link no mesmo disco, senão cópia.
    Fica enquanto o vídeo está no visor (a prévia do Gyroflow usa de novo)."""
    f = Path(f)
    if not P.IS_MAC or str(f).startswith(str(P.GYRO_DATA)):
        return f
    AREA_PREVIA.mkdir(parents=True, exist_ok=True)
    t = AREA_PREVIA / f.name
    if not t.exists():
        try:
            os.link(f, t)
        except OSError:
            shutil.copy2(f, t)
    GF_LINKS[str(f)] = t
    return t


def _soltar_links(manter=None):
    """Apaga os links/cópias de vídeos que saíram do visor."""
    for k, t in list(GF_LINKS.items()):
        if k != manter:
            GF_LINKS.pop(k, None)
            try:
                Path(t).unlink(missing_ok=True)
            except OSError:
                pass


def _limpar_area_previa():
    try:
        for t in AREA_PREVIA.iterdir():
            if t.is_dir() and t.name.startswith("seq_"):
                shutil.rmtree(t, ignore_errors=True)
            elif t.suffix.lower() in (".mp4", ".mov", ".json", ".gyroflow", ".tmp", ".png"):
                t.unlink(missing_ok=True)
    except OSError:
        pass


threading.Thread(target=_limpar_area_previa, daemon=True).start()   # restos de uma sessão anterior


def gyro_sequencia(f, ini_ms, aj, pasta):
    """Começa o render do próprio Gyroflow a partir de ini_ms, em imagens pequenas (960 px) gravadas uma a uma,
    para o visor tocar enquanto ele ainda está renderizando. É a estabilização final de verdade."""
    import gyroflow_auto as GA
    cfg = GA.load_json(GA.CONFIG_FILE, GA.DEFAULT_CONFIG)
    cfg.update(aj)
    src = _no_gyroflow(f)
    info = GA.probe(src)
    fim = min(info.get("duration", 0) * 1000 or ini_ms + 180000, ini_ms + 180000)
    preset, _ = GA.build_preset(cfg, info, pasta, "pv_%05d.png", src, trim=(ini_ms, fim))
    p = json.loads(preset)
    o = p["output"]
    ow, oh = o.get("output_width") or 1920, o.get("output_height") or 1080
    k = int(os.environ.get("GFA_PV_LADO", "640")) / max(ow, oh)
    o.update(output_width=int(ow * k) // 2 * 2, output_height=int(oh * k) // 2 * 2, codec="PNG Sequence",
             audio=False, interpolation="Bilinear")
    for x in ("encoder_options", "bitrate", "pixel_format", "codec_options"):
        o.pop(x, None)
    stb = p.setdefault("stabilization", {})
    sp = [x for x in (stb.get("smoothing_params") or []) if x.get("name") != "trim_range_only"]
    stb["smoothing_params"] = sp + [{"name": "trim_range_only", "value": 0.0}]   # suaviza olhando o vídeo todo
    return subprocess.Popen([P.find_gyroflow(cfg), str(src), "--preset", json.dumps(p), "-f"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def calcular_estab(fonte, ao_terminar, ajustes=None, forcar=False):
    """Pede ao Gyroflow a correção de giro de cada quadro (≈ 1–4 s) e guarda [(t, yaw, pitch, roll)]."""
    import hashlib
    f = Path(fonte)
    try:
        aj = ajustes or ajustes_atuais()
        sig = {k: aj.get(k) for k in ("suavidade_pct", "corte_vel", "corte_estatico", "correcao_lente", "horizonte")}
        chave = hashlib.md5(f"{f}:{f.stat().st_size}:{f.stat().st_mtime}:{json.dumps(sig, sort_keys=True)}"
                            .encode()).hexdigest()[:16]
    except OSError:
        return
    cache = PROXY_DIR / f"giro2_{chave}.json"
    chave_l = hashlib.md5(f"{f}:{f.stat().st_size}:{f.stat().st_mtime}".encode()).hexdigest()[:16]
    cache_l = PROXY_DIR / f"lente_{chave_l}.json"
    if cache.exists() and cache_l.exists():
        try:
            ESTAB["dados"][str(f)] = [tuple(x) for x in json.loads(cache.read_text())]
            ESTAB["lente"][str(f)] = json.loads(cache_l.read_text()).get("lente")
            root.after(0, ao_terminar)
            return
        except Exception:
            pass
    if str(f) in ESTAB["calc"] and not forcar:
        return
    ESTAB["calc"].add(str(f))
    ESTAB["ultimo"] = chave

    def tarefa():
        import gyroflow_auto as GA
        temp = None
        try:
            cfg = GA.load_json(GA.CONFIG_FILE, GA.DEFAULT_CONFIG)
            cfg.update(sig)   # os ajustes que estão na tela agora
            gy = P.find_gyroflow(cfg)
            area = P.GYRO_DATA / "GyroflowAuto_previa"
            area.mkdir(parents=True, exist_ok=True)
            src = _no_gyroflow(f)
            info = GA.probe(src)
            preset, _params = GA.build_preset(cfg, info, area, "x.mp4", src)
            saida = area / f"meta_{chave}.json"
            campos = ("{ 'original': { 'gyroscope': false, 'accelerometer': false, 'quaternion': true, "
                      "'euler_angles': false }, 'stabilized': { 'quaternion': true, 'euler_angles': false }, "
                      "'zooming': { 'minimal_fovs': false, 'fovs': true, 'focal_length': false } }")
            if not cache_l.exists():   # perfil da lente (o mesmo que o Gyroflow usa na exportação): uma vez por vídeo
                proj = area / "x.gyroflow"
                proj.unlink(missing_ok=True)
                subprocess.run([gy, str(src), "--preset", preset, "--export-project", "1"], capture_output=True, timeout=300)
                lente = PV.lente_do_projeto(PV.carregar_projeto(proj))
                proj.unlink(missing_ok=True)
                PROXY_DIR.mkdir(parents=True, exist_ok=True)
                cache_l.write_text(json.dumps({"lente": lente}))
            lente = json.loads(cache_l.read_text()).get("lente")
            ESTAB["lente"][str(f)] = lente
            if lente:   # mapa da lente pronto antes de mostrar (fica guardado)
                pw, ph = _tam_previa(lente["w"], lente["h"])
                PV.mapas_lente(lente, pw, ph, P.LUT_DIR)
            subprocess.run([gy, str(src), "--preset", preset, "--export-metadata", f"3:{saida}",
                            "--export-metadata-fields", campos], capture_output=True, timeout=300)
            d = sorted(json.loads(saida.read_text(encoding="utf-8")), key=lambda x: x["frame"])
            saida.unlink(missing_ok=True)
            pts = PV.pontos_do_metadata(d)
            if pts:
                PROXY_DIR.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps(pts))
                if ESTAB.get("ultimo") == chave:   # só vale o pedido mais recente
                    ESTAB["dados"][str(f)] = pts
        except Exception as e:
            print("prévia estabilizada:", e, file=sys.stderr)
        finally:
            ESTAB["calc"].discard(str(f))
        root.after(0, ao_terminar)
    threading.Thread(target=tarefa, daemon=True).start()


def _estab_ativa():
    if not ESTAB["ligada"] or not VIS["fontes"] or len(VIS["fontes"]) != 1:
        return None
    if VIS.get("par") and VIS["par"][0] and str(VIS["par"][0]) == VIS["fontes"][0]:
        return None   # já é o estabilizado de verdade
    return ESTAB["dados"].get(VIS["fontes"][0])


def _angulo_em(pts, ms):
    import bisect
    i = bisect.bisect_left(pts, (ms,))
    i = min(max(i, 0), len(pts) - 1)
    return pts[i][1:]


def _tam_previa(sw, sh):
    """Tamanho em que a prévia entra no filtro (o mesmo do proxy)."""
    return PROXY_W, int(round(PROXY_W * sh / sw / 2)) * 2


def filtro_estab(inicio_ms, tocar, antes=""):
    """Prévia estabilizada: perfil da lente + giro + zoom do Gyroflow, na proporção escolhida (sem cortar)."""
    pts = _estab_ativa()
    if not pts:
        return ""
    import math
    f0 = VIS["fontes"][0]
    lente = ESTAB["lente"].get(f0)
    sw, sh = VIS.get("tam") or ((lente["w"], lente["h"]) if lente else (4, 3))
    prop = ajustes_atuais().get("proporcao") or "original"
    ow, oh = sw, sh
    if prop != "original":
        a_, b_ = (float(x) for x in prop.split(":"))
        if sw / sh > a_ / b_:
            ow = sh * a_ / b_
        else:
            oh = sw * b_ / a_
    asp = ow / oh
    if asp >= VW / VH:
        w, h = VW, int(VW / asp)
    else:
        w, h = int(VH * asp), VH
    w, h = w // 2 * 2, h // 2 * 2
    mapas, esc = None, None
    if lente:
        esc = _tam_previa(sw, sh)
        try:
            mapas = PV.mapas_lente(lente, esc[0], esc[1], P.LUT_DIR)
        except Exception:
            mapas = None
    if not mapas:   # sem perfil de lente: olho de peixe genérico
        lente = {"fx": sw / 2 / math.tan(math.radians(54))}
    return PV.filtro(pts, lente, mapas, inicio_ms, w, h, ow, oh, tocar, P.LUT_DIR / "visor_giro.txt",
                     pad=(VW, VH), escala=esc, antes=antes)


def v_entrada():
    px = VIS.get("proxy")
    if px and Path(px).exists():
        return ["-i", str(px)]
    return _entrada_de(VIS["fontes"])


def v_filtro(tocar=False, inicio=None, antes=""):
    est = filtro_estab(VIS["pos"] if inicio is None else inicio, tocar, antes)
    vf = (est + ",format=rgb24") if est else ((antes + "," if antes else "") + f"scale={VW}:{VH}:force_original_aspect_ratio=decrease:flags=bilinear,"
                                               f"pad={VW}:{VH}:(ow-iw)/2:(oh-ih)/2,format=rgb24")
    return vf + _lut_visor()


def _lut_visor():
    vf = ""
    lut = lut_da_camera(Path(VIS["fontes"][0]).name)
    pronto = COR_UI.get("luts", {}).get(str(lut)) if COR_UI.get("ativa") else None
    if pronto and Path(pronto).exists():
        lut = Path(pronto)   # LUT da cor (mesma conta da exportação), feito em segundo plano
    if lut and lut.exists():  # Log -> Rec709 no quadro já pequeno (leve)
        vf += f",lut3d=file={lut.name}"
    return vf


def _hw():
    px = VIS.get("proxy")
    return [] if px and Path(px).exists() else HW   # o proxy H.264 pequeno decodifica rápido sem GPU


def v_mostra(dados):
    try:
        if VIS.get("img") is not None and VIS["img"].width() == VW and VIS["img"].height() == VH:
            VIS["img"].configure(data=dados, format="ppm")   # reaproveita a mesma imagem
        else:
            VIS["img"] = tk.PhotoImage(data=dados, format="ppm")
        tela_v.config(image=VIS["img"], text="")
    except Exception:
        pass


def v_para():
    VIS["tocando"] = False
    VIS["gen"] += 1
    gp = (VIS.get("gf_reg") or {}).pop("proc", None)
    if gp is not None and gp.poll() is None:
        try:
            gp.kill()
        except Exception:
            pass
    pasta = VIS.pop("gf_pasta", None)
    if pasta:
        threading.Thread(target=lambda: (time.sleep(0.5), shutil.rmtree(pasta, ignore_errors=True)), daemon=True).start()
    p = VIS["proc"]
    VIS["proc"] = None
    if p and p.poll() is None:
        try:
            p.kill()
        except Exception:
            pass
    btn_vplay.set_text("▶  Tocar")


def v_quadro(ao_fim=None):
    if not VIS["fontes"]:
        if ao_fim:
            ao_fim()
        return
    g, ms = VIS["gen"], VIS["pos"]
    vf = v_filtro(inicio=ms)

    def tarefa():
        try:
            r = subprocess.run([P.tool("ffmpeg"), "-v", "error", *_hw(), "-ss", f"{ms / 1000:.3f}", *v_entrada(),
                                "-frames:v", "1", "-vf", vf, "-f", "image2pipe", "-vcodec", "ppm", "-"],
                               capture_output=True, timeout=30, cwd=str(P.LUT_DIR))
            if r.stdout and g == VIS["gen"]:
                root.after(0, lambda: v_mostra(r.stdout))
        except Exception:
            pass
        if ao_fim:
            root.after(0, ao_fim)
    threading.Thread(target=tarefa, daemon=True).start()


def v_tocar():
    if not VIS["fontes"]:
        return
    if VIS["tocando"]:
        v_para()
        v_quadro()
        return
    if _estab_ativa():
        return v_tocar_gyro()
    v_para()
    VIS["tocando"] = True
    g, fps = VIS["gen"], 30
    btn_vplay.set_text("❚❚  Pausar")
    p = subprocess.Popen([P.tool("ffmpeg"), "-v", "error", *_hw(), "-ss", f"{VIS['pos'] / 1000:.3f}", *v_entrada(),
                          "-vf", v_filtro(True, VIS["pos"], f"fps={fps}"), "-f", "image2pipe", "-vcodec", "ppm", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=str(P.LUT_DIR), bufsize=0)
    VIS["proc"] = p
    import collections
    quadros = collections.deque()
    tam = VW * VH * 3
    cab = b"P6\n%d %d\n255\n" % (VW, VH)
    fim = {"v": False}

    def le():
        ler = p.stdout.read
        while VIS["gen"] == g:
            h = ler(len(cab))
            px = ler(tam) if len(h) == len(cab) else b""
            while px and len(px) < tam:        # leitura em pedaços
                mais = ler(tam - len(px))
                if not mais:
                    break
                px += mais
            if len(px) < tam:
                break
            while len(quadros) > 45 and VIS["gen"] == g:
                time.sleep(0.005)
            quadros.append(h + px)
        fim["v"] = True
    threading.Thread(target=le, daemon=True).start()
    rel = {"t0": None, "pos0": VIS["pos"], "n": 0}

    def passo():
        if VIS["gen"] != g:
            return
        agora = time.perf_counter()
        if quadros:
            if rel["t0"] is None:           # o relógio começa no 1º quadro pronto
                rel["t0"] = agora
            devido = int((agora - rel["t0"]) * fps)   # quantos quadros já deviam ter passado
            while len(quadros) > 1 and rel["n"] < devido:   # atrasou: pula quadros em vez de engasgar
                quadros.popleft()
                rel["n"] += 1
            v_mostra(quadros.popleft())
            rel["n"] += 1
            VIS["pos"] = min(VIS["dur"], rel["pos0"] + rel["n"] * 1000 / fps)
            if rel["n"] % 3 == 0:
                v_desenha()
            prox = rel["t0"] + rel["n"] / fps
            root.after(max(1, int((prox - time.perf_counter()) * 1000)), passo)
        elif fim["v"]:
            v_para()
        else:
            root.after(5, passo)
    passo()


def v_tocar_gyro():
    """Tocar com a prévia estabilizada: o próprio Gyroflow renderiza a partir da agulha (imagens pequenas,
    uma a uma) e o visor toca enquanto ele renderiza — igual ao vídeo final, sem tremidas."""
    import collections
    v_para()
    VIS["tocando"] = True
    g = VIS["gen"]
    btn_vplay.set_text("❚❚  Pausar")
    f0, aj, ini = VIS["fontes"][0], ajustes_atuais(), VIS["pos"]
    pts = _estab_ativa()
    dt = (pts[-1][0] - pts[0][0]) / max(1, len(pts) - 1) if pts and len(pts) > 1 else 1000 / 30   # ms por quadro
    pular = max(1, round((1000 / dt) / 30))   # 60 qps -> mostra 1 de cada 2
    fps = (1000 / dt) / pular
    pasta = AREA_PREVIA / f"seq_{os.getpid()}_{g}"
    shutil.rmtree(pasta, ignore_errors=True)
    pasta.mkdir(parents=True, exist_ok=True)
    VIS["gf_pasta"] = pasta
    reg = VIS.setdefault("gf_reg", {})
    est = {"fim": False}
    quadros = collections.deque()
    tam = VW * VH * 3
    cab = b"P6\n%d %d\n255\n" % (VW, VH)
    vf = (f"scale={VW}:{VH}:force_original_aspect_ratio=decrease:flags=bilinear,"
          f"pad={VW}:{VH}:(ow-iw)/2:(oh-ih)/2,format=rgb24" + _lut_visor())
    ff = subprocess.Popen([P.tool("ffmpeg"), "-v", "error", "-f", "image2pipe", "-c:v", "png", "-framerate", f"{fps:.3f}",
                           "-i", "-", "-vf", vf, "-f", "image2pipe", "-vcodec", "ppm", "-"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          cwd=str(P.LUT_DIR), bufsize=0)
    VIS["proc"] = ff

    def alimenta():   # passa as imagens do Gyroflow para o ffmpeg, na ordem, e apaga as já usadas
        try:
            gp = gyro_sequencia(f0, ini, aj, pasta)
        except Exception as e:
            print("prévia Gyroflow:", e, file=sys.stderr)
            gp = None
        reg["proc"] = gp
        if VIS["gen"] != g and gp:
            gp.kill()
        i, parado = 1, False
        try:
            while gp and VIS["gen"] == g:
                a = pasta / f"pv_{i:05d}.png"
                vivo = gp.poll() is None
                if not a.exists():
                    if not vivo:
                        break
                    time.sleep(0.01)
                    continue
                if vivo and not (pasta / f"pv_{i + 2:05d}.png").exists():
                    time.sleep(0.01)   # espera a imagem terminar de ser gravada
                    continue
                if (i - 1) % pular == 0:
                    ff.stdin.write(a.read_bytes())
                if DEPURA and i % 30 == 0:
                    print(f"[giro] {time.perf_counter():.2f} i={i} parado={parado} fila={len(quadros)}", file=sys.stderr, flush=True)
                a.unlink(missing_ok=True)
                i += 1
                adiante = (pasta / f"pv_{i + 240:05d}.png").exists()   # não deixa juntar imagens demais no disco
                if vivo and adiante and not parado:
                    P.suspend(gp, True)
                    parado = True
                elif parado and not (pasta / f"pv_{i + 120:05d}.png").exists():
                    P.suspend(gp, False)
                    parado = False
        except Exception:
            pass
        finally:
            if parado and gp:
                P.suspend(gp, False)
            try:
                ff.stdin.close()
            except Exception:
                pass

    def le():
        ler, n = ff.stdout.read, 0
        while VIS["gen"] == g:
            h = ler(len(cab))
            px_ = ler(tam) if len(h) == len(cab) else b""
            while px_ and len(px_) < tam:
                mais = ler(tam - len(px_))
                if not mais:
                    break
                px_ += mais
            if len(px_) < tam:
                break
            while len(quadros) > 45 and VIS["gen"] == g:
                time.sleep(0.005)
            quadros.append((ini + n * pular * dt, h + px_))
            n += 1
        est["fim"] = True
    threading.Thread(target=alimenta, daemon=True).start()
    threading.Thread(target=le, daemon=True).start()
    rel = {"t0": None, "n": 0}

    def passo():
        if VIS["gen"] != g:
            return
        agora = time.perf_counter()
        if quadros and (rel["t0"] is not None or len(quadros) >= 8 or est["fim"]):   # junta um pouquinho antes de tocar
            if rel["t0"] is None:
                rel["t0"], rel["n"] = agora, 0
                lbl_estab.config(text="Prévia do Gyroflow", fg=TEXT)
            devido = int((agora - rel["t0"]) * fps)
            while len(quadros) > 1 and rel["n"] < devido:
                quadros.popleft()
                rel["n"] += 1
            pos, d = quadros.popleft()
            rel["n"] += 1
            v_mostra(d)
            VIS["pos"] = min(VIS["dur"], pos)
            if rel["n"] % 3 == 0:
                v_desenha()
            prox = rel["t0"] + rel["n"] / fps
            root.after(max(1, int((prox - time.perf_counter()) * 1000)), passo)
        elif est["fim"] and not quadros:
            v_para()
            lbl_estab.config(text="Prévia estabilizada", fg=TEXT)
        else:
            if rel["t0"] is not None:
                rel["t0"] = None   # esperando o Gyroflow: o relógio para
            lbl_estab.config(text="preparando prévia do Gyroflow…", fg=MUTED)
            root.after(30, passo)
    passo()


def v_ir(ms):
    VIS["pos"] = max(0.0, min(VIS["dur"], ms))
    tocando = VIS["tocando"]
    v_para()
    v_desenha()
    v_tocar() if tocando else v_quadro()


ARR = {"modo": None}


def v_aperta(e):
    if not VIS["fontes"] or not VIS.get("dur_ok"):
        return
    ARR["modo"] = "pos"
    if corte_ligado():
        da, db = abs(e.x - v_x(VIS["in"])), abs(e.x - v_x(VIS["out"]))
        if min(da, db) <= 10:
            ARR["modo"] = "in" if da <= db else "out"
    if ARR["modo"] == "pos":
        v_para()
    v_arrasta(e)


def v_arrasta(e):
    m = ARR["modo"]
    if not m:
        return
    ms = v_ms(e.x)
    if m == "in":
        VIS["in"] = VIS["in_d"] = min(ms, VIS["out"] - 1000)
        VIS["pos"] = VIS["in"]
    elif m == "out":
        VIS["out"] = VIS["out_d"] = max(ms, VIS["in"] + 1000)
        VIS["pos"] = VIS["out"]
    else:
        VIS["pos"] = ms
    v_desenha()
    v_espiar()


def v_espiar():
    """Arrastando a agulha: mostra o quadro de onde ela está (um de cada vez, sempre o mais recente)."""
    if VIS.get("espiando"):
        VIS["espiar_de_novo"] = True
        return
    VIS["espiando"] = True
    VIS["espiar_de_novo"] = False

    def fim():
        VIS["espiando"] = False
        if VIS.get("espiar_de_novo") and ARR["modo"]:
            v_espiar()
    v_quadro(fim)


def v_solta(e):
    if ARR["modo"]:
        alca = ARR["modo"] in ("in", "out")
        ARR["modo"] = None
        if alca:
            guardar_marcas_auto()
        v_ir(VIS["pos"])


lin_v.bind("<ButtonPress-1>", v_aperta)
lin_v.bind("<B1-Motion>", v_arrasta)
lin_v.bind("<ButtonRelease-1>", v_solta)


def visor_carregar(fontes, nome, item=None, par=None, chave=None):
    """Mostra um vídeo no visor. item = vídeo da fila (permite marcar o corte). par = (estabilizado, original)."""
    VIS["pedido"] = (fontes, nome, item, par, chave)
    if MODO["m"] != "com prévia":
        return   # modo Automático: sem visor, não gasta nada
    v_para()
    _soltar_links(str(fontes[0]) if fontes and len(fontes) == 1 else None)
    VIS["tam"] = None
    if (chave or "").startswith(("pend:", "solto:")):
        btn_vestab.pack(side="right")
        root.after(20, nome_visor)
    else:
        btn_vestab.pack_forget()
    fontes = [str(f) for f in fontes if Path(f).exists()]
    VIS.update(fontes=fontes, item=item, nome=nome, par=par, chave=chave, pos=0.0,
               auto=(item or {}).get("corte_auto"), modo="estab")
    if not fontes:
        tela_v.config(image=VIS["vazio"], text="O vídeo ainda não foi copiado")
        nome_visor(nome)
        return
    chave_ini = chave
    VIS["dur"] = 1000.0
    VIS["dur_ok"] = False
    v_desenha()
    nome_visor(nome)
    tela_v.config(image=VIS["vazio"], text="carregando…")

    def mede():
        try:
            r = subprocess.run([P.tool("ffprobe"), "-v", "error", "-select_streams", "v:0", "-show_entries",
                                "stream=width,height", "-of", "csv=p=0", fontes[0]], capture_output=True, text=True, timeout=30)
            w_, h_ = (int(x) for x in r.stdout.strip().split(",")[:2])
            if VIS.get("chave") == chave_ini:
                VIS["tam"] = (w_, h_)
        except Exception:
            pass
        d = sum(_duracao(f) for f in fontes) or 1000.0
        root.after(0, lambda: VIS.get("chave") == chave_ini and _visor_pronto(d))
    threading.Thread(target=mede, daemon=True).start()


def corte_ligado():
    return bool(cfg_get("cortar_parado", True))


def _visor_pronto(dur):
    item, par, nome = VIS["item"], VIS["par"], VIS["nome"]
    VIS["dur"] = dur
    VIS["dur_ok"] = True
    bruto = len(VIS["fontes"]) == 1 and not (par and par[0] and str(par[0]) == VIS["fontes"][0])
    if bruto:
        estab_box.pack(side="right", padx=(0, 10))
        root.after(20, nome_visor)
        f0, ch0 = VIS["fontes"][0], VIS.get("chave")
        if f0 not in ESTAB["dados"]:
            lbl_estab.config(text="calculando giro…", fg=MUTED)

        def giro_pronto():
            if VIS.get("chave") == ch0:
                ok = f0 in ESTAB["dados"]
                lbl_estab.config(text="Prévia estabilizada" if ok else "prévia indisponível", fg=TEXT if ok else DIM)
                if ok and not VIS["tocando"]:
                    v_quadro()
        if f0 in ESTAB["dados"]:
            lbl_estab.config(text="Prévia estabilizada", fg=TEXT)
        else:
            calcular_estab(f0, giro_pronto)
    else:
        estab_box.pack_forget()
    px = _proxy_path(VIS["fontes"])
    VIS["proxy"] = str(px) if px and px.exists() else None
    if not VIS["proxy"]:
        ch = VIS.get("chave")

        def pronto_px():
            p2 = _proxy_path(VIS["fontes"]) if VIS.get("chave") == ch else None
            if p2 and p2.exists():
                VIS["proxy"] = str(p2)
                lbl_vtag.config(text=lbl_vtag.cget("text").replace("  ·  preparando prévia…", ""))
        gerar_proxy(VIS["fontes"], pronto_px)
    m = ler_cortes().get(item["id"]) if item else None
    if m and not m.get("sem_corte"):
        VIS["in"], VIS["out"] = m["in_ms"], m["out_ms"]
    elif VIS["auto"] and not m:
        VIS["in"], VIS["out"] = VIS["auto"]["in_ms"], VIS["auto"]["out_ms"]
    else:
        VIS["in"], VIS["out"] = 0.0, VIS["dur"]
    if not item:
        chave = str(par[0]) if par and par[0] else str(VIS["fontes"][0])
        mk = ler_marcas().get(chave)
        if mk:
            VIS["in"], VIS["out"] = float(mk[0]), float(min(mk[1], dur))
    VIS["pos"] = VIS["in"]
    VIS["in_d"] = VIS["out_d"] = VIS["in"]   # a barra roxa "abre" do início até o fim
    nome_visor(nome)
    cortavel = corte_ligado() and not (item and item.get("estado") in ("estabilizando", "aplicando cor", "juntando"))
    lbl_vtag.config(text=("na fila" if item else ("estabilizado" if par else "")))
    solto = (VIS.get("chave") or "").startswith(("pend:", "solto:"))
    btn_vsalvar.set_text("Exportar trecho")
    if solto or item:
        btn_vsalvar.pack_forget()   # ainda não estabilizado: o trecho vai junto no "Estabilizar este"
    elif not btn_vsalvar.winfo_ismapped():
        btn_vsalvar.pack(side="right")
    if not VIS.get("proxy"):
        lbl_vtag.config(text=lbl_vtag.cget("text") + "  ·  preparando prévia…")
    if par and par[1]:
        seg_modo.set("estabilizado")
        seg_modo.pack(side="right")
    else:
        seg_modo.pack_forget()
    if cortavel:
        vcorte.pack(fill="x", pady=(10, 0))
    else:
        vcorte.pack_forget()
    v_animar()
    v_quadro()


def visor_modo(v):
    par = VIS.get("par")
    if not par or not par[1]:
        return
    pos = VIS["pos"]
    VIS["fontes"] = [str(par[0] if v == "estabilizado" else par[1])]
    px = _proxy_path(VIS["fontes"])
    VIS["proxy"] = str(px) if px and px.exists() else None
    if not VIS["proxy"]:
        f0 = list(VIS["fontes"])
        gerar_proxy(f0, lambda: VIS["fontes"] == f0 and VIS.__setitem__("proxy", str(_proxy_path(f0))))
    VIS["dur"] = _duracao(VIS["fontes"][0]) or VIS["dur"]
    VIS["pos"] = min(pos, VIS["dur"])
    lbl_vtag.config(text="estabilizado" if v == "estabilizado" else "original (bruto)")
    v_ir(VIS["pos"])


def v_marca(qual):
    if not VIS["fontes"] or not corte_ligado():
        return
    if qual == "in":
        VIS["in"] = min(VIS["pos"], VIS["out"] - 1000)
    else:
        VIS["out"] = max(VIS["pos"], VIS["in"] + 1000)
    v_animar()
    guardar_marcas_auto()


def exportar_trecho():
    if not VIS["fontes"]:
        return
    src = Path(VIS["par"][0]) if VIS.get("par") and VIS["par"][0] else Path(VIS["fontes"][0])
    a, b = VIS["in"], VIS["out"]
    if b - a < 500:
        toast("Marque início e fim antes")
        return
    nome = f"{src.stem}_trecho_{mmss(a).replace(':', 'm')}-{mmss(b).replace(':', 'm')}{src.suffix}"
    out = src.with_name(nome)
    if not confirmar("Exportar este trecho?", f"{src.name}\n{mmss(a)} → {mmss(b)}  (fica {mmss(b - a)})\n\n"
                     f"Salva como {nome} na mesma pasta. O vídeo inteiro continua lá.", "Exportar"):
        return

    def tarefa():
        tmp = out.with_suffix(".part" + out.suffix)
        r = subprocess.run([P.tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{a / 1000:.3f}", "-to", f"{b / 1000:.3f}",
                            "-i", str(src), "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-map_metadata", "0",
                            "-movflags", "+faststart+use_metadata_tags", str(tmp)], capture_output=True, text=True)
        if r.returncode == 0 and tmp.exists():
            os.replace(tmp, out)
            root.after(0, lambda: (toast(f"Trecho salvo: {out.name}"), VL.__setitem__("sig", None)))
        else:
            tmp.unlink(missing_ok=True)
            root.after(0, lambda: toast("Não deu para exportar o trecho — veja o Log completo"))
            print("trecho:", r.stderr[-300:], file=sys.stderr)
    threading.Thread(target=tarefa, daemon=True).start()
    toast("Exportando o trecho…")


MARCAS_FILE = P.APP_DIR / "marcas.json"


def ler_marcas():
    try:
        return json.loads(MARCAS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def guardar_marcas_auto():
    """Grava início/fim na hora (sem precisar clicar em nada). Clicar de novo no vídeo traz as marcas de volta."""
    if not VIS["fontes"] or not VIS.get("dur_ok") or not corte_ligado():
        return
    it = VIS["item"]
    inteiro = VIS["in"] <= 500 and VIS["out"] >= VIS["dur"] - 500
    if it:
        d = ler_cortes()
        a = VIS["auto"]
        if inteiro:
            d[it["id"]] = {"sem_corte": True}
        elif a and abs(VIS["in"] - a["in_ms"]) < 500 and abs(VIS["out"] - a["out_ms"]) < 500:
            d.pop(it["id"], None)
        else:
            d[it["id"]] = {"in_ms": round(VIS["in"]), "out_ms": round(VIS["out"])}
        salvar_cortes(d)
    else:
        chave = str(VIS["par"][0]) if VIS.get("par") and VIS["par"][0] else str(VIS["fontes"][0])
        m = ler_marcas()
        if inteiro:
            m.pop(chave, None)
        else:
            m[chave] = [round(VIS["in"]), round(VIS["out"])]
        tmp = P.APP_DIR / "marcas.tmp"
        tmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, MARCAS_FILE)
    lbl_salvo.config(text="✓ salvo")
    root.after(1500, lambda: lbl_salvo.config(text=""))


def v_salvar_corte():
    it = VIS["item"]
    if not it:
        exportar_trecho()
        return
    d = ler_cortes()
    a = VIS["auto"]
    if VIS["in"] <= 500 and VIS["out"] >= VIS["dur"] - 500:
        d[it["id"]] = {"sem_corte": True}
    elif a and abs(VIS["in"] - a["in_ms"]) < 500 and abs(VIS["out"] - a["out_ms"]) < 500:
        d.pop(it["id"], None)
    else:
        d[it["id"]] = {"in_ms": round(VIS["in"]), "out_ms": round(VIS["out"])}
    salvar_cortes(d)
    toast(f"Corte salvo: {mmss(VIS['in'])}–{mmss(VIS['out'])}")


btn_vplay = V.Button(vctl, "▶  Tocar", v_tocar, "primary", size=12, height=32, padx=14, width=108)
btn_vplay.pack(side="left")
V.Button(vctl, "−5 s", lambda: v_ir(VIS["pos"] - 5000), "ghost", size=12, height=32, padx=10).pack(side="left", padx=(8, 0))
V.Button(vctl, "+5 s", lambda: v_ir(VIS["pos"] + 5000), "ghost", size=12, height=32, padx=10).pack(side="left", padx=(6, 0))
lbl_vtempo.pack(side="left", padx=(12, 0))
V.Button(vcorte, "⟦  Marcar início", lambda: v_marca("in"), "ghost", size=12, height=32, padx=12).pack(side="left")
V.Button(vcorte, "Marcar fim  ⟧", lambda: v_marca("out"), "ghost", size=12, height=32, padx=12).pack(side="left", padx=(6, 0))
btn_vsalvar = V.Button(vcorte, "Exportar trecho", v_salvar_corte, "primary", size=12, height=32, padx=14, width=136)
btn_vsalvar.pack(side="right")
lbl_corte = V.label(vcorte, "", 11, ACC2, mono=True)
lbl_corte.pack(side="left", padx=(12, 0))
lbl_salvo = V.label(vcorte, "", 11, OK)
lbl_salvo.pack(side="left", padx=(8, 0))
for _k, _f in (("<space>", lambda e: v_tocar()), ("<Left>", lambda e: v_ir(VIS["pos"] - 1000)),
               ("<Right>", lambda e: v_ir(VIS["pos"] + 1000)), ("i", lambda e: v_marca("in")), ("o", lambda e: v_marca("out"))):
    root.bind(_k, _f)

def ajustar_visor(_e=None):
    """O visor acompanha o tamanho da janela (largura e altura que sobram no centro), sempre 16:9."""
    if VIS.get("aj"):
        root.after_cancel(VIS["aj"])

    def faz():
        global VW, VH
        VIS["aj"] = None
        larg = colC.winfo_width() - px(36)
        sobra = colC.winfo_height() - px(400)   # controles do visor + "Agora" (barra/tempo/botões têm prioridade sobre o histórico)
        if larg < 100:
            return
        w = max(px(360), min(larg, int(sobra * 16 / 9)))
        w -= w % 4
        h = (w * 9 // 16) // 2 * 2
        if (w, h) == (VW, VH):
            return
        VW, VH = w, h
        tocando = VIS["tocando"]
        v_para()
        VIS["vazio"] = tk.PhotoImage(width=VW, height=VH)
        if not VIS["fontes"]:
            tela_v.config(image=VIS["vazio"])
        else:
            tela_v.config(image=VIS["vazio"])
            v_tocar() if tocando else v_quadro()
        lin_v.config(width=VW)
        v_desenha()
    VIS["aj"] = root.after(250, faz)


colC.bind("<Configure>", ajustar_visor)

# lista de vídeos do projeto (fila + prontos), com status
vids_card = V.Card(colE, pad=16, stretch=True, height=300)
vids_card.pack(fill="both", expand=True, pady=(12, 0))
_vcab = tk.Frame(vids_card.body, bg=SURF)
_vcab.pack(fill="x")
V.caps(_vcab, "Vídeos do projeto").pack(side="left")
lnk_todos = V.label(_vcab, "", 11, OK)
lnk_todos.pack(side="right")
lnk_todos.bind("<Button-1>", lambda e: estabilizar_pendentes())
vl_area = tk.Frame(vids_card.body, bg=SURF)
vl_area.pack(fill="both", expand=True, pady=(8, 0))
vl_cv = tk.Canvas(vl_area, bg=SURF, highlightthickness=0, bd=0, width=px(250))
vl_cv.pack(side="left", fill="both", expand=True)
vl_in = tk.Frame(vl_cv, bg=SURF)
vl_win = vl_cv.create_window(0, 0, window=vl_in, anchor="nw")
vl_in.bind("<Configure>", lambda e: vl_cv.configure(scrollregion=vl_cv.bbox("all")))
vl_cv.bind("<Configure>", lambda e: vl_cv.itemconfigure(vl_win, width=e.width))


def _vl_roda(e):
    w = root.winfo_containing(e.x_root, e.y_root)
    if w is not None and str(w).startswith(str(vl_area)) and vl_in.winfo_reqheight() > vl_cv.winfo_height():
        vl_cv.yview_scroll(-1 if (getattr(e, "delta", 0) > 0 or e.num == 4) else 1, "units")


for _ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
    root.bind_all(_ev, _vl_roda, add="+")
VL = {"sig": None}


def itens_do_projeto():
    """Fila (copiando/esperando/estabilizando) + vídeos prontos da pasta do projeto."""
    itens = []
    for x in ler_pendentes():
        itens.append({"chave": "pend:" + x, "nome": Path(x).stem, "estado": "não iniciado", "item": None,
                      "fontes": [x], "pend": x})
    for it in ler_fila():
        itens.append({"chave": "fila:" + it["id"], "nome": it.get("nome", ""), "estado": it.get("estado", ""),
                      "item": it, "fontes": it.get("arquivos") or []})
    nome, pasta = projeto_atual()
    if pasta and Path(pasta).is_dir():
        brutos = Path(pasta) / str(cfg_get("pasta_brutos", "BRUTOS"))
        try:
            prontos = sorted(videos_estabilizados(pasta), key=lambda f: f.stat().st_mtime, reverse=True)
        except Exception:
            prontos = []
        for f in prontos:
            base = re.split(r"_stabilized", f.stem, flags=re.I)[0]
            orig = next((c for c in (brutos / f"{base}.MP4", brutos / f"{base}.mp4") if c.exists()), None)
            itens.append({"chave": "ok:" + str(f), "nome": base, "estado": "pronto", "item": None,
                          "fontes": [f], "par": (f, orig)})
    return itens


def atualizar_lista():
    itens = itens_do_projeto()
    st = status()
    pct = st.get("pct") if st.get("estado") == "renderizando" else None
    sig = json.dumps([(i["chave"], i["estado"]) for i in itens]) + str(VIS.get("chave"))
    if sig == VL["sig"]:
        return
    VL["sig"] = sig
    npend = sum(1 for i in itens if i.get("pend"))
    lnk_todos.config(text=f"▶ Todos ({npend})" if npend > 1 else "")
    if False:  # (não abre vídeo sozinho: só quando a pessoa clica)
        VIS["auto_aberto"] = True
        i0 = itens[0]
        root.after(50, lambda: (visor_carregar(i0["fontes"], i0["nome"], i0["item"], i0.get("par"), i0["chave"]),
                                VL.__setitem__("sig", None)))
    for w in vl_in.winfo_children():
        w.destroy()
    if not itens:
        V.label(vl_in, "Nada ainda. Plugue um cartão\nou escolha outro projeto.", 12, DIM).pack(anchor="w", pady=8)
    cores = {"não iniciado": WARN, "pronto": OK, "estabilizando": BLUE, "copiando": ACC2, "analisando": ACC1, "juntando": ACC2,
             "na fila": MUTED, "aguardando cópia": DIM, "removendo": ERR, "pausado": WARN, "aplicando cor": ACC1}
    for it in itens:
        sel = it["chave"] == VIS.get("chave")
        bgc = SURF2 if sel else SURF
        row = tk.Frame(vl_in, bg=bgc, highlightthickness=1, highlightbackground=ACC1 if sel else SURF)
        row.pack(fill="x", pady=2)
        l1 = V.label(row, it["nome"][-26:], 12, TEXT, "bold" if sel else "normal", bg=bgc)
        l1.pack(anchor="w", padx=10, pady=(6, 0))
        l2 = V.label(row, ("✓ " if it["estado"] == "pronto" else "● ") + it["estado"], 10,
                     cores.get(it["estado"], MUTED), bg=bgc)
        l2.pack(anchor="w", padx=10, pady=(0, 6))

        if it.get("pend"):
            bx = tk.Frame(row, bg=bgc)
            bx.place(relx=1.0, x=-8, rely=1.0, y=-px(5), anchor="se")   # na linha do estado: não cobre o nome
            V.label(bx, "✕", 12, DIM, bg=bgc).pack(side="right", padx=(8, 0))
            bx.winfo_children()[-1].bind("<Button-1>", lambda e, x=it["pend"]: tirar_pendente(x))
            ini = V.label(bx, "▶ Estabilizar", 11, OK, bg=bgc)
            ini.pack(side="right")
            ini.bind("<Button-1>", lambda e, x=it["pend"]: estabilizar_pendentes([x]))
        if it["item"] and it["estado"] not in ("removendo",):
            def tirar(_e=None, it=it):
                fi = it["item"]
                rodando = fi.get("estado") in ("estabilizando", "aplicando cor")
                if confirmar("Parar e tirar da fila?" if rodando else "Tirar da fila?",
                             f"{fi.get('nome', '')}\n\n" + ("Ele está sendo processado agora. " if rodando else "")
                             + "Não volta ao plugar o cartão de novo (o bruto continua em BRUTOS).",
                             "Remover", "Voltar", perigo=True):
                    pedir_remocao(fi["id"])
                    toast(f"Removendo {fi.get('nome', '')}…")
            x = V.label(row, "Remover", 11, ERR, bg=bgc)
            x.place(relx=1.0, x=-10, rely=1.0, y=-px(5), anchor="se")
            x.bind("<Button-1>", tirar)
        def hover(on, row=row, ls=(l1, l2), sel=sel):
            if sel:
                return
            c = SURF2 if on else SURF
            row.config(bg=c)
            for w in ls:
                w.config(bg=c)
        for w in (row, l1, l2):
            w.bind("<Enter>", lambda e, h=hover: h(True))
            w.bind("<Leave>", lambda e, h=hover: h(False))

        def abrir(_e=None, it=it):
            visor_carregar(it["fontes"], it["nome"], it["item"], it.get("par"), it["chave"])
            VL["sig"] = None
            atualizar_lista()
        for w in (row, l1, l2):
            w.bind("<Button-1>", abrir)
            if DND.get("registrar"):
                DND["registrar"](w, "lista")


# ---------- arrastar vídeos/pastas para o app (ícone do Dock no Mac, atalho no Windows) ----------
EXT_VIDEO = {".mp4", ".mov", ".m4v"}
ENTREGA = {"fila": []}


def _e_bruto(f):
    n = f.name.lower()
    return f.suffix.lower() in EXT_VIDEO and not n.startswith(".") and not any(
        x in n for x in ("_stabilized", "_cor.", "_cor_", "_junto"))


def classificar(caminhos):
    """Entende o que chegou: vídeo solto, pasta de evento (usa a BRUTOS), pasta qualquer ou cartão (DCIM).
    Devolve {pasta: {nomes dos vídeos brutos}}."""
    grupos = {}
    for c in caminhos:
        p = Path(str(c))
        if not p.exists():
            continue
        if p.is_dir():
            base = p
            if (p / "DCIM").is_dir():
                base = p / "DCIM"
            elif (p / str(cfg_get("pasta_brutos", "BRUTOS"))).is_dir():
                base = p / str(cfg_get("pasta_brutos", "BRUTOS"))
            pastas = [base] + [d for d in base.iterdir() if d.is_dir() and not d.name.startswith(".")]
            for d in pastas:
                vids = [f for f in d.iterdir() if f.is_file() and _e_bruto(f)]
                if vids:
                    grupos.setdefault(d, set()).update(f.name for f in vids)
        elif _e_bruto(p):
            grupos.setdefault(p.parent, set()).add(p.name)
    return grupos


def receber_arquivos(caminhos):
    """Soltou no resto da janela (ou no ícone): confirma e já começa a estabilizar."""
    grupos = classificar(caminhos)
    if not grupos:
        toast("Nada para estabilizar aí (só vídeos brutos da GoPro/DJI)")
        return
    total = sum(len(v) for v in grupos.values())
    nomes = ", ".join(d.name for d in list(grupos)[:3]) + ("…" if len(grupos) > 3 else "")
    trazer_pra_frente()
    if not confirmar("Estabilizar estes vídeos?",
                     f"{total} vídeo(s) de {nomes}\n\nSaem na mesma pasta (ou no evento, se vierem da BRUTOS; do cartão vão para o projeto), "
                     "com os ajustes atuais.", "Estabilizar"):
        return
    for d, so in grupos.items():
        ENTREGA["fila"].append({"pasta": str(d), "so": sorted(so)})
    entregar_proximo()


PEND_FILE = P.APP_DIR / "pendentes.json"


def ler_pendentes():
    try:
        return [x for x in json.loads(PEND_FILE.read_text(encoding="utf-8")) if Path(x).exists()]
    except Exception:
        return []


def gravar_pendentes(lst):
    tmp = P.APP_DIR / "pendentes.tmp"
    tmp.write_text(json.dumps(lst, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PEND_FILE)


def adicionar_lista(caminhos):
    """Soltou em "Vídeos do projeto": só entra na lista (não começa). ▶ Estabilizar inicia."""
    grupos = classificar(caminhos)
    novos = [str(d / n) for d, nomes in grupos.items() for n in sorted(nomes)]
    if not novos:
        toast("Nada para adicionar (só vídeos brutos da GoPro/DJI)")
        return
    atual = ler_pendentes()
    atual += [x for x in novos if x not in atual]
    gravar_pendentes(atual)
    VL["sig"] = None
    atualizar_lista()
    toast(f"{len(novos)} vídeo(s) na lista — clique em ▶ Estabilizar quando quiser")


def estabilizar_pendentes(quais=None):
    lst = ler_pendentes()
    alvo = [x for x in lst if quais is None or x in quais]
    if not alvo:
        return
    grupos = {}
    marcas = ler_marcas()
    for x in alvo:
        grupos.setdefault(str(Path(x).parent), []).append(Path(x).name)
    for d, nomes in grupos.items():
        ped = {"pasta": d, "so": sorted(nomes)}
        cortes = {n: marcas[str(Path(d) / n)] for n in nomes if str(Path(d) / n) in marcas}
        if cortes:
            ped["cortes"] = cortes
        ENTREGA["fila"].append(ped)
    gravar_pendentes([x for x in lst if x not in alvo])
    VL["sig"] = None
    entregar_proximo()
    atualizar_lista()


def tirar_pendente(x):
    gravar_pendentes([y for y in ler_pendentes() if y != x])
    VL["sig"] = None
    atualizar_lista()


def ver_no_visor(caminhos):
    """Soltou no visor: só mostra o vídeo (não começa). "Estabilizar este" inicia."""
    if MODO["m"] != "com prévia":
        return adicionar_lista(caminhos)
    grupos = classificar(caminhos)
    arqs = [str(d / n) for d, nomes in grupos.items() for n in sorted(nomes)]
    if not arqs:
        toast("Solte um vídeo bruto da GoPro/DJI no visor")
        return
    f = arqs[0]
    visor_carregar([f], Path(f).stem, None, None, "solto:" + f)
    if len(arqs) > 1:
        toast(f"Mostrando o primeiro de {len(arqs)} vídeos")


def entregar_proximo():
    """Manda um pedido por vez para o motor (ele lê o refazer.flag a cada 3 s)."""
    if not ENTREGA["fila"]:
        return
    flag = P.APP_DIR / "refazer.flag"
    if flag.exists():
        root.after(1500, entregar_proximo)
        return
    pedido = ENTREGA["fila"].pop(0)
    (P.APP_DIR / "pausa.flag").unlink(missing_ok=True)   # pediu para estabilizar: não deixa a fila pausada
    tmp = P.APP_DIR / "refazer.tmp"
    tmp.write_text(json.dumps(pedido, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, flag)
    toast(f"Estabilizando {len(pedido['so'])} vídeo(s) de {Path(pedido['pasta']).name}…")
    if ENTREGA["fila"]:
        root.after(4000, entregar_proximo)


if P.IS_MAC:  # soltar no ícone do Dock / "Abrir com" no Finder
    root.createcommand("::tk::mac::OpenDocument", lambda *c: root.after(10, lambda: receber_arquivos(c)))
ABRIR = P.APP_DIR / "abrir.json"


def checar_abrir():
    """Outro painel (aberto por arrastar no atalho do Windows) passou arquivos para este."""
    if ABRIR.exists():
        try:
            c = json.loads(ABRIR.read_text(encoding="utf-8"))
        except Exception:
            c = []
        ABRIR.unlink(missing_ok=True)
        if c:
            receber_arquivos(c)
    root.after(1000, checar_abrir)


# soltar arquivos direto na janela (tkdnd, se estiver disponível)
def ligar_arrastar():
    import platform
    if P.IS_MAC:
        plat = "mac-arm64" if platform.machine() == "arm64" else "mac-x86_64"
    elif P.IS_WIN:
        plat = "win-x64"
    else:
        return False
    pasta = AQUI / "tkdnd" / plat
    if not pasta.is_dir():
        return False
    try:
        root.tk.call("lappend", "auto_path", str(pasta))
        root.tk.call("package", "require", "tkdnd")
    except Exception as e:
        print("tkdnd indisponível:", e, file=sys.stderr)
        return False
    # destaque sem cobrir nada: a borda da caixa acende e aparece uma etiqueta pequena no topo dela
    etiqueta = tk.Label(root, text="", bg=ACC1, fg="#ffffff", font=V.font(12, "bold"), padx=12, pady=4)
    est = {"ultimo": 0.0, "vigia": False, "zona": None, "cand": None, "cand_t": 0.0}
    ZONAS = {
        "lista": ("＋ Adicionar à lista", adicionar_lista, vids_card),
        "visor": ("▶ Ver no visor", ver_no_visor, visor),
        "geral": ("⤓ Estabilizar agora", receber_arquivos, None),
    }

    def acende(card, on):
        if card is None:
            return
        card.outline = ACC1 if on else LINE
        card._tam = None
        card._draw()

    def esconde():
        etiqueta.place_forget()
        for z in ZONAS.values():
            acende(z[2], False)
        est.update(vigia=False, zona=None, cand=None)

    def vigia():  # o Mac nem sempre avisa quando o arrastar sai da janela: some sozinho sem sinal
        if not est["vigia"]:
            return
        if time.time() - est["ultimo"] > 0.6:
            esconde()
        else:
            root.after(200, vigia)

    def aplica(zona):
        antiga = est["zona"]
        if antiga and ZONAS[antiga][2] is not None:
            acende(ZONAS[antiga][2], False)
        est["zona"] = zona
        texto, _f, card = ZONAS[zona]
        etiqueta.config(text=texto)
        if card is None:
            etiqueta.place(in_=root, relx=0.5, y=10, anchor="n")
        else:
            acende(card, True)
            etiqueta.place(in_=card, relx=0.5, y=8, anchor="n")
        etiqueta.lift()

    def mostra(zona):
        if zona == "atual":            # em cima da etiqueta: continua na área que já estava acesa
            zona = est["zona"] or "geral"
        agora = time.time()
        est["ultimo"] = agora
        if est["zona"] is None:
            aplica(zona)
        elif zona != est["zona"]:
            # só troca de área se o mouse ficar nela um instante (não pisca na divisa entre as caixas)
            if est["cand"] != zona:
                est["cand"], est["cand_t"] = zona, agora
            elif agora - est["cand_t"] > 0.15:
                aplica(zona)
        else:
            est["cand"] = None
        if not est["vigia"]:
            est["vigia"] = True
            root.after(200, vigia)
        return "copy"

    def solta(zona, dados):
        zona = est["zona"] or (zona if zona != "atual" else "geral")   # vale a área que estava acesa
        esconde()
        try:
            arquivos = list(root.tk.splitlist(dados))
        except Exception:
            arquivos = [dados]
        root.after(10, lambda: ZONAS[zona][1](arquivos))
        return "copy"

    def registrar(w, zona):
        try:
            root.tk.call("tkdnd::drop_target", "register", w._w, ("DND_Files",))
            cm = root.register(lambda *a, z=zona: mostra(z))
            cs = root.register(lambda d, z=zona: solta(z, d))
            root.tk.call("bind", w._w, "<<DropEnter>>", cm)
            root.tk.call("bind", w._w, "<<DropPosition>>", cm)
            root.tk.call("bind", w._w, "<<DropLeave>>", root.register(lambda *a: "copy"))
            root.tk.call("bind", w._w, "<<Drop>>", cs + " %D")
        except Exception as e:
            print("tkdnd registro:", e, file=sys.stderr)
    DND["registrar"] = registrar
    registrar(etiqueta, "atual")
    for w in (root, wrap, body, colE, colC, colD):
        registrar(w, "geral")
    for w in (vids_card, vids_card.body, vl_area, vl_cv, vl_in):
        registrar(w, "lista")
    for w in (visor, vb, tela_v, lin_v, vcab):
        registrar(w, "visor")
    return True


DND = {}
ARRASTAR_OK = ligar_arrastar()


# ---- atividade ----
act = tk.Frame(hb, bg=SURF)          # histórico embaixo do status, no mesmo card
act.pack(side="bottom", fill="both", expand=True, pady=(14, 0))
tk.Frame(act, bg=LINE, height=1).pack(fill="x", pady=(0, 10))
V.caps(act, "O que aconteceu").pack(anchor="w", pady=(0, 6))
txt = tk.Text(act, height=4, bg=SURF, fg=MUTED, relief="flat", bd=0, highlightthickness=0,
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
        prog_box.pack(fill="x", before=act)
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
            prog_box.pack(fill="x", before=act)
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
        prog_box.pack(fill="x", before=act)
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
            gyro_box.pack(anchor="w", pady=(16, 0), before=act)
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
        ctrl_box.pack(anchor="w", pady=(12, 0), before=act)
    elif not trabalhando and ctrl_box.winfo_ismapped():
        ctrl_box.pack_forget()
    atualizar_controles()
    btn_fila.set_text(f"Fila ({nfila})" if nfila else "Fila")
    l1, l2 = aj_resumo()
    lbl_aj1.config(text=l1)
    lbl_aj2.config(text=l2)
    atualizar_cor()
    atualizar_log()
    atualizar_lista()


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
_TW, _TH = ((int(x) for x in os.environ["GFA_TELA"].split("x")) if os.environ.get("GFA_TELA")
            else (root.winfo_screenwidth(), root.winfo_screenheight()))
W = min(px(1340), _TW - 40)
H = max(px(760), min(max(px(1000), root.winfo_reqheight()), _TH - 80))
root.geometry(f"{W}x{H}+{(root.winfo_screenwidth() - W) // 2}+{max(30, (root.winfo_screenheight() - H) // 3)}")
root.deiconify()


# ---- monitor: ao levar a janela para outra tela, tudo se reajusta ao tamanho dela ----
@V.ao_reescalar
def _layout_escala():
    root.minsize(px(1180), px(760))
    wrap.pack_configure(padx=px(26), pady=(px(22), px(16)))
    colE.configure(width=px(300))
    colD.configure(width=px(320))
    colE.grid_configure(padx=(0, px(16)))
    colD.grid_configure(padx=(px(16), 0))
    vl_cv.configure(width=px(250))
    VIS["vazio"] = tk.PhotoImage(width=VW, height=VH)
    root.after(50, ajustar_visor)
    root.after(80, nome_visor)
    try:
        atualizar_lista(forcar=True)
    except TypeError:
        atualizar_lista()
    except Exception:
        pass


TELA = {"atual": None, "id": None}


def conferir_tela():
    TELA["id"] = None
    if os.environ.get("GFA_TELA"):
        return
    x = root.winfo_rootx() + root.winfo_width() // 2
    y = root.winfo_rooty() + root.winfo_height() // 2
    t = P.tela_em(x, y)
    if not t or t == TELA["atual"]:
        return
    TELA["atual"] = t
    novo = V.calcular_escala(*t)
    if abs(novo - V.ESC) < 0.04:
        return
    V.aplicar_escala(novo)
    W2 = min(px(1340), t[0] - 40)
    H2 = max(px(760), min(px(1000), t[1] - 80))
    root.geometry(f"{W2}x{H2}")


def _janela_mexeu(e):
    if e.widget is root:
        if TELA["id"]:
            root.after_cancel(TELA["id"])
        TELA["id"] = root.after(450, conferir_tela)   # espera parar de arrastar


root.bind("<Configure>", _janela_mexeu, add="+")
root.after(600, conferir_tela)
if os.environ.get("GFA_MOVER"):   # só para testes: leva a janela para outro ponto da tela
    root.after(4000, lambda: root.geometry("+" + os.environ["GFA_MOVER"].replace(",", "+")))
atualizar()
root.after(300, loop)
root.after(50, anima)
root.after(4000, checar_atualizacao)
root.after(2500, mostrar_ponte)
root.after(1500, checar_abrir)
if _ARGS:
    root.after(2500, lambda: receber_arquivos(_ARGS))
_demo = {"evento": lambda: novo_evento(),
         "cor": lambda: (COR_UI["toggle"].set(True), COR_UI.__setitem__("ativa", True), abrir_secao("cor"),
                         cor_luts_em_fundo())}
_demo["visor"] = lambda: (lambda its: its and visor_carregar(its[0]["fontes"], its[0]["nome"], its[0]["item"],
                                                         its[0].get("par"), its[0]["chave"]))(itens_do_projeto())
def _teste_previa():   # só para testes (GFA_DEMO=teste_previa)
    log_ = lambda *m: print("[teste]", *m, file=sys.stderr, flush=True)
    cont = {"n": 0}
    orig = globals()["v_mostra"]

    def conta(d):
        cont["n"] += 1
        orig(d)
    globals()["v_mostra"] = conta
    ver_no_visor([os.environ["GFA_TESTE_VIDEO"]]) if os.environ.get("GFA_TESTE_VIDEO") else _demo["visor"]()
    t0 = time.time()

    def passo1():
        f0 = VIS["fontes"][0] if VIS["fontes"] else None
        if f0 not in ESTAB["dados"]:
            return root.after(500, passo1)
        log_(f"giro pronto em {time.time() - t0:.1f}s, lente={bool(ESTAB['lente'].get(f0))}, pontos={len(ESTAB['dados'][f0])}")
        v_ir(65000)
        root.after(4000, passo2)

    def passo2():
        cont["n"] = 0
        ARR["modo"] = "pos"
        t1 = time.time()

        def mexe(i=0):
            if i < 40:
                VIS["pos"] = 65000 + i * 500
                v_desenha()
                v_espiar()
                return root.after(50, lambda: mexe(i + 1))
            ARR["modo"] = None
            log_(f"arrastando 2 s: {cont['n']} quadros mostrados ({cont['n'] / (time.time() - t1):.1f}/s)")
            root.after(1500, passo3)
        mexe()

    def passo3():
        f0 = VIS["fontes"][0]
        antes = ESTAB["dados"][f0]
        base = AJ_ATUAL["f"]
        AJ_ATUAL["f"] = lambda: dict(base(), suavidade_pct=10)
        t2 = time.time()
        agendar_previa()

        def espera():
            if ESTAB["dados"].get(f0) is antes and time.time() - t2 < 30:
                return root.after(200, espera)
            log_(f"mudou a uniformidade -> prévia nova em {time.time() - t2:.1f}s (dados {'mudaram' if ESTAB['dados'].get(f0) is not antes else 'NÃO mudaram'})")
        espera()
    passo1()


_demo["teste_previa"] = _teste_previa


def _teste_tocar():   # só para testes (GFA_DEMO=teste_tocar): grava os quadros mostrados tocando
    pasta = Path(os.environ["GFA_QUADROS"])
    pasta.mkdir(parents=True, exist_ok=True)
    orig = globals()["v_mostra"]
    cont = {"n": 0}

    def grava(d):
        if VIS["tocando"]:
            cont["n"] += 1
            (pasta / f"{int(VIS['pos']):07d}.ppm").write_bytes(d)
        orig(d)
    globals()["v_mostra"] = grava
    base = AJ_ATUAL["f"]
    AJ_ATUAL["f"] = lambda: dict(base(), suavidade_pct=int(os.environ.get("GFA_U", "31")), corte_vel=50, corte_estatico=False, correcao_lente=100,
                                 horizonte=False, proporcao="original")
    ver_no_visor([os.environ["GFA_TESTE_VIDEO"]])

    def espera():
        f0 = VIS["fontes"][0] if VIS["fontes"] else None
        if f0 not in ESTAB["dados"] or not VIS.get("dur_ok") or not (VIS.get("proxy") and Path(VIS["proxy"]).exists()):
            return root.after(500, espera)
        print("[teste] proxy", VIS.get("proxy"), "tam", VIS.get("tam"), "VW", VW, VH, file=sys.stderr, flush=True)
        VIS["pos"] = float(os.environ.get("GFA_POS", "150000"))
        t0 = time.time()
        v_tocar()

        def primeiro():
            if cont["n"] == 0:
                return root.after(50, primeiro)
            print(f"[teste] primeiro quadro em {time.time() - t0:.1f}s", file=sys.stderr, flush=True)
            root.after(int(os.environ.get("GFA_TEMPO", "4000")),
                       lambda: (v_para(), print("[teste] quadros", cont["n"], file=sys.stderr, flush=True)))
        primeiro()
    espera()


_demo["teste_tocar"] = _teste_tocar
if os.environ.get("GFA_GEOM"):  # só para testar tamanhos de janela
    root.geometry(os.environ["GFA_GEOM"])
if os.environ.get("GFA_DEMO") in _demo:  # só para conferir o visual
    root.after(1200, _demo[os.environ["GFA_DEMO"]])
root.mainloop()

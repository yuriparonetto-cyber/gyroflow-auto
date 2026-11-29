#!/usr/bin/env python3
"""
Gyroflow Auto — by Paroneto
Fica rodando em segundo plano. Quando um cartão (GoPro / DJI O4 Pro) é plugado:
  1. pergunta o nome do evento (já vem preenchido com o último)
  2. copia os brutos novos para um cache local (nunca estabiliza direto do cartão)
  3. junta os arquivos que a O4 cortou (só quando tem certeza que é corte)
  4. estabiliza com o Gyroflow (mesma resolução/fps do original, MP4 H.265 por hardware)
  5. salva em <Filmes ou Vídeos>/Gyroflow Auto/<EVENTO>/ e apaga o cache
  6. registra o arquivo para nunca estabilizar de novo
Funciona no Mac e no Windows (diferenças ficam em plataforma.py).
"""
import json, math, os, re, shutil, signal, struct, subprocess, sys, threading, time, traceback
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plataforma as P

HOME = P.HOME
APP_DIR = P.APP_DIR
CONFIG_FILE = APP_DIR / "config.json"
REGISTRY_FILE = APP_DIR / "estabilizados.json"
LOG_FILE = P.LOG_FILE
PID_FILE = APP_DIR / "gyroflow_auto.pid"
REDO_FLAG = APP_DIR / "refazer.flag"  # criado pelo app: refazer o cartão plugado na suavidade atual
CACHE_ROOT = P.CACHE_ROOT
MP4_MERGE = P.tool("mp4_merge")
FFPROBE = P.tool("ffprobe")
FFMPEG = P.tool("ffmpeg")
GYROFLOW = None  # achado no main() (config "gyroflow_path" ou locais padrão)

DEFAULT_CONFIG = {
    "pasta_destino": str(P.saida_dir()),
    "gyroflow_path": "",
    "ultimo_evento": "",
    "codec": "H.265/HEVC",          # ou "H.264/AVC"
    "renders_em_paralelo": 1,       # testado no M4 Max: 2 em paralelo fica MAIS lento
    "interpolacao": "Lanczos4",
    "audio": True,
    "sufixo": "_stabilized",
    # regra de corte da O4: 1º arquivo >= este tamanho E próximo começa até X s depois
    "o4_tamanho_corte_bytes": 3_700_000_000,
    "o4_intervalo_max_s": 3.0,
    "folga_disco_gb": 20,
    # gravações com mais de X horas de diferença = outro evento (pergunta o nome)
    "horas_novo_evento": 10,
    "eventos": [],
    "dispositivo_gpu": None,
    # suavidade do Gyroflow em %: 30, 60 (padrão) ou 80 — muda pelo app
    "suavidade_pct": 60,        # Uniformidade (0–100)
    "corte_vel": 50,            # Velocidade de corte (0–100): quão rápido o zoom dinâmico acompanha
    "corte_estatico": False,    # Corte estático: um zoom fixo para o vídeo todo
    "correcao_lente": 100,      # Correção de lente (0–100): 0 = mantém o olho de peixe
    "horizonte": False,         # Nivelamento de horizonte
    "proporcao": "original",    # original | 16:9 | 4:3 | 9:16 | 1:1
    "cortar_parado": True,
    "cor_ativa": False,         # painel "Exportar com cor": cada vídeo estabilizado também sai com cor      # corta o começo (antes de decolar) e o fim (depois de pousar) pelo giro
    "refazer_antigos": False,
    "guardar_brutos": True,     # copia os brutos do cartão direto para <Evento>/BRUTOS (dá para refazer sem o cartão)
    "pasta_brutos": "BRUTOS",
    "evento_fixo": None,        # {"nome", "pasta"}: os próximos cartões vão para esse evento (escolhido no painel)   # ao plugar, refaz sozinho o que foi feito com a estabilização antiga (antes de 20/11/2026)
    # COR: só roda quando você pede pelo app (nunca automático)
    "lut_o4": "dlogm_rec709.cube",
    "lut_gopro": "gplog_rec709.cube",
    "lut_look": "fuji_classico.cube",
    "look_pct": 50,
    "sufixo_cor": "_COR",
}

VIDEO_RE_GOPRO = re.compile(r"^G([XHL]|OPR|P)(\d{2})?(\d{4})\.MP4$", re.I)  # GX010123 / GH010123 / GOPR0123
VIDEO_RE_DJI = re.compile(r"^DJI_(\d{14})_(\d{4})_[A-Z]\.MP4$", re.I)

log_lock = threading.Lock()


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    with log_lock:
        print(line, flush=True)
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(default, dict):
            out = dict(default)
            out.update(d)
            return out
        return d
    except Exception:
        return default.copy() if isinstance(default, dict) else default


def save_json(path, data):
    tmp = Path(f"{path}.{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    for tentativa in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Windows: outro processo está lendo o arquivo
            if tentativa == 9:
                raise
            time.sleep(0.2)


def notify(title, msg, sound=None):
    P.notify(title, msg, sound)
    log(f"[notificação] {title}: {msg}")


def panel_alive():
    """O painel grava painel.alive a cada 2 s enquanto está aberto."""
    try:
        return time.time() - (APP_DIR / "painel.alive").stat().st_mtime < 8
    except OSError:
        return False


def ask_event_name(default, card_desc):
    """Com o painel aberto, a pergunta aparece nele (bonita e na frente). Sem painel, usa a janela do sistema."""
    if not panel_alive():
        return P.ask_event_name(default, card_desc)
    qid = f"{time.time():.6f}"
    q, a = APP_DIR / "pergunta.json", APP_DIR / "resposta.json"
    a.unlink(missing_ok=True)
    save_json(q, {"id": qid, "padrao": default, "desc": card_desc, "segundos": 90})
    t0 = time.time()
    try:
        while time.time() - t0 < 110:
            time.sleep(0.5)
            try:
                r = json.loads(a.read_text(encoding="utf-8"))
            except Exception:
                if time.time() - t0 > 15 and not panel_alive():
                    return P.ask_event_name(default, card_desc)  # painel fechou no meio
                continue
            if r.get("id") != qid:
                continue
            nome = (r.get("nome") or "").strip()
            if nome == "__IGNORAR__":
                return None
            nome = re.sub(r'[/:\\*?"<>|]', "-", nome).strip()
            return nome or default
        return default
    finally:
        q.unlink(missing_ok=True)
        a.unlink(missing_ok=True)


# ---------------------------------------------------------------- probing

def probe(path):
    r = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video" and s.get("codec_name") != "mjpeg"), {})
    fmt = d.get("format", {})
    ct = fmt.get("tags", {}).get("creation_time")
    start = None
    if ct:
        try:
            start = datetime.fromisoformat(ct.replace("Z", "+00:00"))
        except Exception:
            pass
    num, den = (v.get("r_frame_rate", "0/1").split("/") + ["1"])[:2]
    return {
        "width": int(v.get("width", 0)),
        "height": int(v.get("height", 0)),
        "fps": round(float(num) / float(den or 1), 3) if float(den or 1) else 0,
        "bitrate": int(v.get("bit_rate") or fmt.get("bit_rate") or 0),
        "duration": float(fmt.get("duration") or 0),
        "start": start,
        "has_audio": any(s.get("codec_type") == "audio" for s in d.get("streams", [])),
    }


def file_key(p: Path):
    st = p.stat()
    return f"{p.name}|{st.st_size}"


# ---------------------------------------------------------------- card scan

def scan_card(vol: Path):
    dcim = vol / "DCIM"
    if dcim.is_dir():
        pastas = [d for d in sorted(dcim.iterdir()) if d.is_dir()]
    elif vol.is_dir():  # pasta comum (ex.: <Evento>/BRUTOS): ela e as subpastas
        pastas = [vol] + [d for d in sorted(vol.iterdir()) if d.is_dir() and not d.name.startswith(".")]
    else:
        return []
    vids = []
    for sub in pastas:
        for f in sorted(sub.iterdir()):
            if f.name.startswith("._") or not f.is_file():
                continue
            if VIDEO_RE_DJI.match(f.name):
                vids.append(("O4", f))
            elif VIDEO_RE_GOPRO.match(f.name):
                vids.append(("GoPro", f))
    return vids


def group_files(vids, cfg):
    """Retorna lista de jobs: [{'cam':..., 'parts':[Path,...], 'info':probe}]"""
    jobs = []
    # --- DJI O4: junta só quando é corte de verdade
    dji = sorted([f for c, f in vids if c == "O4"], key=lambda p: VIDEO_RE_DJI.match(p.name).group(2))
    i = 0
    while i < len(dji):
        parts = [dji[i]]
        infos = [probe(dji[i])]
        while i + 1 < len(dji):
            cur, nxt = parts[-1], dji[i + 1]
            ci, ni = infos[-1], probe(nxt)
            big = cur.stat().st_size >= cfg["o4_tamanho_corte_bytes"]
            same = (ci["width"], ci["height"], ci["fps"]) == (ni["width"], ni["height"], ni["fps"])
            gap = None
            if ci["start"] and ni["start"]:
                gap = (ni["start"] - (ci["start"] + timedelta(seconds=ci["duration"]))).total_seconds()
            if big and same and gap is not None and -1.0 <= gap <= cfg["o4_intervalo_max_s"]:
                log(f"  corte detectado: {cur.name} -> {nxt.name} (intervalo {gap:.2f}s)")
                parts.append(nxt)
                infos.append(ni)
                i += 1
            else:
                break
        jobs.append({"cam": "O4", "parts": parts, "info": infos[0]})
        i += 1
    # --- GoPro: capítulos GX01xxxx, GX02xxxx... com o mesmo número de clipe
    gp = {}
    for c, f in vids:
        if c != "GoPro":
            continue
        m = VIDEO_RE_GOPRO.match(f.name)
        prefix, chap, clip = m.group(1).upper(), m.group(2) or "00", m.group(3)
        gp.setdefault((prefix, clip), []).append((chap, f))
    for (prefix, clip), lst in sorted(gp.items(), key=lambda kv: kv[0][1]):
        parts = [f for _, f in sorted(lst)]
        if len(parts) > 1:
            log(f"  capítulos GoPro: {', '.join(p.name for p in parts)}")
        jobs.append({"cam": "GoPro", "parts": parts, "info": probe(parts[0])})
    return jobs


# ---------------------------------------------------------------- processing

def ajustes(cfg):
    """Os controles do painel (estilo Quik), com padrões."""
    g = lambda k: cfg.get(k, DEFAULT_CONFIG[k])
    return {"u": int(g("suavidade_pct")), "c": int(g("corte_vel")), "e": bool(g("corte_estatico")),
            "l": int(g("correcao_lente")), "h": bool(g("horizonte")), "p": str(g("proporcao"))}


def ajustes_sig(cfg):
    a = ajustes(cfg)
    return f"u{a['u']}-c{'E' if a['e'] else a['c']}-l{a['l']}-h{int(a['h'])}-{a['p']}"


def tamanho_saida(w, h, prop):
    """Proporção de imagem: recorta o centro sem aumentar a resolução."""
    if prop in (None, "", "original"):
        return w, h
    try:
        a, b = (float(x) for x in prop.split(":"))
    except ValueError:
        return w, h
    r = a / b
    if w / h > r:
        w = h * r
    else:
        h = w / r
    return int(w) // 4 * 4, int(h) // 4 * 4


def gopro_readout_ms(path: Path):
    """Tempo de leitura do sensor (rolling shutter) que a GoPro grava no cabeçalho (GPMF 'SROT', em ms).
    Lê só o bloco 'moov' do MP4 (alguns MB), não o arquivo todo."""
    try:
        with open(path, "rb") as f:
            size = path.stat().st_size
            pos = 0
            while pos + 8 <= size:
                f.seek(pos)
                hdr = f.read(16)
                n, kind = struct.unpack(">I4s", hdr[:8])
                head = 8
                if n == 1:
                    n = struct.unpack(">Q", hdr[8:16])[0]
                    head = 16
                elif n == 0:
                    n = size - pos
                if n < head:
                    return None
                if kind == b"moov":
                    if n > 200 * 1024 * 1024:
                        return None
                    f.seek(pos + head)
                    moov = f.read(n - head)
                    i = moov.find(b"SROT")
                    if i >= 0 and moov[i + 4:i + 5] == b"f":
                        v = struct.unpack(">f", moov[i + 8:i + 12])[0]
                        return float(v) if 1.0 <= v <= 60.0 else None
                    return None
                pos += n
    except Exception:
        return None
    return None


def build_preset(cfg, info, out_dir: Path, out_name: str, src: Path = None, trim=None):
    stab = {}
    try:
        pre = P.gyro_default_preset()
        if pre:
            with open(pre, encoding="utf-8") as f:
                stab = json.load(f).get("stabilization", {}) or {}
    except Exception:
        stab = {}
    # rolling shutter: nunca força 0 (o padrão salvo do Gyroflow fazia isso e gerava gelatina).
    # GoPro: usa o valor gravado pela própria câmera; outras: deixa o Gyroflow decidir pelo perfil da lente.
    for k in ("frame_readout_time", "frame_readout_direction"):
        stab.pop(k, None)
    ro = gopro_readout_ms(src) if src is not None and re.match(r"^(G[XHLP]|GOPR)", src.name, re.I) else None
    if ro:
        stab["frame_readout_time"] = ro
        stab["frame_readout_direction"] = "TopToBottom"
    # suavização "Plain 3D" (constante). O "Default" do Gyroflow muda a força conforme a velocidade do giro
    # e isso dá trancos no yaw quando você orbita alguém (medido: -25 a -30% de tranco nas órbitas com Plain 3D).
    # Faixa boa medida: 0,5 a 1,0 s (acima de ~1,2 s os trancos voltam em órbita rápida).
    a = ajustes(cfg)
    tc = 0.3 + 0.7 * max(0, min(100, a["u"])) / 100.0   # Uniformidade 0–100 → 0,3–1,0 s
    stab["method"] = "Plain 3D"
    stab["smoothing_params"] = [{"name": "time_constant", "value": round(tc, 3)}, {"name": "trim_range_only", "value": 1}]
    # Corte: estático = zoom fixo (-1); senão janela do zoom dinâmico 10 s (lento) → 0,5 s (rápido)
    stab["adaptive_zoom_window"] = -1 if a["e"] else round(0.5 + 9.5 * (1 - max(0, min(100, a["c"])) / 100.0), 2)
    stab["lens_correction_amount"] = max(0, min(100, a["l"])) / 100.0
    stab["horizon_lock_amount"] = 100 if a["h"] else 0
    stab["horizon_lock_roll"] = 0
    ow, oh = tamanho_saida(info["width"], info["height"], a["p"])
    mbps = info["bitrate"] / 1_000_000 if info["bitrate"] else 100
    mbps = int(min(max(round(mbps), 40), 200))
    out = {
        "codec": cfg["codec"], "codec_options": "", "bitrate": mbps, "use_gpu": True,
        "audio": bool(cfg["audio"] and info["has_audio"]), "audio_codec": "AAC",
        "interpolation": cfg["interpolacao"],
        "output_folder": P.output_folder_url(out_dir), "output_filename": out_name,
        "output_width": ow, "output_height": oh,
        "preserve_other_tracks": False, "pad_with_black": False, "export_trims_separately": False,
        "keyframe_distance": 1, "encoder_options": "",
    }
    preset = {"version": 2, "output": out}
    if stab:
        preset["stabilization"] = stab
    if trim:  # só estabiliza este trecho (ms) — o resto do vídeo nem é processado
        preset["trim_ranges_ms"] = [[float(trim[0]), float(trim[1])]]
    return json.dumps(preset), json.dumps({k: out[k] for k in ("output_folder", "output_filename", "output_width", "output_height")})


def run_gyroflow(src: Path, cfg, info, out_dir: Path, out_name: str, jid=None, trim=None):
    preset, params = build_preset(cfg, info, out_dir, out_name, src, trim)
    cmd = [GYROFLOW, str(src), "-f", "--stdout-progress", "--preset", preset, "-p", params]
    if cfg.get("dispositivo_gpu") is not None:
        cmd += ["-b", str(cfg["dispositivo_gpu"])]
    timeout = max(900, info["duration"] * 10)
    t0 = time.time()
    P.write_status("renderizando", out_name, pct=0, eta=0, decorrido=0, fila=WORKER_STATE.get("fila", 0),
                   evento=out_dir.name, suavidade=cfg.get("suavidade_pct"))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                            **P.popen_group_kwargs())
    if jid:
        RUNNING[jid] = proc
    error = None
    last = ""
    last_st = 0.0
    pausa = {"total": 0.0, "pct": 0.0}
    fim_render = threading.Event()

    def vigia_pausa():
        """Pausa pedida no painel: congela o Gyroflow e continua de onde parou quando retomar.
        Também mata o Gyroflow se ele travar sem escrever nada (passou do tempo limite)."""
        while not fim_render.wait(0.5):
            if time.time() - t0 - pausa["total"] > timeout and proc.poll() is None and not pausado():
                pausa["travou"] = True
                P.kill_tree(proc)
                return
            if pausado() and proc.poll() is None and jid not in CANCEL:
                P.suspend(proc, True)
                ini = time.time()
                log(f"  pausado: {out_name}")
                while pausado() and jid not in CANCEL and not fim_render.is_set():
                    P.write_status("pausado", out_name, pct=pausa["pct"], fila=WORKER_STATE.get("fila", 0),
                                   evento=out_dir.name)
                    time.sleep(1)
                P.suspend(proc, False)
                pausa["total"] += time.time() - ini
                if jid not in CANCEL:
                    log(f"  retomado: {out_name}")
                    P.write_status("renderizando", out_name, pct=pausa["pct"], eta=0,
                                   decorrido=round(time.time() - t0 - pausa["total"]),
                                   fila=WORKER_STATE.get("fila", 0), evento=out_dir.name,
                                   suavidade=cfg.get("suavidade_pct"))

    threading.Thread(target=vigia_pausa, daemon=True).start()
    for line in proc.stdout:
        last = line.strip() or last
        m = re.search(r"Rendering progress: (\d+)/(\d+) frames \(([\d.]+)%\)(?: ETA ([\d.]+)s)?", line)
        if m:
            pausa["pct"] = float(m.group(3))
        if m and time.time() - last_st > 1 and not pausado():
            last_st = time.time()
            P.write_status("renderizando", out_name, pct=float(m.group(3)), eta=float(m.group(4) or 0),
                           decorrido=round(time.time() - t0 - pausa["total"]), fila=WORKER_STATE.get("fila", 0),
                           evento=out_dir.name, suavidade=cfg.get("suavidade_pct"))
        # O Gyroflow trava em vez de sair quando dá erro: detecta e mata
        if re.search(r"\[ERROR\] \[[0-9a-f]{8}\] Error", line) or "Unable to read the video file" in line:
            error = line.strip()
            break
        if time.time() - t0 - pausa["total"] > timeout and not pausado():
            error = "timeout"
            break
    fim_render.set()
    if pausa.get("travou") and not error:
        error = "timeout (o Gyroflow parou de responder)"
    if jid:
        RUNNING.pop(jid, None)
    if jid in CANCEL:
        P.kill_tree(proc)
        proc.wait()
        P.write_status("ligado")
        raise Cancelado()
    if error:
        P.kill_tree(proc)
        proc.wait()
        P.write_status("ligado")
        raise RuntimeError(f"Gyroflow falhou: {error}")
    proc.wait()
    P.write_status("ligado")
    out = out_dir / out_name
    if proc.returncode != 0 or not out.exists() or out.stat().st_size < 1000:
        raise RuntimeError(f"Gyroflow saiu com código {proc.returncode}: {last}")
    log(f"  render ok (suavidade {cfg.get('suavidade_pct')}% · {ajustes_sig(cfg)}): {out_name} em {time.time() - t0:.0f}s ({info['duration']:.0f}s de vídeo)")
    return out


def nome_bruto(bdir: Path, p: Path):
    """Caminho do bruto em BRUTOS. Mesmo nome e mesmo tamanho = é o mesmo arquivo (reaproveita).
    Mesmo nome mas outro arquivo (ex.: duas GoPros com GX010001) = salva como GX010001_2.MP4."""
    alvo = bdir / p.name
    tam = p.stat().st_size
    i = 2
    while alvo.exists() and alvo.stat().st_size != tam:
        alvo = bdir / f"{p.stem}_{i}{p.suffix}"
        i += 1
    return alvo


def copy_verified(src: Path, dst: Path):
    # mesmo disco (ex.: refazer a partir da pasta BRUTOS): link instantâneo em vez de copiar
    try:
        if src.stat().st_dev == dst.parent.stat().st_dev:
            os.link(src, dst)
            return
    except OSError:
        pass
    tmp = dst.with_suffix(dst.suffix + ".part")
    try:
        shutil.copy2(src, tmp)  # copia preservando datas
        if tmp.stat().st_size != src.stat().st_size:
            raise RuntimeError(f"cópia incompleta: {src.name}")
        os.replace(tmp, dst)
    except BaseException:
        tmp.unlink(missing_ok=True)  # cartão tirado no meio: não deixa arquivo pela metade
        raise


class Worker:
    """Fila de render: roda N renders em paralelo, a partir do cache."""

    def __init__(self):
        self.lock = threading.Lock()
        self.sem = None
        self.active = 0
        self.done_event = threading.Event()
        self.errors = 0
        self.queued = 0  # vídeos na fila (incluindo o que está renderizando)
        self.did_any = False
        self.last_event = ""

    def hold(self):
        """Cartão sendo copiado: não avisa "Tudo pronto" antes de a cópia acabar."""
        with self.lock:
            self.active += 1

    def release(self, event_name=None):
        with self.lock:
            self.active -= 1
            if event_name:
                self.last_event = event_name
            self._maybe_done()

    def _maybe_done(self):
        WORKER_STATE["fila"] = max(0, self.queued)
        if self.active == 0:
            P.write_status("ligado")
            if self.errors:
                notify("Terminou com erro", f"{self.errors} vídeo(s) falharam — veja o log", sound="Basso")
            elif self.did_any:
                notify("Tudo pronto", f"Estabilizados em {self.last_event}", sound="Glass")
            self.errors = 0
            self.did_any = False

    def submit(self, job, cfg, event_dir: Path, reg):
        if self.sem is None:
            self.sem = threading.Semaphore(max(1, int(cfg["renders_em_paralelo"])))
        with self.lock:
            self.active += 1
            self.queued += 1
            WORKER_STATE["fila"] = self.queued
        t = threading.Thread(target=self._run, args=(job, cfg, event_dir, reg), daemon=True)
        t.start()

    def _run(self, job, cfg, event_dir, reg):
        with self.sem:
            try:
                avisou = False
                while pausado() and job.get("id") not in CANCEL:
                    if not avisou:
                        fila_set(job["id"], estado="pausado")
                        avisou = True
                    if not RUNNING:
                        P.write_status("pausado", "Fila pausada", fila=WORKER_STATE.get("fila", 0))
                    time.sleep(1)
                if avisou and job.get("id") not in CANCEL:
                    fila_set(job["id"], estado="na fila")
                    if not RUNNING:
                        P.write_status("ligado")
                if job.get("id") in CANCEL:
                    raise Cancelado()
                process_cached_job(job, cfg, event_dir, reg)
                with self.lock:
                    self.did_any = True
            except Cancelado:
                marcar_ignorado(job, reg)
            except Exception as e:
                with self.lock:
                    self.errors += 1
                if job.get("cache"):
                    shutil.rmtree(job["cache"][0].parent, ignore_errors=True)
                log(f"ERRO em {job['parts'][0].name}: {e}\n{traceback.format_exc()}")
                notify("Erro ao estabilizar", f"{job['parts'][0].name}: {e}", sound="Basso")
            finally:
                with reg_lock:
                    for k in job.get("keys", []):
                        INFLIGHT.discard(k)
                fila_del(job.get("id"))
                with self.lock:
                    self.active -= 1
                    self.queued -= 1
                    self.last_event = event_dir.name
                    self._maybe_done()


reg_lock = threading.Lock()
WORKER_STATE = {"fila": 0}

# ---- fila visível no painel (fila.json) e pedidos de remoção (remover.json)
FILA_FILE = APP_DIR / "fila.json"
REMOVER_FILE = APP_DIR / "remover.json"
FILA = {}            # id -> {nome, evento, estado, t, partes}
CANCEL = set()       # ids que o usuário tirou da fila
RUNNING = {}         # id -> processo do Gyroflow em andamento
fila_lock = threading.Lock()


def fila_set(jid, **kw):
    with fila_lock:
        FILA.setdefault(jid, {"id": jid, "t": time.time()}).update(kw)
        _fila_write()


def fila_del(jid):
    with fila_lock:
        FILA.pop(jid, None)
        _fila_write()


def _fila_write():
    try:
        tmp = APP_DIR / f"fila.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(sorted(FILA.values(), key=lambda x: x["t"]), ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, FILA_FILE)
    except Exception:
        pass


def ler_remocoes():
    """O painel pede para tirar vídeos da fila: marca e, se estiver renderizando, para o Gyroflow."""
    if not REMOVER_FILE.exists():
        return
    meu = APP_DIR / f"remover.{os.getpid()}.lendo"
    try:
        os.replace(REMOVER_FILE, meu)
        ids = json.loads(meu.read_text(encoding="utf-8"))
    except Exception:
        ids = []
    finally:
        try:
            meu.unlink(missing_ok=True)
        except Exception:
            pass
    if "*" in ids:  # Cancelar tudo
        with fila_lock:
            ids = list(FILA.keys())
        log(f"  cancelar tudo: {len(ids)} vídeo(s)")
    for jid in ids:
        with fila_lock:
            if jid not in FILA:
                continue  # já terminou: não deixa um item fantasma "removendo" na fila
            CANCEL.add(jid)
            FILA[jid]["estado"] = "removendo"
            _fila_write()
        proc = RUNNING.get(jid)
        if proc and proc.poll() is None:
            P.kill_tree(proc)


PAUSE_FILE = APP_DIR / "pausa.flag"


def pausado():
    return PAUSE_FILE.exists()


class Cancelado(Exception):
    pass


def marcar_ignorado(job, reg, motivo="removido da fila"):
    """Removido pelo usuário: não volta na próxima vez que plugar o cartão."""
    with reg_lock:
        for k in job.get("keys", []):
            if not (isinstance(reg.get(k), dict) and reg[k].get("saida")):  # já pronto antes: mantém
                reg[k] = {"ignorado": True, "motivo": motivo, "data": datetime.now().isoformat(timespec="seconds")}
            INFLIGHT.discard(k)
        save_json(REGISTRY_FILE, reg)
    if job.get("cache"):
        shutil.rmtree(job["cache"][0].parent, ignore_errors=True)
    fila_del(job.get("id"))
    log(f"  removido da fila: {', '.join(p.name for p in job['parts'])}")
INFLIGHT = set()  # arquivos já na fila/cache (evita duplicar se o cartão remontar)
_REG = None


def registro():
    """Um só registro em memória para todos os cartões/pastas (salvo sempre inteiro, sob reg_lock)."""
    global _REG
    with reg_lock:
        if _REG is None:
            _REG = load_json(REGISTRY_FILE, {})
        return _REG


TRC_CODES = {"bt709": 1, "smpte170m": 6, "bt2020-10": 14, "smpte2084": 16, "arib-std-b67": 18}
PRI_CODES = {"bt709": 1, "smpte170m": 6, "bt2020": 9}
MAT_CODES = {"bt709": 1, "smpte170m": 6, "bt2020nc": 9}


def read_source_meta(path: Path):
    """Guarda as informações do bruto antes de juntar/estabilizar."""
    r = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video" and s.get("codec_name") != "mjpeg"), {})
    st = path.stat()
    return {
        "tags": d.get("format", {}).get("tags", {}),
        "pix_fmt": v.get("pix_fmt", ""),
        "range": v.get("color_range"), "trc": v.get("color_transfer"),
        "pri": v.get("color_primaries"), "mat": v.get("color_space"),
        "birth": getattr(st, "st_birthtime", st.st_mtime), "mtime": st.st_mtime,
        "name": path.name,
    }


# ---- corte automático: decolagem / pouso pelo giro --------------------------------------
CORTES_FILE = APP_DIR / "cortes.json"   # cortes feitos à mão no painel: {id: {"in_ms", "out_ms"} | {"sem_corte": true}}


def _qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2)


def analisar_voo(src: Path):
    """Lê a orientação da câmera (sem renderizar, ~1 s) e acha quando o drone decola e pousa.
    Devolve {"in_ms", "out_ms", "dur_ms"} ou None (sem dados de giro / não vale a pena cortar).
    Regra: parado no chão o giro fica perto de 0°/s; voando passa fácil de 6°/s."""
    if not GYROFLOW:
        return None
    out = src.with_name(src.stem + "_giro.json")
    campos = ("{ 'original': { 'gyroscope': false, 'accelerometer': false, 'quaternion': true, 'euler_angles': false },"
              " 'stabilized': { 'quaternion': false, 'euler_angles': false },"
              " 'zooming': { 'minimal_fovs': false, 'fovs': false, 'focal_length': false } }")
    try:
        subprocess.run([GYROFLOW, str(src), "--export-metadata", f"3:{out}", "--export-metadata-fields", campos],
                       capture_output=True, timeout=180)
        d = json.loads(out.read_text(encoding="utf-8"))
    except Exception as e:
        log(f"  corte automático: não consegui ler o giro de {src.name} ({e})")
        return None
    finally:
        out.unlink(missing_ok=True)
    d = [x for x in d if x.get("org_quat")]
    d.sort(key=lambda x: x["frame"])
    if len(d) < 60:
        return None
    t, w = [], []
    for a, b in zip(d, d[1:]):
        dt = (b["timestamp_ms"] - a["timestamp_ms"]) / 1000
        if dt <= 0:
            continue
        qa = a["org_quat"]
        r = _qmul((qa[0], -qa[1], -qa[2], -qa[3]), b["org_quat"])
        ang = 2 * math.atan2(math.sqrt(r[1] ** 2 + r[2] ** 2 + r[3] ** 2), abs(r[0]))
        t.append(b["timestamp_ms"])
        w.append(math.degrees(ang) / dt)
    if not w:
        return None
    dur = d[-1]["timestamp_ms"]
    fps = len(w) / max(1e-3, (t[-1] - t[0]) / 1000)
    jan = max(3, int(fps))  # média de ~1 s
    acum = [0.0]
    for v in w:
        acum.append(acum[-1] + v)
    media = [(acum[min(len(w), i + jan)] - acum[i]) / (min(len(w), i + jan) - i) for i in range(len(w))]
    LIMITE = 6.0  # °/s
    mov = [m > LIMITE for m in media]
    if sum(mov) < 0.2 * len(mov):  # quase tudo parado (tripé, mesa…): não é voo, não corta
        return None
    ini = next(i for i, m in enumerate(mov) if m)
    fim = len(mov) - 1 - next(i for i, m in enumerate(reversed(mov)) if m)
    in_ms = max(0.0, t[ini] - 1500)                       # 1,5 s antes de decolar
    out_ms = min(dur, t[min(len(t) - 1, fim + jan)] + 2000)  # 2 s depois de pousar
    if in_ms < 3000:   # menos de 3 s parado no começo: não vale cortar
        in_ms = 0.0
    if dur - out_ms < 3000:
        out_ms = dur
    if in_ms == 0 and out_ms == dur:
        return None
    return {"in_ms": round(in_ms), "out_ms": round(out_ms), "dur_ms": round(dur)}


def ler_corte_manual(jid):
    try:
        return json.loads(CORTES_FILE.read_text(encoding="utf-8")).get(jid)
    except Exception:
        return None


def tempo_txt(ms):
    s = int(round(ms / 1000))
    return f"{s // 60}:{s % 60:02d}"


def restore_metadata(out: Path, meta, codec):
    """Remux sem recodificar: devolve tags de cor, metadados da câmera e datas do arquivo."""
    fixed = out.with_name(out.stem + "_meta.mp4")
    cmd = [FFMPEG, "-v", "error", "-y", "-i", str(out),
           "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-map_metadata", "0", "-movflags", "+faststart+use_metadata_tags"]
    for k, v in meta["tags"].items():
        if k in ("major_brand", "minor_version", "compatible_brands", "creation_time"):
            continue
        cmd += ["-metadata", f"{k}={v}"]
    cmd += ["-metadata", f"original_filename={meta['name']}"]
    bsf = []
    if meta["trc"] in TRC_CODES:
        bsf.append(f"transfer_characteristics={TRC_CODES[meta['trc']]}")
    if meta["pri"] in PRI_CODES:
        bsf.append(f"colour_primaries={PRI_CODES[meta['pri']]}")
    if meta["mat"] in MAT_CODES:
        bsf.append(f"matrix_coefficients={MAT_CODES[meta['mat']]}")
    if meta["range"] in ("pc", "tv"):
        bsf.append(f"video_full_range_flag={1 if meta['range'] == 'pc' else 0}")
    if bsf:
        name = "hevc_metadata" if "265" in codec else "h264_metadata"
        cmd += ["-bsf:v", f"{name}={':'.join(bsf)}"]
    for flag, val in (("-color_trc", meta["trc"]), ("-color_primaries", meta["pri"]),
                      ("-colorspace", meta["mat"]), ("-color_range", meta["range"])):
        if val and val != "unknown":
            cmd += [flag, val]
    cmd += [str(fixed)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode == 0 and fixed.exists() and fixed.stat().st_size > out.stat().st_size * 0.95:
        os.replace(fixed, out)
    else:
        fixed.unlink(missing_ok=True)
        log(f"  aviso: não consegui regravar metadados ({r.stderr[-200:]}), mantendo arquivo do Gyroflow")
    # datas do arquivo (Finder / Explorer / NLE) iguais às do bruto
    P.set_file_dates(out, meta["birth"], meta["mtime"])
    # confere 10-bit
    r = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=pix_fmt",
                        "-of", "csv=p=0", str(out)], capture_output=True, text=True)
    pf = r.stdout.strip()
    if "10" in meta["pix_fmt"] and "10" not in pf:
        log(f"  ATENÇÃO: original {meta['pix_fmt']} mas saída {pf} (perdeu 10-bit)")
        notify("Atenção: saiu 8-bit", out.name, sound="Basso")


def process_cached_job(job, cfg, event_dir: Path, reg):
    cache_files = job["cache"]
    jobdir = cache_files[0].parent
    src = cache_files[0]
    meta = job.get("meta") or read_source_meta(src)
    jid = job.get("id")
    guardar = bool(cfg.get("guardar_brutos", True)) and not job.get("sem_guardar")
    if len(cache_files) > 1:
        merged = jobdir / (src.stem + "_JUNTO.MP4")
        fila_set(jid, estado="juntando")
        log(f"  juntando {len(cache_files)} partes -> {merged.name}")
        r = subprocess.run([str(MP4_MERGE)] + [str(p) for p in cache_files] + ["--out", str(merged)],
                           capture_output=True, text=True, errors="replace")
        if r.returncode != 0 or not merged.exists():
            raise RuntimeError(f"mp4_merge falhou: {r.stdout[-300:]} {r.stderr[-300:]}")
        if not guardar:
            for p in cache_files:
                p.unlink(missing_ok=True)  # libera espaço
        src = merged
        job["info"] = probe(merged)
    extra = job.get("sufixo_extra", "")
    out_name = src.stem + cfg["sufixo"] + extra + ".mp4"
    if jid in CANCEL:
        raise Cancelado()
    # corte: o que a pessoa marcou no painel manda; senão, o automático (decolagem / pouso)
    trim = None
    manual = ler_corte_manual(jid) if jid else None
    if not manual and job["parts"][0].name in CORTES_NOME:
        a_, b_ = CORTES_NOME.pop(job["parts"][0].name)
        manual = {"in_ms": a_, "out_ms": b_}
    if manual and not manual.get("sem_corte"):
        trim = (manual["in_ms"], manual["out_ms"])
        log(f"  corte marcado no painel: {tempo_txt(trim[0])} → {tempo_txt(trim[1])}")
    elif not manual and cfg.get("cortar_parado", True):
        if len(cache_files) > 1 or "corte_auto" not in job:
            fila_set(jid, estado="analisando")
            job["corte_auto"] = analisar_voo(src)
        c = job.get("corte_auto")
        if c:
            trim = (c["in_ms"], c["out_ms"])
            log(f"  corte automático: {tempo_txt(c['in_ms'])} → {tempo_txt(c['out_ms'])} "
                f"(de {tempo_txt(c['dur_ms'])}; remove o início e o fim parados)")
    fila_set(jid, estado="estabilizando")
    rendered = run_gyroflow(src, cfg, job["info"], jobdir, out_name, jid, trim)
    if manual:  # corte já usado: tira do arquivo
        try:
            d = json.loads(CORTES_FILE.read_text(encoding="utf-8"))
            d.pop(jid, None)
            save_json(CORTES_FILE, d)
        except Exception:
            pass
    restore_metadata(rendered, meta, cfg["codec"])
    final = event_dir / out_name
    if final.exists():
        final = event_dir / (src.stem + cfg["sufixo"] + extra + f"_{datetime.now():%H%M%S}.mp4")
    shutil.move(str(rendered), str(final))
    brutos = []
    if guardar and job.get("brutos"):  # já copiados para <Evento>/BRUTOS: só limpa o cache
        brutos = [str(b) for b in job["brutos"] if Path(b).exists()]
    elif guardar:
        bdir = event_dir / cfg.get("pasta_brutos", "BRUTOS")
        bdir.mkdir(parents=True, exist_ok=True)
        for c in cache_files:
            if not c.exists():
                continue
            dst = nome_bruto(bdir, c)
            try:
                if dst.exists():
                    c.unlink()  # já estava guardado (ex.: refazer a partir da pasta BRUTOS)
                else:
                    shutil.move(str(c), str(dst))
                brutos.append(str(dst))
            except Exception as e:
                log(f"  aviso: não consegui guardar o bruto {c.name}: {e}")
    with reg_lock:
        for k in job["keys"]:
            reg[k] = {"saida": str(final), "data": datetime.now().isoformat(timespec="seconds"),
                      "suavidade": int(cfg.get("suavidade_pct") or 60), "ajustes": ajustes_sig(cfg)}
            if brutos:
                reg[k]["brutos"] = brutos
        save_json(REGISTRY_FILE, reg)
    shutil.rmtree(jobdir, ignore_errors=True)  # limpa o cache (o JUNTO e o que sobrou)
    log(f"  OK -> {final}")
    # "Exportar com cor" ligado no painel: gera também o *_COR.mp4 com os ajustes de cor
    if load_json(CONFIG_FILE, DEFAULT_CONFIG).get("cor_ativa"):
        fila_set(jid, estado="aplicando cor")
        r = subprocess.run([sys.executable, "-u", str(Path(__file__).with_name("cor.py")), str(final)],
                           cwd=str(Path(__file__).parent), capture_output=True, text=True, errors="replace")
        if r.returncode != 0:
            log(f"  aviso: a cor falhou em {final.name}: {(r.stderr or r.stdout)[-300:]}")


def event_path(cfg, nome):
    """Pasta do evento: a que foi escolhida no painel (pasta antiga) ou <pasta_destino>/<nome>."""
    ev = next((e for e in cfg.get("eventos", []) if e["nome"] == nome), None)
    if ev and ev.get("pasta"):
        pasta = Path(ev["pasta"])
        if disco_presente(pasta):
            return pasta
        log(f"  AVISO: o disco de '{pasta}' não está conectado — salvando em {base_destino(cfg) / nome}")
    return base_destino(cfg) / nome


def disco_presente(p: Path):
    """False se a pasta está num HD externo/pen drive que não está conectado."""
    parts = p.parts
    if P.IS_MAC and len(parts) >= 3 and parts[1] == "Volumes":
        return Path(*parts[:3]).exists()
    return Path(p.anchor).exists()


def base_destino(cfg):
    """Pasta escolhida no painel para salvar; se o disco dela não estiver conectado, usa a padrão (e avisa no log)."""
    base = Path(cfg.get("pasta_destino") or P.saida_dir())
    if not disco_presente(base):
        log(f"  AVISO: o disco de '{base}' não está conectado — salvando em {P.saida_dir()}")
        return P.saida_dir()
    return base


def find_event(cfg, t_ini, t_fim):
    """Evento já conhecido cujas gravações estão perto (pela data/hora) destas."""
    margem = cfg["horas_novo_evento"] * 3600
    for ev in cfg.get("eventos", []):
        if t_ini <= ev["fim"] + margem and t_fim >= ev["inicio"] - margem:
            return ev
    return None


def save_events(cfg):
    """Grava só eventos/último evento, relendo o arquivo (não desfaz mudanças feitas pelo app, ex.: suavidade)."""
    cur = load_json(CONFIG_FILE, DEFAULT_CONFIG)
    cur["eventos"] = cfg.get("eventos", [])
    cur["ultimo_evento"] = cfg.get("ultimo_evento")
    save_json(CONFIG_FILE, cur)


SO_ARQUIVOS = {}  # pasta -> nomes: arquivos soltos no app (só esses, não a pasta toda)
CORTES_NOME = {}  # nome do bruto -> [in_ms, out_ms] marcado no visor antes de estabilizar


def handle_card(vol: Path, worker: Worker, refazer=False):
    cfg = load_json(CONFIG_FILE, DEFAULT_CONFIG)
    pct = int(cfg.get("suavidade_pct") or 60)
    sig = ajustes_sig(cfg)
    vname = P.volume_label(vol)
    reg = registro()
    vids = scan_card(vol)
    so = SO_ARQUIVOS.pop(str(vol), None) if refazer == "pasta" else None
    if so:
        vids = [(c, f) for c, f in vids if f.name in so]
    if not vids:
        if refazer:
            notify(vname, "Nenhum vídeo da GoPro/O4 neste cartão.")
        return

    def precisa(f):
        k = file_key(f)
        if k in INFLIGHT:
            return False
        if k in reg and reg[k].get("ignorado") and refazer != "pasta":
            return False  # o usuário tirou da fila
        if refazer == "pasta":  # o usuário escolheu a pasta: estabiliza tudo dela, mesmo o que já foi feito
            return True
        if refazer == "antigos":  # só o que foi feito com a estabilização antiga (lente/suavização erradas)
            return k in reg and not reg[k].get("ajustes")
        if refazer:  # só o que já foi feito com outros ajustes
            return k in reg and reg[k].get("ajustes") != sig
        return k not in reg

    with reg_lock:
        pending = [(c, f) for c, f in vids if precisa(f)]
        for _, f in pending:
            INFLIGHT.add(file_key(f))
    if refazer:
        log(f"Cartão {vname}: refazer com os ajustes atuais ({sig}) — {len(pending)} vídeo(s)")
        if not pending:
            notify(vname, "Nada para refazer: os vídeos deste cartão já estão com os ajustes atuais (ou ainda não foram estabilizados).")
            return
        notify(vname, f"Refazendo {len(pending)} vídeo(s) com os ajustes atuais…")
    else:
        log(f"Cartão {vname}: {len(vids)} vídeos, {len(pending)} novos")
        if not pending:
            antigos = [f for _, f in vids if file_key(f) in reg and not reg[file_key(f)].get("ajustes")
                       and not reg[file_key(f)].get("ignorado") and file_key(f) not in INFLIGHT]
            if cfg.get("refazer_antigos") and antigos:
                log(f"  {len(antigos)} arquivo(s) feitos com a estabilização antiga — refazendo sozinho")
                return handle_card(vol, worker, refazer="antigos")
            notify(vname, "Nada novo: tudo já foi estabilizado ou já está na fila.")
            return

    try:
        jobs = group_files(pending, cfg)
    except Exception:
        with reg_lock:
            for _, f in pending:
                INFLIGHT.discard(file_key(f))
        raise
    for job in jobs:
        if refazer == "pasta":
            job["sem_guardar"] = True  # os brutos já estão nessa pasta
        if refazer:
            prop = ajustes(cfg)["p"]
            job["sufixo_extra"] = f"_{pct}" + ("" if prop == "original" else "_" + prop.replace(":", "x"))  # ex.: _stabilized_60.mp4, ao lado do anterior
        job["meta"] = read_source_meta(job["parts"][0])  # infos do arquivo no cartão
        job["t"] = job["meta"]["birth"]
    jobs.sort(key=lambda j: j["t"])

    # separa por sessão de gravação: intervalo grande entre takes = outro evento
    sessions = []
    for job in jobs:
        if sessions and job["t"] - sessions[-1][-1]["t"] <= cfg["horas_novo_evento"] * 3600:
            sessions[-1].append(job)
        else:
            sessions.append([job])

    plan = []
    fixo = cfg.get("evento_fixo") if isinstance(cfg.get("evento_fixo"), dict) else None
    no_cartao = "DCIM" in [x.upper() for x in vol.parts]
    if refazer == "pasta" and not no_cartao:  # saída na própria pasta (ou no evento, se for a pasta BRUTOS)
        dest = vol.parent if vol.name.upper() == str(cfg.get("pasta_brutos", "BRUTOS")).upper() else vol
        fixo = {"nome": dest.name, "pasta": str(dest)}
    # vídeos soltos que estão num cartão (DCIM): nunca grava no cartão — vai para o projeto, como cartão plugado
    for sess in sessions:
        t_ini, t_fim = sess[0]["t"], sess[-1]["t"]
        dia = datetime.fromtimestamp(t_ini).strftime("%d/%m/%Y %H:%M")
        if fixo and fixo.get("nome"):  # escolhido no painel: "Novo evento" ou "Pasta antiga"
            ev = next((e for e in cfg.get("eventos", []) if e["nome"] == fixo["nome"]), None)
            if not ev:
                ev = {"nome": fixo["nome"], "inicio": t_ini, "fim": t_fim}
                cfg.setdefault("eventos", []).append(ev)
            if fixo.get("pasta"):
                ev["pasta"] = fixo["pasta"]
            log(f"  sessão de {dia}: destino escolhido no painel '{ev['nome']}'")
        else:
            ev = find_event(cfg, t_ini, t_fim)
        if fixo and fixo.get("nome"):
            pass
        elif ev:
            log(f"  sessão de {dia}: evento conhecido '{ev['nome']}' (sem perguntar)")
        else:
            # só pergunta quando é evento novo; se ninguém responder, usa o nome padrão
            padrao = "Evento " + datetime.fromtimestamp(t_ini).strftime("%d-%m-%Y")
            desc = f"{vname} — {len(sess)} vídeo(s) gravados em {dia}"
            nome = ask_event_name(padrao, desc)
            if not nome:
                log(f"  sessão de {dia} ignorada pelo usuário")
                continue
            ev = next((e for e in cfg.get("eventos", []) if e["nome"] == nome), None)
            if not ev:
                ev = {"nome": nome, "inicio": t_ini, "fim": t_fim}
                cfg.setdefault("eventos", []).append(ev)
        ev["inicio"], ev["fim"] = min(ev["inicio"], t_ini), max(ev["fim"], t_fim)
        cfg["ultimo_evento"] = ev["nome"]
        save_events(cfg)
        plan.append((ev["nome"], sess))

    # o que o usuário ignorou volta a ficar disponível para o próximo plug
    planned = {file_key(p) for _, sess in plan for j in sess for p in j["parts"]}
    with reg_lock:
        for _, f in pending:
            if file_key(f) not in planned:
                INFLIGHT.discard(file_key(f))
    if not plan:
        return
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    all_jobs = [j for _, s in plan for j in s]
    total = sum(p.stat().st_size for j in all_jobs for p in j["parts"])
    free = shutil.disk_usage(CACHE_ROOT).free
    copy_all_first = free > total * 2 + cfg["folga_disco_gb"] * 1e9  # bruto + render
    nomes = ", ".join(sorted({n for n, _ in plan}))
    try:  # destino em outro disco (ex.: HD externo): confere o espaço lá também
        dest = event_path(cfg, plan[0][0])
        raiz = dest
        while not raiz.exists() and raiz != raiz.parent:
            raiz = raiz.parent
        if raiz.stat().st_dev != CACHE_ROOT.stat().st_dev and shutil.disk_usage(raiz).free < total * 2:
            notify("Pouco espaço no destino", f"{raiz} tem só {shutil.disk_usage(raiz).free / 1e9:.0f} GB livres "
                   f"para {total / 1e9:.0f} GB de vídeo (+ estabilizados).", sound="Basso")
    except Exception:
        pass
    notify(nomes, f"Copiando {len(all_jobs)} vídeo(s) ({total / 1e9:.1f} GB)…")
    worker.hold()
    try:
        _copy_and_queue(plan, all_jobs, cfg, reg, worker, copy_all_first, nomes)
    finally:
        worker.release(plan[-1][0])


def _copy_and_queue(plan, all_jobs, cfg, reg, worker, copy_all_first, nomes):
    enviados = set()
    try:
        _copiar(plan, all_jobs, cfg, reg, worker, copy_all_first, nomes, enviados)
    except Exception as e:
        log(f"ERRO na cópia do cartão: {e}\n{traceback.format_exc()}")
        notify("Erro na cópia", str(e), sound="Basso")
    finally:  # o que não foi para o render sai da fila (e pode ser copiado de novo)
        for job in all_jobs:
            if job.get("id") in enviados:
                continue
            with reg_lock:
                for k in job.get("keys") or [file_key(p) for p in job["parts"]]:
                    INFLIGHT.discard(k)
            if job.get("cache"):
                shutil.rmtree(job["cache"][0].parent, ignore_errors=True)
            if job.get("id"):
                fila_del(job["id"])


def _copiar(plan, all_jobs, cfg, reg, worker, copy_all_first, nomes, enviados):

    n = 0
    k0 = 0
    for event, sess in plan:  # tudo aparece na fila do painel já de cara
        for job in sess:
            k0 += 1
            job["id"] = f"{time.time():.3f}-{k0}"
            job["keys"] = [file_key(p) for p in job["parts"]]
            fila_set(job["id"], nome=job["parts"][0].stem + ("_JUNTO" if len(job["parts"]) > 1 else ""),
                     evento=event, estado="aguardando cópia", partes=[p.name for p in job["parts"]],
                     gb=round(sum(p.stat().st_size for p in job["parts"]) / 1e9, 2))
    for event, sess in plan:
        event_dir = event_path(cfg, event)
        event_dir.mkdir(parents=True, exist_ok=True)
        for job in sess:
            n += 1
            if job["id"] in CANCEL:
                marcar_ignorado(job, reg)
                continue
            fila_set(job["id"], estado="copiando")
            jobdir = CACHE_ROOT / f"{datetime.now():%Y%m%d_%H%M%S}_{n:03d}_{job['parts'][0].stem}"
            jobdir.mkdir(parents=True, exist_ok=True)
            job["cache"] = []
            guardar = bool(cfg.get("guardar_brutos", True)) and not job.get("sem_guardar")
            job["brutos"] = []
            try:
                for p in job["parts"]:
                    if job["id"] in CANCEL:
                        raise Cancelado()
                    dst = jobdir / p.name
                    if guardar:
                        # o bruto vai direto para <Evento>/BRUTOS (aparece na hora); o cache do Gyroflow
                        # recebe um link do mesmo arquivo (mesmo disco: instantâneo e sem ocupar espaço a mais)
                        bdir = event_dir / cfg.get("pasta_brutos", "BRUTOS")
                        bdir.mkdir(parents=True, exist_ok=True)
                        bdst = nome_bruto(bdir, p)
                        mesmo_disco = bdir.stat().st_dev == jobdir.stat().st_dev
                        if mesmo_disco:
                            if not bdst.exists():
                                copy_verified(p, bdst)
                            copy_verified(bdst, dst)  # link instantâneo
                        else:  # HD externo: lê o cartão uma vez só (cartão -> cache -> HD)
                            copy_verified(p, dst)
                            if not bdst.exists():
                                copy_verified(dst, bdst)
                        job["brutos"].append(bdst)
                    else:
                        copy_verified(p, dst)
                    job["cache"].append(dst)
            except Cancelado:
                shutil.rmtree(jobdir, ignore_errors=True)
                job["cache"] = []
                marcar_ignorado(job, reg)
                continue
            except Exception as e:
                log(f"ERRO copiando {job['parts'][0].name}: {e}")
                notify("Erro na cópia", f"{job['parts'][0].name}: {e}", sound="Basso")
                shutil.rmtree(jobdir, ignore_errors=True)
                with reg_lock:
                    for k in job["keys"]:
                        INFLIGHT.discard(k)
                fila_del(job["id"])
                continue
            log(f"  copiado [{n}/{len(all_jobs)}] {', '.join(p.name for p in job['parts'])} -> {event}")
            extra = {"arquivos": [str(c) for c in job["cache"]]}
            if len(job["cache"]) == 1 and cfg.get("cortar_parado", True):
                fila_set(job["id"], estado="analisando")
                job["corte_auto"] = analisar_voo(job["cache"][0])
                if job["corte_auto"]:
                    extra["corte_auto"] = job["corte_auto"]
            fila_set(job["id"], **extra)
            if not WORKER_STATE.get("fila"):
                P.write_status("copiando", f"{n}/{len(all_jobs)} · {job['parts'][0].name}", evento=event)
            fila_set(job["id"], estado="na fila")
            if copy_all_first:
                enviados.add(job["id"])
                worker.submit(job, cfg, event_dir, reg)
            else:
                try:  # pouco espaço: processa um por vez
                    process_cached_job(job, cfg, event_dir, reg)
                    with worker.lock:
                        worker.did_any = True
                except Cancelado:
                    marcar_ignorado(job, reg)
                except Exception as e:
                    with worker.lock:
                        worker.errors += 1
                    log(f"ERRO: {e}")
                    notify("Erro ao estabilizar", f"{job['parts'][0].name}: {e}", sound="Basso")
                    shutil.rmtree(jobdir, ignore_errors=True)
                finally:
                    with reg_lock:
                        for k in job["keys"]:
                            INFLIGHT.discard(k)
                    fila_del(job["id"])
    notify(nomes, "Cópia terminada — pode tirar o cartão. Estabilizando…", sound="Hero")


def main():
    global GYROFLOW
    APP_DIR.mkdir(parents=True, exist_ok=True)
    lock = P.SingleInstance(APP_DIR / "motor.lock")  # só UM motor rodando
    if not lock.ok:
        print("já está rodando — saindo")
        return
    PID_FILE.write_text(str(os.getpid()))
    if not CONFIG_FILE.exists():
        save_json(CONFIG_FILE, DEFAULT_CONFIG)
    cfg = load_json(CONFIG_FILE, DEFAULT_CONFIG)
    GYROFLOW = P.find_gyroflow(cfg)
    if not GYROFLOW:
        log("ERRO: Gyroflow não encontrado. Instale o Gyroflow ou coloque o caminho em gyroflow_path no config.json")
        notify("Gyroflow não encontrado", "Instale o Gyroflow (gyroflow.xyz) e abra o Gyroflow Auto de novo.", sound="Basso")
        P.write_status("erro", "Gyroflow não encontrado")
        return
    # começa sempre sem pausa e sem pedidos velhos de remoção
    PAUSE_FILE.unlink(missing_ok=True)
    REMOVER_FILE.unlink(missing_ok=True)
    _fila_write()
    # limpa cache de execuções interrompidas
    if CACHE_ROOT.exists():
        for d in CACHE_ROOT.iterdir():
            shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink(missing_ok=True)
    log(f"=== Gyroflow Auto iniciado ({sys.platform}) — Gyroflow {P.gyroflow_versao(GYROFLOW) or ''}: {GYROFLOW} ===")
    # padrão do Gyroflow com lente fixa = todas as câmeras usam essa lente (estabilização ruim)
    try:
        pre = P.gyro_default_preset()
        cal = json.load(open(pre, encoding="utf-8")).get("calibration_data") if pre else None
        if cal and (cal.get("camera_brand") or cal.get("camera_model")):
            lente = f"{cal.get('camera_brand', '')} {cal.get('camera_model', '')}".strip()
            log(f"ATENÇÃO: o padrão salvo do Gyroflow tem a lente '{lente}' fixa — vale para TODAS as câmeras. "
                f"Abra o Gyroflow, carregue um vídeo sem lente definida e salve o padrão de novo (ou apague {pre}).")
            notify("Atenção: lente fixa no Gyroflow",
                   f"O padrão do Gyroflow força a lente {lente} em todas as câmeras. Veja o log.", sound="Basso")
    except Exception:
        pass
    P.write_status("ligado")
    notify("Ligado", "Esperando cartão de memória…")
    worker = Worker()
    busy = set()

    def acordado():
        """Enquanto copia ou estabiliza, não deixa o computador dormir (renova a cada 60 s)."""
        while True:
            if worker.active > 0 or RUNNING or busy:
                P.manter_acordado(90)
            time.sleep(60)

    threading.Thread(target=acordado, daemon=True).start()

    def process(key, vol, refazer=False):
        try:
            handle_card(vol, worker, refazer)
        except Exception as e:
            log(f"ERRO no cartão {key}: {e}\n{traceback.format_exc()}")
            notify("Erro", str(e), sound="Basso")
        finally:
            busy.discard(key)

    def start(key, vol, refazer=False):
        if (vol / "DCIM").is_dir() and key not in busy:
            busy.add(key)
            threading.Thread(target=process, args=(key, vol, refazer), daemon=True).start()
            return True
        return False

    seen = P.mounted_volumes()  # cartões já plugados quando abriu: processa também
    for k, v in sorted(seen.items()):
        start(k, v)

    estado = {"seen": seen}

    def passo():
        seen = estado["seen"]
        now = P.mounted_volumes()
        for k in sorted(set(now) - set(seen)):
            time.sleep(2)  # dá tempo de montar
            start(k, now[k])
        estado["seen"] = seen = now
        ler_remocoes()
        if REDO_FLAG.exists():  # pedido do app: refazer o cartão plugado (ou uma pasta) com os ajustes atuais
            meu = APP_DIR / f"refazer.{os.getpid()}.lendo"
            try:
                os.replace(REDO_FLAG, meu)
                pedido = json.loads(meu.read_text(encoding="utf-8") or "{}")
            except Exception:
                pedido = {}
            try:
                meu.unlink(missing_ok=True)
            except Exception:
                pass
            pasta = Path(pedido["pasta"]) if isinstance(pedido, dict) and pedido.get("pasta") else None
            if pasta and pedido.get("so"):
                SO_ARQUIVOS[str(pasta)] = set(pedido["so"])
            if pasta and isinstance(pedido.get("cortes"), dict):
                CORTES_NOME.update(pedido["cortes"])
            if pasta:
                if not pasta.is_dir():
                    notify("Refazer", f"Pasta não encontrada: {pasta.name}", sound="Basso")
                else:
                    k = "pasta:" + str(pasta)
                    if k not in busy:
                        busy.add(k)
                        threading.Thread(target=process, args=(k, pasta, "pasta"), daemon=True).start()
                return
            cards = {k: v for k, v in now.items() if (v / "DCIM").is_dir()}
            if not cards:
                notify("Refazer", "Plugue o cartão primeiro e peça de novo.", sound="Basso")
            for k, v in sorted(cards.items()):
                if not start(k, v, refazer=True):
                    notify("Refazer", "Esse cartão ainda está sendo copiado — peça de novo quando a cópia terminar.")

    while True:
        time.sleep(3)
        try:
            passo()
        except Exception as e:  # nunca deixa o motor cair por um erro pontual
            log(f"ERRO no laço principal: {e}\n{traceback.format_exc()}")
            time.sleep(5)


if __name__ == "__main__":
    def bye(*_):
        for proc in list(RUNNING.values()):
            try:
                P.suspend(proc, False)  # se estava pausado, solta antes de matar
                P.kill_tree(proc)
            except Exception:
                pass
        try:
            if PID_FILE.read_text().strip() == str(os.getpid()):
                PID_FILE.unlink()
            P.write_status("desligado")
        except Exception:
            pass
        sys.exit(0)
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    main()

"""Gyroflow: preset a partir dos ajustes do clipe, render com pausa/cancelar, giro e corte de decolagem."""
import json
import math
import os
import re
import shutil
import subprocess
import uuid
import threading
import time
from pathlib import Path

from . import plataforma as P
from . import previa as PV
from .base import CACHE, log
from .midia import tamanho_saida, taxa_mbps

_EXE = {"caminho": None, "usado": None}
NUCLEOS_TOCANDO = 3   # com todos, trocar de motor no meio da reprodução derrubava quadros; com 3 leva só +0,5 s
tela_tocando_ate = 0.0   # (time.monotonic) o visor avisa enquanto a prévia toca


def _com_calma():
    """As perguntas ao Gyroflow (giro, lente) feitas enquanto a prévia toca deixam o processador para a tela."""
    if time.monotonic() >= tela_tocando_ate:
        return {}
    return {"env": dict(os.environ, RAYON_NUM_THREADS=str(NUCLEOS_TOCANDO))}


def gyroflow(preferido=""):
    """Caminho do Gyroflow (o escolhido nos ajustes do app, senão o instalado)."""
    if preferido and Path(preferido).exists():
        _EXE["usado"] = preferido
        return preferido
    if not _EXE["caminho"] or not Path(_EXE["caminho"]).exists():
        _EXE["caminho"] = P.find_gyroflow({"gyroflow_path": preferido or ""})
    _EXE["usado"] = _EXE["caminho"]
    return _EXE["caminho"]


def da_loja():
    """O Gyroflow em uso é o da App Store (só lê dentro da pasta dele)?"""
    return P.gyroflow_da_loja(_EXE.get("usado") or gyroflow())


def _dentro(src: Path):
    s = str(src)
    return s.startswith(str(P.GYRO_DATA)) or s.startswith(str(CACHE))


def _rascunho(src: Path):
    """Onde ficam os arquivos passageiros das leituras: junto do vídeo quando ele já está na pasta de trabalho;
    senão na pasta de trabalho do app — nada é escrito no cartão nem na pasta do projeto."""
    if _dentro(src):
        return Path(src).parent
    d = CACHE / "leituras"
    d.mkdir(parents=True, exist_ok=True)
    return d


_LINK = threading.Lock()


def no_alcance(src: Path, area: Path):
    """O Gyroflow da App Store só abre arquivos dentro da pasta dele: link (mesmo disco) ou cópia.
    O do site lê o arquivo onde ele estiver (cartão, HD), sem cópia nenhuma.
    Uma coisa por vez: a prévia, o recorte e o render pedem o mesmo link ao mesmo tempo."""
    src = Path(src)
    if not P.IS_MAC or _dentro(src) or not da_loja():
        return src, False
    if not src.exists():
        raise FileNotFoundError(f"o vídeo original sumiu: {src}")
    with _LINK:
        for tentativa in range(3):
            area.mkdir(parents=True, exist_ok=True)
            alvo = area / src.name
            try:
                if alvo.exists() and alvo.stat().st_size == src.stat().st_size:
                    return alvo, True
                tmp = area / f".{uuid.uuid4().hex[:8]}{src.suffix}"
                try:
                    os.link(src, tmp)
                except OSError:
                    shutil.copy2(src, tmp)
                os.replace(tmp, alvo)
                return alvo, True
            except FileNotFoundError:
                if tentativa == 2:
                    raise
                time.sleep(0.3)


def preset(estab: dict, saida: dict, info: dict, pasta_saida: Path, nome_saida: str, src: Path = None,
           trecho=None, largura_max=None, suavizar_tudo=True):
    """Preset do Gyroflow (texto JSON) com os ajustes DESTE clipe. Devolve (preset, parametros_-p)."""
    stab = {}
    try:
        base = P.gyro_default_preset()
        if base:
            with open(base, encoding="utf-8") as f:
                stab = json.load(f).get("stabilization", {}) or {}
    except (OSError, ValueError):
        stab = {}
    # leitura do sensor (rolling shutter): quem decide é o próprio Gyroflow, igual a importar na mão.
    # O default.gyroflow do usuário pode trazer o valor de outra câmera; forçar o 'SROT' da GoPro (24 ms
    # na HERO12) deixava gelatina nas bordas (céu) — o Gyroflow sozinho usa 0 nela e fica limpo.
    for k in ("frame_readout_time", "frame_readout_direction"):
        stab.pop(k, None)
    u = max(0, min(100, int(estab.get("uniformidade", 60))))
    c = max(0, min(100, int(estab.get("velocidade_corte", 50))))
    stab["method"] = "Plain 3D"   # constante: o "Default" dava trancos no yaw em órbitas
    stab["smoothing_params"] = [{"name": "time_constant", "value": round(0.3 + 0.7 * u / 100, 3)},
                                {"name": "trim_range_only", "value": 0.0 if suavizar_tudo else 1.0}]
    stab["adaptive_zoom_window"] = -1 if estab.get("corte_estatico") else round(0.5 + 9.5 * (1 - c / 100), 2)
    stab["lens_correction_amount"] = max(0, min(100, int(estab.get("correcao_lente", 100)))) / 100
    stab["horizon_lock_amount"] = 100 if estab.get("horizonte") else 0
    stab["horizon_lock_roll"] = 0
    ow, oh = tamanho_saida(info["largura"], info["altura"], estab.get("proporcao", "original"))
    if largura_max and max(ow, oh) > largura_max:   # prévia pequena
        k = largura_max / max(ow, oh)
        ow, oh = int(ow * k) // 2 * 2, int(oh * k) // 2 * 2
    mbps = taxa_mbps(saida.get("bitrate_mbps"), info.get("bitrate"))
    out = {
        "codec": saida.get("codec", "H.265/HEVC"), "codec_options": "", "bitrate": mbps, "use_gpu": True,
        "audio": bool(saida.get("audio", True) and info.get("audio")), "audio_codec": "AAC",
        "interpolation": saida.get("interpolacao", "Lanczos4"),
        "output_folder": P.output_folder_url(pasta_saida), "output_filename": nome_saida,
        "output_width": ow, "output_height": oh,
        "preserve_other_tracks": False, "pad_with_black": False, "export_trims_separately": False,
        "keyframe_distance": 1, "encoder_options": "",
    }
    p = {"version": 2, "output": out, "stabilization": stab}
    if trecho:
        p["trim_ranges_ms"] = [[float(trecho[0]), float(trecho[1])]]
    return p, {k: out[k] for k in ("output_folder", "output_filename", "output_width", "output_height")}


class Cancelado(Exception):
    pass


class Travou(RuntimeError):
    """O Gyroflow parou de responder (foi encerrado); vale tentar de novo."""


SEM_RESPOSTA_S = 240   # o Gyroflow avisa o progresso várias vezes por segundo; 4 min calado = travado


def renderizar(exe, src: Path, p: dict, params: dict, duracao_s, progresso=None, pausado=None, cancelado=None,
               gpu=None):
    """Roda o Gyroflow. progresso(pct, eta_s); pausado()/cancelado() são consultados o tempo todo.
    A pausa congela o processo (continua de onde parou). Devolve o arquivo de saída."""
    cmd = [exe, str(src), "-f", "--stdout-progress", "--preset", json.dumps(p), "-p", json.dumps(params)]
    if gpu is not None:
        cmd += ["-b", str(gpu)]
    limite = max(900, duracao_s * 10)
    # relógio que não anda com o Mac dormindo: bloquear/fechar a tampa não conta como Gyroflow lento
    t0 = time.monotonic()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                            **P.popen_group_kwargs(), **P.escondido())
    estado = {"pausa": 0.0, "travou": False, "erro": None, "ultima": "", "visto": time.monotonic()}
    fim = threading.Event()

    def vigia():
        while not fim.wait(0.3):
            if cancelado and cancelado():
                P.kill_tree(proc)
                return
            if pausado and pausado() and proc.poll() is None:
                P.suspend(proc, True)
                ini = time.monotonic()
                while pausado() and not (cancelado and cancelado()) and not fim.is_set():
                    time.sleep(0.3)
                P.suspend(proc, False)
                estado["pausa"] += time.monotonic() - ini
                estado["visto"] = time.monotonic()
            calado = time.monotonic() - estado["visto"]   # sem dizer nada (depois do Mac acordar, a placa de vídeo às vezes some)
            if proc.poll() is None and (time.monotonic() - t0 - estado["pausa"] > limite or calado > SEM_RESPOSTA_S):
                estado["travou"] = True
                P.kill_tree(proc)
                return
    threading.Thread(target=vigia, daemon=True).start()
    for linha in proc.stdout:
        estado["visto"] = time.monotonic()
        estado["ultima"] = linha.strip() or estado["ultima"]
        m = re.search(r"Rendering progress: (\d+)/(\d+) frames \(([\d.]+)%\)(?: ETA ([\d.]+)s)?", linha)
        if m and progresso:
            progresso(float(m.group(3)), float(m.group(4) or 0))
        # o Gyroflow trava em vez de sair quando dá erro: detecta e mata
        if re.search(r"\[ERROR\] \[[0-9a-f]{8}\] Error", linha) or "Unable to read the video file" in linha:
            estado["erro"] = linha.strip()
            P.kill_tree(proc)
            break
    fim.set()
    proc.wait()
    if cancelado and cancelado():
        raise Cancelado()
    if estado["travou"]:
        raise Travou("o Gyroflow parou de responder")
    if estado["erro"]:
        raise RuntimeError(f"o Gyroflow deu erro: {estado['erro']}")
    return proc.returncode, estado["ultima"]


CAMPOS_GIRO = ("{ 'original': { 'gyroscope': false, 'accelerometer': %s, 'quaternion': true, "
               "'euler_angles': false }, 'stabilized': { 'quaternion': %s, 'euler_angles': false }, "
               "'zooming': { 'minimal_fovs': false, 'fovs': %s, 'focal_length': false } }")


def giro(exe, src_no_alcance: Path, p=None, estabilizado=True, timeout=300, acelerometro=False):
    """Lê do Gyroflow, sem renderizar (~2 s), a orientação de cada quadro (e a estabilizada + zoom)."""
    saida = _rascunho(src_no_alcance) / (src_no_alcance.stem + f".giro{uuid.uuid4().hex[:10]}.json")   # nome único: duas leituras ao mesmo tempo não se apagam
    cmd = [exe, str(src_no_alcance)]
    if p is not None:
        cmd += ["--preset", json.dumps(p)]
    v = "true" if estabilizado else "false"
    cmd += ["--export-metadata", f"3:{saida}", "--export-metadata-fields", CAMPOS_GIRO % ("true" if acelerometro else "false", v, v),
            "-f"]   # -f: o que sobrou de uma estabilização interrompida não barra a leitura (file_exists)
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, **_com_calma(), **P.escondido())
        if not saida.exists():
            raise RuntimeError("o Gyroflow não devolveu o giro deste vídeo"
                               + (f" ({r.stderr.decode(errors='ignore').strip().splitlines()[-1][:160]})" if r.stderr.strip() else ""))
        return json.loads(saida.read_text(encoding="utf-8"))
    finally:
        saida.unlink(missing_ok=True)


def giro_bruto(exe, src_no_alcance: Path, timeout=600):
    """Giro de alta taxa (~2 mil por segundo) e o tempo de leitura do sensor, para o anti-jello do motor FlowFPV.
    Devolve (tempos_us, quaternions, leitura_ms) ou None."""
    saida = _rascunho(src_no_alcance) / (src_no_alcance.stem + f".bruto{uuid.uuid4().hex[:10]}.json")
    campos = '{"original": {"gyroscope": false, "accelerometer": false, "quaternion": true}, "stabilized": {}, "zooming": {}}'
    try:
        subprocess.run([exe, str(src_no_alcance), "--export-metadata", f"2:{saida}", "--export-metadata-fields", campos, "-f"],
                       capture_output=True, timeout=timeout, **_com_calma(), **P.escondido())
        if not saida.exists():
            return None
        d = json.loads(saida.read_text(encoding="utf-8"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    finally:
        saida.unlink(missing_ok=True)
    q = d.get("quaternions") or {}
    if len(q) < 100:
        return None
    ks = sorted(q, key=int)
    return [int(k) for k in ks], [q[k] for k in ks], d.get("frame_readout_time")


_SELO = "com.apple.security.private.scoped-bookmark-token"


def _selo(src: Path, tirar=False):
    """Ao salvar um projeto o Gyroflow marca o vídeo com um atributo do macOS; em cartão (exFAT/FAT) isso vira
    um arquivo oculto "._nome". Diz se a marca já existia; `tirar` apaga a que acabou de ser criada."""
    if not P.IS_MAC:
        return True
    try:
        if tirar:
            subprocess.run(["/usr/bin/xattr", "-d", _SELO, str(src)], capture_output=True, timeout=10)
            return False
        r = subprocess.run(["/usr/bin/xattr", str(src)], capture_output=True, text=True, timeout=10)
        return _SELO in r.stdout
    except Exception:
        return True


def lente(exe, src_no_alcance: Path, p: dict):
    """Perfil da lente que o Gyroflow usa para este vídeo (para a prévia ficar igual)."""
    d = projeto_lente(exe, src_no_alcance, p)
    cal = d.get("calibration_data") or {}
    return {"perfil": PV.lente_do_projeto(d), "leitura_ms": (d.get("stabilization") or {}).get("frame_readout_time")
            or cal.get("frame_readout_time"), "fps": (d.get("video_info") or {}).get("fps")}


def projeto_lente(exe, src_no_alcance: Path, p: dict, timeout=300):
    """O projeto .gyroflow que o Gyroflow monta para este vídeo (lente, leitura do sensor). O arquivo passageiro
    fica na pasta de trabalho do app, nunca no cartão; vazio ({}) se o Gyroflow não gerou nada."""
    src_no_alcance = Path(src_no_alcance)
    nome = src_no_alcance.stem + f".perfil{uuid.uuid4().hex[:10]}"
    q = json.loads(json.dumps(p))
    pasta = _rascunho(src_no_alcance)
    q["output"]["output_folder"] = P.output_folder_url(pasta)
    q["output"]["output_filename"] = nome + ".mp4"
    proj = pasta / (nome + ".gyroflow")
    ao_lado = src_no_alcance.parent / (nome + ".gyroflow")   # algumas versões gravam junto do vídeo
    limpar = not _dentro(src_no_alcance) and not _selo(src_no_alcance)   # lendo do cartão: não deixa rastro nele
    try:
        subprocess.run([exe, str(src_no_alcance), "--preset", json.dumps(q), "--export-project", "1", "-f"],
                       capture_output=True, timeout=timeout, **_com_calma(), **P.escondido())
        return PV.carregar_projeto(proj if proj.exists() or not ao_lado.exists() else ao_lado)
    finally:
        proj.unlink(missing_ok=True)
        if ao_lado != proj:
            try:
                ao_lado.unlink(missing_ok=True)
            except OSError:
                pass
        if limpar:
            _selo(src_no_alcance, tirar=True)


def _qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2)


FOLGA_VOO_MS = 2500   # o vídeo começa 2,5 s depois de decolar e termina 2,5 s antes de pousar
REGRA_VOO = 4         # muda quando a detecção muda: recortes antigos são recalculados
SEM_VOO = {"folga_ms": FOLGA_VOO_MS, "regra": REGRA_VOO}   # analisado: não é voo, usa o vídeo todo


def voo_atual(auto):
    """O recorte guardado é desta regra? (None ou de uma regra antiga = precisa calcular de novo)"""
    return auto is not None and (auto.get("folga_ms"), auto.get("regra")) == (FOLGA_VOO_MS, REGRA_VOO)


def voo_pelo_arquivo(dados_giro, folga_ms=FOLGA_VOO_MS):
    """DJI O4: a câmera começa a gravar quando decola e para quando pousa. O voo é o arquivo todo: corta só a
    folga no começo e no fim (adivinhar pelo giro errava o pouso)."""
    ts = [x["timestamp_ms"] for x in dados_giro if x.get("timestamp_ms") is not None]
    dur = max(ts) if ts else 0
    if dur < 4 * folga_ms:      # curto demais para cortar dos dois lados
        return None
    return {"in_ms": round(folga_ms), "out_ms": round(dur - folga_ms), "dur_ms": round(dur),
            "decolou_ms": 0, "pousou_ms": round(dur), "folga_ms": folga_ms, "regra": REGRA_VOO, "pelo_arquivo": True}


def achar_voo(dados_giro, folga_ms=FOLGA_VOO_MS, limiar=6.0, camera=None):
    """Decolagem e pouso de drone (FPV com GoPro ou DJI). O vídeo final começa 2,5 s DEPOIS de sair do chão e
    termina 2,5 s ANTES de tocar o chão.
    Voando, o motor vibra a câmera o tempo todo (acelerômetro) e a câmera gira; no chão, com o motor desligado,
    fica tudo parado. Trechos curtos de movimento (apertar o botão da GoPro, pegar o drone na mão) não contam.
    Devolve {"in_ms", "out_ms", "dur_ms", "decolou_ms", "pousou_ms"} ou None (não é voo / não vale cortar)."""
    if camera == "DJI":
        return voo_pelo_arquivo(dados_giro, folga_ms)
    d = sorted((x for x in dados_giro if x.get("org_quat")), key=lambda x: x["frame"])
    if len(d) < 60:
        return None
    t, w, idx = [], [], []
    for n, (a, b) in enumerate(zip(d, d[1:])):
        dt = (b["timestamp_ms"] - a["timestamp_ms"]) / 1000
        if dt <= 0:
            continue
        qa = a["org_quat"]
        r = _qmul((qa[0], -qa[1], -qa[2], -qa[3]), b["org_quat"])
        ang = 2 * math.atan2(math.sqrt(r[1] ** 2 + r[2] ** 2 + r[3] ** 2), abs(r[0]))
        t.append(b["timestamp_ms"])
        w.append(math.degrees(ang) / dt)
        idx.append(n + 1)
    if len(w) < 60:
        return None
    dur = d[-1]["timestamp_ms"]
    fps = len(w) / max(1e-3, (t[-1] - t[0]) / 1000)
    N = len(w)

    def centrada(v, meia):   # média numa janela em volta de cada quadro
        acum = [0.0]
        for x in v:
            acum.append(acum[-1] + x)
        return [(acum[min(N, i + meia + 1)] - acum[max(0, i - meia)]) / (min(N, i + meia + 1) - max(0, i - meia))
                for i in range(N)]

    meia = max(1, int(fps * 0.25))
    w_m = centrada(w, meia)
    acc = [d[n].get("org_acc") for n in idx]
    g = [math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2) / 9.80665 for a in acc] if all(acc) else None
    if g:
        g_m = centrada(g, meia)
        g2_m = centrada([x * x for x in g], meia)
        vib = [math.sqrt(max(0.0, q - m * m)) for q, m in zip(g2_m, g_m)]   # tremor do motor
        vivo = [a > 0.035 or b > limiar for a, b in zip(vib, w_m)]
    else:
        vivo = [b > limiar for b in w_m]

    # motor desligado = câmera parada de verdade (voando isso nunca acontece): separa um trecho do outro
    if g:
        parado = [v < 0.012 and m < 0.6 for v, m in zip(vib, w_m)]
    else:
        parado = [m < 0.5 for m in w_m]
    # no chão com o motor armado a câmera treme mas não gira: 2 s sem girar também separa
    quieto = [m < 1.0 for m in w_m]
    corte_parado = [False] * N
    for marca, minimo in ((parado, int(fps * 0.8)), (quieto, int(fps * 2.0))):
        run = 0
        for i, p in enumerate(marca):
            run = run + 1 if p else 0
            if run >= minimo:
                for j in range(i - run + 1, i + 1):
                    corte_parado[j] = True
    vivo = [v and not c for v, c in zip(vivo, corte_parado)]

    # trechos de movimento; pausas (pairando, devagar) fazem parte do mesmo voo, a não ser que o motor tenha parado
    trechos, ini = [], None
    for i, v in enumerate(vivo + [False]):
        if v and ini is None:
            ini = i
        elif not v and ini is not None:
            if trechos and not any(corte_parado[trechos[-1][1]:ini]):   # sem motor desligado no meio: mesmo voo
                trechos[-1][1] = i - 1
            else:
                trechos.append([ini, i - 1])
            ini = None
    # o voo é o trecho mais longo: carregar o drone na mão antes ou pegar depois de pousar ficam de fora
    trechos = [(a, b) for a, b in trechos if t[b] - t[a] >= 4000]
    if not trechos:
        return None
    voos = [max(trechos, key=lambda x: t[x[1]] - t[x[0]])]
    k_dec, k_pou = voos[0][0], voos[-1][1]

    # instante de sair do chão: 1º quadro (até 3 s depois do motor acordar) com giro ou empuxo de verdade
    for k in range(k_dec, min(N, k_dec + int(3 * fps))):
        if w_m[k] > limiar or (g and g_m[k] - 1.0 > 0.05):
            k_dec = k
            break
    decolou = t[k_dec]
    # pouso duro: a última pancada forte seguida de câmera quieta (o que vem depois é gente mexendo no drone)
    if g:
        meio_s = max(2, int(fps * 0.5))
        for k in range(k_pou, k_dec, -1):
            if abs(g[k] - 1.0) > 0.8:
                depois = range(k + int(fps * 0.35) + 1, min(N, k + int(fps * 0.35) + 1 + meio_s))
                if depois and all(vib[i] < 0.03 and w_m[i] < 6 for i in depois):
                    k_pou = k
                    break
    # instante de tocar o chão: a pancada mais forte no fim do voo
    pousou = t[k_pou]
    if g:
        fim = range(max(0, k_pou - int(1.5 * fps)), min(N, k_pou + meia + 1))
        k = max(fim, key=lambda i: abs(g[i] - 1.0))
        if abs(g[k] - 1.0) > 0.3:
            pousou = t[k]
    in_ms = decolou + folga_ms if decolou > 1500 else 0.0            # já começou voando: não corta o início
    out_ms = pousou - folga_ms if dur - pousou > 1500 else dur       # ainda voando no fim: não corta o fim
    if out_ms - in_ms < 2000 or (in_ms == 0 and out_ms == dur):
        return None
    return {"in_ms": round(in_ms), "out_ms": round(min(dur, out_ms)), "dur_ms": round(dur),
            "decolou_ms": round(decolou), "pousou_ms": round(pousou), "folga_ms": folga_ms, "regra": REGRA_VOO}
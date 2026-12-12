"""Cor no export: LUT da câmera + ajustes (look.py) num LUT só, aplicado pela placa de vídeo (Mac)
ou pelo ffmpeg. Sai um arquivo só, já com cor."""
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import look as LK
from . import plataforma as P
from .base import DADOS, LUTS, log  # noqa: F401  (LUTS também é usado pelo visor)
from .midia import FFMPEG, FFPROBE, taxa_mbps

LUT_CAMERA = {"DJI": "dlogm_rec709.cube", "GoPro": "gplog_rec709.cube"}
MEUS = DADOS / "luts" / "meus"   # LUTs carregados pela pessoa
LK.PASTA_MEUS = MEUS


def meus_luts():
    return sorted(f.name for f in MEUS.glob("*.cube")) if MEUS.exists() else []


def carregar_lut(caminho):
    """Copia um .cube da pessoa para a pasta do app (fica valendo mesmo se o original sumir). Devolve o nome."""
    import re
    src = Path(caminho)
    if src.suffix.lower() != ".cube" or not src.is_file():
        raise ValueError("escolha um arquivo .cube")
    try:
        n, dados, _, _ = LK.ler_cube(src)
    except (AssertionError, ValueError, UnicodeError):
        raise ValueError("este .cube não é um LUT 3D que eu consiga ler")
    if n < 2 or n > 129:
        raise ValueError("tamanho de LUT fora do comum")
    MEUS.mkdir(parents=True, exist_ok=True)
    nome = re.sub(r"[^\w\- .()]+", "_", src.stem).strip() or "LUT"
    destino = MEUS / f"{nome}.cube"
    destino.write_bytes(src.read_bytes())
    log(f"LUT carregado: {destino.name} ({n}³).")
    return destino.name


_LUT = threading.Lock()


def lut_camera(camera):
    nome = LUT_CAMERA.get(camera)
    return LUTS / nome if nome else None


def lut_final(camera, params, tamanho=33):
    """LUT único (Log da câmera -> imagem pronta) com os ajustes; fica guardado pelos ajustes."""
    conv = lut_camera(camera)
    if not conv:
        return None
    pasta = DADOS / "luts"
    with _LUT:   # dois clipes com os mesmos ajustes ao mesmo tempo gravariam o mesmo arquivo
        pasta.mkdir(parents=True, exist_ok=True)
        p = LK.completar(params)
        if p.get("look") and not (pasta / p["look"]).exists() and (LUTS / p["look"]).exists():
            (pasta / p["look"]).write_bytes((LUTS / p["look"]).read_bytes())
        return LK.assar_lut(conv, p, pasta, size=tamanho)


def corgpu():
    if not P.IS_MAC:
        return None
    import platform
    if platform.machine() == "x86_64":   # no Intel ele é compilado para o macOS 13+; antes disso vai pelo ffmpeg
        try:
            if int(platform.mac_ver()[0].split(".")[0]) < 13:
                return None
        except ValueError:
            return None
    t = Path(P.tool("corgpu"))
    return str(t) if t.is_absolute() and t.exists() else None


_ENC = {}


def encoder():
    """H.265 10-bit mais rápido que funciona neste computador (testa de verdade, uma vez)."""
    if _ENC:
        return _ENC
    cands = ([("hevc_videotoolbox", ["-profile:v", "main10"])] if P.IS_MAC else
             [("hevc_nvenc", ["-profile:v", "main10", "-preset", "p5"]), ("hevc_qsv", ["-profile:v", "main10"]),
              ("hevc_amf", ["-profile:v", "main10"])])
    cands.append(("libx265", ["-preset", "fast"]))
    for nome, extra in cands:
        r = subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=640x480:d=0.2",
                            "-c:v", nome, *extra, "-pix_fmt", "p010le", "-f", "null", "-"], capture_output=True)
        if r.returncode == 0:
            _ENC.update(nome=nome, args=extra)
            return _ENC
    raise RuntimeError("nenhum encoder H.265 10-bit funcionou neste computador")


def aplicar(src: Path, destino: Path, camera, params, progresso=None, cancelado=None, bitrate=None):
    """Grava `destino` com a cor. `bitrate` = Mbps escolhido nos ajustes (None: o do vídeo que entrou).
    Devolve o caminho ou levanta erro."""
    lut = lut_final(camera, params)
    if not lut:
        raise RuntimeError(f"não sei a cor desta câmera ({camera})")
    r = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=color_range,bit_rate,width,height:format=bit_rate,duration", "-of", "json", str(src)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    d = json.loads(r.stdout or "{}")
    st = (d.get("streams") or [{}])[0]
    fmt = d.get("format", {})
    mbps = taxa_mbps(bitrate, int(st.get("bit_rate") or fmt.get("bit_rate") or 1e8))
    dur = float(fmt.get("duration") or 0)
    tmp = destino.with_name(destino.stem + ".part.mp4")
    efeitos = LK.filtros_efeitos(params, largura=int(st.get("width") or 3840), altura=int(st.get("height") or 2160))
    t0 = time.time()
    gpu = corgpu() if not efeitos else None   # halation/grão/vinheta ainda passam pelo ffmpeg
    err = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    if gpu:
        proc = subprocess.Popen([gpu, str(src), str(tmp), str(lut), str(mbps), "--progresso"], stdout=subprocess.PIPE,
                                stderr=err, text=True, errors="replace")
        padrao = "pct="
    else:
        rng = "pc" if st.get("color_range") == "pc" else "tv"
        g = (f"[0:v]scale=in_range={rng}:in_color_matrix=bt709:out_range=pc,format=gbrp16le,"
             f"lut3d=file={lut.name}:interp=tetrahedral," + (efeitos + ",format=gbrp16le," if efeitos else "") +
             "scale=in_range=pc:out_range=tv:out_color_matrix=bt709,format=p010le[v]")
        enc = encoder()
        taxa = ["-crf", "16"] if enc["nome"] == "libx265" and not bitrate else ["-b:v", f"{mbps}M"]
        hw = ["-hwaccel", "videotoolbox"] if P.IS_MAC else ["-hwaccel", "auto"]
        cmd = [FFMPEG, "-v", "error", "-nostats", "-progress", "pipe:1", "-y", *hw, "-i", str(src),
               "-filter_complex", g, "-map", "[v]", "-map", "0:a?", "-c:a", "copy", "-map_metadata", "0",
               "-c:v", enc["nome"], *enc["args"], *taxa, "-tag:v", "hvc1", "-color_primaries", "bt709",
               "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
               "-movflags", "+faststart+use_metadata_tags", str(tmp)]
        proc = subprocess.Popen(cmd, cwd=str(lut.parent), stdout=subprocess.PIPE, stderr=err, text=True,
                                errors="replace")
        padrao = "out_time_us="
    for linha in proc.stdout:
        if cancelado and cancelado():
            proc.kill()
            break
        if linha.startswith(padrao) and progresso:
            try:
                v = float(linha.split("=", 1)[1])
            except ValueError:
                continue
            pct = v if gpu else (v / 1e6 / dur * 100 if dur else 0)
            el = time.time() - t0
            progresso(min(100.0, pct), el / pct * (100 - pct) if pct > 1 else 0)
    proc.wait()
    if (cancelado and cancelado()) or proc.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        err.seek(0)
        if cancelado and cancelado():
            raise InterruptedError("cancelado")
        raise RuntimeError("a cor falhou: " + err.read()[-300:])
    os.replace(tmp, destino)
    s = src.stat()
    P.set_file_dates(destino, getattr(s, "st_birthtime", s.st_mtime), s.st_mtime)
    log(f"Cor aplicada em {destino.name} ({'placa de vídeo' if gpu else 'ffmpeg'}, {time.time() - t0:.0f} s).")
    return destino

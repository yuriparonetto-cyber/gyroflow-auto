"""Arquivos de vídeo: ler informações, copiar com segurança, juntar partes e devolver os metadados."""
import json
import os
import re
import shutil
import struct
import subprocess
from datetime import datetime
from pathlib import Path

from . import plataforma as P
from .base import log
from .casca import modelo_dji

FFPROBE = P.tool("ffprobe")
FFMPEG = P.tool("ffmpeg")
MP4_MERGE = P.tool("mp4_merge")

RE_GOPRO = re.compile(r"^G([XHL]|OPR|P)(\d{2})?(\d{4})\.MP4$", re.I)   # GX010123 / GH010123 / GOPR0123
RE_DJI = re.compile(r"^DJI_(\d{14})_(\d{4})_[A-Z]\.MP4$", re.I)
# Modelos da DJI que já gravam o vídeo estabilizado (drone comum, Osmo Pocket). wa3, wm26 e pm: Matrice e Mavic 3;
# pp-: Osmo Pocket. "Air" só com o número do drone (Air3, Air3s): "Air Unit" é o O3/O4, que é FPV.
# Só entra aqui o que é certo. É a mesma lista do Transfera (flowfpv.rs): mudou aqui, muda lá.
RE_JA_ESTABILIZADO = re.compile(r"(dji_)?(air[_-]*[0-9]|mini|mavic|lito|flip|pp-|pm|wa3|wm26)", re.I)


def ja_estabilizado(caminho: Path):
    """Vídeo de drone DJI comum (com gimbal), que já saiu estabilizado da câmera? O nome não separa (o Avata e o Mini
    gravam os dois como DJI_…_0001_D.MP4): vale o modelo gravado dentro do vídeo. Na dúvida, não: o vídeo entra."""
    if not RE_DJI.match(caminho.name):
        return False                       # GoPro nem é aberta
    return bool(RE_JA_ESTABILIZADO.match(modelo_dji(caminho) or ""))


def camera_do_nome(nome):
    if RE_DJI.match(nome):
        return "DJI"
    if RE_GOPRO.match(nome):
        return "GoPro"
    return "Outra"


def ler_info(caminho):
    """Largura, altura, fps, bitrate, duração (s), início da gravação e se tem áudio."""
    r = subprocess.run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
                        str(caminho)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    d = json.loads(r.stdout or "{}")
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video" and s.get("codec_name") != "mjpeg"), {})
    fmt = d.get("format", {})
    inicio = None
    ct = fmt.get("tags", {}).get("creation_time")
    if ct:
        try:
            inicio = datetime.fromisoformat(ct.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    num, den = (v.get("r_frame_rate", "0/1").split("/") + ["1"])[:2]
    den = float(den or 1)
    return {
        "largura": int(v.get("width", 0)), "altura": int(v.get("height", 0)),
        "fps": round(float(num) / den, 3) if den else 0.0,
        "bitrate": int(v.get("bit_rate") or fmt.get("bit_rate") or 0),
        "duracao": float(fmt.get("duration") or 0),
        "inicio": inicio,
        "audio": any(s.get("codec_type") == "audio" for s in d.get("streams", [])),
        "pix_fmt": v.get("pix_fmt", ""),
        "range": v.get("color_range"), "trc": v.get("color_transfer"),
        "pri": v.get("color_primaries"), "mat": v.get("color_space"),
        "tags": fmt.get("tags", {}),
    }


def chave_arquivo(p: Path):
    """Identifica um bruto entre cartões (nome + tamanho)."""
    return f"{p.name}|{p.stat().st_size}"


def tamanho_saida(w, h, prop):
    """Proporção: recorta o centro sem aumentar a resolução (lados múltiplos de 4)."""
    if prop in (None, "", "original"):
        return w, h
    try:
        a, b = (float(x) for x in str(prop).split(":"))
    except ValueError:
        return w, h
    r = a / b
    if w / h > r:
        w = h * r
    else:
        h = w / r
    return int(w) // 4 * 4, int(h) // 4 * 4


def gopro_leitura_ms(caminho: Path):
    """Tempo de leitura do sensor (rolling shutter) gravado pela GoPro (GPMF 'SROT', ms). Lê só o 'moov'."""
    try:
        with open(caminho, "rb") as f:
            tam = caminho.stat().st_size
            pos = 0
            while pos + 8 <= tam:
                f.seek(pos)
                cab = f.read(16)
                n, tipo = struct.unpack(">I4s", cab[:8])
                h = 8
                if n == 1:
                    n, h = struct.unpack(">Q", cab[8:16])[0], 16
                elif n == 0:
                    n = tam - pos
                if n < h:
                    return None
                if tipo == b"moov":
                    if n > 200 * 1024 * 1024:
                        return None
                    f.seek(pos + h)
                    moov = f.read(n - h)
                    i = moov.find(b"SROT")
                    if i >= 0 and moov[i + 4:i + 5] == b"f":
                        v = struct.unpack(">f", moov[i + 8:i + 12])[0]
                        return float(v) if 1.0 <= v <= 60.0 else None
                    return None
                pos += n
    except (OSError, struct.error):
        return None
    return None


def nome_livre(pasta: Path, p: Path):
    """Destino em BRUTOS: mesmo nome e tamanho = mesmo arquivo; nome repetido de outro arquivo ganha _2, _3…"""
    alvo = pasta / p.name
    tam = p.stat().st_size
    i = 2
    while alvo.exists() and alvo.stat().st_size != tam:
        alvo = pasta / f"{p.stem}_{i}{p.suffix}"
        i += 1
    return alvo


TAXA_MIN, TAXA_MAX = 5, 400   # Mbps que o app aceita no campo de bitrate


def taxa_mbps(escolhida, original_bps):
    """Bitrate do vídeo exportado, em Mbps. Com número escolhido nos ajustes vale ele; sem número, o do
    original (entre 40 e 200)."""
    try:
        n = float(escolhida) if escolhida not in (None, "", False) else 0
    except (TypeError, ValueError):
        n = 0
    if n > 0:
        return int(min(max(round(n), TAXA_MIN), TAXA_MAX))
    return int(min(max(round((original_bps or 100e6) / 1e6), 40), 200))


def no_volume(clipe, vol):
    """Os arquivos que o app lê deste clipe estão dentro deste cartão?"""
    raiz = Path(vol)
    return any(raiz in Path(f).parents for f in (clipe.get("brutos") or clipe.get("partes") or []))


def _mesmo_video(a: Path, b: Path):
    """Mesmo tamanho e mesmo começo e fim (a data não serve: muda conforme o sistema do cartão)."""
    tam = a.stat().st_size
    if b.stat().st_size != tam:
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        for pos in (0, max(0, tam - 1_000_000)):
            fa.seek(pos)
            fb.seek(pos)
            if fa.read(1_000_000) != fb.read(1_000_000):
                return False
    return True


def entregar(src: Path, raiz: Path, nossos=None, progresso=None, cancelado=None):
    """Copia um vídeo pronto para a raiz do cartão e devolve onde ficou. Só passa por cima do que o próprio app
    pôs lá antes (nossos: {nome: tamanho}, a versão anterior deste vídeo); de resto, nome repetido ganha _2, _3…"""
    tam = src.stat().st_size
    alvo, i = raiz / src.name, 2
    while alvo.exists():
        if _mesmo_video(src, alvo):
            return alvo
        if (nossos or {}).get(alvo.name) == alvo.stat().st_size:
            break
        alvo = raiz / f"{src.stem}_{i}{src.suffix}"
        i += 1
    if tam >= 2 ** 32 and P.e_fat32(raiz):
        raise OSError("o cartão é FAT32, que não aceita vídeo de 4 GB ou mais")
    falta = tam + 32_000_000 - shutil.disk_usage(raiz).free
    if falta > 0:
        raise OSError(f"não cabe no cartão (faltam {max(0.1, falta / 1e9):.1f} GB)".replace(".", ","))
    copiar(src, alvo, progresso, cancelado, no_cartao=True)
    if P.IS_MAC:      # o macOS deixa um "._nome" escondido ao lado, que aparece como vídeo quebrado em outros aparelhos
        (raiz / f"._{alvo.name}").unlink(missing_ok=True)
    return alvo


def copiar(src: Path, dst: Path, progresso=None, cancelado=None, no_cartao=False):
    """Copia conferindo o tamanho. Mesmo disco: link instantâneo. Nunca deixa arquivo pela metade.
    no_cartao: grava de verdade a cada tanto (senão o progresso corre na frente e a ejeção é que espera)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not no_cartao and dst.exists() and dst.stat().st_size == src.stat().st_size:
        return dst
    try:
        if not no_cartao and src.stat().st_dev == dst.parent.stat().st_dev:
            os.link(src, dst)
            return dst
    except OSError:
        pass
    tmp = dst.with_name(dst.name + ".part")
    total = src.stat().st_size
    feito = 0
    try:
        with open(src, "rb") as a, open(tmp, "wb") as b:
            while True:
                if cancelado and cancelado():
                    raise InterruptedError("cópia cancelada")
                bloco = a.read(16 * 1024 * 1024)
                if not bloco:
                    break
                b.write(bloco)
                feito += len(bloco)
                if no_cartao and (feito == total or feito % (128 * 1024 * 1024) == 0):
                    b.flush()
                    os.fsync(b.fileno())
                if progresso:
                    progresso(feito / total * 100 if total else 100)
        shutil.copystat(src, tmp)
        if tmp.stat().st_size != total:
            raise OSError(f"cópia incompleta: {src.name}")
        os.replace(tmp, dst)
        return dst
    except BaseException:
        tmp.unlink(missing_ok=True)   # cartão tirado no meio: não deixa lixo
        raise


def juntar(partes, destino: Path):
    """Partes de um mesmo vídeo (capítulos da GoPro / cortes da DJI) viram um arquivo só, sem recodificar."""
    r = subprocess.run([MP4_MERGE, *map(str, partes), "--out", str(destino)], capture_output=True, text=True,
                       errors="replace")
    if r.returncode != 0 or not destino.exists():
        raise RuntimeError(f"não consegui juntar as partes: {(r.stderr or r.stdout)[-300:]}")
    return destino


_TRC = {"bt709": 1, "smpte170m": 6, "bt2020-10": 14, "smpte2084": 16, "arib-std-b67": 18}
_PRI = {"bt709": 1, "smpte170m": 6, "bt2020": 9}
_MAT = {"bt709": 1, "smpte170m": 6, "bt2020nc": 9}


def devolver_metadados(saida: Path, original: dict, nome_original: str, datas, codec="H.265/HEVC"):
    """Remux sem recodificar: tags de cor e da câmera do original + datas do arquivo iguais às do bruto."""
    fixo = saida.with_name(saida.stem + "_meta.mp4")
    cmd = [FFMPEG, "-v", "error", "-y", "-i", str(saida), "-map", "0:v:0", "-map", "0:a?", "-c", "copy",
           "-map_metadata", "0", "-movflags", "+faststart+use_metadata_tags"]
    for k, v in (original.get("tags") or {}).items():
        if k not in ("major_brand", "minor_version", "compatible_brands", "creation_time"):
            cmd += ["-metadata", f"{k}={v}"]
    cmd += ["-metadata", f"original_filename={nome_original}"]
    bsf = []
    if original.get("trc") in _TRC:
        bsf.append(f"transfer_characteristics={_TRC[original['trc']]}")
    if original.get("pri") in _PRI:
        bsf.append(f"colour_primaries={_PRI[original['pri']]}")
    if original.get("mat") in _MAT:
        bsf.append(f"matrix_coefficients={_MAT[original['mat']]}")
    if original.get("range") in ("pc", "tv"):
        bsf.append(f"video_full_range_flag={1 if original['range'] == 'pc' else 0}")
    if bsf:
        cmd += ["-bsf:v", ("hevc_metadata" if "265" in codec else "h264_metadata") + "=" + ":".join(bsf)]
    for flag, val in (("-color_trc", original.get("trc")), ("-color_primaries", original.get("pri")),
                      ("-colorspace", original.get("mat")), ("-color_range", original.get("range"))):
        if val and val != "unknown":
            cmd += [flag, val]
    cmd.append(str(fixo))
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode == 0 and fixo.exists() and fixo.stat().st_size > saida.stat().st_size * 0.95:
        os.replace(fixo, saida)
    else:
        fixo.unlink(missing_ok=True)
        log(f"Aviso: não consegui regravar os metadados de {saida.name}; mantive o arquivo do Gyroflow.", "aviso")
    if datas:
        P.set_file_dates(saida, datas[0], datas[1])

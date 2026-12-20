"""Exportação pelo motor FlowFPV: caminho e zoom calculados aqui, render numa passada só pela placa de vídeo
(estabilização + anti-jello + cor, uma codificação). Só no Mac (Metal); fora dele o app segue pelo Gyroflow."""
import subprocess
import tempfile
import time
from pathlib import Path

from . import cor as COR
from . import gyro as G
from . import plataforma as P
from .base import log
from .midia import tamanho_saida

MARGEM_S = 3.0   # o caminho é calculado com folga antes e depois do corte (sem tranco nas pontas)


def disponivel():
    t = Path(P.tool("estabgpu"))
    if not (P.IS_MAC and t.is_absolute() and t.exists()):
        return False
    try:
        import numpy  # noqa: F401  (o motor usa numpy; sem ele o app segue pelo Gyroflow)
    except ImportError:
        return False
    return True


def lente(exe, src, p):
    from .visor import lente_do_arquivo
    return lente_do_arquivo(exe, src, p)


_BASES = {}
_BASES_VEZ = {}      # uma leitura por arquivo: a prévia e a preparação pedem o mesmo ao mesmo tempo
_BASES_TRAVA = __import__("threading").Lock()


def _base(exe, src, p):
    """Giro de cada quadro e perfil da lente, pedidos ao Gyroflow em paralelo. Não dependem dos ajustes do motor:
    ficam guardados pelo arquivo, e mexer num controle só refaz o caminho (~1-2 s num voo inteiro)."""
    st = Path(src).stat()
    k = (str(src), st.st_size, st.st_mtime)
    with _BASES_TRAVA:
        if k in _BASES:
            return _BASES[k]
        vez = _BASES_VEZ.setdefault(k, __import__("threading").Lock())
    with vez:
        return _BASES.get(k) or _ler_base(exe, src, p, k)


def _ler_base(exe, src, p, k):
    import numpy as np
    from concurrent.futures import ThreadPoolExecutor
    from . import motor as MO
    with ThreadPoolExecutor(2) as ex:
        fq = ex.submit(G.giro, exe, src, p, estabilizado=False)
        fl = ex.submit(lente, exe, src, p)
        quadros, le = fq.result(), fl.result()
    quadros = sorted((x for x in quadros if x.get("org_quat")), key=lambda x: x["frame"])
    if len(quadros) < 10:
        raise RuntimeError("o Gyroflow não devolveu o giro deste vídeo")
    if not le:
        raise RuntimeError("não achei o perfil de lente deste vídeo")
    t = np.array([x["timestamp_ms"] for x in quadros], float)
    org = MO.qn(np.array([x["org_quat"] for x in quadros], float))
    with _BASES_TRAVA:
        if len(_BASES) > 8:
            _BASES.clear()
        _BASES[k] = (t, org, le)
    return t, org, le


def caminho(exe, src, estab, info, p, trecho=None, rapido=False):
    """Orientação de cada quadro (do Gyroflow) -> caminho estabilizado e zoom (nosso). Devolve um dicionário."""
    import numpy as np
    from . import motor as MO

    t, org, le = _base(exe, src, p)
    fps = info.get("fps") or 30
    saida = tamanho_saida(info["largura"], info["altura"], estab.get("proporcao", "original"))
    fonte = [info["largura"], info["altura"]]
    i0, i1 = 0, len(t)
    if trecho:
        i0 = int(np.searchsorted(t, trecho[0] - MARGEM_S * 1000))
        i1 = int(np.searchsorted(t, trecho[1] + MARGEM_S * 1000))
    geo = MO.Geo(le, saida, fonte, lente_pct=estab.get("correcao_lente", 100))
    s, fov = MO.estabilizar(org[i0:i1], geo, fps, estab, **({"rapido": True} if rapido else {}))
    return {"t": t[i0:i1], "org": org[i0:i1], "stab": s, "fov": fov, "lente": le, "saida": saida, "fonte": fonte,
            "fps": fps}


def exportar(exe, src, destino: Path, estab, info, p, trecho, camera, cor, mbps, progresso=None, cancelado=None):

    import numpy as np
    from . import motor as MO
    t0 = time.time()
    c = caminho(exe, src, estab, info, p, trecho)
    leitura = None
    cal = None
    if MO.ajustes(estab)["anti_jello"] and camera == "GoPro":
        # a GoPro grava o giroscópio a ~200 Hz (a O4 a ~2 kHz) e sem o tempo de leitura do sensor: o anti-jello
        # ainda não sabe usar isso
        log("anti-jello: ainda só funciona na DJI O4 Pro; este vídeo da GoPro sai sem anti-jello.")
    elif MO.ajustes(estab)["anti_jello"]:
        b = G.giro_bruto(exe, src)
        if b:
            tus, qs, leitura = b
            cal = MO.calibrar_bruto(c["org"], c["t"], tus, qs)
            if not cal or cal["erro"] > 0.05:
                log(f"anti-jello: o giro bruto não casou com a câmera (erro {cal and round(cal['erro'], 3)}°); sem anti-jello.",
                    "aviso")
                cal = None
        else:
            log("anti-jello: este vídeo não tem giro de alta taxa; sai sem anti-jello.", "aviso")
    R = MO.matrizes_faixas(c["org"], c["stab"], c["t"], cal, leitura if cal else None)
    tmp = Path(tempfile.mkdtemp(prefix="flowfpv_"))
    traj = tmp / "trajeto.bin"
    MO.gravar_trajeto(traj, R, c["fov"], c["t"], c["lente"], c["fonte"], c["saida"], estab.get("correcao_lente", 100))
    cmd = [P.tool("estabgpu"), str(src), str(destino), str(traj), str(mbps), "--progresso"]
    if cor and cor.get("ativa"):
        lut = COR.lut_final(camera, cor)
        if not lut:
            raise RuntimeError(f"não sei a cor desta câmera ({camera})")
        cmd += ["--lut", str(lut)]
    if trecho:
        cmd += ["--de", str(trecho[0]), "--ate", str(trecho[1])]
    log(f"Motor FlowFPV: caminho pronto em {time.time() - t0:.1f} s"
        f"{' (com anti-jello)' if cal else ''}; renderizando numa passada só.")
    err = tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True, errors="replace")
    t1 = time.time()
    for linha in proc.stdout:
        if cancelado and cancelado():
            proc.kill()
            break
        if linha.startswith("pct=") and progresso:
            try:
                pct = float(linha[4:])
            except ValueError:
                continue
            el = time.time() - t1
            progresso(pct, el / pct * (100 - pct) if pct > 1 else 0)
    proc.wait()
    traj.unlink(missing_ok=True)
    tmp.rmdir()
    if cancelado and cancelado():
        destino.unlink(missing_ok=True)
        raise InterruptedError("cancelado")
    if proc.returncode != 0 or not destino.exists():
        err.seek(0)
        raise RuntimeError("o render do motor FlowFPV falhou: " + err.read()[-300:])
    log(f"Motor FlowFPV: render em {time.time() - t1:.0f} s (total {time.time() - t0:.0f} s).")
    return destino

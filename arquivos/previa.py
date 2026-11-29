"""Prévia estabilizada no visor (sem exportar) — mesma conta que o Gyroflow faz, em versão leve.

1. lente: o perfil da câmera que o próprio Gyroflow usa (olho de peixe Kannala-Brandt) vira um mapa fixo
   que "desentorta" a prévia pequena (filtro remap do ffmpeg);
2. giro: a correção de cada quadro (original -> estabilizado, do Gyroflow) vira rotação de câmera
   no filtro v360 (plano -> plano), quadro a quadro, sem atraso;
3. zoom: o mesmo zoom adaptativo do Gyroflow (fov_scale de cada quadro).
"""
import json
import math
import struct
from pathlib import Path


# ---------------------------------------------------------------- quaternions (w, x, y, z)
def q_mul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2)


def q_conj(q):
    return (q[0], -q[1], -q[2], -q[3])


def q_norm(q):
    n = math.sqrt(sum(v * v for v in q)) or 1.0
    return tuple(v / n for v in q)


def _q_eixo(eixo, graus):
    h = math.radians(graus) / 2
    v = [0.0, 0.0, 0.0]
    v[eixo] = math.sin(h)
    return (math.cos(h), v[0], v[1], v[2])


def q_ypr(yaw, pitch, roll):
    """Mesma composição do v360 (ordem ypr): yaw no eixo Y, pitch no X, roll no Z."""
    return q_mul(q_mul(_q_eixo(1, yaw), _q_eixo(0, pitch)), _q_eixo(2, roll))


def ypr_de(q):
    """Decompõe q = Ry(yaw)·Rx(pitch)·Rz(roll) (graus)."""
    w, x, y, z = q_norm(q)
    m02 = 2 * (x * z + w * y)
    m22 = 1 - 2 * (x * x + y * y)
    m12 = 2 * (y * z - w * x)
    m10 = 2 * (x * y + w * z)
    m11 = 1 - 2 * (x * x + z * z)
    pitch = math.asin(max(-1.0, min(1.0, -m12)))
    return math.degrees(math.atan2(m02, m22)), math.degrees(pitch), math.degrees(math.atan2(m10, m11))


def correcao(org, stab):
    """Rotação que leva o quadro original ao estabilizado, já nos eixos do v360."""
    w, x, y, z = q_norm(q_mul(q_conj(org), stab))
    return q_norm((w, x, -y, -z))


# ---------------------------------------------------------------- dados do Gyroflow
def pontos_do_metadata(d):
    """[(t_quadro_ms, w, x, y, z, fov_scale)] — t é o início do quadro (o Gyroflow marca o meio da leitura)."""
    d = sorted((x for x in d if x.get("org_quat") and x.get("stab_quat")), key=lambda x: x["frame"])
    if len(d) < 2:
        return []
    f0, f1 = d[0]["frame"], d[-1]["frame"]
    passo = (d[-1]["timestamp_ms"] - d[0]["timestamp_ms"]) / max(1, f1 - f0)   # ms por quadro
    pts = []
    for x in d:
        q = correcao(x["org_quat"], x["stab_quat"])
        pts.append((round(x["frame"] * passo, 3),) + tuple(round(v, 7) for v in q) + (round(x.get("fov_scale") or 1.0, 5),))
    return pts


def lente_do_projeto(proj):
    """Perfil da lente do arquivo .gyroflow (None se não for olho de peixe comum)."""
    cal = proj.get("calibration_data") or {}
    fp = cal.get("fisheye_params") or {}
    K, D = fp.get("camera_matrix"), fp.get("distortion_coeffs")
    dim = cal.get("calib_dimension") or {}
    modelo = cal.get("distortion_model") or "opencv_fisheye"
    if not K or not D or len(D) < 4 or not dim.get("w") or modelo not in ("opencv_fisheye", ""):
        return None
    if cal.get("digital_lens"):
        return None
    return {"fx": K[0][0], "fy": K[1][1], "cx": K[0][2], "cy": K[1][2], "D": list(D[:4]),
            "w": dim["w"], "h": dim["h"], "lim": fp.get("radial_distortion_limit")}


def _theta_d(t, D):
    t2 = t * t
    return t * (1 + D[0] * t2 + D[1] * t2 ** 2 + D[2] * t2 ** 3 + D[3] * t2 ** 4)


def _theta(td, D):
    t = td
    for _ in range(20):
        f = _theta_d(t, D) - td
        h = 1e-6
        dv = (_theta_d(t + h, D) - _theta_d(t - h, D)) / (2 * h)
        if abs(dv) < 1e-9:
            break
        t -= f / dv
    return t


# ---------------------------------------------------------------- mapa da lente (remap)
def mapas_lente(lente, pw, ph, pasta, fi=None):
    """Gera xmap/ymap (PGM 16 bits) que levam a prévia (pw×ph, olho de peixe) para uma imagem plana larga.
    Devolve (xmap, ymap, Wi, Hi, ih_fov, iv_fov). Fica guardado: só calcula uma vez por lente/tamanho."""
    sx, sy = pw / lente["w"], ph / lente["h"]
    fx, fy = lente["fx"] * sx, lente["fy"] * sy
    cx, cy = lente["cx"] * sx, lente["cy"] * sy
    D = lente["D"]
    fi = fi or round(fx * 0.8, 2)
    # quanto a lente enxerga na horizontal e na vertical (até a borda da imagem)
    tx = min(math.radians(80), _theta(cx / fx, D))
    ty = min(math.radians(75), _theta(cy / fy, D))
    Wi = min(2400, int(2 * fi * math.tan(tx))) // 2 * 2
    Hi = min(1800, int(2 * fi * math.tan(ty))) // 2 * 2
    chave = f"lente_{abs(hash((tuple(D), lente['fx'], lente['cx'], lente['cy'], pw, ph, fi))) % 10**10}"
    pasta = Path(pasta)
    fx_, fy_ = pasta / f"{chave}_x.pgm", pasta / f"{chave}_y.pgm"
    if not (fx_.exists() and fy_.exists()):
        cab = b"P5\n%d %d\n65535\n" % (Wi, Hi)
        xs, ys = bytearray(), bytearray()
        fora = struct.pack(">H", 65535)
        ci, cj = (Wi - 1) / 2, (Hi - 1) / 2
        for j in range(Hi):
            b = (j - cj) / fi
            linx, liny = [], []
            for i in range(Wi):
                a = (i - ci) / fi
                r = math.hypot(a, b)
                if r < 1e-9:
                    u, v = cx, cy
                else:
                    td = _theta_d(math.atan(r), D)
                    u, v = cx + fx * td * a / r, cy + fy * td * b / r
                if 0 <= u <= pw - 1 and 0 <= v <= ph - 1:
                    linx.append(struct.pack(">H", int(u + 0.5)))
                    liny.append(struct.pack(">H", int(v + 0.5)))
                else:
                    linx.append(fora)
                    liny.append(fora)
            xs += b"".join(linx)
            ys += b"".join(liny)
        pasta.mkdir(parents=True, exist_ok=True)
        tmpx, tmpy = fx_.with_suffix(".tmp"), fy_.with_suffix(".tmp")
        tmpx.write_bytes(cab + bytes(xs))
        tmpy.write_bytes(cab + bytes(ys))
        tmpx.replace(fx_)
        tmpy.replace(fy_)
    ihf = 2 * math.degrees(math.atan(Wi / 2 / fi))
    ivf = 2 * math.degrees(math.atan(Hi / 2 / fi))
    return fx_.name, fy_.name, Wi, Hi, ihf, ivf


# ---------------------------------------------------------------- filtro do visor
def fov_saida(lente, ow_src, oh_src, fov_scale):
    """Campo de visão da saída do Gyroflow (graus): lente corrigida, enquadramento ow×oh em pixels do vídeo."""
    f = lente["fx"] / max(0.2, fov_scale)
    return 2 * math.degrees(math.atan(ow_src / 2 / f)), 2 * math.degrees(math.atan(oh_src / 2 / f))


ADIANTO = 0.017   # meio quadro da prévia (30 qps): medido contra a exportação do Gyroflow


def _achar(pts, ms):
    import bisect
    i = bisect.bisect_right(pts, (ms + ADIANTO * 1000, 9))   # último quadro que já começou
    return max(0, min(len(pts) - 1, i - 1))


def filtro(pts, lente, mapas, inicio_ms, w, h, ow_src, oh_src, tocar, arq_cmd, pad=None, escala=None, antes="", qps=30):
    """Monta a cadeia de filtros. tocar=True grava os comandos de cada quadro (o v360 soma as rotações).
    mapas=None: sem perfil de lente (usa um olho de peixe genérico)."""
    i0 = _achar(pts, inicio_ms)
    alvo = pts[i0][1:5]
    yaw, pitch, roll = (round(v, 5) for v in ypr_de(alvo))
    hf, vf = fov_saida(lente, ow_src, oh_src, pts[i0][5])
    if mapas:
        xm, ym, Wi, Hi, ihf, ivf = mapas
        esc = ",".join(x for x in (antes, f"scale={escala[0]}:{escala[1]}" if escala else "") if x) or "null"
        cad = (f"movie={xm}:loop=0,setpts=N/TB[mx];movie={ym}:loop=0,setpts=N/TB[my];"
               f"[in]{esc}[e];[e][mx][my]remap=fill=black:format=color,")
        ent = f"input=flat:ih_fov={ihf:.3f}:iv_fov={ivf:.3f}"
    else:
        cad, ent = (antes + "," if antes else ""), "input=fisheye:id_fov=178"
    base = (f"v360@g={ent}:output=flat:h_fov={hf:.3f}:v_fov={vf:.3f}"
            f":w={w}:h={h}:interp=line:yaw={yaw}:pitch={pitch}:roll={roll}")
    fim = f",pad={pad[0]}:{pad[1]}:(ow-iw)/2:(oh-ih)/2" if pad else ""
    if not tocar:
        return cad + base + fim
    R = q_ypr(yaw, pitch, roll)   # o que o filtro já aplicou
    linhas, zoom_ant, ult = [], pts[i0][5], i0
    k = 1
    fim_ms = pts[-1][0]
    while inicio_ms + k * 1000 / qps <= fim_ms + 1:   # um comando por quadro da prévia (cada comando refaz o filtro)
        i = _achar(pts, inicio_ms + k * 1000 / qps)
        t = k / qps - 0.002
        k += 1
        if i == ult:
            continue
        ult = i
        p = pts[i]
        dq = q_mul(q_conj(R), p[1:5])
        a, b, c = (round(v, 5) for v in ypr_de(dq))
        R = q_norm(q_mul(R, q_ypr(a, b, c)))
        cmds = [f"[enter] v360@g {n} {v}" for n, v in (("yaw", a), ("pitch", b), ("roll", c)) if v != 0]
        if abs(p[5] - zoom_ant) > 0.002:
            zoom_ant = p[5]
            h2, v2 = fov_saida(lente, ow_src, oh_src, p[5])
            cmds += [f"[enter] v360@g h_fov {h2:.3f}", f"[enter] v360@g v_fov {v2:.3f}"]
        if cmds:
            linhas.append(f"{t:.4f} " + ", ".join(cmds) + ";")
    Path(arq_cmd).write_text("\n".join(linhas), encoding="utf-8")
    return cad + f"sendcmd=f={Path(arq_cmd).name}," + base + fim


def carregar_projeto(caminho):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8"))
    except Exception:
        return {}

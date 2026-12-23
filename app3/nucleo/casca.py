"""O giro da câmera guardado no computador: uma cópia do original sem as imagens (poucos MB), com tudo que o Gyroflow
lê dele — as faixas de telemetria, o cabeçalho e os primeiros quadros. Com ela qualquer motor calcula o caminho sem o
cartão: sem isso, trocar de motor com o cartão fora largava a prévia e abria o arquivo final de 5.3K, que travava."""
import os
import re
import struct
from pathlib import Path

VIDEO_MAX = 4 << 20        # os primeiros quadros (o Gyroflow só confere o formato): até isto
PULA = {b"dbgi"}           # DJI: registro interno da câmera (5 Mb/s), só o anti-jello da exportação usa
LEITURAS_MAX = 1024        # procurando o modelo da DJI (gasta perto de 100): arquivo estragado não prende o app
AMOSTRA_MAX = 64 << 10     # o modelo é a primeira coisa gravada na faixa da DJI: basta o começo


def _caixas(b, i, fim):
    """Caixas do MP4 dentro de b[i:fim]: (tipo, começo do conteúdo, fim)."""
    while i + 8 <= fim:
        n, tipo = struct.unpack(">I4s", b[i:i + 8])
        ini = i + 8
        if n == 1:
            n, ini = struct.unpack(">Q", b[i + 8:i + 16])[0], i + 16
        elif n == 0:
            n = fim - i
        if n < ini - i or i + n > fim:
            raise ValueError("caixa fora do lugar")
        yield tipo, ini, i + n
        i += n


def _acha(b, i, fim, *caminho):
    for tipo in caminho:
        i, fim = next(((a, z) for t, a, z in _caixas(b, i, fim) if t == tipo), (None, None))
        if i is None:
            return None
    return i, fim


def _pedacos(m, stbl):
    """(posição da tabela, largura do número, [(endereço, bytes)]) dos pedaços de uma faixa."""
    so, n64 = _acha(m, *stbl, b"stco"), _acha(m, *stbl, b"co64")
    tab, larg = (n64[0], 8) if n64 else (so[0], 4)
    n = struct.unpack(">I", m[tab + 4:tab + 8])[0]
    ends = struct.unpack(f">{n}{'Q' if larg == 8 else 'I'}", m[tab + 8:tab + 8 + n * larg])
    z = _acha(m, *stbl, b"stsz")[0]
    fixo, q = struct.unpack(">II", m[z + 4:z + 12])
    tams = [fixo] * q if fixo else struct.unpack(f">{q}I", m[z + 12:z + 12 + q * 4])
    c = _acha(m, *stbl, b"stsc")[0]
    k = struct.unpack(">I", m[c + 4:c + 8])[0]
    por = [struct.unpack(">II", m[c + 8 + i * 12:c + 16 + i * 12]) for i in range(k)]
    out, j = [], 0
    for x, (prim, quantos) in enumerate(por):
        ate = por[x + 1][0] - 1 if x + 1 < k else n
        for i in range(prim - 1, ate):
            out.append((ends[i], sum(tams[j:j + quantos])))
            j += quantos
    return tab + 8, larg, out


class _Trechos:
    """Um arquivo aberto lido aos pedacinhos, b[i:j], como se estivesse todo na memória (serve para _caixas e _acha)."""

    def __init__(self, f):
        self.f, self.faltam = f, LEITURAS_MAX

    def __getitem__(self, s):
        self.faltam -= 1
        if self.faltam < 0:
            raise ValueError("leituras demais")
        self.f.seek(s.start)
        b = self.f.read(s.stop - s.start)
        if len(b) != s.stop - s.start:
            raise ValueError("o arquivo acabou antes da hora")
        return b


def _num(b, caixa, pula, n=4):
    """Número de n bytes, a `pula` bytes do começo do conteúdo da caixa. Só se couber nela."""
    i, fim = caixa
    if i + pula + n > fim:
        raise ValueError("tabela cortada")
    return int.from_bytes(b[i + pula:i + pula + n], "big")


def _modelo_da_faixa(b, trak):
    """O modelo, se esta for a faixa de dados da DJI (vídeo e som: None)."""
    stbl = _acha(b, *trak, b"mdia", b"minf", b"stbl")
    if _num(b, _acha(b, *stbl, b"stsd"), 12) != int.from_bytes(b"djmd", "big"):
        return None
    so = _acha(b, *stbl, b"stco")          # a primeira amostra é o começo do primeiro pedaço
    ini = _num(b, so, 8) if so else _num(b, _acha(b, *stbl, b"co64"), 8, 8)
    z = _acha(b, *stbl, b"stsz")
    tam = min(_num(b, z, 4) or _num(b, z, 12), AMOSTRA_MAX)
    d = b[ini:ini + tam]
    i = d.find(b"dvtm_")                   # "dvtm_Mini4_Pro.proto"
    m = re.compile(rb"dvtm_([A-Za-z0-9_-]{1,40})\.proto").match(d, i) if i >= 0 else None
    return m[1].decode() if m else None


def modelo_dji(caminho):
    """O modelo que a DJI grava dentro do vídeo ("Mini4_Pro", "AVATA2"), numa faixa de dados à parte (djmd). Lê só os
    índices e o começo dessa faixa, nunca as imagens. Sem ela, arquivo estragado ou qualquer outra dúvida: None.
    É a mesma leitura do Transfera (flowfpv.rs): mudou aqui, muda lá."""
    try:
        with open(caminho, "rb") as f:
            b = _Trechos(f)
            for tipo, a, z in _caixas(b, *_acha(b, 0, os.fstat(f.fileno()).st_size, b"moov")):
                if tipo != b"trak":
                    continue
                try:
                    modelo = _modelo_da_faixa(b, (a, z))
                except (ValueError, struct.error, TypeError, OverflowError):
                    continue
                if modelo:
                    return modelo
    except (OSError, ValueError, struct.error, TypeError, OverflowError):
        pass
    return None


def fazer(origem, destino):
    """Escreve a cópia sem imagens. Devolve o destino, ou None se o vídeo não tem faixa de giro (aí não serve)."""
    origem, destino = Path(origem), Path(destino)
    tmp = destino.with_name(destino.name + f".{os.getpid()}.part")
    try:
        with open(origem, "rb") as f:
            fim, p, ftyp, m = os.fstat(f.fileno()).st_size, 0, b"", None
            while p + 8 <= fim:
                f.seek(p)
                h = f.read(16)
                n, tipo = struct.unpack(">I4s", h[:8])
                n = struct.unpack(">Q", h[8:16])[0] if n == 1 else n or fim - p
                if n < 8:
                    return None
                if tipo in (b"ftyp", b"moov"):
                    f.seek(p)
                    b = f.read(n)
                    ftyp, m = (b, m) if tipo == b"ftyp" else (ftyp, bytearray(b))
                p += n
            if not m or m[:4] == b"\0\0\0\1":
                return None
            faixas = []
            for tipo, a, z in _caixas(m, 8, len(m)):
                if tipo != b"trak":
                    continue
                stbl, h = _acha(m, a, z, b"mdia", b"minf", b"stbl"), _acha(m, a, z, b"mdia", b"hdlr")
                if not stbl or not h or not (_acha(m, *stbl, b"stco") or _acha(m, *stbl, b"co64")):
                    continue
                sd = _acha(m, *stbl, b"stsd")[0]
                faixas.append((bytes(m[h[0] + 8:h[0] + 12]), bytes(m[sd + 12:sd + 16]), _pedacos(m, stbl)))
            if not any(cod in (b"gpmd", b"djmd") for _, cod, _ in faixas):
                return None
            base = len(ftyp) + len(m) + 8
            quero, cota = [], VIDEO_MAX
            for i, (tipo, cod, (tab, larg, peds)) in enumerate(faixas):
                for j, (end, tam) in enumerate(peds):
                    if tipo == b"vide":
                        if cota <= 0:
                            break
                        tam = min(tam, cota)
                        cota -= tam
                    elif tipo == b"soun" or cod in PULA:
                        break
                    quero.append((end, tam, i, j))
            quero.sort()                       # na ordem do arquivo: o cartão lê em linha reta
            onde, pos = {}, base
            with open(tmp, "wb") as s:
                s.write(b"\0" * base)
                for end, tam, i, j in quero:
                    f.seek(end)
                    b = f.read(tam)
                    if len(b) != tam:
                        raise OSError("o vídeo acabou antes da hora")
                    s.write(b)
                    onde[i, j] = pos
                    pos += tam
                for i, (_, _, (tab, larg, peds)) in enumerate(faixas):
                    # o que ficou de fora aponta para o começo: ninguém lê, mas o endereço existe
                    m[tab:tab + larg * len(peds)] = struct.pack(f">{len(peds)}{'Q' if larg == 8 else 'I'}",
                                                                *(onde.get((i, j), base) for j in range(len(peds))))
                s.seek(0)
                s.write(ftyp + m + struct.pack(">I4s", pos - base + 8, b"mdat"))
            os.replace(tmp, destino)
            return destino
    except (ValueError, struct.error, IndexError, TypeError):
        return None                            # formato que não conheço: fica lendo do original
    finally:
        tmp.unlink(missing_ok=True)

"""Prova da ejeção no Windows de verdade (roda na máquina do GitHub, como administrador): cartão virtual (VHD) e disco
virtual removível (ISO). uso: python testes/prova_ejetar_windows.py"""
import ctypes
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nucleo import plataforma as P  # noqa: E402

falhas = []


def confere(nome, ok, extra=""):
    print(("OK    " if ok else "FALHA ") + nome, extra, flush=True)
    if not ok:
        falhas.append(nome)


def diskpart(*linhas):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write("\n".join(linhas))
    r = subprocess.run(["diskpart", "/s", f.name], capture_output=True, text=True, errors="replace")
    if r.returncode:
        print(r.stdout, r.stderr)
    return r.returncode == 0


tmp = Path(tempfile.mkdtemp())
vhd, T = tmp / "cartao.vhd", Path("T:\\")
confere("cartão virtual criado", diskpart(
    f'create vdisk file="{vhd}" maximum=200 type=expandable', f'select vdisk file="{vhd}"', "attach vdisk",
    "create partition primary", "format fs=exfat quick label=TESTECARD", "assign letter=T"))
video = T / "DCIM/100GOPRO/GX010001.MP4"
video.parent.mkdir(parents=True)
video.write_bytes(b"x" * 5_000_000)
print("tipo do disco T:", ctypes.windll.kernel32.GetDriveTypeW("T:\\"), "| na lista do app:", P.mounted_volumes())
confere("cartão só com pastas de câmera é cartão", P.e_cartao(T))
confere("o disco do sistema não é cartão", not P.e_cartao(Path("C:\\")))
from nucleo.midia import entregar  # noqa: E402
pronto = tmp / "GX010001_stabilized.mp4"
pronto.write_bytes(bytes(range(256)) * 80_000)
(T / pronto.name).write_bytes(b"de outra pessoa")
alvo = entregar(pronto, T)
confere("estabilizado copiado para a raiz, sem passar por cima", alvo.name == "GX010001_stabilized_2.mp4"
        and alvo.read_bytes() == pronto.read_bytes() and (T / pronto.name).read_bytes() == b"de outra pessoa", alvo)
confere("de novo não duplica", entregar(pronto, T) == alvo)
confere("exFAT não é FAT32", not P.e_fat32(T))
confere("com estabilizados na raiz continua sendo cartão", P.e_cartao(T))
with open(video, "rb") as aberto:
    aberto.read(10)
    r = P.ejetar(T)
    confere("com arquivo aberto, não ejeta", not r[0] and "em uso" in r[1], r)
    confere("e o arquivo continua lendo", len(aberto.read()) == 5_000_000 - 10)
r = P.ejetar(T)
print("livre:", r, "(disco virtual fixo pode não aceitar o comando de ejetar)")
confere("livre: passou da trava e do desmonte", r[0] or "não aceitou ejetar" in r[1], r)
time.sleep(1)
if video.exists():
    confere("nada se perdeu no cartão", video.stat().st_size == 5_000_000)
diskpart(f'select vdisk file="{vhd}"', "detach vdisk")

import pycdlib  # noqa: E402
iso = tmp / "disco.iso"
d = pycdlib.PyCdlib()
d.new(joliet=3, vol_ident="TESTE")
d.add_directory("/DCIM", joliet_path="/DCIM")
d.write(str(iso))
d.close()
r = subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"(Mount-DiskImage -ImagePath '{iso}' -PassThru | Get-Volume).DriveLetter"],
                   capture_output=True, text=True)
letra = r.stdout.strip()[:1]
confere("disco removível virtual montado", bool(letra), r.stdout + r.stderr)
D = Path(f"{letra}:\\")
r = P.ejetar(D)
time.sleep(2)
confere("disco removível ejetado pelo mesmo comando", r[0] and not D.exists(), r)
print("FALHAS:", falhas or "nenhuma")
sys.exit(1 if falhas else 0)

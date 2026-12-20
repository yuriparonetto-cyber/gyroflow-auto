"""Prova da atualização por dentro do app no Windows (chamada por windows_build3.ps1, no GitHub Actions).
O app recém-instalado vira uma versão "antiga" que confia numa chave descartável e procura num servidor local; daí em
diante é tudo o app de verdade: acha, baixa, confere, chama o instalador, fecha e abre sozinho na versão nova."""
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "app3" / "testes"))
from apoio_assinatura import chave, manifesto  # noqa: E402

exe, inst, prova = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
nuc = inst / "app3" / "nucleo"
dados = Path(os.environ["LOCALAPPDATA"]) / "GyroflowAuto" / "v3"
passos = []


def diz(*t):
    passos.append(f"{time.strftime('%H:%M:%S')}  " + " ".join(str(x) for x in t))
    print(passos[-1], flush=True)
    (prova / "atualizar.txt").write_text("\n".join(passos), encoding="utf-8")


def versao_no_disco():
    return re.search(r'^VERSAO = "(.*)"', (nuc / "servidor.py").read_text(encoding="utf-8"), re.M).group(1)


def foto(espera=5):
    try:
        r = json.loads((dados / "rodando.json").read_text(encoding="utf-8"))
        q = urllib.request.Request(f"http://127.0.0.1:{r['porta']}/api/foto", headers={"X-Chave": r["chave"]})
        return r, json.loads(urllib.request.urlopen(q, timeout=espera).read())
    except (OSError, ValueError, KeyError):
        return None, None


def mandar(r, rota):
    q = urllib.request.Request(f"http://127.0.0.1:{r['porta']}/api/{rota}", data=b"{}", method="POST",
                               headers={"X-Chave": r["chave"], "Content-Type": "application/json"})
    return urllib.request.urlopen(q, timeout=10).read()


def ate(f, s, o_que):
    fim = time.time() + s
    while time.time() < fim:
        x = f()
        if x:
            return x
        time.sleep(0.4)
    raise SystemExit(f"não aconteceu em {s}s: {o_que}")


nova = versao_no_disco()
n, d = chave()
pasta = prova.parent / "servidor"
pasta.mkdir(exist_ok=True)
man = f"FlowFPV-{nova}-atualizacao.json"
(pasta / man).write_bytes(manifesto(nova, {exe.name: exe.read_bytes()}, n, d))
os.link(exe, pasta / exe.name)


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a):
        super().__init__(*a, directory=str(pasta))

    def log_message(self, f, *a):
        diz("servidor:", f % a)


srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
base = f"http://127.0.0.1:{srv.server_address[1]}"
(pasta / "release.json").write_text(json.dumps({"tag_name": f"v{nova}", "assets": [
    {"name": x, "browser_download_url": f"{base}/{x}"} for x in (exe.name, man)]}))
threading.Thread(target=srv.serve_forever, daemon=True).start()

t = (nuc / "servidor.py").read_text(encoding="utf-8")
(nuc / "servidor.py").write_text(t.replace(f'VERSAO = "{nova}"', 'VERSAO = "3.0.1"'), encoding="utf-8")
t = original = (nuc / "atualizar.py").read_text(encoding="utf-8")
t, a = re.subn(r'CHAVE_N = int\(""".*?""".*?, 16\)', f"CHAVE_N = {n}", t, flags=re.S)
t, b = re.subn(r'^API = .*$', f'API = "{base}/release.json"', t, flags=re.M)
assert a == b == 1, (a, b)
(nuc / "atualizar.py").write_text(t, encoding="utf-8")
(nuc / "so_na_antiga.txt").write_text("some na troca")
diz("instalada como versão", versao_no_disco(), "· publicada:", nova)

subprocess.Popen([str(inst / "python" / "pythonw.exe"), str(inst / "GyroflowAuto.pyw")], cwd=inst)
t0 = time.time()
r1, f = ate(lambda: (lambda x: x if x[1] and x[1].get("atualizacao") else None)(foto()), 60, "o app avisar da versão nova")
diz(f"o app {f['versao']} (pid {r1['pid']}) avisou da {f['atualizacao']['v']} em {time.time() - t0:.1f}s")
assert f["versao"] == "3.0.1" and f["atualizacao"] == {"v": nova, "fase": "nova", "pct": None, "motivo": None}, f["atualizacao"]
time.sleep(5)                    # a janela termina de abrir

mandar(r1, "atualizacao/instalar")
t0, ultimo, fases = time.time(), None, []


def reabriu():
    global ultimo
    r, f = foto(2)
    if f and r["pid"] != r1["pid"]:
        return r, f
    x = f and f["atualizacao"] and f["atualizacao"]["fase"]
    if x and x != ultimo:
        ultimo = x
        fases.append(x)
        diz("fase:", x, f["atualizacao"])
    if x == "erro":
        raise SystemExit(f"deu erro: {f['atualizacao']['motivo']}")


r2, f = ate(reabriu, 180, "o app fechar, atualizar e abrir sozinho")
diz(f"abriu sozinho em {time.time() - t0:.1f}s: versão {f['versao']}, pid {r2['pid']}, veio da {f['veio_de']}, aviso {f['atualizacao']}")
assert (f["versao"], versao_no_disco(), f["veio_de"]) == (nova, nova, "3.0.1")
assert (nuc / "atualizar.py").read_text(encoding="utf-8") == original and not (nuc / "so_na_antiga.txt").exists()
antigo = subprocess.run(["tasklist", "/FI", f"PID eq {r1['pid']}", "/NH"], capture_output=True, text=True).stdout
assert str(r1["pid"]) not in antigo, antigo
ate(lambda: not (dados / "atualizacao").exists(), 75, "apagar o instalador baixado")
diz("instalador baixado apagado; app antigo encerrado; arquivos trocados")
h = (dados / "historico.log").read_text(encoding="utf-8", errors="replace")
(prova / "historico_atualizar.log").write_text(h, encoding="utf-8")
diz("TUDO CERTO")

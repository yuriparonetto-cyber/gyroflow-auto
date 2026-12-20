#!/usr/bin/env python3
"""Gyroflow Auto 3 — by Paroneto.
Liga o núcleo (cartões, fila, Gyroflow) e o servidor local; abre a janela do app.
  python3 app.py               abre o app
  python3 app.py --sem-janela  só o núcleo (mostra o endereço para abrir no navegador)
"""
import os
# a biblioteca de contas que vai no app (OpenBLAS) dá resultados errados quando várias partes do app fazem contas
# ao mesmo tempo com ela em vários núcleos (dois vídeos estabilizando juntos): um núcleo por conta, o paralelismo
# já vem do próprio app. Precisa valer antes de o numpy ser carregado.
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
import json
import signal
import sys
import threading
import time
import urllib.request
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

from nucleo import plataforma as P            # noqa: E402
from nucleo.base import DADOS, TESTE, log      # noqa: E402


def ja_aberto():
    """Outra cópia já rodando? Se for de OUTRA versão e estiver parada, ela sai e esta assume: depois de
    atualizar, a antiga costuma continuar aberta com a janela escondida (e abriria no lugar da nova).
    Se estiver estabilizando, ninguém interrompe: ela aparece e esta desiste. Devolve True quando desiste."""
    try:
        info = json.loads((DADOS / "rodando.json").read_text(encoding="utf-8"))
        if not P.pid_alive(info["pid"]) or info["pid"] == os.getpid():
            return False
        base = f"http://127.0.0.1:{info['porta']}/api/"
        cab = {"X-Chave": info["chave"], "Content-Type": "application/json"}
        try:
            from nucleo.servidor import VERSAO
            with urllib.request.urlopen(urllib.request.Request(base + "foto", headers=cab), timeout=3) as r:
                foto = json.loads(r.read())
            ativos = ("copiando", "na_fila", "juntando", "analisando", "estabilizando", "aplicando_cor")
            fila = foto.get("fila") or {}
            ocupada = bool(fila.get("atual") or fila.get("ordem")) or any(
                c.get("estado") in ativos for c in foto.get("clipes") or [])
            if foto.get("versao") != VERSAO and not ocupada:
                os.kill(info["pid"], signal.SIGTERM)
                for _ in range(60):
                    if not P.pid_alive(info["pid"]):
                        log(f"A versão {foto.get('versao')} que estava aberta saiu; a {VERSAO} assumiu.")
                        return False
                    time.sleep(0.1)
        except Exception:
            pass
        urllib.request.urlopen(urllib.request.Request(base + "janela/mostrar", data=b"{}", headers=cab), timeout=3)
        return True
    except Exception:
        return False


def v2_ocupada():
    try:
        st = json.loads((P.APP_DIR / "status.json").read_text(encoding="utf-8"))
        fila = json.loads((P.APP_DIR / "fila.json").read_text(encoding="utf-8"))
        return st.get("estado") in ("renderizando", "copiando", "pausado") or bool(fila)
    except Exception:
        return False


def pids_v2():
    out = []
    for nome in ("gyroflow_auto.pid", "painel.alive"):
        try:
            pid = int((P.APP_DIR / nome).read_text().strip())
            if pid != os.getpid() and P.pid_alive(pid):
                out.append(pid)
        except Exception:
            pass
    return out


def desligar_v2(ao_terminar):
    """A versão 2 não pode continuar olhando os cartões junto com a 3. Espera ela terminar o que estiver
    fazendo (não corta render no meio) e então desliga o motor e o painel antigos."""
    def laco():
        avisou = False
        while pids_v2():
            if v2_ocupada():
                if not avisou:
                    log("A versão 2 ainda está estabilizando; a 3 assume os cartões quando ela terminar.", "aviso")
                    avisou = True
                time.sleep(5)
                continue
            for pid in pids_v2():
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass
            time.sleep(2)
            log("Versão 2 desligada: agora é só a 3.")
        ao_terminar()
    threading.Thread(target=laco, daemon=True, name="v2").start()


def main():
    if P.IS_WIN:   # agrupa na barra de tarefas com o atalho do app (e não como "Python")
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Paroneto.GyroflowAuto")
        except Exception:
            pass
    sem_janela = "--sem-janela" in sys.argv
    DADOS.mkdir(parents=True, exist_ok=True)
    if not sem_janela and ja_aberto():
        return
    from nucleo import Nucleo
    from nucleo.servidor import Servidor
    interface = AQUI / "interface" / "dist"
    tem_v2 = False if TESTE else bool(pids_v2())   # a cópia de teste não mexe na versão 2
    nucleo = Nucleo(olhar_cartoes=not tem_v2)
    if tem_v2:
        def assumir():
            from nucleo.cartao import Cartoes
            nucleo.cartoes = Cartoes(nucleo.estado, nucleo.fila)
        desligar_v2(assumir)
    srv = Servidor(nucleo, interface if interface.is_dir() else None).iniciar()
    if P.IS_MAC and not TESTE:   # o app mudou de nome: a cópia com o nome antigo sai da pasta Aplicativos
        from nucleo import antigos
        threading.Timer(4, lambda: antigos.tirar(AQUI, v2_rodando=bool(pids_v2()))).start()
    (DADOS / "rodando.json").write_text(json.dumps({"pid": os.getpid(), "porta": srv.porta, "chave": srv.chave}),
                                        encoding="utf-8")
    if sem_janela:
        print(f"FlowFPV em {srv.url}", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return
    import janela
    nucleo.mostrar_janela = janela.mostrar
    ativos = {"copiando", "na_fila", "juntando", "analisando", "estabilizando", "aplicando_cor"}
    janela.ESTADO["ocupado"] = lambda: bool(nucleo.cartoes and nucleo.cartoes.copiando()) or any(
        c.get("estado") in ativos for c in nucleo.estado.foto()["clipes"])
    janela.ESTADO["ao_sair"] = P.encerrar_filhos
    nucleo.atualizacao.sair = janela.sair_para_atualizar
    janela.abrir(srv.url)


if __name__ == "__main__":
    main()

"""Testes do núcleo (rápidos: o render do Gyroflow é simulado). Rodar: python3 -m unittest discover -s testes"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="gfa3_teste_"))
APP3 = Path(__file__).resolve().parent.parent
os.environ["GFA3_DADOS"] = str(TMP / "dados")
os.environ["GFA3_CACHE"] = str(TMP / "cache")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nucleo import plataforma as P          # noqa: E402
P.notify = lambda *a, **k: None
P.manter_acordado = lambda *a, **k: None
from nucleo import gyro as G                # noqa: E402
from nucleo.cartao import agrupar           # noqa: E402
from nucleo.estado import Estado, assinatura  # noqa: E402
from nucleo.fila import Fila                # noqa: E402
from nucleo.midia import FFMPEG, ler_info, tamanho_saida  # noqa: E402

G.gyroflow = lambda *a, **k: sys.executable   # "existe" (o render é simulado)


def video_teste(caminho, seg=2):
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=640x360:r=30:d={seg}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(caminho)], check=True)
    return caminho


class RenderFalso:
    """Faz o papel do Gyroflow: guarda o preset recebido e copia a entrada para a saída."""

    def __init__(self, segundos=0.0):
        self.presets, self.segundos = [], segundos

    def __call__(self, exe, src, p, params, dur, progresso=None, pausado=None, cancelado=None, gpu=None):
        self.presets.append(p)
        t0 = time.time()
        while time.time() - t0 < self.segundos:
            if cancelado and cancelado():
                raise G.Cancelado()
            while pausado and pausado():
                time.sleep(0.05)
            if progresso:
                progresso(min(100, (time.time() - t0) / self.segundos * 100), 0)
            time.sleep(0.05)
        pasta = Path(p["output"]["output_folder"].replace("file://", "").replace("%20", " "))
        shutil.copy(src, pasta / p["output"]["output_filename"])
        return 0, ""


def esperar(cond, seg=20):
    t0 = time.time()
    while time.time() - t0 < seg:
        if cond():
            return True
        time.sleep(0.05)
    return False


class TesteMedidas(unittest.TestCase):
    def test_proporcao(self):
        self.assertEqual(tamanho_saida(3840, 2160, "9:16"), (1212, 2160))
        self.assertEqual(tamanho_saida(3840, 2880, "16:9"), (3840, 2160))
        self.assertEqual(tamanho_saida(3840, 2160, "original"), (3840, 2160))
        self.assertEqual(tamanho_saida(5312, 4648, "1:1"), (4648, 4648))

    def test_preset_usa_ajustes_do_clipe(self):
        info = {"largura": 3840, "altura": 2160, "bitrate": 120e6, "audio": True}
        p, params = G.preset({"proporcao": "9:16", "uniformidade": 100, "correcao_lente": 50}, {}, info,
                             TMP, "x.mp4", trecho=(1000, 5000))
        self.assertEqual((p["output"]["output_width"], p["output"]["output_height"]), (1212, 2160))
        self.assertEqual(p["stabilization"]["smoothing_params"][0]["value"], 1.0)
        self.assertEqual(p["stabilization"]["lens_correction_amount"], 0.5)
        self.assertEqual(p["trim_ranges_ms"], [[1000.0, 5000.0]])
        self.assertEqual(params["output_width"], 1212)

    def test_agrupa_capitulos_gopro(self):
        pasta = TMP / "cartao"
        pasta.mkdir(exist_ok=True)
        nomes = ["GX010123.MP4", "GX020123.MP4", "GX010124.MP4"]
        for n in nomes:
            (pasta / n).write_bytes(b"x")
        g = agrupar([pasta / n for n in nomes], Estado(TMP / "e_ag.json").prefs, info_de=lambda p: {})
        self.assertEqual([[x.name for x in gr["partes"]] for gr in g],
                         [["GX010123.MP4", "GX020123.MP4"], ["GX010124.MP4"]])


class TesteSombras(unittest.TestCase):
    def test_sombras_mexem_so_no_escuro(self):
        from nucleo import look as LK
        cinza = lambda sh, v: LK.tela([v, v, v], LK.completar({"sombras": sh, "look": ""}))[0]
        self.assertEqual(cinza(100, 0.0), 0.0)                       # preto puro fica preto
        self.assertGreater(cinza(100, 0.15), cinza(0, 0.15) + 0.03)  # escuro clareia
        self.assertLess(cinza(-100, 0.15), cinza(0, 0.15) - 0.02)    # ou escurece
        self.assertAlmostEqual(cinza(100, 0.8), 0.8, places=3)       # altas não mudam
        tons = [cinza(100, v / 20) for v in range(21)]
        self.assertEqual(tons, sorted(tons))                         # sem inverter a ordem dos tons
        r, g, b = LK.tela([0.3, 0.15, 0.1], LK.completar({"sombras": 80, "look": ""}))
        self.assertAlmostEqual(r / g, 2.0, places=2)                 # a cor (proporção) não muda

    def test_campo_novo_nao_deixa_video_desatualizado(self):
        from nucleo.estado import assinatura, completar_ajustes
        antes = completar_ajustes({"cor": {"ativa": True, "exposicao": 0.5}})
        antes["cor"].pop("sombras")
        self.assertEqual(assinatura(antes), assinatura({"cor": {"ativa": True, "exposicao": 0.5}}))
        self.assertNotEqual(assinatura({"cor": {"ativa": True, "sombras": 30}}), assinatura({"cor": {"ativa": True}}))


class TestePerfilDaLente(unittest.TestCase):
    """O erro do cartão: a prévia pedia o perfil da lente junto do vídeo (no cartão) e o arquivo não existia."""

    def test_prevista_nao_escreve_no_cartao(self):
        import json as _j
        import stat
        base = Path(tempfile.mkdtemp(dir=TMP))
        cartao = base / "SD_Card" / "DCIM" / "100GOPRO"
        cartao.mkdir(parents=True)
        video = cartao / "GX010001.MP4"
        video.write_bytes(b"x" * 100)
        py = base / "gyroflow_falso.py"
        exe = base / "gyroflow_falso"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py}" "$@"\n')
        # faz o papel do Gyroflow: grava o projeto na pasta de saída do preset
        py.write_text("import json, sys, urllib.parse\n"
                       "q = json.loads(sys.argv[3])\n"
                       "pasta = urllib.parse.unquote(q['output']['output_folder'].replace('file://', ''))\n"
                       "nome = q['output']['output_filename'].rsplit('.', 1)[0]\n"
                       "open(pasta.rstrip('/') + '/' + nome + '.gyroflow', 'w').write(json.dumps("
                       "{'calibration_data': {'fisheye_params': {'camera_matrix': [[1000, 0, 960], [0, 1000, 540], [0, 0, 1]],"
                       " 'distortion_coeffs': [0.01, 0.0, 0.0, 0.0]}, 'calib_dimension': {'w': 1920, 'h': 1080}}}))\n")
        exe.chmod(0o755)
        cartao.chmod(stat.S_IRUSR | stat.S_IXUSR)   # cartão só de leitura
        try:
            from nucleo.visor import Visor
            p = {"output": {"output_folder": "", "output_filename": "x.mp4"}}
            tab = Visor._lente(None, str(exe), video, p)
            self.assertTrue(tab)
            self.assertEqual(sorted(f.name for f in cartao.iterdir()), ["GX010001.MP4"])   # nada ficou no cartão
        finally:
            cartao.chmod(stat.S_IRWXU)


class TestePreviaExata(unittest.TestCase):
    """Parou a agulha: o próprio Gyroflow renderiza aquele quadro (igual ao vídeo final) e ele fica guardado."""

    def test_quadro_exato_pede_o_quadro_certo_e_guarda(self):
        import threading as _t
        base = Path(tempfile.mkdtemp(dir=TMP))
        video = video_teste(base / "GX010001.MP4")
        py, exe, cont = base / "g.py", base / "g", base / "chamadas.txt"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{py}" "$@"\n')
        # faz o papel do Gyroflow: anota o começo pedido e grava um PNG na pasta de saída
        py.write_text("import json, sys, urllib.parse\n"
                      "q = json.loads(sys.argv[3])\n"
                      f"open({str(cont)!r}, 'a').write(str(q['output'].get('trim_start', q.get('trim_start'))) + '\\n')\n"
                      "pasta = urllib.parse.unquote(q['output']['output_folder'].replace('file://', ''))\n"
                      "open(pasta.rstrip('/') + '/q_00001.png', 'wb').write(b'PNG')\n")
        exe.chmod(0o755)
        estado = Estado(base / "estado.json")
        proj = estado.criar_projeto("T")
        c = estado.adicionar_clipe(proj["id"], "GoPro", [video], ler_info(video))
        estado.mudar(c["id"], brutos=[str(video)])
        from nucleo.visor import Visor
        v = Visor.__new__(Visor)
        v.estado, v._exato_lock, v._exato_proc, v._exato_vez = estado, _t.Lock(), None, 0
        v._exe = lambda: str(exe)
        r = v.exato(c["id"], 1000, 720)
        self.assertEqual(r["n"], round(ler_info(video)["fps"]))
        self.assertTrue(Path(r["arquivo"]).exists())
        r2 = v.exato(c["id"], 1000, 720)            # de novo: vem guardado, sem chamar o Gyroflow
        self.assertEqual(r2["arquivo"], r["arquivo"])
        self.assertEqual(len(cont.read_text().splitlines()), 1)
        estado.ajustar_clipe(c["id"], {"estab": {"uniformidade": 10}})   # mudou o ajuste: renderiza de novo
        self.assertNotEqual(v.exato(c["id"], 1000, 720)["arquivo"], r["arquivo"])


class TesteAppDeTeste(unittest.TestCase):
    def test_copia_de_teste_usa_pasta_propria(self):
        env = {k: x for k, x in os.environ.items() if not k.startswith("GFA3_")}
        cmd = [sys.executable, "-c", "from nucleo import base; print(base.DADOS); print(base.CACHE)"]
        normal = subprocess.run(cmd, capture_output=True, text=True, cwd=APP3, env=env).stdout.splitlines()
        teste = subprocess.run(cmd, capture_output=True, text=True, cwd=APP3, env={**env, "GFA3_TESTE": "1"}).stdout.splitlines()
        self.assertTrue(normal[0].endswith("v3"))
        self.assertTrue(teste[0].endswith("teste"))
        self.assertNotEqual(normal[1], teste[1])


class TesteMotoresEPredefinicoes(unittest.TestCase):
    def test_cada_motor_lembra_os_seus_ajustes(self):
        base = Path(tempfile.mkdtemp(dir=TMP))
        e = Estado(base / "estado.json")
        e.ajustar_padrao({"estab": {"uniformidade": 80, "proporcao": "9:16"}})
        e.ajustar_padrao({"estab": {"motor": "hsp"}})              # HSP ainda não tinha nada: vem o padrão
        self.assertEqual(e.padrao["estab"]["uniformidade"], 60)
        self.assertEqual(e.padrao["estab"]["motor"], "hsp")
        e.ajustar_padrao({"estab": {"uniformidade": 10}})
        e.ajustar_padrao({"estab": {"motor": "gyroflow"}})         # volta o que estava no Gyroflow
        self.assertEqual((e.padrao["estab"]["uniformidade"], e.padrao["estab"]["proporcao"]), (80, "9:16"))
        e.ajustar_padrao({"estab": {"motor": "hsp"}})              # e o HSP lembra o dele
        self.assertEqual(e.padrao["estab"]["uniformidade"], 10)
        de_novo = Estado(base / "estado.json")                     # fica salvo
        self.assertEqual(de_novo.motores["gyroflow"]["uniformidade"], 80)
        self.assertEqual(de_novo.motores["hsp"]["uniformidade"], 10)

    def test_predefinicoes_por_motor(self):
        base = Path(tempfile.mkdtemp(dir=TMP))
        e = Estado(base / "estado.json")
        e.salvar_predef("FPV", "gyroflow", {"uniformidade": 90, "motor": "hsp", "lixo": 1})
        e.salvar_predef("FPV", "hsp", {"uniformidade": 5})
        e.salvar_predef("fpv", "gyroflow", {"uniformidade": 70})   # mesmo nome no mesmo motor: atualiza
        self.assertEqual(len(e.predef), 2)
        g = next(x for x in e.predef if x["motor"] == "gyroflow")
        self.assertEqual(g["estab"], {"uniformidade": 70})
        e.apagar_predef(g["id"])
        self.assertEqual([x["motor"] for x in Estado(base / "estado.json").predef], ["hsp"])
        with self.assertRaises(ValueError):
            e.salvar_predef("X", "outro", {})


class TesteMotorFlowFPV(unittest.TestCase):
    """Motor próprio: o caminho do take inteiro (exato, com borda) e o recorte que sempre cabe."""

    @staticmethod
    def lente():
        import numpy as np
        th = 1.55
        return {"modelo": "opencv_fisheye", "fx": 1000.0, "c": [960.0, 720.0], "calib": [1920, 1440],
                "theta_max": th, "tabela": list(1000.0 * np.linspace(0, th, 512))}   # olho de peixe equidistante

    @staticmethod
    def pesos(n=1.2 * 60):
        return [n ** 2 * 1.5] * 3, [n ** 4 * 0.2] * 3, [n ** 6 * 0.002] * 3

    def test_caminho_livre_e_exato(self):
        import numpy as np
        from nucleo import motor as MO
        if MO._LAPACK is None:
            self.skipTest("conta em faixa só no Mac")
        rng = np.random.default_rng(3)
        n = 400
        x = np.cumsum(rng.normal(0, 0.01, (n, 3)), 0)
        w1, w2, w3 = self.pesos(20.0)
        p = MO._caminho(x, x - 9, x + 9, w1, w2, w3)
        D = [np.diff(np.eye(n), k, axis=0) for k in (1, 2, 3)]
        H = np.eye(n) + w1[0] * D[0].T @ D[0] + w2[0] * D[1].T @ D[1] + w3[0] * D[2].T @ D[2]
        self.assertLess(np.abs(p - np.linalg.solve(H, x)).max(), 1e-8)

    def test_caminho_com_borda_respeita_e_chega_ao_otimo(self):
        import numpy as np
        from nucleo import motor as MO
        if MO._LAPACK is None:
            self.skipTest("conta em faixa só no Mac")
        rng = np.random.default_rng(1)
        n = 1500
        x = np.cumsum(np.cumsum(rng.normal(0, 1e-4, (n, 1)), 0), 0) + rng.normal(0, 2e-3, (n, 1))
        F = 0.01
        w1, w2, w3 = [a[:1] for a in self.pesos()]

        def custo(p):
            return float(np.sum((p - x) ** 2) + w1[0] * np.sum(np.diff(p, 1, 0) ** 2)
                         + w2[0] * np.sum(np.diff(p, 2, 0) ** 2) + w3[0] * np.sum(np.diff(p, 3, 0) ** 2))
        p = MO._resolver_inteiro(x, x - F, x + F, w1, w2, w3)
        self.assertLessEqual(np.abs(p - x).max(), F + 1e-12)
        longo = MO._resolver_inteiro(x, x - F, x + F, w1, w2, w3, it=20000)
        self.assertLess(custo(p), custo(longo) * 1.01)
        velho = MO._resolver(x, x - F, x + F, w2, w3, w1=w1)        # o de antes: parava no meio
        self.assertLess(custo(p), custo(velho))

    def test_estabilizar_tira_a_tremida_e_o_recorte_cabe(self):
        import numpy as np
        from nucleo import motor as MO
        fps, n = 60.0, 1200
        t = np.arange(n) / fps
        rng = np.random.default_rng(7)
        ang = np.stack([0.15 * np.sin(2 * np.pi * 0.2 * t), 0.6 * t / t[-1], 0.1 * np.sin(2 * np.pi * 0.13 * t)], 1)
        ang += 0.004 * np.sin(2 * np.pi * 5 * t)[:, None] + rng.normal(0, 0.0015, (n, 3))   # tremida de 5 Hz
        org = MO.v2q(np.zeros((n, 3)))
        for i in range(1, n):                     # giro no referencial da câmera, quadro a quadro
            org[i] = MO.qmul(org[i - 1:i], MO.v2q((ang[i] - ang[i - 1])[None]))[0]
        geo = MO.Geo(self.lente(), [1920, 1440], [1920, 1440])
        estab = {"suavidade": 50, "correcao_lente": 100}
        s, fov = MO.estabilizar(org, geo, fps, estab)
        self.assertEqual((s.shape, fov.shape), ((n, 4), (n,)))
        self.assertTrue((geo.fov_max(MO.matrizes(org, s)) >= fov * 0.999).all())     # nunca aparece borda
        amostra = org[::6]
        f0 = float(np.median(geo.fov_max(MO.matrizes(amostra, amostra))))
        self.assertLessEqual(float((f0 / fov).max()), 1.2 + 1e-6)                   # teto padrão: 120%

        def tremida(q):
            w = MO.q2v(MO.qmul(MO.conj(q[:-1]), q[1:])) * fps
            f = np.abs(np.fft.rfft(w - w.mean(0), axis=0))
            fr = np.fft.rfftfreq(len(w), 1 / fps)
            return float(np.sqrt((f[(fr > 2) & (fr < 8)] ** 2).sum()))
        self.assertLess(tremida(MO.qn(s)), tremida(org) * 0.1)


class TesteMigracaoMotor2(unittest.TestCase):
    def test_zoom_maximo_antigo_vira_o_novo_uma_vez(self):
        base = Path(tempfile.mkdtemp(dir=TMP))
        pasta = base / "proj"
        pasta.mkdir()
        flow = {"motor": "flowfpv", "zoom_max": 150}
        from nucleo import estado as EST
        (pasta / EST.ARQ_PROJETO).write_text(json.dumps({"versao": 3, "id": "p1", "nome": "P", "clipes": [
            {"id": "c1", "projeto": "p1", "nome": "a", "estado": "pronto", "ajustes": {"estab": dict(flow)}},
            {"id": "c2", "projeto": "p1", "nome": "b", "estado": "novo", "ajustes": {"estab": {"zoom_max": 140}}}]}))
        (base / "estado.json").write_text(json.dumps({
            "versao": 3, "padrao": {"estab": dict(flow)}, "motores": {"flowfpv": {"zoom_max": 150}},
            "predef": [{"id": "x", "nome": "FPV", "motor": "flowfpv", "estab": {"zoom_max": 150}}],
            "projetos": [{"id": "p1", "nome": "P", "pasta": str(pasta)}]}))
        e = Estado(base / "estado.json")
        self.assertEqual(e.padrao["estab"]["zoom_max"], 120)
        self.assertEqual(e.motores["flowfpv"]["zoom_max"], 120)
        self.assertEqual(e.predef[0]["estab"]["zoom_max"], 120)
        self.assertEqual(e.clipes["c1"]["ajustes"]["estab"]["zoom_max"], 120)
        self.assertEqual(e.clipes["c2"]["ajustes"]["estab"]["zoom_max"], 140)       # escolhido à mão: fica
        e.ajustar_padrao({"estab": {"zoom_max": 150}})                                # depois, 150 de propósito
        self.assertEqual(Estado(base / "estado.json").padrao["estab"]["zoom_max"], 150)
        self.assertEqual(Estado(base / "nova" / "estado.json").padrao["estab"]["zoom_max"], 120)


class TesteEstadoEFila(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(dir=TMP))
        self.estado = Estado(self.base / "estado.json")
        self.estado.prefs["pasta_destino"] = str(self.base / "saida")
        self.proj = self.estado.criar_projeto("Teste")
        self.video = video_teste(self.base / "GX010001.MP4")

    def novo_clipe(self):
        c = self.estado.adicionar_clipe(self.proj["id"], "GoPro", [self.video], ler_info(self.video))
        self.estado.mudar(c["id"], brutos=[str(self.video)])
        self.estado.ajustar_clipe(c["id"], {"corte": {"auto": False}})
        return c["id"]

    def test_ajuste_depois_de_entrar_na_fila_vale_no_render(self):
        """O bug do 9:16: mudar a proporção com o clipe já na fila TEM que valer."""
        render = RenderFalso()
        fila = Fila(self.estado, renderizar=render)
        fila.pausar(True)
        cid = self.novo_clipe()
        fila.enfileirar(cid)
        self.estado.ajustar_clipe(cid, {"estab": {"proporcao": "9:16"}})
        fila.pausar(False)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"), self.estado.clipe(cid))
        out = render.presets[-1]["output"]
        self.assertEqual((out["output_width"], out["output_height"]), (200, 360))
        c = self.estado.clipe(cid)
        self.assertTrue(Path(c["saida"]).exists())
        self.assertEqual(Path(c["saida"]).parent, Path(self.proj["pasta"]))

    def test_pronto_fica_desatualizado_e_volta(self):
        render = RenderFalso()
        fila = Fila(self.estado, renderizar=render)
        cid = self.novo_clipe()
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"))
        self.estado.ajustar_clipe(cid, {"estab": {"uniformidade": 90}})
        self.assertEqual(self.estado.clipe(cid)["estado"], "desatualizado")
        self.estado.ajustar_clipe(cid, {"estab": {"uniformidade": 60}})
        self.assertEqual(self.estado.clipe(cid)["estado"], "pronto")

    def test_corte_marcado(self):
        render = RenderFalso()
        fila = Fila(self.estado, renderizar=render)
        cid = self.novo_clipe()
        self.estado.ajustar_clipe(cid, {"corte": {"in_ms": 200, "out_ms": 1500}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"))
        self.assertEqual(render.presets[-1]["trim_ranges_ms"], [[200.0, 1500.0]])

    def test_varios_cortes_saem_em_arquivos_separados(self):
        render = RenderFalso()
        fila = Fila(self.estado, renderizar=render)
        cid = self.novo_clipe()
        # marcados fora de ordem: saem numerados pela ordem no vídeo
        self.estado.ajustar_clipe(cid, {"corte": {"trechos": [[1200, 1800], [100, 600], [600, 1100]]}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"), self.estado.clipe(cid))
        self.assertEqual([p["trim_ranges_ms"] for p in render.presets],
                         [[[100.0, 600.0]], [[600.0, 1100.0]], [[1200.0, 1800.0]]])
        c = self.estado.clipe(cid)
        self.assertEqual([Path(x).name for x in c["saidas"]],
                         [f"GX010001_stabilized_corte{n}.mp4" for n in (1, 2, 3)])
        self.assertTrue(all(Path(x).exists() for x in c["saidas"]))
        self.assertEqual(c["saida"], c["saidas"][0])

    def test_refazer_com_menos_cortes_tira_os_que_sobraram(self):
        lixo = []
        antes = P.para_lixo
        P.para_lixo = lambda f: (lixo.append(Path(f).name), Path(f).unlink())
        try:
            fila = Fila(self.estado, renderizar=RenderFalso())
            cid = self.novo_clipe()
            self.estado.ajustar_clipe(cid, {"corte": {"trechos": [[100, 600], [700, 1200], [1300, 1800]]}})
            fila.enfileirar(cid)
            self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"))
            self.estado.ajustar_clipe(cid, {"corte": {"trechos": [[100, 600], [700, 1200]]}})
            self.assertEqual(self.estado.clipe(cid)["estado"], "desatualizado")
            fila.enfileirar(cid)
            self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"))
            c = self.estado.clipe(cid)
            self.assertEqual([Path(x).name for x in c["saidas"]],
                             ["GX010001_stabilized_corte1.mp4", "GX010001_stabilized_corte2.mp4"])
            self.assertEqual(lixo, ["GX010001_stabilized_corte3.mp4"])
            pasta = Path(c["saida"]).parent
            self.assertEqual(sorted(f.name for f in pasta.glob("*.mp4")),
                             ["GX010001_stabilized_corte1.mp4", "GX010001_stabilized_corte2.mp4"])   # sem cópia com hora
        finally:
            P.para_lixo = antes

    def test_um_trecho_continua_com_o_nome_de_sempre(self):
        fila = Fila(self.estado, renderizar=RenderFalso())
        cid = self.novo_clipe()
        self.estado.ajustar_clipe(cid, {"corte": {"trechos": [[200, 1500]]}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"))
        self.assertEqual(Path(self.estado.clipe(cid)["saida"]).name, "GX010001_stabilized.mp4")

    def test_trechos_marcados(self):
        from nucleo.estado import trechos_marcados
        self.assertEqual(trechos_marcados({"trechos": [[900, 1500], [0, 400.4], [10, 100]]}),
                         [(0, 400), (900, 1500)])                   # curto demais (< 0,2 s) fica de fora
        self.assertEqual(trechos_marcados({"in_ms": 5, "out_ms": 900, "trechos": []}), [(5, 900)])   # jeito antigo
        self.assertEqual(trechos_marcados({"auto": True, "in_ms": None, "out_ms": None}), [])

    def test_excluir_leva_todos_os_cortes(self):
        from nucleo import excluir
        c = {"saida": "/x/a_corte1.mp4", "saidas": ["/x/a_corte1.mp4", "/x/a_corte2.mp4"], "brutos": [], "partes": []}
        self.assertEqual([p.name for p in excluir._do_app(c, None)], ["a_corte1.mp4", "a_corte2.mp4"])

    def test_cancelar_no_meio(self):
        fila = Fila(self.estado, renderizar=RenderFalso(segundos=5))
        cid = self.novo_clipe()
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "estabilizando"))
        fila.cancelar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "cancelado"))

    def test_pausa_segura_o_render(self):
        render = RenderFalso(segundos=1)
        fila = Fila(self.estado, renderizar=render)
        cid = self.novo_clipe()
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "estabilizando"))
        fila.pausar(True)
        time.sleep(1.5)
        self.assertEqual(self.estado.clipe(cid)["estado"], "estabilizando")
        fila.pausar(False)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"))

    def test_estado_sobrevive_reabrir(self):
        cid = self.novo_clipe()
        self.estado.ajustar_clipe(cid, {"estab": {"proporcao": "1:1"}, "cor": {"ativa": True, "exposicao": -1}})
        de_novo = Estado(self.base / "estado.json")
        c = de_novo.clipe(cid)
        self.assertEqual(c["ajustes"]["estab"]["proporcao"], "1:1")
        self.assertEqual(c["ajustes"]["cor"]["exposicao"], -1)
        self.assertEqual(c["ajustes"]["estab"]["uniformidade"], 60)   # o resto vem do padrão
        self.assertNotEqual(assinatura(c["ajustes"]), assinatura({}))


class RenderConta(RenderFalso):
    """Como o RenderFalso, contando quantos rodam ao mesmo tempo."""

    def __init__(self, segundos=0.6):
        super().__init__(segundos)
        self.agora = self.pico = 0
        self._t = threading.Lock()

    def __call__(self, *a, **k):
        with self._t:
            self.agora += 1
            self.pico = max(self.pico, self.agora)
        try:
            return super().__call__(*a, **k)
        finally:
            with self._t:
                self.agora -= 1


class TesteExportacaoRapida(unittest.TestCase):
    """Padrão: um clipe por vez. Rápida: dois ao mesmo tempo (e o GoPro Player sempre sozinho)."""

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(dir=TMP))
        self.estado = Estado(self.base / "estado.json")
        self.estado.prefs["pasta_destino"] = str(self.base / "saida")
        self.proj = self.estado.criar_projeto("Teste rápida")
        self.video = video_teste(self.base / "GX010003.MP4", seg=1)

    def clipes(self, n, mesmo_nome=False, **estab):
        ids = []
        for i in range(n):
            v = self.video
            if not mesmo_nome:
                self.n = getattr(self, "n", 0) + 1
                v = self.base / f"GX02{self.n:04d}.MP4"
                shutil.copy(self.video, v)
            c = self.estado.adicionar_clipe(self.proj["id"], "GoPro", [v], ler_info(v))
            self.estado.mudar(c["id"], brutos=[str(v)])
            self.estado.ajustar_clipe(c["id"], {"corte": {"auto": False}, "estab": estab})
            ids.append(c["id"])
        return ids

    def rodar(self, fila, ids):
        fila.pausar(True)
        for i in ids:
            fila.enfileirar(i)
        fila.pausar(False)
        self.assertTrue(esperar(lambda: all(self.estado.clipe(i)["estado"] == "pronto" for i in ids)),
                        [self.estado.clipe(i)["estado"] for i in ids])

    def test_padrao_roda_um_por_vez(self):
        render = RenderConta()
        self.rodar(Fila(self.estado, renderizar=render), self.clipes(3))
        self.assertEqual(render.pico, 1)

    def test_rapida_roda_dois_por_vez(self):
        self.estado.ajustar_prefs({"velocidade": "rapida"})
        render = RenderConta()
        fila = Fila(self.estado, renderizar=render)
        ids = self.clipes(4)
        self.rodar(fila, ids)
        self.assertEqual(render.pico, 2)
        saidas = [self.estado.clipe(i)["saida"] for i in ids]
        self.assertEqual(len(set(saidas)), 4)
        self.assertTrue(all(Path(x).exists() for x in saidas))
        self.assertTrue(esperar(lambda: fila.foto()["atuais"] == [] and fila.foto()["atual"] is None))

    def test_rapida_com_nomes_iguais_nao_perde_video(self):
        self.estado.ajustar_prefs({"velocidade": "rapida"})
        ids = self.clipes(4, mesmo_nome=True)
        self.rodar(Fila(self.estado, renderizar=RenderConta(0.3)), ids)
        saidas = [self.estado.clipe(i)["saida"] for i in ids]
        self.assertEqual(len(set(saidas)), 4, saidas)
        self.assertTrue(all(Path(x).exists() for x in saidas))

    def test_rapida_cancelar_tudo_para_os_dois(self):
        self.estado.ajustar_prefs({"velocidade": "rapida"})
        fila = Fila(self.estado, renderizar=RenderConta(5))
        ids = self.clipes(3)
        for i in ids:
            fila.enfileirar(i)
        self.assertTrue(esperar(lambda: len(fila.foto()["atuais"]) == 2))
        fila.cancelar()
        self.assertTrue(esperar(lambda: all(self.estado.clipe(i)["estado"] == "cancelado" for i in ids)),
                        [self.estado.clipe(i)["estado"] for i in ids])
        self.assertTrue(esperar(lambda: fila.foto()["atuais"] == []))

    def test_rapida_gopro_player_roda_sozinho(self):
        from nucleo import hsp as HSP
        antes = (HSP.estabilizar, P.IS_MAC)
        P.IS_MAC = True
        conta = {"agora": 0, "junto": 0}
        render = RenderConta(0.5)

        def estabilizar(src, saida, estab, info, dur, progresso=None, cancelado=None, mbps=None):
            conta["agora"] += 1
            conta["junto"] = max(conta["junto"], conta["agora"] + render.agora)
            time.sleep(0.5)
            conta["junto"] = max(conta["junto"], conta["agora"] + render.agora)
            shutil.copy(src, saida)
            conta["agora"] -= 1
            return saida
        HSP.estabilizar = estabilizar
        try:
            self.estado.ajustar_prefs({"velocidade": "rapida"})
            ids = self.clipes(2) + self.clipes(2, motor="hsp")
            ids = [ids[0], ids[2], ids[1], ids[3]]      # Gyroflow, Player, Gyroflow, Player
            self.rodar(Fila(self.estado, renderizar=render), ids)
            self.assertEqual(conta["junto"], 1)          # nada rodou junto com o Player
        finally:
            HSP.estabilizar, P.IS_MAC = antes


if __name__ == "__main__":
    unittest.main()


class TestVoo(unittest.TestCase):
    """Remover decolagem e pouso: começa 2,5 s depois de sair do chão, termina 2,5 s antes de tocar."""

    def _voo(self, botao=True, arma=9.0, decola=11.0, toca=79.0, mao=88.0, total=90.0, fps=30, acc=True):
        import math, random
        from nucleo import gyro as G
        random.seed(1)
        d, yaw = [], 0.0
        for f in range(int(total * fps)):
            s = f / fps
            voando = decola <= s < toca
            if voando:
                yaw += (25 + 15 * math.sin(s)) / fps
            if botao and s < 0.6:
                yaw += 40 / fps                                    # apertar o botão da GoPro
            if mao <= s < mao + 1.5:
                yaw += 150 / fps                                   # pegam o drone na mão
            g = 1.0
            if arma <= s < toca:
                g += random.uniform(-0.04, 0.04)                   # motor armado no chão: tremor fraco
            if voando:
                g += random.uniform(-0.2, 0.2)                     # voando: tremor forte
            if decola <= s < decola + 0.8:
                g += 0.25                                          # empuxo saindo do chão
            if toca - 0.2 <= s < toca:
                g += 0.9                                           # pancada do pouso
            a = math.radians(yaw) / 2
            x = {"frame": f, "timestamp_ms": s * 1000, "org_quat": [math.cos(a), 0, 0, math.sin(a)]}
            if acc:
                x["org_acc"] = [0, 0, g * 9.80665]
            d.append(x)
        return G.achar_voo(d)

    def test_corta_depois_de_decolar_e_antes_de_pousar(self):
        r = self._voo()
        self.assertAlmostEqual(r["in_ms"], 13500, delta=300)    # decolou 11 s → começa 13,5 s
        self.assertAlmostEqual(r["out_ms"], 76500, delta=300)   # tocou 79 s → termina 76,5 s

    def test_motor_armado_no_chao_nao_conta(self):
        self.assertGreater(self._voo()["decolou_ms"], 10500)    # armou aos 9 s, decolou aos 11 s

    def test_sem_acelerometro_usa_o_giro(self):
        r = self._voo(acc=False)
        self.assertAlmostEqual(r["in_ms"], 13500, delta=400)
        self.assertAlmostEqual(r["out_ms"], 76500, delta=400)

    def test_video_que_ja_comeca_voando_nao_corta_o_inicio(self):
        r = self._voo(botao=False, arma=0, decola=0, toca=60, mao=999, total=70)
        self.assertEqual(r["in_ms"], 0)
        self.assertAlmostEqual(r["out_ms"], 57500, delta=300)

    def test_sem_voo_nao_corta(self):
        self.assertIsNone(self._voo(arma=999, decola=999, toca=999))


class TestVooReal(unittest.TestCase):
    """Voos FPV de verdade (GoPro em cima do drone), conferidos quadro a quadro."""
    ESPERADO = {   # decolou, pousou (s)
        "GX019787": (15.6, 237.2),   # pousa com pancada e depois mexem no drone
        "GX019788": (36.4, 298.3),   # fica 20 s no chão com o motor armado antes de decolar
        "GX019791": (20.3, 211.2),   # depois do pouso pegam o drone na mão
        "GX019798": (67.0, 207.5),   # carregam o drone aos 38 s, ele fica parado e só decola aos 67 s
    }

    def test_decolagem_e_pouso(self):
        import gzip
        from nucleo import gyro as G
        for n, (dec, pou) in self.ESPERADO.items():
            with gzip.open(Path(__file__).parent / "dados" / f"voo_{n}.json.gz", "rt") as f:
                r = G.achar_voo(json.load(f))
            self.assertAlmostEqual(r["decolou_ms"] / 1000, dec, delta=1.5, msg=n)
            self.assertAlmostEqual(r["pousou_ms"] / 1000, pou, delta=1.5, msg=n)


class TestWindows(unittest.TestCase):
    """Defeitos achados no teste em Windows de 07/12/2026 (3.0.0)."""

    def test_registro_nao_quebra_com_saida_cp1252(self):
        # a saída do app no Windows é cp1252, sem a seta: o log("… pronto → arquivo") derrubava o fim do render
        import io
        from nucleo import base
        antes = sys.stdout
        sys.stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        try:
            base.log("GX010001: pronto → GX010001_stabilized.mp4")
            sys.stdout = None                     # pythonw pode nem ter saída
            base.log("GX010001: corte automático 0:02 → 0:09")
        finally:
            sys.stdout = antes
        self.assertIn("pronto → GX010001_stabilized.mp4", base.HISTORICO.read_text(encoding="utf-8"))

    def test_historico_tem_limite_de_tamanho(self):
        from nucleo import base
        antes = base.HISTORICO_MAX
        base.HISTORICO_MAX = 2000
        try:
            for i in range(450):
                base.log(f"linha de teste {i} " + "x" * 40)
        finally:
            base.HISTORICO_MAX = antes
        self.assertTrue(base.HISTORICO.with_name("historico.antigo.log").exists())
        self.assertLess(base.HISTORICO.stat().st_size, 450 * 80)

    def test_versao_do_pacote_da_loja(self):
        v = P._versao_no_nome
        self.assertEqual(v("29160AdrianRoss.Gyroflow_1.71.2961.0_arm64__q81n4e8pq4bra"), (1, 71, 2961, 0))
        self.assertGreater(v("X.Gyroflow_1.71.2961.0_x64__q"), v("X.Gyroflow_1.9.0.0_x64__q"))
        self.assertEqual(v("sem versao"), ())
        self.assertEqual(P._gyroflow_da_loja() if not P.IS_WIN else [], [])   # fora do Windows: nada, sem erro

    def test_console_oculto_so_no_windows(self):
        k = P.escondido()
        self.assertEqual(set(k), {"startupinfo"} if P.IS_WIN else set())

    def test_previa_sem_gyroflow_nao_entra_em_laco(self):
        # sem Gyroflow, a decolagem/pouso falha: tem que avisar UMA vez, com mensagem clara, e não mexer no clipe
        # (cada mudança do clipe fazia a interface pedir de novo: 11.548 linhas iguais em 4 minutos)
        from nucleo import base
        from nucleo.visor import Visor
        pasta = Path(tempfile.mkdtemp(dir=TMP))
        estado = Estado(pasta / "estado.json")
        estado.prefs["pasta_destino"] = str(pasta / "saida")
        proj = estado.criar_projeto("Laco")
        bruto = video_teste(pasta / "GX010009.MP4", seg=1)
        c = estado.adicionar_clipe(proj["id"], "GoPro", [bruto], ler_info(bruto))
        estado.mudar(c["id"], brutos=[str(bruto)])
        antes_g = G.gyroflow
        G.gyroflow = lambda *a, **k: None
        q = base.eventos.ouvir()
        try:
            visor = Visor(estado)                 # já põe o clipe na fila: faz o vídeo leve e tenta o voo (falha)
            self.assertTrue(esperar(lambda: c["id"] in visor._voo_falhou, 30))
            # (o voo agora vem antes do vídeo leve: espera o vídeo leve também, que muda o clipe uma vez)
            self.assertTrue(esperar(lambda: (estado.clipe(c["id"]) or {}).get("proxy"), 60))
            time.sleep(0.3)
            while not q.empty():
                q.get()
            for _ in range(30):                   # a interface pedindo de novo
                visor._preparar(c["id"])
            avisos = []
            while not q.empty():
                avisos.append(q.get())
        finally:
            G.gyroflow = antes_g
        self.assertEqual([m["tipo"] for m in avisos], [], "pedir de novo não pode gerar aviso nem mudança")
        linhas = [x for x in base.HISTORICO.read_text(encoding="utf-8").splitlines() if "GX010009" in x]
        self.assertEqual(len(linhas), 1, linhas)
        self.assertIn("Gyroflow não foi encontrado", linhas[0])
        self.assertNotIn("NoneType", linhas[0])
        # trocaram o Gyroflow nos ajustes: tenta de novo
        visor.tentar_de_novo()
        self.assertEqual(visor._voo_falhou, {})

    def test_video_leve_espera_a_estabilizacao(self):
        # o ffmpeg do vídeo leve não pode disputar a máquina com o render: fica congelado enquanto a fila trabalha
        from nucleo.visor import Visor
        pasta = Path(tempfile.mkdtemp(dir=TMP))
        estado = Estado(pasta / "estado.json")
        estado.prefs["pasta_destino"] = str(pasta / "saida")
        proj = estado.criar_projeto("Espera")
        bruto = video_teste(pasta / "GX010010.MP4", seg=1)
        c = estado.adicionar_clipe(proj["id"], "GoPro", [bruto], ler_info(bruto))
        visor = Visor.__new__(Visor)          # só o que o _rodar_leve usa (sem ligar as filas de fundo)
        visor.estado = estado
        cmd = [sys.executable, "-c", "import time; time.sleep(0.6)"]
        t = time.monotonic()
        self.assertEqual(visor._rodar_leve(cmd), 0)             # fila parada: roda direto
        self.assertLess(time.monotonic() - t, 5)
        estado.mudar(c["id"], estado="estabilizando")
        fim = {}
        th = threading.Thread(target=lambda: fim.update(rc=visor._rodar_leve(cmd), t=time.monotonic()))
        t = time.monotonic()
        th.start()
        time.sleep(3)
        self.assertNotIn("rc", fim, "com a fila trabalhando o vídeo leve tem que ficar congelado")
        estado.mudar(c["id"], estado="pronto")
        th.join(15)
        self.assertEqual(fim.get("rc"), 0)
        self.assertGreater(fim["t"] - t, 3)


class TestTravou(unittest.TestCase):
    def test_gyroflow_calado_e_encerrado(self):
        import tempfile, stat
        from nucleo import gyro as G
        d = Path(tempfile.mkdtemp())
        exe = d / "gyroflow_falso"
        exe.write_text("#!/bin/sh\necho 'Rendering progress: 1/100 frames (1.00%)'\nsleep 30\n")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        antes = G.SEM_RESPOSTA_S
        G.SEM_RESPOSTA_S = 1
        try:
            t = time.monotonic()
            with self.assertRaises(G.Travou):
                G.renderizar(str(exe), d / "x.mp4", {}, {}, 10)
            self.assertLess(time.monotonic() - t, 10)
        finally:
            G.SEM_RESPOSTA_S = antes


class TesteHyperSmoothPro(unittest.TestCase):
    """O motor HyperSmooth Pro (GoPro Player). Aqui o Player é simulado: o que se confere é o caminho do app."""

    def setUp(self):
        from nucleo import hsp as HSP
        self.HSP = HSP
        self.base = Path(tempfile.mkdtemp(dir=TMP))
        self.estado = Estado(self.base / "estado.json")
        self.estado.prefs["pasta_destino"] = str(self.base / "saida")
        self.proj = self.estado.criar_projeto("Teste HSP")
        self.video = video_teste(self.base / "GX010002.MP4")
        self.chamadas = []
        self._antes = (HSP.cortar, HSP.estabilizar, P.IS_MAC)
        P.IS_MAC = True

        def cortar(src, destino, in_ms, out_ms):
            self.chamadas.append(("cortar", Path(src).name, in_ms, out_ms))
            shutil.copy(src, destino)
            return 0, out_ms

        def estabilizar(src, saida, estab, info, dur, progresso=None, cancelado=None, mbps=None):
            self.chamadas.append(("estabilizar", Path(src).name, dict(estab), round(dur, 2)))
            self.saidas.append(Path(saida))
            shutil.copy(src, saida)
            return saida
        self.saidas = []
        HSP.cortar, HSP.estabilizar = cortar, estabilizar

    def tearDown(self):
        self.HSP.cortar, self.HSP.estabilizar, P.IS_MAC = self._antes

    def clipe(self, camera, ajustes):
        c = self.estado.adicionar_clipe(self.proj["id"], camera, [self.video], ler_info(self.video))
        self.estado.mudar(c["id"], brutos=[str(self.video)])
        self.estado.ajustar_clipe(c["id"], ajustes)
        return c["id"]

    def test_gopro_com_corte_vai_cortado_para_o_player(self):
        render = RenderFalso()
        fila = Fila(self.estado, renderizar=render)
        cid = self.clipe("GoPro", {"estab": {"motor": "hsp", "uniformidade": 1},
                                   "corte": {"auto": False, "in_ms": 300, "out_ms": 1500}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"), self.estado.clipe(cid))
        self.assertEqual(render.presets, [])                        # o Gyroflow não entrou
        self.assertEqual(self.chamadas[0], ("cortar", "GX010002.MP4", 300, 1500))
        nome, entrada, estab, dur = self.chamadas[1]
        self.assertEqual(nome, "estabilizar")
        self.assertNotEqual(entrada, "GX010002.MP4")                 # o Player recebe o pedaço, nunca o clipe todo
        self.assertEqual((estab["uniformidade"], dur), (1, 1.5))
        self.assertTrue(Path(self.estado.clipe(cid)["saida"]).exists())

    def test_gopro_com_varios_cortes_vai_cada_pedaco_para_o_player(self):
        fila = Fila(self.estado, renderizar=RenderFalso())
        cid = self.clipe("GoPro", {"estab": {"motor": "hsp"}, "corte": {"auto": False, "trechos": [[1000, 1800], [100, 700]]}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"), self.estado.clipe(cid))
        cortes = [x for x in self.chamadas if x[0] == "cortar"]
        self.assertEqual([x[2:] for x in cortes], [(100, 700), (1000, 1800)])
        self.assertEqual(len([x for x in self.chamadas if x[0] == "estabilizar"]), 2)
        saidas = self.estado.clipe(cid)["saidas"]
        self.assertEqual([Path(x).name for x in saidas], ["GX010002_stabilized_corte1.mp4", "GX010002_stabilized_corte2.mp4"])
        self.assertTrue(all(Path(x).exists() for x in saidas))
        self.assertEqual(list(Path(saidas[0]).parent.glob("*.parcial.mp4")), [])

    def test_gopro_sem_corte_vai_o_original(self):
        fila = Fila(self.estado, renderizar=RenderFalso())
        cid = self.clipe("GoPro", {"estab": {"motor": "hsp"}, "corte": {"auto": False}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"), self.estado.clipe(cid))
        self.assertEqual([c[:2] for c in self.chamadas], [("estabilizar", "GX010002.MP4")])

    def test_player_exporta_direto_na_pasta_do_projeto(self):
        fila = Fila(self.estado, renderizar=RenderFalso())
        cid = self.clipe("GoPro", {"estab": {"motor": "hsp"}, "corte": {"auto": False}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"), self.estado.clipe(cid))
        final = Path(self.estado.clipe(cid)["saida"])
        parcial = self.saidas[0]
        self.assertEqual(parcial.parent, final.parent)               # mesma pasta: a entrega só troca o nome
        self.assertTrue(parcial.name.endswith(".parcial.mp4"))
        self.assertEqual(final.name, "GX010002_stabilized.mp4")
        self.assertTrue(final.exists())
        self.assertEqual(list(final.parent.glob("*.parcial.mp4")), [])

    def test_erro_no_player_nao_deixa_parcial_no_projeto(self):
        def falha(src, saida, *a, **k):
            Path(saida).write_bytes(b"x" * 2000)
            raise RuntimeError("o GoPro Player não exportou")
        self.HSP.estabilizar = falha
        fila = Fila(self.estado, renderizar=RenderFalso())
        cid = self.clipe("GoPro", {"estab": {"motor": "hsp"}, "corte": {"auto": False}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "erro"), self.estado.clipe(cid))
        self.assertTrue(esperar(lambda: not list(self.base.rglob("*.parcial.mp4"))))

    def test_outra_camera_segue_pelo_gyroflow(self):
        render = RenderFalso()
        fila = Fila(self.estado, renderizar=render)
        cid = self.clipe("DJI", {"estab": {"motor": "hsp"}, "corte": {"auto": False}})
        fila.enfileirar(cid)
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"), self.estado.clipe(cid))
        self.assertEqual(self.chamadas, [])
        self.assertEqual(len(render.presets), 1)

    def test_motor_padrao_nao_muda_a_assinatura(self):
        from nucleo.estado import CAMPOS_FLOWFPV
        sem = {"estab": {k: v for k, v in self.estado.padrao["estab"].items() if k != "motor"}}
        antigo = {k: v for k, v in sem["estab"].items() if k not in CAMPOS_FLOWFPV}   # como era antes do motor FlowFPV
        self.assertEqual(assinatura(dict(sem, estab=dict(sem["estab"], motor="gyroflow"))), assinatura({"estab": antigo}))
        self.assertEqual(assinatura({"estab": antigo}),
                         "%s" % __import__("hashlib").md5(json.dumps(
                             {"estab": antigo, "cor": {"ativa": False},
                              "corte": {"auto": True, "in_ms": None, "out_ms": None}}, sort_keys=True).encode()
                         ).hexdigest()[:12])
        self.assertNotEqual(assinatura({"estab": {"motor": "hsp"}}), assinatura({"estab": {"motor": "gyroflow"}}))
        # ajustes do motor FlowFPV só contam quando ele é o motor escolhido
        self.assertEqual(assinatura({"estab": {"suavidade": 90}}), assinatura({"estab": {}}))
        self.assertNotEqual(assinatura({"estab": {"motor": "flowfpv", "suavidade": 90}}),
                            assinatura({"estab": {"motor": "flowfpv"}}))

    def test_enxerto_leva_os_dados_da_camera(self):
        from nucleo.hsp import _caixas, enxertar_udta
        import struct
        original = video_teste(self.base / "orig.mp4", 1)
        corte = video_teste(self.base / "corte.mp4", 1)
        marca = b"GPMFDVNM-camera-de-teste"
        with open(original, "r+b") as f:      # põe uma 'udta' de GoPro no original
            pos, tam, tipo, h = list(_caixas(f, 0, original.stat().st_size))[-1]
            self.assertEqual(tipo, b"moov")
            f.seek(pos + h)
            partes = [f.read(tam - h)]
            f.seek(pos)
            f.truncate()
            udta = struct.pack(">I4s", 8 + len(marca), b"udta") + marca
            corpo = b"".join(partes) + udta
            f.write(struct.pack(">I4s", 8 + len(corpo), b"moov") + corpo)
        enxertar_udta(original, corte)
        self.assertIn(marca, corte.read_bytes())
        self.assertEqual(corte.read_bytes().count(b"udta"), 1)       # a do ffmpeg saiu, ficou só a da câmera
        self.assertGreater(ler_info(corte)["duracao"], 0.9)           # e o vídeo continua abrindo

    def test_proporcao_do_app_no_nome_do_player(self):
        f = self.HSP.proporcao_player
        self.assertEqual(f("original", 5312, 4648), "8:7")
        self.assertEqual(f("original", 3840, 2160), "16:9")
        self.assertEqual(f("9:16", 5312, 4648), "9:16")
        self.assertEqual(f("original", 1000, 300), "Padrão")


@unittest.skipUnless(P.IS_MAC, "só no Mac")
class TesteAppsAntigos(unittest.TestCase):
    """O app virou FlowFPV: a cópia com o nome antigo sai da pasta Aplicativos, e só ela."""
    def setUp(self):
        from nucleo import antigos
        self.A = antigos
        self.raiz = Path(tempfile.mkdtemp(prefix="gfa3_apps_", dir=TMP))
        self.apps = self.raiz / "Applications"
        self.lixo = self.raiz / "Lixo"
        self.apps.mkdir()

    def app(self, nome, ident, pasta=None):
        import plistlib
        c = (pasta or self.apps) / nome / "Contents"
        (c / "Resources" / "app3").mkdir(parents=True)
        with open(c / "Info.plist", "wb") as f:
            plistlib.dump({"CFBundleIdentifier": ident}, f)
        return c / "Resources" / "app3"

    def tirar(self, aqui, **k):
        return self.A.tirar(aqui, pastas=[self.apps], lixo=self.lixo, **k)

    def test_os_dois_antigos_vao_para_o_lixo(self):
        aqui = self.app("FlowFPV.app", "com.paroneto.gyroflowauto3")
        self.app("Gyroflow Auto 3.app", "com.paroneto.gyroflowauto3")
        self.app("Gyroflow Auto.app", "com.paroneto.gyroflowauto")
        self.app("Gyroflow.app", "xyz.gyroflow")          # o Gyroflow de verdade nunca sai
        self.assertEqual(sorted(self.tirar(aqui)), ["Gyroflow Auto 3.app", "Gyroflow Auto.app"])
        self.assertEqual(sorted(p.name for p in self.apps.iterdir()), ["FlowFPV.app", "Gyroflow.app"])
        self.assertEqual(sorted(p.name for p in self.lixo.iterdir()), ["Gyroflow Auto 3.app", "Gyroflow Auto.app"])
        self.assertEqual(self.tirar(aqui), [])               # de novo: nada a fazer

    def test_versao_2_rodando_fica(self):
        aqui = self.app("FlowFPV.app", "com.paroneto.gyroflowauto3")
        self.app("Gyroflow Auto 3.app", "com.paroneto.gyroflowauto3")
        self.app("Gyroflow Auto.app", "com.paroneto.gyroflowauto")
        self.assertEqual(self.tirar(aqui, v2_rodando=True), ["Gyroflow Auto 3.app"])
        self.assertTrue((self.apps / "Gyroflow Auto.app").is_dir())

    def test_app_de_outra_pessoa_com_o_mesmo_nome_fica(self):
        aqui = self.app("FlowFPV.app", "com.paroneto.gyroflowauto3")
        self.app("Gyroflow Auto 3.app", "com.outra.empresa")
        self.assertEqual(self.tirar(aqui), [])
        self.assertTrue((self.apps / "Gyroflow Auto 3.app").is_dir())

    def test_fora_da_pasta_de_aplicativos_nao_mexe(self):
        # aberto direto do instalador (ou de Downloads): o antigo instalado continua lá
        fora = self.raiz / "Volumes" / "FlowFPV"
        aqui = self.app("FlowFPV.app", "com.paroneto.gyroflowauto3", pasta=fora)
        self.app("Gyroflow Auto 3.app", "com.paroneto.gyroflowauto3")
        self.assertEqual(self.tirar(aqui), [])
        # e o próprio app antigo, quando é ele que está rodando, não se apaga
        velho = self.apps / "Gyroflow Auto 3.app" / "Contents" / "Resources" / "app3"
        self.assertEqual(self.tirar(velho), [])
        self.assertEqual(self.tirar(Path(__file__).resolve().parent), [])   # rodando do código, sem .app

    def test_lixo_ja_tem_um_com_o_mesmo_nome(self):
        aqui = self.app("FlowFPV.app", "com.paroneto.gyroflowauto3")
        self.app("Gyroflow Auto 3.app", "com.paroneto.gyroflowauto3")
        (self.lixo / "Gyroflow Auto 3.app").mkdir(parents=True)
        self.assertEqual(self.tirar(aqui), ["Gyroflow Auto 3.app"])
        self.assertEqual(sorted(p.name for p in self.lixo.iterdir()), ["Gyroflow Auto 3 2.app", "Gyroflow Auto 3.app"])



class TesteDiretoDoCartao(unittest.TestCase):
    """Estabilizar lendo do cartão: nada dos originais vai para o computador (com o Gyroflow do site)."""
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="gfa3_direto_", dir=TMP))
        self.cartao = self.base / "CARTAO" / "DCIM" / "100GOPRO"
        self.cartao.mkdir(parents=True)
        self.video = video_teste(self.cartao / "GX010007.MP4")
        self.estado = Estado(self.base / "estado.json")
        self.estado.prefs["pasta_destino"] = str(self.base / "saida")
        self._antes = (P.IS_MAC, G.da_loja)

    def tearDown(self):
        P.IS_MAC, G.da_loja = self._antes

    def test_gyroflow_do_site_le_o_arquivo_onde_ele_esta(self):
        P.IS_MAC, G.da_loja = True, lambda: False
        area = self.base / "area"
        self.assertEqual(G.no_alcance(self.video, area), (self.video, False))
        self.assertFalse(area.exists())

    def test_gyroflow_da_loja_continua_com_copia_na_pasta_dele(self):
        P.IS_MAC, G.da_loja = True, lambda: True
        area = self.base / "area"
        alvo, copiou = G.no_alcance(self.video, area)
        self.assertTrue(copiou)
        self.assertEqual(alvo, area / self.video.name)
        self.assertEqual(alvo.stat().st_size, self.video.stat().st_size)

    def test_leituras_nao_escrevem_no_cartao(self):
        from nucleo.base import CACHE
        self.assertEqual(G._rascunho(self.video), CACHE / "leituras")
        dentro = CACHE / "abc" / "GX010007.MP4"
        self.assertEqual(G._rascunho(dentro), dentro.parent)

    def test_reconhece_o_gyroflow_da_loja(self):
        import plistlib
        antes = P.IS_MAC
        try:
            P.IS_MAC = False
            self.assertFalse(P.gyroflow_da_loja("C:/Gyroflow/gyroflow.exe"))
            P.IS_MAC = True
            self.assertTrue(P.gyroflow_da_loja(None))                       # sem Gyroflow: o caminho seguro
            self.assertTrue(P.gyroflow_da_loja(self.base / "nao_existe"))
            loja = self.base / "Gyroflow.app" / "Contents"
            (loja / "MacOS").mkdir(parents=True)
            (loja / "_MASReceipt").mkdir()
            (loja / "MacOS" / "gyroflow").write_text("x")
            with open(loja / "Info.plist", "wb") as f:
                plistlib.dump({"CFBundleIdentifier": "xyz.gyroflow"}, f)
            self.assertTrue(P.gyroflow_da_loja(loja / "MacOS" / "gyroflow"))
            solto = self.base / "gyroflow"
            solto.write_text("x")
            self.assertFalse(P.gyroflow_da_loja(solto))                     # binário fora de um .app
        finally:
            P.IS_MAC = antes

    def test_cartao_no_modo_direto_nao_copia_os_brutos(self):
        from nucleo.cartao import Cartoes
        self.estado.ajustar_prefs({"guardar_brutos": False, "auto_iniciar": False})
        render = RenderFalso()
        fila = Fila(self.estado, renderizar=render)
        car = object.__new__(Cartoes)          # sem o vigia de volumes
        car.estado, car.fila, car.vistos, car.pendentes, car._timers = self.estado, fila, set(), {}, {}
        car._reservados, car._lock = set(), threading.Lock()
        car._importar(self.cartao.parents[1], "Direto", True, True)
        self.assertTrue(esperar(lambda: [c["estado"] for c in self.estado.foto()["clipes"]] == ["pronto"]))
        c = self.estado.foto()["clipes"][0]
        self.assertTrue(c["direto"])
        self.assertEqual(c["brutos"], [str(self.video)])
        self.assertFalse(list((self.base / "saida").rglob("BRUTOS")))
        self.assertTrue(Path(c["saida"]).exists())
        self.assertEqual(sorted(p.name for p in self.cartao.iterdir()), ["GX010007.MP4"])   # cartão intacto

    def test_copiando_para_o_projeto_continua_igual(self):
        from nucleo.cartao import Cartoes
        self.estado.ajustar_prefs({"guardar_brutos": True, "auto_iniciar": False})
        fila = Fila(self.estado, renderizar=RenderFalso())
        car = object.__new__(Cartoes)
        car.estado, car.fila, car.vistos, car.pendentes, car._timers = self.estado, fila, set(), {}, {}
        car._reservados, car._lock = set(), threading.Lock()
        car._importar(self.cartao.parents[1], "Copia", True, True)
        self.assertTrue(esperar(lambda: [c["estado"] for c in self.estado.foto()["clipes"]] == ["pronto"]))
        c = self.estado.foto()["clipes"][0]
        self.assertFalse(c.get("direto"))
        self.assertIn("BRUTOS", c["brutos"][0])
        self.assertTrue(Path(c["brutos"][0]).exists())


class TesteBitrate(unittest.TestCase):
    """O bitrate do vídeo exportado é um número em Mbps, igual nos dois motores."""
    def test_numero_escolhido_ou_o_do_original(self):
        from nucleo.midia import taxa_mbps
        self.assertEqual(taxa_mbps(None, 103e6), 103)
        self.assertEqual(taxa_mbps(None, 10e6), 40)        # sem número continua como era: entre 40 e 200
        self.assertEqual(taxa_mbps(None, 900e6), 200)
        self.assertEqual(taxa_mbps(60, 103e6), 60)
        self.assertEqual(taxa_mbps("80", 103e6), 80)
        self.assertEqual(taxa_mbps(2, 103e6), 5)
        self.assertEqual(taxa_mbps(9999, 103e6), 400)
        self.assertEqual(taxa_mbps("abc", 103e6), 103)

    def test_ajustes_guardam_so_numero_valido(self):
        e = Estado(Path(tempfile.mkdtemp(dir=TMP)) / "estado.json")
        self.assertIsNone(e.prefs["bitrate_mbps"])
        for mandou, ficou in (("80", 80), (120.4, 120), (0, None), (None, None), ("", None), (1000, 400), (1, 5)):
            e.ajustar_prefs({"bitrate_mbps": mandou})
            self.assertEqual(e.prefs["bitrate_mbps"], ficou, mandou)

    def test_preset_do_gyroflow_leva_o_numero(self):
        info = {"largura": 3840, "altura": 2160, "fps": 30, "bitrate": 103e6, "audio": True}
        estab = {"uniformidade": 60, "velocidade_corte": 50, "proporcao": "original"}
        p, _ = G.preset(estab, {"bitrate_mbps": 75}, info, TMP, "x.mp4")
        self.assertEqual(p["output"]["bitrate"], 75)
        p, _ = G.preset(estab, {"bitrate_mbps": None}, info, TMP, "x.mp4")
        self.assertEqual(p["output"]["bitrate"], 103)

    def test_fila_passa_o_bitrate_para_o_player(self):
        from nucleo import hsp as HSP
        base = Path(tempfile.mkdtemp(dir=TMP))
        estado = Estado(base / "estado.json")
        estado.prefs["pasta_destino"] = str(base / "saida")
        proj = estado.criar_projeto("Taxa")
        video = video_teste(base / "GX010009.MP4")
        antes = (HSP.estabilizar, P.IS_MAC)
        visto = []

        def estabilizar(src, saida, estab, info, dur, progresso=None, cancelado=None, mbps=None):
            visto.append(mbps)
            shutil.copy(src, saida)
            return saida
        HSP.estabilizar, P.IS_MAC = estabilizar, True
        try:
            fila = Fila(estado, renderizar=RenderFalso())
            for pedido in (90, None):
                estado.ajustar_prefs({"bitrate_mbps": pedido})
                c = estado.adicionar_clipe(proj["id"], "GoPro", [video], dict(ler_info(video), bitrate=120e6))
                estado.mudar(c["id"], brutos=[str(video)])
                estado.ajustar_clipe(c["id"], {"estab": {"motor": "hsp"}, "corte": {"auto": False}})
                fila.enfileirar(c["id"])
                self.assertTrue(esperar(lambda: estado.clipe(c["id"])["estado"] in ("pronto", "erro")))
                self.assertEqual(estado.clipe(c["id"])["estado"], "pronto", estado.clipe(c["id"]).get("erro"))
            self.assertEqual(visto, [90, 120])     # sem número: o do original
        finally:
            HSP.estabilizar, P.IS_MAC = antes

    def test_mbps_vira_posicao_do_deslizante_do_player(self):
        from nucleo import hsp as HSP
        t = (5312, 4648, 29.97)
        self.assertEqual(HSP.posicao_taxa(1, *t), 1)
        self.assertEqual(HSP.posicao_taxa(999, *t), 100)
        for mbps in (15, 30, 60, 100, 130):
            pos = HSP.posicao_taxa(mbps, *t)
            self.assertAlmostEqual(HSP.taxa_da_posicao(pos, *t), mbps, delta=mbps * 0.05 + 1)
        self.assertGreater(HSP.posicao_taxa(60, 3840, 2160, 29.97), HSP.posicao_taxa(60, *t))   # vídeo menor: mais alto
        self.assertLess(HSP.posicao_taxa(60, *t, fator=1.3), HSP.posicao_taxa(60, *t))

    def test_aprende_com_o_que_o_player_entregou(self):
        from nucleo import hsp as HSP
        antes = HSP.ARQ_TAXA
        HSP.ARQ_TAXA = Path(tempfile.mkdtemp(dir=TMP)) / "hsp_taxa.json"
        try:
            t = (4000, 3000, 30)
            self.assertEqual(HSP.fator_taxa(*t), 1.0)
            previsto = HSP.taxa_da_posicao(50, *t)
            HSP.aprender_taxa(50, *t, previsto * 1.2)
            self.assertAlmostEqual(HSP.fator_taxa(*t), 1.2, places=2)
            HSP.aprender_taxa(50, *t, previsto * 1.0)
            self.assertAlmostEqual(HSP.fator_taxa(*t), 1.1, places=2)
            self.assertEqual(HSP.fator_taxa(1920, 1080, 30), 1.0)    # outro formato não herda
        finally:
            HSP.ARQ_TAXA = antes


class BaseExcluir:
    def setUp(self):
        from nucleo import excluir
        self.X = excluir
        self.base = Path(tempfile.mkdtemp(prefix="gfa3_excluir_", dir=TMP))
        self.estado = Estado(self.base / "estado.json")
        self.estado.prefs["pasta_destino"] = str(self.base / "saida")
        self.proj = self.estado.criar_projeto("Teste")
        self.pasta = Path(self.proj["pasta"])
        self.fila = Fila(self.estado, renderizar=RenderFalso(1.5))
        self.lixo, self._antes = [], P.para_lixo

        def lixo(p):
            self.lixo.append(Path(p).name)
            Path(p).unlink()
        P.para_lixo = lixo

    def tearDown(self):
        P.para_lixo = self._antes

    def pronto(self, nome="GX010001", copiado=True):
        cartao = self.base / "cartao" / f"{nome}.MP4"
        bruto = self.pasta / "BRUTOS" / f"{nome}.MP4"
        saida = self.pasta / f"{nome}_stabilized.mp4"
        for f in (cartao, bruto, saida):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x")
        c = self.estado.adicionar_clipe(self.proj["id"], "GoPro", [cartao if copiado else bruto], {}, chaves=[nome])
        self.estado.mudar(c["id"], brutos=[str(bruto)], saida=str(saida), estado="pronto")
        return c["id"], cartao, bruto, saida

    def novo(self):
        v = video_teste(self.base / "GX010050.MP4")
        c = self.estado.adicionar_clipe(self.proj["id"], "GoPro", [v], ler_info(v))
        self.estado.mudar(c["id"], brutos=[str(v)])
        self.estado.ajustar_clipe(c["id"], {"corte": {"auto": False}})
        self.fila.enfileirar(c["id"])
        return c["id"]


class TesteExcluir(BaseExcluir, unittest.TestCase):
    """Excluir vídeo/projeto: só o que o app criou vai para o Lixo, e só quando pedem."""
    def test_sem_lixo_os_arquivos_ficam(self):
        cid, *arqs = self.pronto()
        self.X.clipes(self.estado, self.fila, [cid])
        self.assertTrue(all(f.exists() for f in arqs))
        self.assertEqual(self.lixo, [])
        self.assertNotIn(cid, Estado(self.base / "estado.json").clipes)    # não volta ao reabrir
        self.assertIn("GX010001", self.estado.vistos)                      # nem entra sozinho pelo cartão

    def test_com_lixo_vai_o_estabilizado_e_a_copia_nunca_o_cartao(self):
        cid, cartao, bruto, saida = self.pronto()
        r = self.X.clipes(self.estado, self.fila, [cid], True)
        self.assertEqual(r["lixo"], 2)
        self.assertTrue(cartao.exists())
        self.assertFalse(bruto.exists() or saida.exists())

    def test_original_arrastado_de_brutos_nao_e_tocado(self):
        cid, _, bruto, saida = self.pronto(copiado=False)
        self.X.clipes(self.estado, self.fila, [cid], True)
        self.assertTrue(bruto.exists())
        self.assertFalse(saida.exists())

    def test_arquivo_usado_por_outro_projeto_fica(self):
        cid, _, bruto, _ = self.pronto()
        outro = self.estado.criar_projeto("Outro")
        self.estado.adicionar_clipe(outro["id"], "GoPro", [bruto], {})
        self.X.clipes(self.estado, self.fila, [cid], True)
        self.assertTrue(bruto.exists())

    def test_projeto_com_lixo_preserva_o_que_nao_e_do_app(self):
        self.pronto()
        meu = self.pasta / "edicao.prproj"
        meu.write_text("x")
        self.X.projeto(self.estado, self.fila, self.proj["id"], True)
        self.assertTrue(meu.exists())
        self.assertFalse((self.pasta / "BRUTOS").exists())
        self.assertIsNone(self.estado.ativo)
        novo = self.estado.criar_projeto("Teste")     # mesmo nome não traz os vídeos de volta
        self.assertEqual(self.estado.clipes_do_projeto(novo["id"]), [])

    def test_lixo_recusado_nao_apaga(self):
        def nao(p):
            raise OSError("sem Lixo")
        P.para_lixo = nao
        cid, _, bruto, saida = self.pronto()
        r = self.X.clipes(self.estado, self.fila, [cid], True)
        self.assertEqual(len(r["falhas"]), 2)
        self.assertTrue(bruto.exists() and saida.exists())

    def test_pasta_do_projeto_apagada_ainda_deixa_excluir(self):
        """Apagou a pasta do projeto no Finder (HD ligado): o vídeo tem que sair do app, não travar."""
        cid, _, _, _ = self.pronto()
        shutil.rmtree(self.pasta)
        r = self.X.clipes(self.estado, self.fila, [cid], True)
        self.assertEqual(r["excluidos"], 1)
        self.assertIsNone(self.estado.clipe(cid))

    def test_hd_desligado_segura_a_exclusao(self):
        self.assertTrue(self.X._hd_desconectado("/Volumes/HD_QUE_NAO_EXISTE_123/PROJETO") if P.IS_MAC
                        else self.X._hd_desconectado("Q:/PROJETO"))
        self.assertFalse(self.X._hd_desconectado(str(self.base / "apagada")))

    def test_excluir_estabilizando_para_e_nao_entrega(self):
        cid = self.novo()
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "estabilizando"))
        self.X.clipes(self.estado, self.fila, [cid])
        self.assertTrue(esperar(lambda: not self.fila.atuais))
        self.assertEqual(list(self.pasta.glob("*.mp4")), [])
        self.assertEqual(self.fila._erros, 0)

    def test_exporta_na_pasta_escolhida(self):
        fora = self.base / "HD"
        self.assertRaises(ValueError, self.estado.mudar_exportacao, self.proj["id"], str(fora))
        fora.mkdir()
        self.estado.mudar_exportacao(self.proj["id"], str(fora))
        self.assertEqual(Estado(self.base / "estado.json").projeto(self.proj["id"])["exportar"], str(fora))
        cid = self.novo()
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "pronto"))
        self.assertEqual(Path(self.estado.clipe(cid)["saida"]).parent, fora)

    def test_pasta_de_exportacao_desconectada_avisa_antes(self):
        fora = self.base / "HD"
        fora.mkdir()
        self.estado.mudar_exportacao(self.proj["id"], str(fora))
        fora.rmdir()
        cid = self.novo()
        self.assertTrue(esperar(lambda: self.estado.clipe(cid)["estado"] == "erro"))
        self.assertIn("pasta de exportação", self.estado.clipe(cid)["erro"])
        self.assertFalse(fora.exists())


class TesteRegistroDoCartao(BaseExcluir, unittest.TestCase):
    """O que já saiu estabilizado fica anotado mesmo depois de excluir o vídeo ou o projeto."""
    def test_registro_sobrevive_a_excluir_video_e_projeto(self):
        cid = self.novo()
        with self.estado.lock:
            self.estado.clipes[cid]["chaves"] = ["A|1"]
            self.estado.vistos["A|1"] = cid
        self.assertEqual(self.estado.situacao_cartao("A|1"), "no_app")
        self.assertTrue(esperar(lambda: "A|1" in self.estado.feitos))
        self.X.clipes(self.estado, self.fila, [cid], True)
        self.X.projeto(self.estado, self.fila, self.proj["id"], True)
        e = Estado(self.base / "estado.json")
        self.assertEqual(e.situacao_cartao("A|1"), "feito")
        self.assertEqual(e.feitos["A|1"]["projeto"], "Teste")

    def test_situacoes(self):
        cid, *_ = self.pronto()           # "pronto" sem passar pela fila: não conta como estabilizado
        self.X.clipes(self.estado, self.fila, [cid])
        self.assertEqual(self.estado.situacao_cartao("GX010001"), "excluido")
        self.estado.vistos["B|2"] = "migrado-2x"
        self.assertEqual(self.estado.situacao_cartao("B|2"), "feito")
        self.assertEqual(self.estado.situacao_cartao("C|3"), "novo")

    def test_feitos_antigos_entram_no_registro(self):
        cid, *_ = self.pronto()
        self.estado.mudar(cid, assinatura_saida="abc")
        self.assertEqual(Estado(self.base / "estado.json").situacao_cartao("GX010001"), "feito")

    def test_recupera_do_historico_uma_vez(self):
        h = self.base / "h.log"
        h.write_text("2026-12-05 10:54:27  1 vídeo(s) entrando em PRIME.\n2026-12-05 10:58:53  GX1: pronto → GX1_stabilized.mp4\n"
                     "2026-12-05 11:00:00  GX2: pronto → GX2_stabilized.mp4\n", encoding="utf-8")
        self.estado.vistos.update({"GX1.MP4|1": "a", "GX2.MP4|1": "b", "GX2.MP4|2": "c", "GX3.MP4|1": "d"})
        self.assertEqual(self.estado.recuperar_feitos(h), 1)
        self.assertEqual(self.estado.feitos["GX1.MP4|1"]["projeto"], "PRIME")
        self.assertEqual(self.estado.situacao_cartao("GX2.MP4|1"), "excluido")   # dois com o mesmo nome: não chuta
        self.assertEqual(Estado(self.base / "estado.json").recuperar_feitos(h), 0)


class TesteEjetarSozinho(unittest.TestCase):
    """Modo automático: cópia terminada, ou tudo estabilizado direto do cartão, ejeta o cartão. Nunca antes."""
    def setUp(self):
        from nucleo.cartao import Cartoes
        self.base = Path(tempfile.mkdtemp(prefix="gfa3_ejetar_", dir=TMP))
        self.cartao = self.base / "CARTAO"
        pasta = self.cartao / "DCIM" / "100GOPRO"
        pasta.mkdir(parents=True)
        video_teste(pasta / "GX010001.MP4")
        video_teste(pasta / "GX010002.MP4")
        self.vid = str(self.cartao)
        self.estado = Estado(self.base / "estado.json")
        self.estado.ajustar_prefs({"pasta_destino": str(self.base / "saida"), "auto_iniciar": False})
        self.ejetados, self.respostas = [], []
        self._antes = (P.mounted_volumes, P.ejetar, P.e_cartao, P.notify)
        self.avisos = []
        P.mounted_volumes = lambda: {} if self.saiu else {"CARTAO": self.cartao}
        P.ejetar = self._ejeta
        P.e_cartao = lambda v: True
        P.notify = lambda t, m, *a: self.avisos.append(m)
        self.saiu = False
        self.Cartoes = Cartoes

    def tearDown(self):
        self.saiu = True
        P.mounted_volumes, P.ejetar, P.e_cartao, P.notify = self._antes

    def _ejeta(self, vol):
        self.ejetados.append((str(vol), sorted(c["estado"] for c in self.estado.foto()["clipes"])))
        r = self.respostas.pop(0) if self.respostas else (True, "")
        self.saiu = r[0]
        return r

    def liga(self, render=None, **prefs):
        self.estado.ajustar_prefs(prefs)
        self.fila = Fila(self.estado, renderizar=render or RenderFalso(0.6))
        self.car = self.Cartoes(self.estado, self.fila)
        self.assertTrue(esperar(lambda: self.vid in self.car.vistos))

    def test_copiando_ejeta_quando_a_copia_termina(self):
        self.liga(RenderFalso(6), guardar_brutos=True)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.ejetados))
        self.assertNotIn("copiando", self.ejetados[0][1])
        self.assertNotEqual(self.ejetados[0][1], ["pronto", "pronto"])      # não esperou a estabilização
        self.assertEqual(len(list((self.base / "saida").rglob("BRUTOS/*.MP4"))), 2)
        self.assertTrue(esperar(lambda: self.vid not in self.car._a_ejetar))
        self.assertFalse([a for a in self.avisos if "Cópia terminada" in a])   # quem diz "pode tirar" é a ejeção
        self.assertTrue(esperar(lambda: [a for a in self.avisos if "ejetado: pode tirar" in a]))

    def test_direto_so_ejeta_com_todos_prontos(self):
        self.liga(guardar_brutos=False)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.ejetados))
        self.assertEqual(self.ejetados, [(self.vid, ["pronto", "pronto"])])

    def test_desligado_ou_manual_nao_ejeta(self):
        for prefs in ({"ejetar_auto": False}, {"modo": "manual", "ejetar_auto": True}):
            with self.subTest(prefs):
                self.estado.vistos.clear()
                self.liga(guardar_brutos=True, **prefs)
                self.car.importar(self.vid)
                self.assertTrue(esperar(lambda: self.vid not in self.car._a_ejetar))
                self.assertEqual(self.ejetados, [])

    def test_video_com_erro_segura_o_cartao(self):
        def quebra(*a, **k):
            raise RuntimeError("falhou")
        self.liga(quebra, guardar_brutos=False)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.vid not in self.car._a_ejetar))
        self.assertEqual(self.ejetados, [])

    def test_em_uso_tenta_de_novo_e_depois_avisa(self):
        from nucleo import cartao as CT
        antes, CT.TENTATIVAS_EJETAR = CT.TENTATIVAS_EJETAR, 2
        try:
            self.respostas = [(False, "em uso por Fotos"), (False, "em uso por Fotos")]
            self.liga(guardar_brutos=True)
            self.car.importar(self.vid)
            self.assertTrue(esperar(lambda: [a for a in self.avisos if "em uso por Fotos" in a]))
            self.assertEqual(len(self.ejetados), 2)
            time.sleep(2.5)
            self.assertEqual(len(self.ejetados), 2)        # não fica insistindo
            self.car.ejetar(self.vid)                      # o botão tenta de novo
            self.assertTrue(esperar(lambda: len(self.ejetados) == 3))
        finally:
            CT.TENTATIVAS_EJETAR = antes

    def test_botao_nao_ejeta_com_o_cartao_em_uso(self):
        self.liga(RenderFalso(4), guardar_brutos=False, ejetar_auto=False)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.fila.atual))
        with self.assertRaises(ValueError):
            self.car.ejetar(self.vid)
        self.assertEqual(self.ejetados, [])

    def test_disco_com_os_projetos_nunca_e_ejetado(self):
        self.estado.ajustar_prefs({"pasta_destino": str(self.cartao / "PROJETOS")})
        self.liga(guardar_brutos=True)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.vid not in self.car._a_ejetar))
        self.assertEqual(self.ejetados, [])

    def test_hd_de_trabalho_com_dcim_nao_e_cartao(self):
        e_cartao, antes = self._antes[2], P._midia_removivel
        try:
            P._midia_removivel = lambda v: False
            self.assertTrue(e_cartao(self.cartao))
            (self.cartao / "PROJETO CLIENTE").mkdir()
            self.assertFalse(e_cartao(self.cartao))
            P._midia_removivel = lambda v: True
            self.assertTrue(e_cartao(self.cartao))
        finally:
            P._midia_removivel = antes

    def test_video_leve_larga_o_cartao(self):
        from nucleo.visor import Visor
        self.liga(guardar_brutos=False, ejetar_auto=False)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: [c["estado"] for c in self.estado.foto()["clipes"]] == ["pronto"] * 2))
        v = object.__new__(Visor)
        v.estado, v._soltos, v._fila, v._lock, v._acorda = self.estado, set(), [], threading.Lock(), threading.Event()
        cid = self.estado.foto()["clipes"][0]["id"]
        t0 = time.time()
        threading.Timer(0.7, v.soltar, args=(self.vid,)).start()
        self.assertNotEqual(v._rodar_leve(["sleep", "20"], cid), 0)
        self.assertLess(time.time() - t0, 5)
        v.prender(self.vid)                # o cartão voltou: os que ficaram sem vídeo leve entram de novo
        self.assertEqual(len(v._fila), 2)


class TesteEntregarNoCartao(unittest.TestCase):
    """Modo automático com "Copiar os estabilizados para o cartão": vão para a RAIZ do cartão, e só então ele é ejetado."""
    setUp, liga = TesteEjetarSozinho.setUp, TesteEjetarSozinho.liga
    DOIS = ["GX010001_stabilized.mp4", "GX010002_stabilized.mp4"]

    def tearDown(self):
        TesteEjetarSozinho.tearDown(self)

    def _ejeta(self, vol):
        self.na_hora = self.raiz()
        return TesteEjetarSozinho._ejeta(self, vol)

    def raiz(self):
        return sorted(p.name for p in self.cartao.iterdir() if p.is_file())

    def prontos(self):
        return [c["estado"] for c in self.estado.foto()["clipes"]] == ["pronto"] * 2

    def acabou(self):
        return esperar(lambda: self.vid not in self.car._a_ejetar)

    def test_direto_copia_para_a_raiz_e_depois_ejeta(self):
        self.liga(guardar_brutos=False, entregar_no_cartao=True)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.ejetados))
        self.assertEqual(self.na_hora, self.DOIS)                     # já estavam lá quando ejetou, sem sobra de .part
        for c in self.estado.foto()["clipes"]:
            s = Path(c["saida"])
            self.assertEqual(s.read_bytes(), (self.cartao / s.name).read_bytes())
            self.assertTrue(s.exists())                               # é cópia: o do computador continua
            self.assertFalse(c["entregar"])
        self.assertTrue(esperar(lambda: [a for a in self.avisos if "2 vídeo(s) copiado(s) para o cartão" in a and "pode tirar" in a]))
        self.assertFalse([a for a in self.avisos if "Já pode tirar" in a])

    def test_copiando_os_brutos_espera_estabilizar(self):
        self.liga(RenderFalso(1.5), guardar_brutos=True, entregar_no_cartao=True)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.ejetados))
        self.assertEqual(self.ejetados[0][1], ["pronto", "pronto"])
        self.assertEqual(self.na_hora, self.DOIS)
        self.assertTrue([a for a in self.avisos if "Deixe o cartão conectado: no fim eu copio" in a])

    def test_sem_ejetar_so_copia(self):
        self.liga(guardar_brutos=False, entregar_no_cartao=True, ejetar_auto=False)
        self.car.importar(self.vid)
        self.assertTrue(esperar(self.prontos) and self.acabou())
        self.assertEqual((self.raiz(), self.ejetados), (self.DOIS, []))
        self.assertTrue(esperar(lambda: [a for a in self.avisos if "já pode ejetar" in a]))

    def test_desligado_ou_manual_nao_escreve_no_cartao(self):
        for prefs in ({"entregar_no_cartao": False}, {"entregar_no_cartao": True, "modo": "manual"}):
            with self.subTest(prefs):
                self.estado.vistos.clear()
                self.saiu = False
                self.liga(guardar_brutos=False, **prefs)
                self.car.importar(self.vid)
                self.assertTrue(self.acabou())
                self.assertEqual(self.raiz(), [])

    def test_nao_passa_por_cima_de_arquivo_dos_outros(self):
        (self.cartao / self.DOIS[0]).write_bytes(b"outro video")
        self.liga(guardar_brutos=False, entregar_no_cartao=True)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.ejetados))
        self.assertEqual((self.cartao / self.DOIS[0]).read_bytes(), b"outro video")
        self.assertEqual(self.na_hora, [self.DOIS[0], "GX010001_stabilized_2.mp4", self.DOIS[1]])

    def test_refeito_troca_a_versao_que_o_app_tinha_posto(self):
        self.liga(guardar_brutos=False, entregar_no_cartao=True, ejetar_auto=False)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.raiz() == self.DOIS) and self.acabou())
        antes = (self.cartao / self.DOIS[0]).read_bytes()
        outro = video_teste(self.base / "outro.mp4", 1)
        falso = RenderFalso()                                         # outros ajustes: o arquivo sai diferente
        self.fila._render = lambda exe, src, *a, **k: falso(exe, outro, *a, **k)
        self.car.refazer(self.vid)
        self.assertTrue(esperar(lambda: (self.cartao / self.DOIS[0]).read_bytes() != antes) and self.acabou())
        self.assertEqual(self.raiz(), self.DOIS)                      # trocou, não virou _2

    def test_sem_espaco_avisa_e_nao_ejeta(self):
        from nucleo import midia
        antes = midia.shutil.disk_usage
        midia.shutil.disk_usage = lambda p: antes(p)._replace(free=1000) if Path(p) == self.cartao else antes(p)
        try:
            self.liga(guardar_brutos=False, entregar_no_cartao=True)
            self.car.importar(self.vid)
            self.assertTrue(esperar(lambda: [a for a in self.avisos if "não cabe no cartão" in a]))
            self.assertTrue(self.acabou())
        finally:
            midia.shutil.disk_usage = antes
        self.assertEqual((self.raiz(), self.ejetados), ([], []))

    def test_cartao_que_saiu_antes_recebe_quando_volta(self):
        self.liga(RenderFalso(4), guardar_brutos=True, entregar_no_cartao=True)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.car._a_ejetar.get(self.vid, {}).get("marcado")))
        self.saiu = True                                              # tirou para continuar gravando
        self.assertTrue(esperar(lambda: [a for a in self.avisos if "O cartão saiu antes" in a]))
        self.assertTrue(esperar(self.prontos))
        self.assertEqual(self.raiz(), [])
        self.saiu = False
        self.assertTrue(esperar(lambda: self.ejetados))
        self.assertEqual(self.na_hora, self.DOIS)

    def test_com_erro_copia_os_outros_e_o_cartao_fica(self):
        falso = RenderFalso()

        def um_quebra(exe, src, *a, **k):
            if "0002" in str(src):
                raise RuntimeError("falhou")
            return falso(exe, src, *a, **k)
        self.liga(um_quebra, guardar_brutos=False, entregar_no_cartao=True)
        self.car.importar(self.vid)
        self.assertTrue(esperar(lambda: self.raiz()) and self.acabou())
        self.assertEqual((self.raiz(), self.ejetados), (self.DOIS[:1], []))

    def test_disco_com_os_projetos_nao_recebe_nada(self):
        self.estado.ajustar_prefs({"pasta_destino": str(self.cartao / "PROJETOS")})
        self.liga(guardar_brutos=True, entregar_no_cartao=True)
        self.car.importar(self.vid)
        self.assertTrue(self.acabou() and esperar(self.prontos))
        self.assertEqual((self.raiz(), self.ejetados), ([], []))

    def test_cartao_com_estabilizados_na_raiz_continua_cartao(self):
        e_cartao, antes = self._antes[2], P._midia_removivel
        P._midia_removivel = lambda v: False                          # leitor que se apresenta como disco fixo
        try:
            for nome in ("GX019838_stabilized.mp4", "DJI_20261213113307_0001_D_stabilized.mp4", "mdb_h_12.bk",
                         "Get_started_with_GoPro.url"):
                (self.cartao / nome).write_bytes(b"x")
            self.assertTrue(e_cartao(self.cartao))
            (self.cartao / "entrega final.mp4").write_bytes(b"x")
            self.assertFalse(e_cartao(self.cartao))
        finally:
            P._midia_removivel = antes


class TesteContagem(unittest.TestCase):
    def test_contagem_manda_a_hora_e_comeca_sozinho(self):
        from nucleo.cartao import Cartoes
        base = Path(tempfile.mkdtemp(dir=TMP))
        (base / "DCIM" / "100GOPRO").mkdir(parents=True)
        (base / "DCIM" / "100GOPRO" / "GX010001.MP4").write_text("x")
        car = object.__new__(Cartoes)
        car.estado = Estado(base / "estado.json")
        car.fila = Fila(car.estado, renderizar=RenderFalso())
        self.assertEqual(car.estado.prefs["segundos_auto"], 10)
        car.pendentes, car._timers, car._lock, chamou = {}, {}, threading.Lock(), []
        car.importar = chamou.append
        antes, P.notify = P.notify, lambda *a, **k: None
        try:
            for modo, ligou, espera in (("manual", 0, None), ("automatico", 0, 0.3), ("automatico", time.time(), 4.3)):
                car.estado.prefs.update(modo=modo, segundos_auto=0.3)
                car._ligou = ligou
                car._novo(base)
                a = car.pendentes[str(base)]
                if espera is None:
                    self.assertIsNone(a["comeca"])
                else:
                    self.assertAlmostEqual(a["comeca"] - time.time(), espera, delta=0.25)
            self.assertTrue(esperar(lambda: chamou == [str(base)], 3))
            car.segurar(str(base))      # Cancelar: não começa, mas o cartão continua na tela
            self.assertIsNone(car.pendentes[str(base)]["comeca"])
            self.assertNotIn(str(base), car._timers)
        finally:
            P.notify = antes


class TestePermissaoHsp(unittest.TestCase):
    def test_abrir_ajustes_limpa_so_a_entrada_velha_do_app(self):
        from types import SimpleNamespace
        from unittest import mock
        from nucleo import hsp
        for liberado, exe, limpa, abre in ((True, "/Applications/FlowFPV.app/Contents/x", 0, 0),
                                           (False, "/Applications/FlowFPV.app/Contents/x", 1, 1),
                                           (False, "/usr/bin/python3", 0, 1)):
            feitos = []
            with mock.patch.object(hsp, "permissao", lambda: liberado), \
                 mock.patch.object(hsp, "sys", SimpleNamespace(executable=exe)), \
                 mock.patch.object(hsp.ctypes.cdll, "LoadLibrary", side_effect=OSError("teste")), \
                 mock.patch.object(hsp.subprocess, "run", lambda cmd, **k: feitos.append(cmd)):
                hsp.abrir_permissao()
            lim = [c for c in feitos if "tccutil" in c[0]]
            self.assertEqual((len(lim), sum(c[0] == "open" for c in feitos)), (limpa, abre))
            if lim:
                self.assertEqual(lim[0][1:], ["reset", "Accessibility", "com.paroneto.gyroflowauto3"])


class TesteHspDiretoNaFila(unittest.TestCase):
    """O clipe entra direto na fila de exportação do GoPro Player (sem abrir a janela do vídeo)."""

    def rodar(self, adicionar=None, ajustes=None):
        from unittest import mock
        from nucleo import hsp
        casa = Path(tempfile.mkdtemp(dir=TMP))
        destino = casa / "projeto" / "GX01_2026-12-08_03-17-08-588.mp4"
        saida = casa / "projeto" / "GX01_stabilized.abc123.parcial.mp4"
        destino.parent.mkdir(parents=True)
        self.feito = []
        fila = iter(["Pronto", "exportando|0.1", "exportando|0.1", "exportando|0.6", "Concluído"])

        def status(d):
            s = next(fila)
            if s == "Concluído":
                destino.write_bytes(b"x" * 5000)
            return s

        def padrao(src, frente):
            self.feito.append("adicionar")
            return str(destino)

        def janela(src, saida, cancelado=None):
            self.feito.append("janela")
            return str(destino)

        with mock.patch.object(hsp.time, "sleep", lambda s: None), mock.patch.object(hsp, "_checar", lambda: None), \
             mock.patch.object(hsp, "_osa", lambda *a, **k: "com.apple.finder"), \
             mock.patch.object(hsp, "_frente_atual", lambda: "x"), mock.patch.object(hsp, "_devolver_frente", lambda b: None), \
             mock.patch.object(hsp, "_abrir_fila", lambda f: None), \
             mock.patch.object(hsp, "_pasta_saida", lambda p: self.feito.append(("pasta", Path(p)))), \
             mock.patch.object(hsp, "_adicionar", adicionar or padrao), mock.patch.object(hsp, "_pela_janela", janela), \
             mock.patch.object(hsp, "_gravar_ajustes", ajustes or (lambda *a: None)), \
             mock.patch.object(hsp, "_tirar_da_fila", lambda d: self.feito.append(("tirar", d))), \
             mock.patch.object(hsp, "_botao", lambda *a: self.feito.append(a[0])), \
             mock.patch.object(hsp, "_status", status), mock.patch.object(hsp, "ler_info", lambda a: {"duracao": 10.0}):
            hsp._estabilizar(casa / "GX01.MP4", saida, {"proporcao": "original"},
                             {"largura": 5312, "altura": 4648, "fps": 29.97}, 10.0)
        return saida, destino

    def test_entra_pela_fila_e_sai_na_pasta_do_projeto(self):
        saida, destino = self.rodar()
        self.assertEqual(self.feito, [("pasta", saida.parent), "adicionar", "Início"])   # sem abrir a janela do vídeo
        self.assertTrue(saida.exists())
        self.assertFalse(destino.exists())

    def test_se_a_fila_nao_aceitar_cai_no_caminho_antigo(self):
        def falha(src, frente):
            raise RuntimeError("a janela de abrir não está em lista")
        saida, _ = self.rodar(adicionar=falha)
        self.assertIn("janela", self.feito)
        self.assertTrue(saida.exists())

    def test_arquivo_sem_estabilizacao_sai_da_fila(self):
        from nucleo import hsp

        def sem(*a):
            raise hsp.NaoEstabiliza("sem dados de movimento")
        with self.assertRaises(hsp.NaoEstabiliza):
            self.rodar(ajustes=sem)
        self.assertEqual(self.feito[-1][0], "tirar")          # não fica uma linha pronta para o próximo Início
        self.assertNotIn("Início", self.feito)


class TesteFilaDoPlayerPisca(unittest.TestCase):
    """A linha do clipe some da leitura por um instante quando a fila do GoPro Player se redesenha."""

    def rodar(self, leituras, grava=True):
        from types import SimpleNamespace
        from unittest import mock
        from nucleo import hsp
        casa = Path(tempfile.mkdtemp(dir=TMP))
        (casa / "Movies").mkdir()
        temp = casa / "Movies" / "GX01_stabilized_abcdef.mp4"
        saida = casa / "projeto" / "GX01_stabilized.mp4"
        fila = iter(leituras)

        def status(destino):
            s = next(fila)
            if s in ("Concluído", "fim") and grava:
                temp.write_bytes(b"x" * 5000)
            return "fora" if s == "fim" else s

        def gp(corpo, t=90):
            if "exists (first window" in corpo:
                return "true"
            return "Apple, GoPro Player, Arquivo" if "menu bar items" in corpo else "ok"

        with mock.patch.object(hsp.Path, "home", return_value=casa), \
             mock.patch.object(hsp.uuid, "uuid4", lambda: SimpleNamespace(hex="abcdef00")), \
             mock.patch.object(hsp.time, "sleep", lambda s: None), \
             mock.patch.object(hsp.subprocess, "run", lambda *a, **k: None), \
             mock.patch.object(hsp, "_checar", lambda: None), mock.patch.object(hsp, "_gp", gp), \
             mock.patch.object(hsp, "_osa", lambda *a, **k: "com.apple.finder"), \
             mock.patch.object(hsp, "_frente_atual", lambda: "x"), mock.patch.object(hsp, "_devolver_frente", lambda b: None), \
             mock.patch.object(hsp, "_trazer", lambda n: n), mock.patch.object(hsp, "_fechar", lambda n: None), \
             mock.patch.object(hsp, "_menu", lambda: "Desligar a estabilização|true|true|GX01.MP4"), \
             mock.patch.object(hsp, "_gravar_ajustes", lambda *a: None), mock.patch.object(hsp, "_botao", lambda *a: None), \
             mock.patch.object(hsp, "_status", status), mock.patch.object(hsp, "ler_info", lambda a: {"duracao": 10.0}):
            hsp._estabilizar(casa / "GX01.MP4", saida, {"proporcao": "original"}, {"largura": 5312, "altura": 4648, "fps": 29.97}, 10.0)
        return saida, temp

    def test_piscada_ao_terminar_nao_derruba(self):
        inicio = ["Pronto", "exportando|0.1", "exportando|0.1"]
        saida, temp = self.rodar(inicio + ["exportando|0.5", "fora", "fora", "exportando|0.9", "fora", "Concluído"])
        self.assertTrue(saida.exists())
        self.assertFalse(temp.exists())

    def test_linha_saiu_da_fila_mas_o_video_esta_inteiro(self):
        inicio = ["Pronto", "exportando|0.1", "exportando|0.1"]
        saida, _ = self.rodar(inicio + ["exportando|0.9"] + ["fora"] * 7 + ["fim"])
        self.assertTrue(saida.exists())

    def test_linha_saiu_da_fila_sem_video_da_erro_claro(self):
        inicio = ["Pronto", "exportando|0.1", "exportando|0.1"]
        with self.assertRaisesRegex(RuntimeError, "saiu da fila"):
            self.rodar(inicio + ["exportando|0.2"] + ["fora"] * 8, grava=False)

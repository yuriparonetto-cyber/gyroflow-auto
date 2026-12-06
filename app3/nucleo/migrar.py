"""Primeira vez na 3.0: traz da 2.x a pasta de destino, os ajustes, os projetos (eventos) e o registro
do que já foi estabilizado (para o cartão não ser importado de novo)."""
import json
import time
import uuid
from pathlib import Path

from . import plataforma as P
from .base import DADOS, gravar_json, ler_json, log


def precisa():
    return not (DADOS / "estado.json").exists() and (P.APP_DIR / "config.json").exists()


def migrar(app_dir=None, destino=None):
    app_dir = Path(app_dir or P.APP_DIR)
    destino = Path(destino or DADOS / "estado.json")
    c = ler_json(app_dir / "config.json", {})
    reg = ler_json(app_dir / "estabilizados.json", {})
    base = Path(c.get("pasta_destino") or P.saida_dir())
    prefs = {
        "pasta_destino": str(base),
        "gyroflow": c.get("gyroflow_path") or "",
        "guardar_brutos": bool(c.get("guardar_brutos", True)),
        "codec": c.get("codec") or "H.265/HEVC",
        "interpolacao": c.get("interpolacao") or "Lanczos4",
        "audio": bool(c.get("audio", True)),
        "gpu": c.get("dispositivo_gpu"),
        "horas_novo_projeto": c.get("horas_novo_evento", 10),
        "sufixo": c.get("sufixo") or "_stabilized",
        "sufixo_cor": c.get("sufixo_cor") or "_COR",
    }
    estab = {
        "uniformidade": int(c.get("suavidade_pct", 60)), "velocidade_corte": int(c.get("corte_vel", 50)),
        "corte_estatico": bool(c.get("corte_estatico", False)), "correcao_lente": int(c.get("correcao_lente", 100)),
        "horizonte": bool(c.get("horizonte", False)), "proporcao": c.get("proporcao") or "original",
    }
    cor = dict(c.get("cor_params") or {})
    cor["ativa"] = bool(c.get("cor_ativa", False))
    padrao = {"estab": estab, "cor": cor, "corte": {"auto": bool(c.get("cortar_parado", True))}}
    projetos, ativo = [], None
    vistos_pastas = set()
    eventos = list(c.get("eventos") or [])
    if c.get("evento_fixo"):
        eventos.append(c["evento_fixo"])
    for e in eventos:
        nome = (e.get("nome") or "").strip()
        if not nome:
            continue
        pasta = Path(e.get("pasta") or base / nome)
        if not pasta.exists() or str(pasta) in vistos_pastas:
            continue
        vistos_pastas.add(str(pasta))
        p = {"id": uuid.uuid4().hex[:10], "nome": nome, "pasta": str(pasta), "criado": pasta.stat().st_mtime}
        projetos.append(p)
        fixo = (c.get("evento_fixo") or {}).get("pasta")
        if (fixo and Path(fixo) == pasta) or (not fixo and nome == c.get("ultimo_evento")):
            ativo = p["id"]
    # pastas dos vídeos já feitos (a pasta de destino mudou ao longo do tempo: Mesa, Filmes, Downloads…)
    for item in reg.values():
        saida = isinstance(item, dict) and item.get("saida")
        if not saida:
            continue
        pasta = Path(saida).parent
        if pasta.name.upper() == "BRUTOS":
            pasta = pasta.parent
        if not pasta.exists() or str(pasta) in vistos_pastas:
            continue
        vistos_pastas.add(str(pasta))
        projetos.append({"id": uuid.uuid4().hex[:10], "nome": pasta.name, "pasta": str(pasta),
                         "criado": pasta.stat().st_mtime})
    if not ativo and projetos:
        ativo = max(projetos, key=lambda p: p["criado"])["id"]
    vistos = {k: "migrado-2x" for k in reg}
    gravar_json(destino, {"versao": 3, "prefs": prefs, "padrao": padrao, "ativo": ativo, "projetos": projetos,
                          "vistos": vistos, "migrado": time.time()})
    log(f"Trouxe da versão 2: {len(projetos)} projeto(s), {len(vistos)} vídeo(s) já feitos, ajustes e pasta de destino.")
    return {"projetos": len(projetos), "vistos": len(vistos)}

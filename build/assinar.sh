#!/bin/bash
# Assina os instaladores de uma versão, para o app se atualizar sozinho: gera FlowFPV-<versão>-atualizacao.json, que vai
# junto na publicação do GitHub. Sem este arquivo o app avisa da versão nova, mas manda baixar pelo navegador.
# uso: build/assinar.sh 3.6.7 pasta_com_os_instaladores
set -euo pipefail
VER="${1:?versão}"; PASTA="$(cd "${2:?pasta}" && pwd)"
ASS="${FLOWFPV_ASSINATURA:-$HOME/Library/Application Support/FlowFPV-assinatura}"
SAIDA="$PASTA/FlowFPV-$VER-atualizacao.json"
W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
python3 - "$VER" "$PASTA" "$W/dados" <<'PY'
import hashlib, json, sys
from pathlib import Path
ver, pasta, saida = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
arqs = sorted(p for p in pasta.iterdir() if p.name.startswith((f"FlowFPV-{ver}-", f"FlowFPV-Teste-{ver}-")) and p.suffix in (".dmg", ".exe"))
assert arqs, "nenhum instalador desta versão na pasta"
d = {"versao": ver, "arquivos": {p.name: {"sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "tam": p.stat().st_size} for p in arqs}}
saida.write_text(json.dumps(d, sort_keys=True), encoding="utf-8")
PY
# a chave sai do chaveiro de arquivo direto para o openssl: nunca é escrita em disco nem mostrada
/usr/bin/openssl dgst -sha256 -sign <(/usr/bin/openssl pkcs12 -in "$ASS/assinatura.p12" -passin "file:$ASS/senha" -nodes -nocerts 2>/dev/null) \
  -out "$W/sig" "$W/dados"
/usr/bin/openssl dgst -sha256 -verify <(/usr/bin/openssl x509 -in "$ASS/certificado.pem" -noout -pubkey) -signature "$W/sig" "$W/dados" >/dev/null
python3 - "$W/dados" "$W/sig" "$SAIDA" <<'PY'
import base64, json, sys
from pathlib import Path
dados, sig, saida = map(Path, sys.argv[1:])
saida.write_text(json.dumps({"dados": dados.read_text(encoding="utf-8"), "assinatura": base64.b64encode(sig.read_bytes()).decode()}, indent=1), encoding="utf-8")
print("✅", saida, *json.loads(dados.read_text())["arquivos"])
PY

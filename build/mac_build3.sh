#!/bin/bash
# Gera o "FlowFPV.app" (antes "Gyroflow Auto") 3.x (Python + pywebview + interface + ffmpeg + mp4_merge + corgpu) e o .dmg.
# uso: build/mac_build3.sh arm64|x86_64 [pasta_de_saida] [nome_do_app]
set -euo pipefail
ARCH="${1:?arm64 ou x86_64}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(mkdir -p "${2:-$HERE/dist}" && cd "${2:-$HERE/dist}" && pwd)"
NOMEAPP="${3:-FlowFPV}"
# TESTE=1: "FlowFPV Teste", outro identificador e pasta de dados própria (abre junto com o normal, não mexe nele)
IDENT="com.paroneto.gyroflowauto3"
if [ -n "${TESTE:-}" ]; then NOMEAPP="FlowFPV Teste"; IDENT="com.paroneto.gyroflowauto3.teste"; fi
SRC="$HERE/app3"
VER="$(sed -n 's/^VERSAO = "\(.*\)"/\1/p' "$SRC/nucleo/servidor.py")"
PBS_TAG="20261110"; PBS_PY="3.12.16"
case "$ARCH" in
  arm64)  PBS_ARCH="aarch64-apple-darwin"; FF_ARCH="arm64"; MERGE="mp4_merge-mac-arm64"; NOME="AppleSilicon" ;;
  x86_64) PBS_ARCH="x86_64-apple-darwin";  FF_ARCH="amd64"; MERGE="mp4_merge-mac64";     NOME="Intel" ;;
  *) echo "arquitetura inválida: $ARCH"; exit 1 ;;
esac
UV="$(command -v uv || echo "$HOME/Library/Application Support/GyroflowAuto/bin/uv")"

W="$(mktemp -d)"; trap 'rm -rf "$W"' EXIT
APPB="$W/$NOMEAPP.app"; C="$APPB/Contents"
mkdir -p "$C/MacOS" "$C/Resources/bin"

echo "• interface"
( cd "$SRC/interface" && npm ci --silent >/dev/null 2>&1 || npm install --silent >/dev/null; npm run build --silent >/dev/null )

echo "• Python $PBS_PY ($ARCH)"
curl -fsSL "https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG/cpython-$PBS_PY+$PBS_TAG-$PBS_ARCH-install_only.tar.gz" \
  | tar -xz -C "$C/Resources"
L="$C/Resources/python/lib/python3.12"
# o executável principal do .app: liga o Python embutido (o macOS mostra o nome do app, não "python3.12")
clang -arch "$ARCH" -mmacosx-version-min=12.0 -O2 -I "$C/Resources/python/include/python3.12" "$HERE/build/lancador.c" \
  -L "$C/Resources/python/lib" -lpython3.12 -Wl,-rpath,@executable_path/../Resources/python/lib -o "$C/MacOS/FlowFPV"
rm -rf "$L/test" "$L/idlelib" "$L/ensurepip" "$L/lib2to3" "$L/pydoc_data" "$L/turtledemo" \
       "$L/site-packages/pip"* "$C/Resources/python/include" "$C/Resources/python/share"
echo "• pywebview"
"$UV" pip install --quiet --target "$L/site-packages" --python-platform "$PBS_ARCH" --python-version 3.12 \
  --only-binary pyobjc-core,pyobjc-framework-cocoa,pyobjc-framework-webkit,pyobjc-framework-quartz,pyobjc-framework-security,pyobjc-framework-uniformtypeidentifiers \
  "pywebview==6.2.1"
# motor FlowFPV (caminho e zoom calculados em numpy)
"$UV" pip install --quiet --target "$L/site-packages" --python-platform "$PBS_ARCH" --python-version 3.12 --only-binary numpy "numpy==2.5.5"
"$C/Resources/python/bin/python3.12" -c "import webview.dom" 2>/dev/null || [ "$ARCH" != "$(uname -m)" ] || { echo "pywebview errado"; exit 1; }
find "$C/Resources/python" -name "__pycache__" -type d -prune -exec rm -rf {} +

echo "• ffmpeg / ffprobe / mp4_merge / corgpu / estabgpu"
for t in ffmpeg ffprobe; do
  curl -fsSL "https://ffmpeg.martin-riedl.de/redirect/latest/macos/$FF_ARCH/release/$t.zip" -o "$W/$t.zip"
  unzip -o -q "$W/$t.zip" -d "$C/Resources/bin"
done
curl -fsSL "https://github.com/gyroflow/mp4-merge/releases/download/v0.1.11/$MERGE" -o "$C/Resources/bin/mp4_merge"
# Intel: as bibliotecas de compatibilidade do Swift para macOS 12 só vêm para arm64 nas Command Line Tools
SWMIN=12; [ "$ARCH" = x86_64 ] && SWMIN=13
swiftc -O -target "$ARCH-apple-macos$SWMIN" "$HERE/build/corgpu.swift" -o "$C/Resources/bin/corgpu"
swiftc -O -target "$ARCH-apple-macos$SWMIN" "$HERE/build/estabgpu.swift" -o "$C/Resources/bin/estabgpu"   # motor FlowFPV
chmod +x "$C/Resources/bin/"*

echo "• app $VER"
mkdir -p "$C/Resources/app3/interface"
cp "$SRC/app.py" "$SRC/janela.py" "$C/Resources/app3/"
rsync -a --exclude __pycache__ "$SRC/nucleo" "$C/Resources/app3/"
rsync -a "$SRC/interface/dist" "$C/Resources/app3/interface/"
cp "$HERE/arquivos/icone.icns" "$C/Resources/AppIcon.icns"
# TESTE_ORIGEM: endereço de onde a cópia de teste se atualiza (nucleo/atualizar.py); sem ele, ela nunca procura versão nova
if [ -n "${TESTE:-}" ]; then echo "${TESTE_ORIGEM:-cópia de teste}" > "$C/Resources/app3/TESTE"; fi

cat > "$C/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>$NOMEAPP</string>
  <key>CFBundleDisplayName</key><string>$NOMEAPP</string>
  <key>CFBundleIdentifier</key><string>$IDENT</string>
  <key>CFBundleExecutable</key><string>FlowFPV</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VER</string>
  <key>CFBundleVersion</key><string>$VER</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppleEventsUsageDescription</key><string>Para comandar o GoPro Player quando você escolhe o motor HyperSmooth Pro.</string>
  <key>NSRemovableVolumesUsageDescription</key><string>Para ler os vídeos do cartão de memória.</string>
  <key>NSDesktopFolderUsageDescription</key><string>Para salvar os vídeos estabilizados, se você escolher a Mesa.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Para salvar os vídeos estabilizados, se você escolher Documentos.</string>
  <key>NSDownloadsFolderUsageDescription</key><string>Para salvar ou abrir vídeos em Downloads.</string>
</dict></plist>
PL

# Assinatura fixa (certificado próprio, fora do repositório): com a mesma em todas as versões, o macOS reconhece o
# FlowFPV depois de atualizar e mantém a permissão de Acessibilidade. Sem ela, cada versão vira outro programa.
xattr -cr "$APPB"
ASS="${FLOWFPV_ASSINATURA:-$HOME/Library/Application Support/FlowFPV-assinatura}"
if [ -f "$ASS/flowfpv.keychain-db" ]; then
  echo "• assinatura fixa"
  security unlock-keychain -p "$(cat "$ASS/senha")" "$ASS/flowfpv.keychain-db"
  DIGITAL="$(openssl x509 -in "$ASS/certificado.pem" -noout -fingerprint -sha1 | sed 's/.*=//;s/://g')"
  codesign --force --deep --timestamp=none --keychain "$ASS/flowfpv.keychain-db" --sign "$DIGITAL" "$APPB"
elif [ -n "${ADHOC:-}" ]; then
  echo "• assinatura local (ad-hoc): só para teste"
  codesign --force --deep --sign - "$APPB"
else
  echo "Falta a assinatura fixa em $ASS. Para um teste sem ela: ADHOC=1"; exit 1
fi
codesign --verify --deep --strict "$APPB"

if [ -n "${SO_APP:-}" ]; then   # só o .app (para instalar e testar)
  rm -rf "$OUT/$NOMEAPP.app"; cp -R "$APPB" "$OUT/"; echo "✅ $OUT/$NOMEAPP.app"; exit 0
fi
echo "• .dmg"
D="$W/dmg"; mkdir -p "$D"; cp -R "$APPB" "$D/"; ln -s /Applications "$D/Aplicativos"
DMG="$OUT/FlowFPV${TESTE:+-Teste}-$VER-Mac-$NOME.dmg"; rm -f "$DMG"
hdiutil create -quiet -volname "$NOMEAPP" -srcfolder "$D" -fs HFS+ -format UDZO -imagekey zlib-level=9 "$DMG"
echo "✅ $DMG ($(du -h "$DMG" | cut -f1))"

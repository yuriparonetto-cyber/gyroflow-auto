#!/bin/bash
# Gera o "Gyroflow Auto.app" completo (Python + ffmpeg + mp4_merge dentro) e o .dmg.
# uso: build/mac_build.sh arm64|x86_64 [pasta_de_saida]
set -euo pipefail
ARCH="${1:?arm64 ou x86_64}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"          # raiz do pacote (tem arquivos/)
OUT="$(mkdir -p "${2:-$HERE/dist}" && cd "${2:-$HERE/dist}" && pwd)"
SRC="$HERE/arquivos"
VER="$(tr -d '[:space:]' < "$SRC/versao.txt")"
PBS_TAG="20261110"
PBS_PY="3.12.16"
case "$ARCH" in
  arm64)  PBS_ARCH="aarch64-apple-darwin"; FF_ARCH="arm64"; MERGE="mp4_merge-mac-arm64"; NOME="AppleSilicon" ;;
  x86_64) PBS_ARCH="x86_64-apple-darwin";  FF_ARCH="amd64"; MERGE="mp4_merge-mac64";     NOME="Intel" ;;
  *) echo "arquitetura inválida: $ARCH"; exit 1 ;;
esac

W="$(mktemp -d)"
trap 'rm -rf "$W"' EXIT
APPB="$W/Gyroflow Auto.app"
C="$APPB/Contents"
mkdir -p "$C/MacOS" "$C/Resources/app/luts" "$C/Resources/bin"

echo "• Python $PBS_PY ($ARCH)"
curl -fsSL "https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG/cpython-$PBS_PY+$PBS_TAG-$PBS_ARCH-install_only.tar.gz" \
  | tar -xz -C "$C/Resources"          # cria Resources/python
L="$C/Resources/python/lib/python3.12"
rm -rf "$L/test" "$L/idlelib" "$L/ensurepip" "$L/lib2to3" "$L/pydoc_data" "$L/turtledemo" \
       "$L/site-packages/pip"* "$C/Resources/python/include" "$C/Resources/python/share"
find "$C/Resources/python" -name "__pycache__" -type d -prune -exec rm -rf {} +

echo "• ffmpeg / ffprobe ($FF_ARCH)"
for t in ffmpeg ffprobe; do
  curl -fsSL "https://ffmpeg.martin-riedl.de/redirect/latest/macos/$FF_ARCH/release/$t.zip" -o "$W/$t.zip"
  unzip -o -q "$W/$t.zip" -d "$C/Resources/bin"
done
echo "• mp4_merge"
curl -fsSL "https://github.com/gyroflow/mp4-merge/releases/download/v0.1.11/$MERGE" -o "$C/Resources/bin/mp4_merge"
echo "• corgpu (cor na placa de vídeo)"
swiftc -O -target "$ARCH-apple-macos12" "$HERE/build/corgpu.swift" -o "$C/Resources/bin/corgpu"
chmod +x "$C/Resources/bin/"*

echo "• código do app ($VER)"
cp "$SRC"/*.py "$SRC"/painel.pyw "$SRC"/versao.txt "$SRC"/icone.png "$SRC"/icone.icns "$C/Resources/app/"
cp "$SRC"/luts/*.cube "$C/Resources/app/luts/"
mkdir -p "$C/Resources/app/tkdnd" && cp -R "$SRC/tkdnd/mac-$ARCH" "$C/Resources/app/tkdnd/"   # arrastar e soltar
cp "$SRC/icone.icns" "$C/Resources/AppIcon.icns"
# o Dock mostra "Gyroflow Auto" porque o Python roda de dentro de Contents/MacOS
ln -s ../Resources/python/bin/python3.12 "$C/MacOS/python3"

cat > "$C/MacOS/GyroflowAuto" <<'SH'
#!/bin/bash
# Abre o painel. Na 1ª vez (ou quando este app é mais novo) instala o código em
# ~/Library/Application Support/GyroflowAuto — é lá que o botão "Atualizar" grava as versões novas.
M="$(cd "$(dirname "$0")" && pwd)"
R="$(cd "$M/../Resources" && pwd)"
B="$(cd "$M/../.." && pwd)"
PY="$M/python3"
APP="$HOME/Library/Application Support/GyroflowAuto"
mkdir -p "$APP/bin" "$APP/luts"
if "$PY" - "$R/app/versao.txt" "$APP/versao.txt" "$APP/painel.pyw" <<'PYV'
import re, sys, os
v = lambda f: tuple(int(x) for x in re.findall(r"\d+", open(f).read())) if os.path.exists(f) else (0,)
sys.exit(0 if (not os.path.exists(sys.argv[3]) or v(sys.argv[1]) > v(sys.argv[2])) else 1)
PYV
then
  cp -f "$R/app/"*.py "$R/app/painel.pyw" "$R/app/versao.txt" "$R/app/icone.png" "$R/app/icone.icns" "$APP/"
  cp -f "$R/app/luts/"*.cube "$APP/luts/"
  mkdir -p "$APP/tkdnd" && cp -R "$R/app/tkdnd/"* "$APP/tkdnd/" 2>/dev/null
fi
for t in ffmpeg ffprobe mp4_merge corgpu; do [ -e "$R/bin/$t" ] && ln -sfn "$R/bin/$t" "$APP/bin/$t"; done
export GFA_BUNDLE="$B"
cd "$APP"
exec "$PY" -u "$APP/painel.pyw" 2>>"$HOME/Library/Logs/GyroflowAuto.err"
SH
chmod +x "$C/MacOS/GyroflowAuto"

cat > "$C/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Gyroflow Auto</string>
  <key>CFBundleDisplayName</key><string>Gyroflow Auto</string>
  <key>CFBundleIdentifier</key><string>com.paroneto.gyroflowauto</string>
  <key>CFBundleExecutable</key><string>GyroflowAuto</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VER</string>
  <key>CFBundleVersion</key><string>$VER</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>CFBundleDocumentTypes</key><array><dict>
    <key>CFBundleTypeName</key><string>Vídeo ou pasta</string>
    <key>CFBundleTypeRole</key><string>Viewer</string>
    <key>LSHandlerRank</key><string>Alternate</string>
    <key>LSItemContentTypes</key><array><string>public.movie</string><string>public.mpeg-4</string><string>public.folder</string></array>
  </dict></array>
  <key>NSRemovableVolumesUsageDescription</key><string>Para ler os vídeos do cartão de memória.</string>
  <key>NSDesktopFolderUsageDescription</key><string>Para salvar os vídeos estabilizados, se você escolher a Mesa.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Para salvar os vídeos estabilizados, se você escolher Documentos.</string>
  <key>NSDownloadsFolderUsageDescription</key><string>Para achar o Gyroflow, se ele estiver em Downloads.</string>
</dict></plist>
PL

echo "• assinatura local (ad-hoc)"
xattr -cr "$APPB"
codesign --force --deep --sign - "$APPB" >/dev/null 2>&1 || codesign --force --deep --sign - "$APPB"

echo "• .dmg"
D="$W/dmg"; mkdir -p "$D"
cp -R "$APPB" "$D/"
ln -s /Applications "$D/Aplicativos"
cat > "$D/LEIA ANTES DE ABRIR.txt" <<'TX'
GYROFLOW AUTO — by Paroneto

1. Arraste "Gyroflow Auto" para a pasta Aplicativos.
2. Abra o Gyroflow Auto em Aplicativos.
3. Na primeira vez o Mac avisa que não conseguiu verificar o app
   (ele não é da App Store). Para liberar:
     Ajustes do Sistema > Privacidade e Segurança > role até o fim >
     "Gyroflow Auto foi bloqueado…" > "Abrir Mesmo Assim" > digite a senha.
   Só precisa fazer isso uma vez.
4. Aceite quando ele pedir acesso a volumes removíveis (para ler o cartão).

Precisa ter o Gyroflow instalado (gyroflow.xyz ou App Store).
Atualizações: aparecem no próprio app ("Nova versão disponível").
TX
DMG="$OUT/GyroflowAuto-$VER-Mac-$NOME.dmg"
rm -f "$DMG"
hdiutil create -quiet -volname "Gyroflow Auto" -srcfolder "$D" -fs HFS+ -format UDZO -imagekey zlib-level=9 "$DMG"
echo "✅ $DMG ($(du -h "$DMG" | cut -f1))"

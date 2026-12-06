#!/bin/bash
# Gera o "Gyroflow Auto.app" 3.x (Python + pywebview + interface + ffmpeg + mp4_merge + corgpu) e o .dmg.
# uso: build/mac_build3.sh arm64|x86_64 [pasta_de_saida] [nome_do_app]
set -euo pipefail
ARCH="${1:?arm64 ou x86_64}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(mkdir -p "${2:-$HERE/dist}" && cd "${2:-$HERE/dist}" && pwd)"
NOMEAPP="${3:-Gyroflow Auto}"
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
rm -rf "$L/test" "$L/idlelib" "$L/ensurepip" "$L/lib2to3" "$L/pydoc_data" "$L/turtledemo" \
       "$L/site-packages/pip"* "$C/Resources/python/include" "$C/Resources/python/share"
echo "• pywebview"
"$UV" pip install --quiet --target "$L/site-packages" --python-platform "$PBS_ARCH" --python-version 3.12 \
  --only-binary pyobjc-core,pyobjc-framework-cocoa,pyobjc-framework-webkit,pyobjc-framework-quartz,pyobjc-framework-security,pyobjc-framework-uniformtypeidentifiers \
  "pywebview==6.2.1"
"$C/Resources/python/bin/python3.12" -c "import webview.dom" 2>/dev/null || [ "$ARCH" != "$(uname -m)" ] || { echo "pywebview errado"; exit 1; }
find "$C/Resources/python" -name "__pycache__" -type d -prune -exec rm -rf {} +

echo "• ffmpeg / ffprobe / mp4_merge / corgpu"
for t in ffmpeg ffprobe; do
  curl -fsSL "https://ffmpeg.martin-riedl.de/redirect/latest/macos/$FF_ARCH/release/$t.zip" -o "$W/$t.zip"
  unzip -o -q "$W/$t.zip" -d "$C/Resources/bin"
done
curl -fsSL "https://github.com/gyroflow/mp4-merge/releases/download/v0.1.11/$MERGE" -o "$C/Resources/bin/mp4_merge"
# Intel: as bibliotecas de compatibilidade do Swift para macOS 12 só vêm para arm64 nas Command Line Tools
SWMIN=12; [ "$ARCH" = x86_64 ] && SWMIN=13
swiftc -O -target "$ARCH-apple-macos$SWMIN" "$HERE/build/corgpu.swift" -o "$C/Resources/bin/corgpu"
chmod +x "$C/Resources/bin/"*

echo "• app $VER"
mkdir -p "$C/Resources/app3/interface"
cp "$SRC/app.py" "$SRC/janela.py" "$C/Resources/app3/"
rsync -a --exclude __pycache__ "$SRC/nucleo" "$C/Resources/app3/"
rsync -a "$SRC/interface/dist" "$C/Resources/app3/interface/"
cp "$HERE/arquivos/icone.icns" "$C/Resources/AppIcon.icns"
ln -s ../Resources/python/bin/python3.12 "$C/MacOS/python3"   # o Dock mostra o nome do app

cat > "$C/MacOS/GyroflowAuto" <<'SH'
#!/bin/bash
M="$(cd "$(dirname "$0")" && pwd)"; R="$(cd "$M/../Resources" && pwd)"
APP="$HOME/Library/Application Support/GyroflowAuto"
mkdir -p "$APP/bin"
for t in ffmpeg ffprobe mp4_merge corgpu; do [ -e "$R/bin/$t" ] && ln -sfn "$R/bin/$t" "$APP/bin/$t"; done
mkdir -p "$HOME/Library/Logs"
exec "$M/python3" -u "$R/app3/app.py" 2>>"$HOME/Library/Logs/GyroflowAuto3.err"
SH
chmod +x "$C/MacOS/GyroflowAuto"

cat > "$C/Info.plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>$NOMEAPP</string>
  <key>CFBundleDisplayName</key><string>$NOMEAPP</string>
  <key>CFBundleIdentifier</key><string>com.paroneto.gyroflowauto3</string>
  <key>CFBundleExecutable</key><string>GyroflowAuto</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VER</string>
  <key>CFBundleVersion</key><string>$VER</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSRemovableVolumesUsageDescription</key><string>Para ler os vídeos do cartão de memória.</string>
  <key>NSDesktopFolderUsageDescription</key><string>Para salvar os vídeos estabilizados, se você escolher a Mesa.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Para salvar os vídeos estabilizados, se você escolher Documentos.</string>
  <key>NSDownloadsFolderUsageDescription</key><string>Para salvar ou abrir vídeos em Downloads.</string>
</dict></plist>
PL

echo "• assinatura local (ad-hoc)"
xattr -cr "$APPB"
codesign --force --deep --sign - "$APPB" >/dev/null 2>&1 || codesign --force --deep --sign - "$APPB"

if [ -n "${SO_APP:-}" ]; then   # só o .app (para instalar e testar)
  rm -rf "$OUT/$NOMEAPP.app"; cp -R "$APPB" "$OUT/"; echo "✅ $OUT/$NOMEAPP.app"; exit 0
fi
echo "• .dmg"
D="$W/dmg"; mkdir -p "$D"; cp -R "$APPB" "$D/"; ln -s /Applications "$D/Aplicativos"
DMG="$OUT/GyroflowAuto-$VER-Mac-$NOME.dmg"; rm -f "$DMG"
hdiutil create -quiet -volname "Gyroflow Auto" -srcfolder "$D" -fs HFS+ -format UDZO -imagekey zlib-level=9 "$DMG"
echo "✅ $DMG ($(du -h "$DMG" | cut -f1))"

#!/bin/bash
# Monta o Compressor EBAC.app (Apple Silicon + Intel) e o instalador .dmg.
#
#   scripts/build.sh                  # gera build/Compressor EBAC.app e dist/Compressor-EBAC-<versão>.dmg
#   ENGINE_SRC=<pasta> scripts/build.sh   # copia o motor de outra pasta antes (ex.: public/compressor do Programs)
set -euo pipefail
cd "$(dirname "$0")/.."

NOME="Compressor EBAC"
ID="br.com.ebacbusiness.compressor.app"
VERSAO="$(cat VERSION)"
APP="build/$NOME.app"
DMG="dist/Compressor-EBAC-$VERSAO.dmg"
MIN_MACOS="13.0"

if [ -n "${ENGINE_SRC:-}" ]; then
  echo "Copiando o motor de $ENGINE_SRC"
  cp "$ENGINE_SRC"/{motor.py,comprime_video.py,app.html} engine/
fi
for f in motor.py comprime_video.py app.html; do [ -f "engine/$f" ] || { echo "falta engine/$f"; exit 1; }; done

rm -rf build dist
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/engine" build/obj dist

echo "1/5  Compilando (arm64 e x86_64)"
for arch in arm64 x86_64; do
  xcrun swiftc -O -target "$arch-apple-macos$MIN_MACOS" -framework AppKit -framework WebKit \
    Sources/main.swift -o "build/obj/app-$arch"
done
lipo -create build/obj/app-arm64 build/obj/app-x86_64 -output "$APP/Contents/MacOS/Compressor EBAC"

echo "2/5  Ícone"
swift scripts/icon.swift build/obj/icon-1024.png >/dev/null
ICONSET=build/obj/AppIcon.iconset
mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z $s $s build/obj/icon-1024.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) build/obj/icon-1024.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"

echo "3/5  Motor, ferramentas embutidas e Info.plist"
cp engine/{motor.py,comprime_video.py,app.html} "$APP/Contents/Resources/engine/"
# ffmpeg, Python, yt-dlp e deno dentro do app (Apple Silicon), para não depender de Homebrew nem de Terminal
python3 scripts/bundle_deps.py build/deps
ditto build/deps "$APP/Contents/Resources/deps"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$NOME</string>
  <key>CFBundleDisplayName</key><string>$NOME</string>
  <key>CFBundleIdentifier</key><string>$ID</string>
  <key>CFBundleExecutable</key><string>Compressor EBAC</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSAO</string>
  <key>CFBundleVersion</key><string>$VERSAO</string>
  <key>CFBundleDevelopmentRegion</key><string>pt-BR</string>
  <key>CFBundleLocalizations</key><array><string>pt-BR</string><string>es-MX</string><string>en</string></array>
  <key>LSMinimumSystemVersion</key><string>$MIN_MACOS</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.video</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSHumanReadableCopyright</key><string>EBAC</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict>
</plist>
PLIST
plutil -lint "$APP/Contents/Info.plist" >/dev/null

echo "4/5  Assinando (assinatura local)"
codesign --force --deep --sign - --timestamp=none "$APP"
codesign --verify --deep --strict "$APP"

echo "5/5  Criando o $DMG"
STAGE=build/dmg
mkdir -p "$STAGE"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Aplicativos"
hdiutil create -volname "$NOME" -srcfolder "$STAGE" -ov -format UDZO -fs HFS+ "$DMG" >/dev/null
hdiutil verify "$DMG" >/dev/null

echo "     Instalador .pkg"
PKGROOT=build/pkgroot
rm -rf "$PKGROOT" && mkdir -p "$PKGROOT"
ditto --norsrc --noextattr "$APP" "$PKGROOT/$NOME.app"
chmod -R u+w "$PKGROOT"
xattr -cr "$PKGROOT"
codesign --verify --deep --strict "$PKGROOT/$NOME.app"
export COPYFILE_DISABLE=1  # sem arquivos ._ no pacote
pkgbuild --analyze --root "$PKGROOT" build/obj/component.plist >/dev/null
# instala sempre em /Applications (não "segue" uma cópia antiga do app em outro lugar)
plutil -replace 0.BundleIsRelocatable -bool NO build/obj/component.plist
pkgbuild --root "$PKGROOT" --component-plist build/obj/component.plist --install-location /Applications \
  --identifier "$ID" --version "$VERSAO" --scripts installer/scripts build/obj/CompressorEBAC-app.pkg >/dev/null
sed "s/__VERSAO__/$VERSAO/" installer/distribution.xml > build/obj/distribution.xml
productbuild --distribution build/obj/distribution.xml --resources installer/resources --package-path build/obj \
  "dist/Instalar-Compressor-EBAC-$VERSAO.pkg" >/dev/null

echo "     Pacote para o instalador pelo Terminal"
ditto -c -k --keepParent "$APP" "dist/Compressor-EBAC.zip"
( cd dist && shasum -a 256 Compressor-EBAC.zip > Compressor-EBAC.zip.sha256 )
cp scripts/instalar-app.sh dist/instalar-app.sh
chmod +x dist/instalar-app.sh

echo
echo "Pronto:"
echo "  app: $APP"
echo "  dmg: $DMG ($(du -h "$DMG" | cut -f1))"
echo "  pkg: dist/Instalar-Compressor-EBAC-$VERSAO.pkg ($(du -h "dist/Instalar-Compressor-EBAC-$VERSAO.pkg" | cut -f1))"
echo "  Terminal: dist/instalar-app.sh + dist/Compressor-EBAC.zip (+ .sha256), publicar os três juntos"

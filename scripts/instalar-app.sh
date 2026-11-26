#!/bin/bash
# Instala o app Compressor EBAC neste Mac, direto pelo Terminal.
#
#   curl -fsSL https://github.com/luknapoleao/compressor-ebac-mac/releases/latest/download/instalar-app.sh | bash
#
# Baixado pelo Terminal, o app não recebe a marca de "baixado da internet", então o macOS não o bloqueia
# (o DMG mandado por chat ou e-mail é bloqueado porque o app não tem assinatura da Apple).
# Instala em /Applications (ou em ~/Applications, se não puder gravar lá) e abre o app.
# No primeiro uso, o próprio app oferece instalar o que faltar (Homebrew, ffmpeg, yt-dlp).
set -euo pipefail

BASE="${1:-https://github.com/luknapoleao/compressor-ebac-mac/releases/latest/download}"
BASE="${BASE%/}"
NOME="Compressor EBAC"
ZIP="Compressor-EBAC.zip"

passo() { printf '\n\033[1m%s\033[0m\n' "$1"; }
falha() { printf '\n\033[31mErro:\033[0m %s\n' "$1" >&2; exit 1; }

[ "$(uname)" = "Darwin" ] || falha "este instalador é para macOS."
MACOS_MAIOR="$(sw_vers -productVersion | cut -d. -f1)"
[ "$MACOS_MAIOR" -ge 13 ] || falha "o Compressor EBAC precisa do macOS 13 ou mais novo (este Mac tem $(sw_vers -productVersion))."

if [ -n "${COMPRESSOR_DESTINO:-}" ]; then
  DESTINO="$COMPRESSOR_DESTINO"            # só para teste
elif [ -w /Applications ]; then
  DESTINO="/Applications"
else
  DESTINO="$HOME/Applications"
fi
mkdir -p "$DESTINO"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

passo "1/3  Baixando o Compressor EBAC"
curl -fL --progress-bar "$BASE/$ZIP" -o "$TMP/$ZIP" || falha "não consegui baixar $BASE/$ZIP"
if curl -fsSL "$BASE/$ZIP.sha256" -o "$TMP/$ZIP.sha256" 2>/dev/null; then
  ESPERADO="$(cut -d' ' -f1 < "$TMP/$ZIP.sha256")"
  OBTIDO="$(shasum -a 256 "$TMP/$ZIP" | cut -d' ' -f1)"
  [ "$ESPERADO" = "$OBTIDO" ] || falha "o arquivo baixado está diferente do publicado (soma de verificação). Tente de novo."
fi

passo "2/3  Instalando em $DESTINO"
ditto -x -k "$TMP/$ZIP" "$TMP/app"
[ -d "$TMP/app/$NOME.app" ] || falha "o pacote baixado não tem o $NOME.app."
osascript -e "quit app \"$NOME\"" >/dev/null 2>&1 || true
rm -rf "$DESTINO/$NOME.app"
ditto "$TMP/app/$NOME.app" "$DESTINO/$NOME.app"
codesign --verify --deep "$DESTINO/$NOME.app" >/dev/null 2>&1 || falha "a assinatura do app não confere. Tente de novo."

passo "3/3  Abrindo"
if [ "${COMPRESSOR_SEM_ABRIR:-}" != "1" ]; then
  open "$DESTINO/$NOME.app"
fi
echo "Pronto. O Compressor EBAC está em $DESTINO e aparece no Launchpad."

# Compressor EBAC (app de Mac)

App de Mac para reduzir vídeos para o deploy mantendo a qualidade: tamanho final (400, 100, 50 MB ou outro) ou
qualidade constante, em H.264 ou AV1, com nota de qualidade (VMAF) por versão. Aceita arquivos do Mac e links do
YouTube. Tudo roda no próprio Mac. Mesmo motor e mesma tela do "Compressor de vídeo" do Programs (EBAC28), numa
janela própria, sem navegador.

## Instalar

**Pelo instalador (dois cliques):** baixe `Instalar-Compressor-EBAC-<versão>.pkg` da página de releases e abra.
Como o app não tem assinatura da Apple, na primeira vez o macOS bloqueia o instalador: clique em **OK**, abra
**Ajustes do Sistema, Privacidade e Segurança**, role até o aviso do instalador e clique em **Abrir mesmo assim**
(pede a senha do Mac). Depois é **Continuar, Instalar**: o app vai para Aplicativos, abre sozinho no fim e não é
bloqueado de novo.

**Pelo Terminal (sem nenhum aviso do macOS):**

```bash
curl -fsSL https://github.com/luknapoleao/compressor-ebac-mac/releases/latest/download/instalar-app.sh | bash
```

Baixa a versão mais recente, confere a soma de verificação, instala em Aplicativos e abre o app.

**Pelo DMG** (da página de releases):

1. Abra `dist/Compressor-EBAC-<versão>.dmg`.
2. Arraste **Compressor EBAC** para **Aplicativos**.
3. Abra pelo Launchpad ou pela pasta Aplicativos.

**Tudo vem dentro do app:** ffmpeg, ffprobe, Python, yt-dlp e deno (que o YouTube exige) estão em
`Contents/Resources/deps`. Em Mac com chip Apple (M1 ou mais novo) não precisa de Homebrew, Terminal nem
internet para instalar nada; a pessoa só instala o app e autoriza. Precisa do macOS 13 ou mais novo. Num Mac Intel
o app usa as ferramentas do Homebrew e, se faltarem, mostra o botão **Instalar**.

O app é assinado só localmente (sem conta de desenvolvedor da Apple). No Mac onde foi gerado abre direto. Em outro
Mac, um DMG que chegou pela internet (chat, e-mail, Drive, AirDrop) vem marcado como "baixado", e o Gatekeeper
recusa o app: aparece **"The application Compressor EBAC.app can't be opened"**. Depois de arrastar o app para
Aplicativos, rode uma vez no Terminal:

```bash
xattr -dr com.apple.quarantine "/Applications/Compressor EBAC.app"
```

Isso tira a marca de "baixado" só desse app; depois ele abre normalmente. Em algumas versões do macOS também dá
para liberar em **Ajustes do Sistema, Privacidade e Segurança, Abrir mesmo assim**, logo depois da tentativa.
Para não ter esse passo, o app precisa ser assinado e notarizado com uma conta de desenvolvedor da Apple
(Developer ID, Apple Developer Program).

## Como funciona

- O app é uma janela nativa (AppKit + WebKit) que mostra a tela do Compressor servida pelo motor em
  `http://127.0.0.1:47821`.
- O motor (`engine/motor.py`, `engine/comprime_video.py`, `engine/app.html`) vai dentro do app, em
  `Contents/Resources/engine`.
- Se já houver um motor ligado neste Mac (o instalado pelo comando do Programs), o app usa esse mesmo, e a fila é uma
  só. Se não houver, o app liga o seu e o desliga ao fechar; se houver um vídeo comprimindo, ele avisa antes.
- Vídeos prontos: `~/Movies/Compressor EBAC/Comprimidos` (menu Visualizar, "Abrir a pasta dos vídeos", Cmd+O).
- Log do motor ligado pelo app: `~/Library/Logs/compressor-ebac-app.log`.
- Textos do app em pt-BR, es-MX e en, pelo idioma do Mac.

## Gerar de novo

```bash
scripts/build.sh
```

Compila para arm64 e x86_64, embute as ferramentas (`scripts/bundle_deps.py`, a partir do Homebrew deste Mac:
copia ffmpeg, Python enxuto, yt-dlp e deno, troca os caminhos /opt/homebrew por caminhos relativos e assina cada
binário), desenha o ícone (`scripts/icon.swift`), monta `build/Compressor EBAC.app`, assina
localmente e cria `dist/Compressor-EBAC-<versão>.dmg` e o instalador `dist/Instalar-Compressor-EBAC-<versão>.pkg`
(textos em `installer/`, nos três idiomas). A versão está em `VERSION`. Também gera `dist/Compressor-EBAC.zip`, a soma `.sha256` e
`dist/instalar-app.sh`, que vão juntos na release do GitHub:

```bash
gh release create v$(cat VERSION) dist/* --title "Compressor EBAC $(cat VERSION)"
```

Para levar uma versão nova do motor do Programs para o app:

```bash
ENGINE_SRC=~/Developer/ebac-program-design-dublagem/public/compressor scripts/build.sh
```

Para testar sem mexer no motor já instalado, abra o app em outra porta:
`open -n --env COMPRESSOR_EBAC_PORT=47898 "build/Compressor EBAC.app"`.

# Instala o motor local do "Compressor de video" do Programs (EBAC28) neste Windows (10 ou 11, 64 bits).
#
#   $b='<endereco do Programs>/compressor'; irm "$b/instalar.ps1" | iex
#
# O que faz, sem pedir administrador: baixa o Python (python.org), o ffmpeg (BtbN/FFmpeg-Builds),
# o yt-dlp e o deno (paginas oficiais no GitHub) e o motor para %LOCALAPPDATA%\CompressorEBAC, e deixa o
# motor ligado sempre que voce entrar no Windows (atalho na pasta Inicializar).
# O motor escuta so em 127.0.0.1:47821 e serve a tela do Compressor nesse endereco (funciona em qualquer
# navegador); os videos ficam em Videos\Compressor EBAC.
#
# Para remover:  $remover=1; irm "$b/instalar.ps1" | iex
# Este arquivo fica so com letras sem acento: o PowerShell 5 le scripts baixados sem saber a codificacao.

& {
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # sem isso o download no PowerShell 5 fica muito lento
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Porta = 47821
$Destino = Join-Path $env:LOCALAPPDATA 'CompressorEBAC'
$Bin = Join-Path $Destino 'bin'
$Py = Join-Path $Destino 'python'
$Atalho = Join-Path ([Environment]::GetFolderPath('Startup')) 'Compressor EBAC.lnk'
$Base = if ($b) { "$b".TrimEnd('/') } else { 'https://progdesign.ebacbusiness.com.br/compressor' }

# Python oficial (pacote "embeddable", sem instalar no sistema); o hash confere o download.
$PyVersao = '3.14.10'
$PyUrl = "https://www.python.org/ftp/python/$PyVersao/python-$PyVersao-embed-amd64.zip"
$PySha256 = '90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'
$FfmpegUrl = 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip'
$YtdlpUrl = 'https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe'
$DenoUrl = 'https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip'

function Passo($t) { Write-Host ''; Write-Host $t -ForegroundColor Cyan }
function Falha($t) { Write-Host ''; Write-Host "Erro: $t" -ForegroundColor Red; throw $t }

function Parar-Motor {
  $c = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $Porta -State Listen -ErrorAction SilentlyContinue
  foreach ($x in @($c)) { if ($x) { Stop-Process -Id $x.OwningProcess -Force -ErrorAction SilentlyContinue } }
  Start-Sleep -Milliseconds 500
}

function Baixar($url, $arquivo) {
  try { Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $arquivo }
  catch { Falha "nao consegui baixar $url ($($_.Exception.Message))" }
}

if ($remover) {
  Parar-Motor
  Remove-Item $Atalho -Force -ErrorAction SilentlyContinue
  Remove-Item $Destino -Recurse -Force -ErrorAction SilentlyContinue
  Write-Host 'Motor removido. Os videos em Videos\Compressor EBAC continuam la.'
  return
}

if (-not [Environment]::Is64BitOperatingSystem) { Falha 'este instalador e para Windows de 64 bits.' }

$tmp = Join-Path ([IO.Path]::GetTempPath()) ('compressor-ebac-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force -Path $tmp, $Destino, $Bin | Out-Null
try {
  Parar-Motor   # o motor antigo prende os arquivos; ele volta a ligar no fim

  Passo "1/5  Python $PyVersao"
  if (-not (Test-Path (Join-Path $Py "python.exe")) -or -not (Test-Path (Join-Path $Py "versao-$PyVersao"))) {
    $z = Join-Path $tmp 'python.zip'
    Baixar $PyUrl $z
    if ((Get-FileHash $z -Algorithm SHA256).Hash -ne $PySha256) { Falha 'o Python baixado nao confere (hash diferente).' }
    Remove-Item $Py -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive $z -DestinationPath $Py -Force
    New-Item -ItemType File -Path (Join-Path $Py "versao-$PyVersao") | Out-Null
  } else { Write-Host 'Ja instalado.' }

  Passo '2/5  ffmpeg (com a medida de qualidade VMAF)'
  $z = Join-Path $tmp 'ffmpeg.zip'
  Baixar $FfmpegUrl $z
  Expand-Archive $z -DestinationPath (Join-Path $tmp 'ffmpeg') -Force
  foreach ($exe in 'ffmpeg.exe', 'ffprobe.exe') {
    $achado = Get-ChildItem (Join-Path $tmp 'ffmpeg') -Recurse -Filter $exe | Select-Object -First 1
    if (-not $achado) { Falha "o pacote do ffmpeg veio sem $exe." }
    Copy-Item $achado.FullName (Join-Path $Bin $exe) -Force
  }

  Passo '3/5  yt-dlp e deno (para baixar videos de links)'
  Baixar $YtdlpUrl (Join-Path $Bin 'yt-dlp.exe')
  $z = Join-Path $tmp 'deno.zip'
  Baixar $DenoUrl $z
  Expand-Archive $z -DestinationPath $Bin -Force

  Passo '4/5  Motor'
  foreach ($f in 'comprime_video.py', 'motor.py', 'app.html') {
    Baixar "$Base/$f" (Join-Path $Destino "$f.novo")
    Move-Item (Join-Path $Destino "$f.novo") (Join-Path $Destino $f) -Force
  }
  & (Join-Path $Py 'python.exe') -c "import sys; sys.path.insert(0, r'$Destino'); import motor"
  if ($LASTEXITCODE -ne 0) { Falha 'o motor baixado nao abriu.' }
} finally {
  Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}

Passo '5/5  Ligando o motor (inicia sozinho quando voce entra no Windows)'
$pythonw = Join-Path $Py 'pythonw.exe'
$argumentos = "`"$(Join-Path $Destino 'motor.py')`" --porta $Porta"
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($Atalho)
$lnk.TargetPath = $pythonw
$lnk.Arguments = $argumentos
$lnk.WorkingDirectory = $Destino
$lnk.WindowStyle = 7
$lnk.Description = 'Compressor EBAC (motor local)'
$lnk.Save()
if ($env:COMPRESSOR_SEM_INICIAR -eq '1') { Write-Host "Instalado em $Destino (sem ligar o motor)."; return }
Start-Process -FilePath $pythonw -ArgumentList $argumentos -WorkingDirectory $Destino -WindowStyle Hidden

for ($i = 0; $i -lt 40; $i++) {
  try {
    Invoke-RestMethod -UseBasicParsing "http://127.0.0.1:$Porta/v1/status" | Out-Null
    Write-Host "Pronto. O Compressor esta ligado em http://127.0.0.1:$Porta" -ForegroundColor Green
    Write-Host 'Abrindo a tela do Compressor no navegador (guarde este endereco nos favoritos).'
    if ($env:COMPRESSOR_SEM_NAVEGADOR -ne '1') { Start-Process "http://127.0.0.1:$Porta/" }
    return
  } catch { Start-Sleep -Milliseconds 500 }
}
Falha "o motor nao respondeu. Veja $(Join-Path $Destino 'motor.log')"
}

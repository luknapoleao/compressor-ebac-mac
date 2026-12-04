#!/usr/bin/env python3
"""
comprime_video.py: reduz o tamanho de vídeos para deploy (site/app) mantendo a qualidade.

Motor do "Compressor de vídeo" do Programs (EBAC28). Roda no Mac de quem usa: o vídeo
nunca sai da máquina. Também funciona sozinho, pela linha de comando.

Precisa de ffmpeg (e yt-dlp para links): `brew install ffmpeg yt-dlp`.

Dois modos:
  1) Qualidade constante (padrão): mantém a qualidade e o tamanho é o que der.
  2) Tamanho final (--tamanho-alvo): você diz quantos MB quer; o script calcula o
     bitrate pela duração, testa resoluções em trechos do próprio vídeo, usa a que
     fica melhor e garante que o arquivo final não passa do alvo.
     1 MB = 1.000.000 bytes, a mesma conta do Finder.

Exemplos:
  python3 comprime_video.py video.mp4
  python3 comprime_video.py pasta_de_videos/ --saida public/videos
  python3 comprime_video.py hero.mov --sem-audio --altura-max 720
  python3 comprime_video.py aula.mp4 --formato ambos --checar-qualidade
  python3 comprime_video.py bruto_6GB.mov --tamanho-alvo 400 100 50

Links (YouTube e outros sites, via yt-dlp):
  python3 comprime_video.py "https://www.youtube.com/watch?v=XXXX" -t 100
  python3 comprime_video.py "https://youtu.be/XXXX" --so-baixar
  python3 comprime_video.py "https://www.youtube.com/playlist?list=XXXX" --playlist -t 50
  Funciona com YouTube, Instagram, Vimeo, TikTok e centenas de outros sites (os que o yt-dlp suporta).

Formatos:
  mp4   H.264 + AAC, toca em qualquer navegador e dispositivo (padrão)
  av1   AV1 em MP4, bem menor que o H.264 na mesma qualidade, navegadores modernos
  ambos gera os dois e imprime o <video> com fallback
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

VERSAO = "1.2.0"
MB = 1_000_000  # mesma conta do Finder e dos limites de upload

EXTENSOES = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".wmv", ".flv", ".mts", ".m2ts", ".3gp", ".mxf"}

# CRF por codec e nível de qualidade (menor = melhor qualidade e arquivo maior)
CRF = {
    "h264": {"alta": 20, "web": 23, "leve": 27},
    "av1":  {"alta": 28, "web": 34, "leve": 40},
}

# Saída dos programas sempre em UTF-8 (nomes com acento) e, no Windows, sem abrir uma janela de console
# para cada ffmpeg quando o motor roda em segundo plano.
SUBPROC: dict = {"encoding": "utf-8", "errors": "replace"}
if os.name == "nt":
    SUBPROC["creationflags"] = subprocess.CREATE_NO_WINDOW

SVT_PRESET = {"veryslow": 3, "slower": 4, "slow": 5, "medium": 6, "fast": 8, "faster": 9}

# ---------------------------------------------------------------- progresso e cancelamento
# Quem usa como biblioteca (o motor.py) define AO_PROGRESSO; a linha de comando não usa.
AO_PROGRESSO = None          # função(evento: dict)
CONTEXTO: dict = {}          # alvo/codec em andamento, vai junto de cada evento
_cancelar = threading.Event()
_processo: subprocess.Popen | None = None
ULTIMO_ERRO = ""             # últimas linhas do ffmpeg na última falha (vai no detalhe do erro)


class Cancelado(Exception):
    pass


def novo_trabalho():
    """Zera o pedido de cancelamento antes de começar um trabalho."""
    _cancelar.clear()
    CONTEXTO.clear()


def cancelar():
    """Pede para parar o trabalho em andamento (mata o ffmpeg/yt-dlp atual)."""
    _cancelar.set()
    p = _processo
    if p and p.poll() is None:
        p.terminate()


def _avisar(etapa: str, pct: float | None = None):
    if AO_PROGRESSO:
        AO_PROGRESSO({**CONTEXTO, "etapa": etapa, "pct": None if pct is None else max(0.0, min(1.0, pct))})


def _checar_cancelamento():
    if _cancelar.is_set():
        raise Cancelado()


def executar(cmd: list, etapa: str | None = None, duracao: float | None = None) -> tuple[bool, str]:
    """Roda um ffmpeg. Com etapa+duracao e AO_PROGRESSO definido, informa o progresso (0 a 1).
    Devolve (ok, stderr). O stderr vai para um arquivo temporário (nunca trava o pipe)."""
    global _processo, ULTIMO_ERRO
    _checar_cancelamento()
    acompanhar = bool(AO_PROGRESSO and etapa and duracao)
    if acompanhar:
        cmd = [x for x in cmd if x != "-stats"]
        cmd = cmd[:1] + ["-progress", "pipe:1", "-nostats"] + cmd[1:]
        _avisar(etapa, 0)
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as err:
        _processo = subprocess.Popen(
            cmd, stdout=subprocess.PIPE if acompanhar else None, stderr=err if AO_PROGRESSO else None,
            text=True, **SUBPROC, env={**os.environ, "SVT_LOG": "1"},
        )
        if acompanhar:
            for linha in _processo.stdout:
                if linha.startswith("out_time_us=") or linha.startswith("out_time_ms="):
                    try:
                        us = int(linha.split("=", 1)[1])
                        _avisar(etapa, us / 1_000_000 / duracao)
                    except ValueError:
                        pass
        codigo = _processo.wait()
        _processo = None
        err.seek(0)
        saida = err.read() if AO_PROGRESSO else ""
    _checar_cancelamento()
    if codigo != 0:
        linhas = [l.strip() for l in saida.splitlines() if l.strip() and not l.startswith("Svt[")]
        ULTIMO_ERRO = " | ".join(linhas[-3:])[-300:]
    return codigo == 0, saida


def falha_ffmpeg() -> str:
    return "o ffmpeg não conseguiu codificar este vídeo" + (f": {ULTIMO_ERRO}" if ULTIMO_ERRO else "")


def rodar(cmd: list, etapa: str | None = None, duracao: float | None = None) -> bool:
    return executar(cmd, etapa, duracao)[0]


# ---------------------------------------------------------------- utilidades
def checar_ffmpeg():
    for exe in ("ffmpeg", "ffprobe"):
        if not shutil.which(exe):
            sys.exit(f"Erro: '{exe}' não encontrado. Instale o ffmpeg (no Mac: brew install ffmpeg).")


def mb(n: float) -> str:
    return f"{n / MB:.1f} MB" if n < 1000 * MB else f"{n / (1000 * MB):.2f} GB"


def eh_link(texto: str) -> bool:
    return bool(re.match(r"https?://", texto.strip(), re.I))


def info(caminho: Path) -> dict:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(caminho)],
        capture_output=True, text=True, **SUBPROC,
    )
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "ffprobe falhou")
    dados = json.loads(r.stdout)
    video = next((s for s in dados["streams"] if s["codec_type"] == "video"), None)
    audio = next((s for s in dados["streams"] if s["codec_type"] == "audio"), None)
    if not video:
        raise RuntimeError("arquivo sem trilha de vídeo")
    largura, altura = int(video["width"]), int(video["height"])
    # vídeo de celular gravado em pé: as dimensões vêm deitadas e a rotação vem à parte
    rot = 0
    for sd in video.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = abs(int(sd["rotation"]))
    if rot in (90, 270):
        largura, altura = altura, largura
    return {
        "largura": largura,
        "altura": altura,
        "codec": video.get("codec_name"),
        "duracao": float(dados["format"].get("duration", 0) or 0),
        "tem_audio": audio is not None,
    }


def dimensoes(caminho: Path) -> str:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "csv=p=0:s=x", str(caminho)],
                       capture_output=True, text=True, **SUBPROC)
    return r.stdout.strip()


def filtro_escala(lado_max: int) -> str:
    # Limita o LADO MENOR a `lado_max` (1080 -> 1920x1080 ou 1080x1920 em vertical),
    # nunca amplia, e mantém dimensões pares (exigência do yuv420p).
    return (
        f"scale='if(gte(iw,ih),-2,min(iw,{lado_max}))':'if(gte(iw,ih),min(ih,{lado_max}),-2)'"
        ":flags=lanczos"
    )


def dims_exibicao(largura: int, altura: int, lado: int) -> tuple[int, int]:
    fator = min(1.0, lado / min(largura, altura))
    return int(largura * fator / 2) * 2, int(altura * fator / 2) * 2


# ---------------------------------------------------------------- download de links
def baixar_link(url: str, pasta: Path, args) -> list[Path]:
    """Baixa um vídeo (ou playlist, com --playlist) do YouTube ou de qualquer site suportado
    pelo yt-dlp, na melhor qualidade disponível. Devolve os arquivos baixados."""
    global _processo
    if not shutil.which("yt-dlp"):
        raise RuntimeError("yt-dlp não encontrado. Rode o instalador do Compressor de novo.")
    _checar_cancelamento()
    pasta.mkdir(parents=True, exist_ok=True)
    fd, nome_lista = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    lista = Path(nome_lista)
    cmd = [
        "yt-dlp", url,
        # melhor vídeo + melhor áudio; se o site só tiver arquivo único, pega ele
        "-f", "bv*+ba/b",
        "-S", f"res:{args.baixar_resolucao}" if getattr(args, "baixar_resolucao", None) else "res",
        "--merge-output-format", "mkv",          # junta sem recodificar (a conversão vem depois)
        "-o", str(pasta / "%(title).120B [%(id)s].%(ext)s"),
        "--restrict-filenames" if getattr(args, "nomes_simples", False) else "--no-restrict-filenames",
        "--yes-playlist" if getattr(args, "playlist", False) else "--no-playlist",
        "--no-overwrites", "--continue", "--newline", "--progress", "--encoding", "utf-8",
        "--print-to-file", "after_move:filepath", str(lista),
    ]
    print(f"\nBaixando: {url}", flush=True)
    _avisar("baixar", 0)
    _processo = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **SUBPROC)
    ultimas = []
    for linha in _processo.stdout:
        ultimas = (ultimas + [linha.rstrip()])[-8:]
        m = re.search(r"\[download\]\s+([\d.]+)%", linha)
        if m:
            _avisar("baixar", float(m.group(1)) / 100)
        if not AO_PROGRESSO:
            sys.stdout.write(linha)
    codigo = _processo.wait()
    _processo = None
    _checar_cancelamento()
    arquivos = [Path(l) for l in lista.read_text(encoding="utf-8").splitlines() if l.strip()] if lista.exists() else []
    lista.unlink(missing_ok=True)
    if codigo != 0 and not arquivos:
        erro = next((l for l in reversed(ultimas) if "ERROR" in l), "") or "falha no download"
        raise RuntimeError(erro.replace("ERROR: ", ""))
    for a in arquivos:
        print(f"  ok, baixado: {a.name} ({mb(a.stat().st_size)})")
    return arquivos


# ---------------------------------------------------------------- codificação
def plano_alvo(alvo_mb: float, duracao: float, com_audio: bool) -> dict:
    """Converte um tamanho em MB em bitrate de vídeo e de áudio."""
    total_kbps = alvo_mb * MB * 8 / duracao / 1000 * 0.97  # 3% de folga para o container
    audio_kbps = 0
    if com_audio:
        audio_kbps = 128 if total_kbps > 2000 else 96 if total_kbps > 700 else 64
    video_kbps = int(total_kbps - audio_kbps)
    if video_kbps < 80:
        raise RuntimeError(f"{alvo_mb:g} MB é pouco demais para {duracao / 60:.0f} min de vídeo "
                           f"(sobrariam {video_kbps} kbps). Aumente o tamanho ou corte o vídeo.")
    return {"video_kbps": video_kbps, "audio_kbps": audio_kbps}


def montar_comando(entrada: Path, saida: Path, codec: str, args, com_audio: bool, lado: int,
                   crf: int | None = None, video_kbps: int | None = None, audio_kbps: int = 128,
                   passo: int | None = None, passlog: str | None = None) -> list:
    cmd = ["ffmpeg", "-hide_banner", "-y", "-loglevel", "error", "-stats", "-i", str(entrada), "-map", "0:v:0"]
    if com_audio and passo != 1:
        cmd += ["-map", "0:a:0?"]
    cmd += ["-vf", filtro_escala(lado), "-pix_fmt", "yuv420p"]
    if getattr(args, "fps", None):
        cmd += ["-r", str(args.fps)]

    if codec == "h264":
        cmd += ["-c:v", "libx264", "-preset", args.preset, "-profile:v", "high"]
        if video_kbps:
            # keyframe a cada ~10 s (economiza muito em podcast e aula) e aq-mode 3 (protege áreas escuras e lisas)
            cmd += ["-b:v", f"{video_kbps}k", "-maxrate", f"{int(video_kbps * 2)}k",
                    "-bufsize", f"{int(video_kbps * 4)}k", "-g", "300", "-x264-params", "aq-mode=3"]
            if passo:
                cmd += ["-pass:v", str(passo), "-passlogfile:v", passlog]  # só o vídeo; no áudio o Windows quebra
        else:
            cmd += ["-crf", str(crf)]
    else:  # av1
        cmd += ["-c:v", "libsvtav1", "-preset", str(SVT_PRESET.get(args.preset, 6)), "-g", "300"]
        if video_kbps:
            cmd += ["-b:v", f"{video_kbps}k", "-svtav1-params", "tune=0:rc=1"]
        else:
            cmd += ["-crf", str(crf), "-svtav1-params", "tune=0"]

    if passo == 1:
        # a 1a passada só gera estatísticas; avisos de timestamp do muxer nulo são irrelevantes
        cmd[cmd.index("error")] = "fatal"
        return cmd + ["-an", "-f", "null", os.devnull]

    if com_audio:
        cmd += ["-c:a", "aac", "-b:a", f"{audio_kbps}k", "-ac", "2"]
    else:
        cmd += ["-an"]
    # faststart: o índice vai para o início, e o vídeo começa a tocar antes de baixar inteiro
    cmd += ["-movflags", "+faststart", "-map_metadata", "-1", str(saida)]
    return cmd


def vmaf_arquivos(dist: Path, ref: Path, w: int, h: int, subsample: int = 10,
                  etapa: str | None = None, duracao: float | None = None) -> float | None:
    # Pareia quadro a quadro pelo índice (setpts=N), não pelo timestamp: vídeos baixados
    # (MKV do YouTube) têm timestamps imprecisos que desalinham a comparação e derrubam a nota.
    filtro = (f"[0:v]scale={w}:{h}:flags=bicubic,settb=1/1000,setpts=N[d];"
              f"[1:v]scale={w}:{h}:flags=bicubic,settb=1/1000,setpts=N[r];"
              f"[d][r]libvmaf=n_threads={max(2, (os.cpu_count() or 4) - 2)}:n_subsample={subsample}")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "info", "-nostats", "-i", str(dist), "-i", str(ref),
           "-lavfi", filtro, "-f", "null", "-"]
    if AO_PROGRESSO is None:
        r = subprocess.run(cmd, capture_output=True, text=True, **SUBPROC)
        saida = r.stderr
    else:
        _, saida = executar(cmd, etapa, duracao)
    m = re.search(r"VMAF score:\s*([\d.]+)", saida)
    return float(m.group(1)) if m else None


def medir_vmaf(original: Path, comprimido: Path, largura: int, altura: int, duracao: float | None = None) -> float | None:
    """VMAF de 0 a 100 (Netflix). 93 ou mais: praticamente indistinguível; 95 ou mais: transparente.
    Compara na resolução de exibição (lado menor até 1080), que é como o vídeo será visto."""
    w, h = dims_exibicao(largura, altura, 1080)
    return vmaf_arquivos(comprimido, original, w, h, subsample=10, etapa="qualidade", duracao=duracao)


def escolher_resolucao(entrada: Path, meta: dict, codec: str, video_kbps: int, args) -> tuple[int, list]:
    """Testa resoluções em 3 trechos do próprio vídeo e devolve a que dá o maior VMAF
    nesse bitrate. Assim um podcast parado fica em 1080/720 e um drone cai para 540."""
    menor_lado = min(meta["largura"], meta["altura"])
    candidatos = [r for r in (1080, 720, 540, 360) if r <= menor_lado] or [menor_lado]
    if len(candidatos) == 1:
        return candidatos[0], []
    w, h = dims_exibicao(meta["largura"], meta["altura"], 1080)
    dur = meta["duracao"]
    trecho = min(15.0, dur / 3)
    inicios = [dur * f for f in (0.15, 0.5, 0.8)]
    _avisar("analisar", 0)

    with tempfile.TemporaryDirectory() as tmp:
        ref = Path(tmp) / "ref.mkv"
        cmd = ["ffmpeg", "-hide_banner", "-y", "-loglevel", "error"]
        for s in inicios:
            cmd += ["-ss", f"{s:.2f}", "-t", f"{trecho:.2f}", "-i", str(entrada)]
        partes = "".join(f"[{i}:v]scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p[v{i}];"
                         for i in range(len(inicios)))
        cmd += ["-filter_complex", partes + "".join(f"[v{i}]" for i in range(len(inicios)))
                + f"concat=n={len(inicios)}:v=1:a=0[out]", "-map", "[out]",
                "-c:v", "libx264", "-crf", "8", "-preset", "veryfast", str(ref)]
        if not rodar(cmd):
            return candidatos[-1], []

        melhor, melhor_vmaf, notas = candidatos[0], -1.0, []
        for i, lado in enumerate(candidatos):
            _avisar("analisar", (i + 0.5) / len(candidatos))
            teste = Path(tmp) / f"t{lado}.mp4"
            c = [x for x in montar_comando(ref, teste, codec, args, False, lado, video_kbps=video_kbps) if x != "-stats"]
            if not rodar(c):
                continue
            v = vmaf_arquivos(teste, ref, w, h, subsample=2) or 0
            notas.append({"lado": lado, "vmaf": round(v, 1)})
            if v > melhor_vmaf:
                melhor, melhor_vmaf = lado, v
            elif v < melhor_vmaf - 1:
                break  # já piorou; resoluções menores tendem a piorar ainda mais
        resumo = ", ".join("%dp=%.1f" % (n["lado"], n["vmaf"]) for n in notas)
        print(f"    resolução testada em trechos ({video_kbps} kbps): {resumo}, escolhida {melhor}p", flush=True)
        _avisar("analisar", 1)
        return melhor, notas


def codificar_alvo(entrada: Path, saida: Path, codec: str, args, meta: dict, alvo_mb: float) -> dict | None:
    com_audio = meta["tem_audio"] and not args.sem_audio
    plano = plano_alvo(alvo_mb, meta["duracao"], com_audio)
    lado = args.altura_max
    if not lado:
        lado, plano["testes"] = escolher_resolucao(entrada, meta, codec, plano["video_kbps"], args)
    plano["lado"] = lado
    limite = alvo_mb * MB
    video_kbps = plano["video_kbps"]
    dur = meta["duracao"]

    for tentativa in range(3):
        if codec == "h264":  # 2 passadas: bitrate distribuído onde importa, tamanho exato
            with tempfile.TemporaryDirectory() as tmp:
                log = str(Path(tmp) / "x264")
                ok = all(rodar(montar_comando(entrada, saida, codec, args, com_audio, lado,
                                              video_kbps=video_kbps, audio_kbps=plano["audio_kbps"],
                                              passo=p, passlog=log), f"passo{p}", dur) for p in (1, 2))
        else:
            ok = rodar(montar_comando(entrada, saida, codec, args, com_audio, lado,
                                      video_kbps=video_kbps, audio_kbps=plano["audio_kbps"]), "codificar", dur)
        if not ok:
            return None
        tam = saida.stat().st_size
        if tam <= limite:
            break
        # passou do alvo: reduz o bitrate na proporção do excesso e tenta de novo
        video_kbps = int(video_kbps / (tam / limite) * 0.97)
        print(f"    ficou {mb(tam)} (mais que {alvo_mb:g} MB), refazendo com {video_kbps} kbps", flush=True)
    plano["video_kbps"] = video_kbps
    return plano


def processar(entrada: Path, pasta_saida: Path, args, ao_resultado=None) -> list:
    """Comprime um arquivo em todas as versões pedidas. Devolve uma lista de resultados;
    `ao_resultado(res)` é chamado assim que cada versão fica pronta."""
    meta = info(entrada)
    codecs = {"mp4": ["h264"], "av1": ["av1"], "ambos": ["h264", "av1"]}[args.formato]
    alvos = args.tamanho_alvo or [None]
    tam_orig = entrada.stat().st_size
    resultados = []
    print(f"\n> {entrada.name}  ({meta['largura']}x{meta['altura']}, {meta['codec']}, "
          f"{meta['duracao'] / 60:.1f} min, {mb(tam_orig)})", flush=True)

    for alvo in alvos:
        for codec in codecs:
            CONTEXTO.update({"alvo": alvo, "codec": codec})
            sufixo = ("" if codec == "h264" else ".av1") + (f".{alvo:g}MB" if alvo else "")
            saida = pasta_saida / f"{entrada.stem}{sufixo}.mp4"
            if saida.resolve() == entrada.resolve():
                saida = pasta_saida / f"{entrada.stem}{sufixo}.comprimido.mp4"

            t0 = time.time()
            res = {"alvo_mb": alvo, "codec": codec, "arquivo": str(saida), "original": tam_orig}
            cabe = bool(alvo and alvo * MB >= tam_orig and not args.forcar)
            # já é um MP4 no formato pedido? (um MKV em AV1 baixado do YouTube não é: precisa virar MP4)
            mesmo_formato = entrada.suffix.lower() == ".mp4" and meta["codec"] == codec
            converter = cabe and not mesmo_formato
            if cabe and mesmo_formato:
                # o original já cabe no tamanho pedido: comprimir só gastaria tempo e perderia qualidade
                print(f"  {alvo:g} MB: o original ({mb(tam_orig)}) já cabe; mantendo o original.", flush=True)
                res.update({"maior_que_original": True, "arquivo": None})
                resultados.append(res)
                if ao_resultado:
                    ao_resultado(res)
                continue
            try:
                # sem tamanho, ou já cabe mas em outro formato: codifica pela qualidade (sem inflar até o tamanho)
                if not alvo or converter:
                    crf = args.crf if args.crf is not None else CRF[codec][args.qualidade]
                    com_audio = meta["tem_audio"] and not args.sem_audio
                    if not rodar(montar_comando(entrada, saida, codec, args, com_audio, args.altura_max or 1080,
                                                crf=crf, audio_kbps=args.audio_kbps), "codificar", meta["duracao"]):
                        raise RuntimeError(falha_ffmpeg())
                    if converter and saida.stat().st_size > alvo * MB:  # passou do tamanho: vai pelo tamanho
                        converter = False
                if alvo and not converter:
                    plano = codificar_alvo(entrada, saida, codec, args, meta, alvo)
                    if plano is None:
                        raise RuntimeError(falha_ffmpeg())
                    res.update({"video_kbps": plano["video_kbps"], "testes": plano.get("testes", [])})
            except RuntimeError as e:
                print(f"  erro: {e}", flush=True)
                res["erro"] = str(e)
                resultados.append(res)
                if ao_resultado:
                    ao_resultado(res)
                continue

            # mesmo codec, só a caixa errada (o YouTube costuma mandar H.264 dentro de MKV): se recomprimir não deixou
            # o vídeo menor que o original, basta trocar a caixa para MP4, sem perda nenhuma e com o mesmo tamanho
            if (not mesmo_formato and meta["codec"] == codec and saida.stat().st_size >= tam_orig
                    and (not alvo or tam_orig <= alvo * MB) and not args.forcar):
                print("    recomprimir não deixou menor; trocando só a caixa para MP4 (sem perda)", flush=True)
                if remuxar(entrada, saida, meta["tem_audio"] and not args.sem_audio, meta["duracao"]):
                    res["sem_perda"] = True

            tam_novo = saida.stat().st_size
            res.update({"tamanho": tam_novo, "dimensoes": dimensoes(saida), "segundos": round(time.time() - t0)})
            linha = (f"  ok, {codec.upper():4} {saida.name}: {mb(tam_novo)}  (-{(1 - tam_novo / tam_orig) * 100:.1f}%)"
                     f"  [{res['dimensoes']}]  em {res['segundos'] / 60:.1f} min")

            if args.checar_qualidade:
                vmaf = medir_vmaf(entrada, saida, meta["largura"], meta["altura"], meta["duracao"])
                res["vmaf"] = None if vmaf is None else round(vmaf, 1)
                if vmaf is not None:
                    linha += f"  | VMAF {vmaf:.1f} ({selo_vmaf(vmaf)})"
            print(linha, flush=True)

            # maior que o original só é descartado quando o original já é um MP4 no formato pedido; vídeo de link
            # (MKV em VP9 ou AV1, bem compacto) vira um MP4 maior com a mesma qualidade, e é esse MP4 que serve
            if tam_novo >= tam_orig and not args.forcar and mesmo_formato:
                print("    ficou maior que o original (o vídeo já estava bem comprimido); mantendo o original.")
                saida.unlink()
                res.update({"maior_que_original": True, "arquivo": None})
            resultados.append(res)
            if ao_resultado:
                ao_resultado(res)
    CONTEXTO.clear()
    return resultados


def remuxar(entrada: Path, saida: Path, com_audio: bool, duracao: float) -> bool:
    """Põe o vídeo numa caixa MP4 sem recomprimir a imagem (o áudio vira AAC, que todo navegador toca)."""
    tmp = saida.with_name(saida.stem + ".caixa.mp4")
    cmd = ["ffmpeg", "-hide_banner", "-y", "-loglevel", "error", "-stats", "-i", str(entrada), "-map", "0:v:0"]
    cmd += (["-map", "0:a:0?", "-c:a", "aac", "-b:a", "160k", "-ac", "2"] if com_audio else ["-an"])
    cmd += ["-c:v", "copy", "-movflags", "+faststart", "-map_metadata", "-1", str(tmp)]
    if not rodar(cmd, "codificar", duracao):
        tmp.unlink(missing_ok=True)
        return False
    tmp.replace(saida)
    return True


def selo_vmaf(v: float) -> str:
    return ("excelente" if v >= 95 else "ótima" if v >= 93 else "boa" if v >= 88 else
            "aceitável" if v >= 80 else "fraca")


# ---------------------------------------------------------------- linha de comando
def criar_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Comprime vídeos para deploy mantendo a qualidade.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("entradas", nargs="*", help="arquivos de vídeo, pastas e/ou links (YouTube etc.)")
    p.add_argument("-o", "--saida", default="comprimidos", help="pasta de saída (padrão: ./comprimidos)")
    p.add_argument("--pasta-download", default="baixados",
                   help="onde salvar vídeos baixados de links (padrão: ./baixados)")
    p.add_argument("--so-baixar", action="store_true", help="só baixa os links, sem comprimir")
    p.add_argument("--playlist", action="store_true", help="se o link for de playlist, baixa todos")
    p.add_argument("--baixar-resolucao", type=int, metavar="PX",
                   help="limita a resolução do download (ex.: 1080). Padrão: a maior disponível")
    p.add_argument("--nomes-simples", action="store_true",
                   help="nomes de arquivo sem acentos nem espaços (bom para deploy)")
    p.add_argument("-q", "--qualidade", choices=["alta", "web", "leve"], default="web")
    p.add_argument("-f", "--formato", choices=["mp4", "av1", "ambos"], default="mp4")
    p.add_argument("-t", "--tamanho-alvo", type=float, nargs="+", metavar="MB",
                   help="tamanho final desejado em MB (pode passar vários: 400 100 50)")
    p.add_argument("--crf", type=int, help="CRF manual (substitui --qualidade)")
    p.add_argument("--altura-max", type=int,
                   help="limite do lado menor em px (padrão: 1080; no modo tamanho final é automático)")
    p.add_argument("--fps", type=int, help="limitar fps (ex.: 30)")
    p.add_argument("--sem-audio", action="store_true", help="remove o áudio (vídeos de fundo)")
    p.add_argument("--audio-kbps", type=int, default=128)
    p.add_argument("--preset", default="slow", choices=list(SVT_PRESET),
                   help="mais lento = menor arquivo com a mesma qualidade (padrão slow)")
    p.add_argument("--checar-qualidade", action="store_true",
                   help="mede o VMAF (0 a 100) comparando com o original")
    p.add_argument("--forcar", action="store_true", help="mantém a saída mesmo se ficar maior")
    p.add_argument("--versao", action="version", version=VERSAO)
    return p


def main():
    p = criar_parser()
    args = p.parse_args()
    if not args.entradas:
        p.error("informe ao menos um arquivo, pasta ou link")

    checar_ffmpeg()
    pasta_saida = Path(args.saida).expanduser()
    pasta_saida.mkdir(parents=True, exist_ok=True)

    arquivos = []
    for e in args.entradas:
        if eh_link(e):
            try:
                arquivos += baixar_link(e, Path(args.pasta_download).expanduser(), args)
            except RuntimeError as err:
                print(f"  erro: não consegui baixar {e}: {err}")
            continue
        caminho = Path(e).expanduser()
        if caminho.is_dir():
            arquivos += sorted(f for f in caminho.rglob("*") if f.suffix.lower() in EXTENSOES)
        elif caminho.is_file():
            arquivos.append(caminho)
        else:
            print(f"ignorado (não encontrado): {e}")
    if not arquivos:
        sys.exit("Nenhum vídeo encontrado.")
    if args.so_baixar:
        print(f"\nDownload concluído em: {Path(args.pasta_download).expanduser().resolve()}")
        return

    inicio = time.time()
    todos = []
    for arq in arquivos:
        try:
            todos += [r for r in processar(arq, pasta_saida, args) if r.get("arquivo")]
        except RuntimeError as e:
            print(f"  erro em {arq.name}: {e}")

    if todos:
        print("\nResumo")
        print(f"  tempo total: {(time.time() - inicio) / 60:.1f} min")
        for r in todos:
            v = f"  VMAF {r['vmaf']:.1f}" if r.get("vmaf") is not None else ""
            print(f"  {Path(r['arquivo']).name:60} {mb(r['tamanho']):>10}{v}")
        print(f"  Saída em: {pasta_saida.resolve()}")
        av1 = next((r for r in todos if r["codec"] == "av1"), None)
        h264 = next((r for r in todos if r["codec"] == "h264"), None)
        if av1 and h264:
            print("\n  HTML com fallback (o navegador escolhe o primeiro que suportar):")
            print(f'  <video controls playsinline preload="metadata">\n'
                  f'    <source src="{Path(av1["arquivo"]).name}" type=\'video/mp4; codecs="av01.0.08M.08"\'>\n'
                  f'    <source src="{Path(h264["arquivo"]).name}" type="video/mp4">\n'
                  f'  </video>')


if __name__ == "__main__":
    main()

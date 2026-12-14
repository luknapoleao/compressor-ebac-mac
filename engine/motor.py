#!/usr/bin/env python3
"""
motor.py: motor local do "Compressor de vídeo" do Programs (EBAC28).

Roda no computador de quem usa (Mac ou Windows) e escuta só em 127.0.0.1. A página do Programs
(no navegador) conversa com ele direto; o vídeo nunca sai do computador e o servidor da EBAC não
faz trabalho.

  python3 motor.py                 # porta 47821, pasta ~/Movies/Compressor EBAC (Windows: ~/Videos)
  python3 motor.py --porta 47821 --pasta "~/Movies/Compressor EBAC"

API (JSON; erros como {"error": "<codigo>", "detail": "<texto>"}):
  GET    /                            a tela do Compressor (app.html), que funciona em qualquer navegador
  GET    /v1/status                   motor, ferramentas, pasta, se está ocupado
  POST   /v1/pick {prompt}            abre a janela do sistema (Mac ou Windows) para escolher vídeos
  PUT    /v1/upload?name=<arquivo>    recebe um vídeo arrastado para a página (corpo = arquivo)
  POST   /v1/jobs {...}               põe um vídeo ou link na fila
  GET    /v1/jobs                     fila, andamento e resultados
  POST   /v1/jobs/<id>/cancel         cancela
  DELETE /v1/jobs/<id>                tira da lista (se não estiver rodando)
  POST   /v1/open {path, reveal}      abre o vídeo pronto (ou a pasta do compressor), ou mostra na pasta
  POST   /v1/save {path, prompt}      "Salvar como": janela do sistema para escolher onde, e copia o vídeo
  POST   /v1/file {path}              o vídeo pronto, em bytes (o navegador salva onde a pessoa escolher)

Segurança: só aceita pedidos de páginas da EBAC (https://*.ebacbusiness.com.br) e de
http://localhost (desenvolvimento), confere o Host (contra DNS rebinding) e só abre
arquivos dentro da pasta do compressor.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import comprime_video as cv  # noqa: E402

PORTA_PADRAO = 47821
ORIGENS = [
    re.compile(r"^https://([a-z0-9-]+\.)*ebacbusiness\.com\.br$"),
    re.compile(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$"),
]
# A tela só fala com o próprio motor e não pode ser posta dentro de outro site (frame-ancestors).
CSP_TELA = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src https://fonts.gstatic.com; connect-src 'self'; img-src 'self' data:; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
FORMATOS = {"mp4", "av1", "ambos"}
QUALIDADES = {"alta", "web", "leve"}
MAX_ALVOS = 6
WINDOWS = os.name == "nt"
PASTA_PADRAO = "~/Videos/Compressor EBAC" if WINDOWS else "~/Movies/Compressor EBAC"
# Traz a janela do PowerShell para a frente do navegador. Sem isso o Windows abre a janela de escolher ou de
# salvar atrás do navegador (o motor roda em segundo plano e o Windows não deixa ele tomar o foco), e a tela
# fica esperando sem a pessoa ver nada.
FRENTE_WINDOWS = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class CompressorFrente {
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, IntPtr p);
  [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
  [DllImport("user32.dll")] static extern bool AttachThreadInput(uint a, uint b, bool f);
  [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] static extern void keybd_event(byte k, byte s, uint f, UIntPtr e);
  public static void Trazer(IntPtr h) {
    uint eu = GetCurrentThreadId();
    uint outro = GetWindowThreadProcessId(GetForegroundWindow(), IntPtr.Zero);
    bool junto = outro != 0 && outro != eu && AttachThreadInput(eu, outro, true);
    if (!SetForegroundWindow(h)) { keybd_event(0x12, 0, 0, UIntPtr.Zero); keybd_event(0x12, 0, 2, UIntPtr.Zero); SetForegroundWindow(h); }
    BringWindowToTop(h);
    if (junto) AttachThreadInput(eu, outro, false);
  }
}
'@
"""
# Dono invisível, já na frente, das janelas de escolher e de salvar.
DONO_WINDOWS = FRENTE_WINDOWS + r"""
$f = New-Object System.Windows.Forms.Form -Property @{TopMost = $true; ShowInTaskbar = $false; Opacity = 0; StartPosition = 'CenterScreen'; Width = 1; Height = 1}
$f.Show(); [CompressorFrente]::Trazer($f.Handle); $f.Activate()
"""
# "Mostrar na pasta" e "Abrir pasta": abre o Explorer na pasta, seleciona o vídeo e traz a janela para a frente.
MOSTRAR_WINDOWS = FRENTE_WINDOWS + r"""
$alvo = $env:COMPRESSOR_ALVO
if (Test-Path -LiteralPath $alvo -PathType Container) { $pasta = $alvo; $nome = '' } else { $pasta = Split-Path -LiteralPath $alvo; $nome = Split-Path -LiteralPath $alvo -Leaf }
if ($nome) { Start-Process explorer.exe -ArgumentList ('/select,"' + $alvo + '"') } else { Start-Process explorer.exe -ArgumentList ('"' + $pasta + '"') }
$sh = New-Object -ComObject Shell.Application
for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Milliseconds 250
  foreach ($w in $sh.Windows()) {
    try { $p = $w.Document.Folder.Self.Path } catch { continue }
    if ($p -ne $pasta) { continue }
    [CompressorFrente]::Trazer([IntPtr]$w.HWND)
    # a lista da pasta demora um pouco para carregar e desfaz uma seleção feita cedo demais
    for ($k = 0; $nome -and $k -lt 12; $k++) {
      try {
        $item = $w.Document.Folder.ParseName($nome)
        if ($item) { $w.Document.SelectItem($item, 29) }
        Start-Sleep -Milliseconds 250
        if (@($w.Document.SelectedItems()).Count -gt 0) { break }
      } catch { Start-Sleep -Milliseconds 250 }
    }
    exit 0
  }
}
"""
# Janela de escolher vídeos do Windows (PowerShell, sem instalar nada); devolve um caminho por linha.
ESCOLHER_WINDOWS = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
""" + DONO_WINDOWS + r"""
$d = New-Object System.Windows.Forms.OpenFileDialog
$d.Title = $env:COMPRESSOR_TITULO
$d.Multiselect = $true
$d.Filter = "Videos|*.mp4;*.mov;*.m4v;*.mkv;*.webm;*.avi;*.wmv;*.flv;*.mts;*.m2ts;*.3gp;*.mxf|*.*|*.*"
if ($d.ShowDialog($f) -eq 'OK') { $d.FileNames | ForEach-Object { Write-Output $_ } }
$f.Close()
"""
# Janela "Salvar como" do Windows; devolve o caminho escolhido (vazio se cancelou).
SALVAR_WINDOWS = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
""" + DONO_WINDOWS + r"""
$d = New-Object System.Windows.Forms.SaveFileDialog
$d.Title = $env:COMPRESSOR_TITULO
$d.FileName = $env:COMPRESSOR_NOME
$d.DefaultExt = $env:COMPRESSOR_EXT
$d.Filter = "Video|*" + $env:COMPRESSOR_EXT
$d.OverwritePrompt = $true
$d.InitialDirectory = (New-Object -ComObject Shell.Application).Namespace('shell:Downloads').Self.Path
if ($d.ShowDialog($f) -eq 'OK') { Write-Output $d.FileName }
$f.Close()
"""


def origem_ok(origem: str | None) -> bool:
    return bool(origem) and any(p.match(origem) for p in ORIGENS)


class Motor:
    def __init__(self, pasta: Path):
        self.pasta = pasta
        self.saida = pasta / "Comprimidos"
        self.baixados = pasta / "Baixados"
        self.originais = pasta / "Originais"
        for p in (self.saida, self.baixados, self.originais):
            p.mkdir(parents=True, exist_ok=True)
        self.arquivo_estado = pasta / ".trabalhos.json"
        self.trava = threading.Lock()
        self.tem_trabalho = threading.Condition(self.trava)
        self.trabalhos: list[dict] = self._carregar()
        self.atual: str | None = None
        threading.Thread(target=self._laco, daemon=True).start()

    # ------------------------------------------------------------ estado
    def _carregar(self) -> list[dict]:
        try:
            dados = json.loads(self.arquivo_estado.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        for t in dados:  # o que estava rodando quando o motor parou não terminou
            if t.get("state") in ("queued", "running"):
                t.update({"state": "failed", "error": "interrupted", "stage": None, "stage_pct": None})
        return dados[-100:]

    def _salvar(self):
        try:
            tmp = self.arquivo_estado.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.trabalhos, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.arquivo_estado)
        except OSError:
            pass

    def lista(self) -> list[dict]:
        with self.trava:
            return json.loads(json.dumps(self.trabalhos))

    def _achar(self, id_: str) -> dict | None:
        return next((t for t in self.trabalhos if t["id"] == id_), None)

    # ------------------------------------------------------------ fila
    def adicionar(self, pedido: dict) -> dict:
        origem = pedido.get("source") or {}
        alvos = pedido.get("targets_mb") or []
        if not isinstance(alvos, list) or len(alvos) > MAX_ALVOS or not all(
            isinstance(a, (int, float)) and 1 <= a <= 100000 for a in alvos
        ):
            raise ErroApi(400, "bad_request", "targets_mb")
        formato = pedido.get("format", "mp4")
        qualidade = pedido.get("quality", "web")
        if formato not in FORMATOS or qualidade not in QUALIDADES:
            raise ErroApi(400, "bad_request", "format/quality")

        if origem.get("kind") == "file":
            caminho = Path(str(origem.get("path", ""))).expanduser()
            if not caminho.is_file():
                raise ErroApi(404, "not_found", str(caminho))
            nome, fonte = caminho.name, {"kind": "file", "path": str(caminho)}
        elif origem.get("kind") == "link":
            url = str(origem.get("url", "")).strip()
            if not cv.eh_link(url):
                raise ErroApi(400, "bad_link", url)
            if not shutil.which("yt-dlp"):
                raise ErroApi(400, "no_ytdlp", "brew install yt-dlp")
            nome, fonte = url, {"kind": "link", "url": url}
        else:
            raise ErroApi(400, "bad_request", "source")

        trabalho = {
            "id": uuid.uuid4().hex[:12],
            "name": nome,
            "source": fonte,
            "targets_mb": sorted({float(a) for a in alvos}, reverse=True),
            "format": formato,
            "quality": qualidade,
            "check_quality": bool(pedido.get("check_quality", True)),
            "no_audio": bool(pedido.get("no_audio", False)),
            "state": "queued",
            "stage": None,
            "stage_pct": None,
            "target_mb": None,
            "codec": None,
            "info": None,
            "results": [],
            "error": None,
            "detail": None,
            "created": time.time(),
            "finished": None,
        }
        with self.tem_trabalho:
            self.trabalhos.append(trabalho)
            self._salvar()
            self.tem_trabalho.notify()
        return trabalho

    def cancelar(self, id_: str):
        with self.trava:
            t = self._achar(id_)
            if not t:
                raise ErroApi(404, "not_found", id_)
            if t["state"] == "queued":
                t.update({"state": "canceled", "finished": time.time()})
                self._salvar()
                return
            if t["state"] != "running":
                return
        cv.cancelar()

    def remover(self, id_: str):
        with self.trava:
            t = self._achar(id_)
            if not t:
                raise ErroApi(404, "not_found", id_)
            if t["state"] == "running":
                raise ErroApi(409, "busy", id_)
            self.trabalhos.remove(t)
            self._salvar()

    def _laco(self):
        while True:
            with self.tem_trabalho:
                while not any(t["state"] == "queued" for t in self.trabalhos):
                    self.tem_trabalho.wait()
                t = next(t for t in self.trabalhos if t["state"] == "queued")
                t["state"] = "running"
                self.atual = t["id"]
                self._salvar()
            try:
                self._rodar(t)
                with self.trava:
                    falhas = [r for r in t["results"] if r.get("error")]
                    if falhas and len(falhas) == len(t["results"]):
                        t.update({"state": "failed", "error": falhas[0]["error"], "detail": falhas[0].get("detail")})
                    else:
                        t["state"] = "done"
            except cv.Cancelado:
                with self.trava:
                    t["state"] = "canceled"
            except ErroTrabalho as e:
                with self.trava:
                    t.update({"state": "failed", "error": e.codigo, "detail": e.detalhe})
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                with self.trava:
                    t.update({"state": "failed", "error": "encode_failed", "detail": str(e)[:300]})
            finally:
                cv.AO_PROGRESSO = None
                with self.trava:
                    t.update({"stage": None, "stage_pct": None, "finished": time.time()})
                    self.atual = None
                    self._salvar()

    def _rodar(self, t: dict):
        cv.novo_trabalho()

        def progresso(ev: dict):
            with self.trava:
                t.update({"stage": ev.get("etapa"), "stage_pct": ev.get("pct"),
                          "target_mb": ev.get("alvo"), "codec": ev.get("codec")})

        cv.AO_PROGRESSO = progresso
        args = cv.criar_parser().parse_args([])
        args.tamanho_alvo = t["targets_mb"] or None
        args.formato = t["format"]
        args.qualidade = t["quality"]
        args.checar_qualidade = t["check_quality"]
        args.sem_audio = t["no_audio"]
        args.nomes_simples = True

        if t["source"]["kind"] == "link":
            try:
                arquivos = cv.baixar_link(t["source"]["url"], self.baixados, args)
            except cv.Cancelado:
                raise
            except RuntimeError as e:
                raise ErroTrabalho("download_failed", str(e))
            if not arquivos:
                raise ErroTrabalho("download_failed", "")
            entrada = arquivos[0]
            with self.trava:
                t["name"] = entrada.name
                t["source"]["path"] = str(entrada)
        else:
            entrada = Path(t["source"]["path"])

        try:
            meta = cv.info(entrada)
        except RuntimeError as e:
            raise ErroTrabalho("not_video", str(e))
        with self.trava:
            t["info"] = {"width": meta["largura"], "height": meta["altura"], "duration": meta["duracao"],
                         "size": entrada.stat().st_size, "codec": meta["codec"]}

        def resultado(r: dict):
            erro = r.get("erro")
            with self.trava:
                t["results"].append({
                    "target_mb": r.get("alvo_mb"),
                    "codec": r.get("codec"),
                    "path": r.get("arquivo"),
                    "size": r.get("tamanho"),
                    "original": r.get("original"),
                    "dims": r.get("dimensoes"),
                    "vmaf": r.get("vmaf"),
                    "seconds": r.get("segundos"),
                    "larger": bool(r.get("maior_que_original")),
                    "lossless": bool(r.get("sem_perda")),
                    "error": None if not erro else ("target_too_small" if "pouco demais" in erro else "encode_failed"),
                    "detail": erro,
                })
                self._salvar()

        cv.processar(entrada, self.saida, args, ao_resultado=resultado)

    # ------------------------------------------------------------ macOS
    def escolher(self, prompt: str) -> list[dict]:
        if WINDOWS:
            r = subprocess.run(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", ESCOLHER_WINDOWS],
                               capture_output=True, text=True, env={**os.environ, "COMPRESSOR_TITULO": prompt or "Videos"},
                               **cv.SUBPROC)
            return [self.descrever(Path(l.strip())) for l in r.stdout.splitlines() if l.strip()]
        script = [
            "on run argv",
            "tell current application to activate",
            'set fs to choose file with prompt (item 1 of argv) of type {"public.movie"} with multiple selections allowed',
            'set out to ""',
            "repeat with f in fs",
            "set out to out & POSIX path of f & linefeed",
            "end repeat",
            "return out",
            "end run",
        ]
        cmd = ["osascript"] + sum((["-e", l] for l in script), []) + [prompt or "Vídeos"]
        r = subprocess.run(cmd, capture_output=True, text=True, **cv.SUBPROC)
        if r.returncode != 0:
            return []  # cancelou a janela
        return [self.descrever(Path(l)) for l in r.stdout.splitlines() if l.strip()]

    def descrever(self, caminho: Path) -> dict:
        d = {"path": str(caminho), "name": caminho.name, "size": caminho.stat().st_size}
        try:
            m = cv.info(caminho)
            d.update({"width": m["largura"], "height": m["altura"], "duration": m["duracao"], "codec": m["codec"]})
        except RuntimeError:
            d["not_video"] = True
        return d

    def _dentro(self, caminho: str) -> Path:
        """Só arquivos (ou a própria pasta) do compressor."""
        p = Path(caminho or self.pasta).expanduser().resolve()
        base = self.pasta.resolve()
        if (p != base and base not in p.parents) or not p.exists():
            raise ErroApi(403, "outside_folder", caminho)
        return p

    def salvar(self, caminho: str, prompt: str) -> dict:
        """Abre a janela "Salvar como" do sistema e copia o vídeo pronto para onde a pessoa escolher."""
        p = self._dentro(caminho)
        if not p.is_file():
            raise ErroApi(400, "bad_request", caminho)
        if WINDOWS:
            r = subprocess.run(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", SALVAR_WINDOWS],
                               capture_output=True, text=True, **cv.SUBPROC,
                               env={**os.environ, "COMPRESSOR_TITULO": prompt or "Salvar", "COMPRESSOR_NOME": p.name,
                                    "COMPRESSOR_EXT": p.suffix})
            escolhido = r.stdout.strip().splitlines()[-1].strip() if r.stdout.strip() else ""
        else:
            script = [
                "on run argv",
                "tell current application to activate",
                "set f to choose file name with prompt (item 1 of argv) default name (item 2 of argv) "
                "default location (path to downloads folder)",
                "return POSIX path of f",
                "end run",
            ]
            cmd = ["osascript"] + sum((["-e", l] for l in script), []) + [prompt or "Salvar", p.name]
            r = subprocess.run(cmd, capture_output=True, text=True, **cv.SUBPROC)
            escolhido = r.stdout.strip() if r.returncode == 0 else ""
        if not escolhido:
            return {"saved": None}  # cancelou a janela
        destino = Path(escolhido)
        if not destino.suffix:
            destino = destino.with_suffix(p.suffix)
        if destino.resolve() == p:
            return {"saved": str(p)}
        parcial = destino.with_name(destino.name + ".parcial")
        try:
            if shutil.disk_usage(destino.parent).free < p.stat().st_size + 10 * cv.MB:
                raise ErroApi(507, "no_space", str(destino.parent))
            shutil.copyfile(p, parcial)
            parcial.replace(destino)
        except OSError as e:
            parcial.unlink(missing_ok=True)
            raise ErroApi(500, "save_failed", str(e)[:300])
        return {"saved": str(destino)}

    def abrir(self, caminho: str, mostrar: bool):
        p = self._dentro(caminho)
        if WINDOWS:
            if mostrar or p.is_dir():
                # Em segundo plano, para o motor não ficar esperando. Sem trazer para a frente, o Windows abre o
                # Explorer atrás do navegador (o motor roda em segundo plano) e parece que nada aconteceu.
                subprocess.Popen(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", MOSTRAR_WINDOWS],
                                 env={**os.environ, "COMPRESSOR_ALVO": str(p)}, **cv.SUBPROC)
            else:
                os.startfile(str(p))  # noqa: abre com o programa padrão do Windows
            return
        subprocess.run(["open", "-R", str(p)] if mostrar else ["open", str(p)])

    def status(self) -> dict:
        vmaf = False
        if shutil.which("ffmpeg"):
            r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, **cv.SUBPROC)
            vmaf = "libvmaf" in r.stdout
        return {
            "app": "compressor-ebac",
            "version": cv.VERSAO,
            "ffmpeg": bool(shutil.which("ffmpeg")),
            "ytdlp": bool(shutil.which("yt-dlp")),
            "vmaf": vmaf,
            "folder": str(self.pasta),
            "busy": self.atual is not None,
            "os": "windows" if WINDOWS else "mac",
            "file": True,  # entrega o vídeo pronto ao navegador (POST /v1/file), desde a 1.2.1
        }


class ErroApi(Exception):
    def __init__(self, status: int, codigo: str, detalhe: str = ""):
        super().__init__(codigo)
        self.status, self.codigo, self.detalhe = status, codigo, detalhe


class ErroTrabalho(Exception):
    def __init__(self, codigo: str, detalhe: str = ""):
        super().__init__(codigo)
        self.codigo, self.detalhe = codigo, detalhe


def criar_handler(motor: Motor, porta: int):
    hosts_ok = {f"127.0.0.1:{porta}", f"localhost:{porta}"}
    status_cache = {"t": 0.0, "v": None}

    class Handler(BaseHTTPRequestHandler):
        server_version = "CompressorEBAC/" + cv.VERSAO
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *a):  # silencioso; erros vão para o stderr pelo traceback
            pass

        # ---------------------------------------------- respostas
        def _cors(self):
            origem = self.headers.get("Origin")
            if origem_ok(origem):
                self.send_header("Access-Control-Allow-Origin", origem)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Private-Network", "true")

        def _json(self, status: int, corpo):
            dados = json.dumps(corpo, ensure_ascii=False).encode()
            self.send_response(status)
            self._cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(dados)

        def _tela(self):
            """A tela do Compressor (app.html), no mesmo endereço do motor: funciona em qualquer navegador."""
            arquivo = Path(__file__).resolve().parent / "app.html"
            if not arquivo.is_file():
                raise ErroApi(404, "not_found", "app.html")
            dados = arquivo.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(dados)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", CSP_TELA)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(dados)

        def _ler_json(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ErroApi(413, "too_large")
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise ErroApi(400, "bad_request", "json")

        def _checar(self, exige_origem: bool):
            if self.headers.get("Host", "") not in hosts_ok:
                raise ErroApi(403, "bad_host")
            origem = self.headers.get("Origin")
            if origem is not None and not origem_ok(origem):
                raise ErroApi(403, "bad_origin", origem)
            if exige_origem and origem is None:
                raise ErroApi(403, "bad_origin", "")

        def _tratar(self, metodo: str):
            try:
                self._checar(exige_origem=metodo != "GET")
                rota = urlparse(self.path)
                if metodo == "GET" and rota.path in ("/", "/index.html"):
                    return self._tela()
                partes = [p for p in rota.path.split("/") if p]
                if partes[:1] != ["v1"]:
                    raise ErroApi(404, "not_found", rota.path)
                partes = partes[1:]
                self._rotear(metodo, partes, parse_qs(rota.query))
            except ErroApi as e:
                if e.status == 413 or metodo == "PUT":
                    self.close_connection = True
                self._json(e.status, {"error": e.codigo, "detail": e.detalhe})
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                self._json(500, {"error": "internal", "detail": str(e)[:300]})

        def _rotear(self, metodo: str, partes: list, query: dict):
            if metodo == "GET" and partes == ["status"]:
                if time.time() - status_cache["t"] > 30 or status_cache["v"] is None:
                    status_cache.update({"t": time.time(), "v": motor.status()})
                return self._json(200, {**status_cache["v"], "busy": motor.atual is not None})
            if metodo == "GET" and partes == ["jobs"]:
                return self._json(200, {"jobs": motor.lista()})
            if metodo == "POST" and partes == ["jobs"]:
                return self._json(201, motor.adicionar(self._ler_json()))
            if metodo == "POST" and len(partes) == 3 and partes[0] == "jobs" and partes[2] == "cancel":
                motor.cancelar(partes[1])
                return self._json(200, {"ok": True})
            if metodo == "DELETE" and len(partes) == 2 and partes[0] == "jobs":
                motor.remover(partes[1])
                return self._json(200, {"ok": True})
            if metodo == "POST" and partes == ["pick"]:
                corpo = self._ler_json()
                return self._json(200, {"files": motor.escolher(str(corpo.get("prompt", ""))[:200])})
            if metodo == "POST" and partes == ["open"]:
                corpo = self._ler_json()
                motor.abrir(str(corpo.get("path", "")), bool(corpo.get("reveal")))
                return self._json(200, {"ok": True})
            if metodo == "POST" and partes == ["save"]:
                corpo = self._ler_json()
                return self._json(200, motor.salvar(str(corpo.get("path", "")), str(corpo.get("prompt", ""))[:200]))
            if metodo == "POST" and partes == ["file"]:
                return self._enviar_arquivo(motor._dentro(str(self._ler_json().get("path", ""))))
            if metodo == "PUT" and partes == ["upload"]:
                return self._receber(query)
            raise ErroApi(404, "not_found", "/".join(partes))

        def _enviar_arquivo(self, p: Path):
            """Manda um vídeo pronto para o navegador, que grava onde a pessoa escolheu (Salvar como)."""
            if not p.is_file():
                raise ErroApi(400, "bad_request", str(p))
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(p.stat().st_size))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                with open(p, "rb") as f:
                    shutil.copyfileobj(f, self.wfile, 8 * 1024 * 1024)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True  # a pessoa cancelou no navegador

        def _receber(self, query: dict):
            # só o nome (sem pastas), sem os caracteres que o Windows não aceita em nomes de arquivo
            nome = re.sub(r'[<>:"|?*\x00-\x1f]', "_", Path(unquote((query.get("name") or [""])[0]).replace("\\", "/")).name).strip(" .")
            if not nome or Path(nome).suffix.lower() not in cv.EXTENSOES:
                raise ErroApi(400, "not_video", nome)
            total = int(self.headers.get("Content-Length") or 0)
            if total <= 0:
                raise ErroApi(411, "bad_request", "Content-Length")
            if shutil.disk_usage(motor.originais).free < total * 1.2:
                raise ErroApi(507, "no_space", str(total))
            destino = motor.originais / nome
            n = 1
            while destino.exists():
                destino = motor.originais / f"{Path(nome).stem} ({n}){Path(nome).suffix}"
                n += 1
            parcial = destino.with_name(destino.name + ".parcial")
            falta = total
            with open(parcial, "wb") as f:
                while falta > 0:
                    bloco = self.rfile.read(min(8 * 1024 * 1024, falta))
                    if not bloco:
                        break
                    f.write(bloco)
                    falta -= len(bloco)
            if falta:
                parcial.unlink(missing_ok=True)
                raise ErroApi(400, "upload_incomplete", str(falta))
            parcial.replace(destino)
            return self._json(201, {"file": motor.descrever(destino)})

        # ---------------------------------------------- métodos
        def do_OPTIONS(self):
            if not origem_ok(self.headers.get("Origin")) or self.headers.get("Host", "") not in hosts_ok:
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(204)
            self._cors()
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self):
            self._tratar("GET")

        def do_POST(self):
            self._tratar("POST")

        def do_PUT(self):
            self._tratar("PUT")

        def do_DELETE(self):
            self._tratar("DELETE")

    return Handler


def main():
    p = argparse.ArgumentParser(description="Motor local do Compressor de vídeo (EBAC28).")
    p.add_argument("--porta", type=int, default=PORTA_PADRAO)
    p.add_argument("--pasta", default=PASTA_PADRAO)
    a = p.parse_args()
    aqui = Path(__file__).resolve().parent
    if sys.stdout is None:  # pythonw.exe (Windows, sem janela): o que o motor escreve vai para motor.log
        sys.stdout = sys.stderr = open(aqui / "motor.log", "a", encoding="utf-8", buffering=1)
    # instalação do Windows (instalar.ps1): ffmpeg, yt-dlp e deno ficam em bin/, ao lado do motor
    bin_local = aqui / "bin"
    if bin_local.is_dir():
        os.environ["PATH"] = str(bin_local) + os.pathsep + os.environ.get("PATH", "")
    motor = Motor(Path(a.pasta).expanduser())
    servidor = ThreadingHTTPServer(("127.0.0.1", a.porta), criar_handler(motor, a.porta))
    servidor.daemon_threads = True
    print(f"Compressor EBAC {cv.VERSAO} em http://127.0.0.1:{a.porta}  (pasta: {motor.pasta})", flush=True)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        cv.cancelar()


if __name__ == "__main__":
    main()

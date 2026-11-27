#!/usr/bin/env python3
"""
Junta tudo o que o Compressor EBAC precisa para rodar sem Homebrew e sem Terminal, a partir das
versões instaladas pelo Homebrew neste Mac (Apple Silicon):

  deps/bin/ffmpeg, ffprobe, deno, yt-dlp (atalho que roda o yt-dlp com o Python embutido)
  deps/lib/*.dylib                       bibliotecas de que eles dependem
  deps/python/                           Python (só a biblioteca padrão, enxuta) + pacotes do yt-dlp

Toda referência a /opt/homebrew dentro dos binários vira @loader_path/... (caminho relativo ao próprio
arquivo), e cada binário é assinado de novo (assinatura local), senão o macOS não deixa rodar.

  python3 scripts/bundle_deps.py build/deps
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

BREW = Path("/opt/homebrew")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "build/deps").resolve()
PYVER = "3.15"
# macOS mínimo das ferramentas embutidas (o das garrafas do Homebrew usadas). Abaixo disso o app usa o Homebrew do Mac.
PISO_MACOS = os.environ.get("PISO_MACOS", "27.0")
PYFW = (BREW / f"opt/python@{PYVER}/Frameworks/Python.framework/Versions/{PYVER}").resolve()
YTDLP_SITE = (BREW / f"opt/yt-dlp/libexec/lib/python{PYVER}/site-packages").resolve()

# partes da biblioteca padrão que o motor e o yt-dlp não usam (testes, interface gráfica, ferramentas de dev)
PY_DROP = ["test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data",
           f"config-{PYVER}-darwin", "turtle.py", "__phello__", "site-packages", "sitecustomize.py"]
PY_DROP_DYNLOAD = re.compile(r"^(_test|_xxtest|xxlimited|xxsubtype|_ctypes_test|_tkinter|_curses|readline|_dbm|_gdbm)")


def sh(*cmd: str) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def is_macho(p: Path) -> bool:
    if not p.is_file() or p.is_symlink():
        return False
    with open(p, "rb") as f:
        magic = f.read(4)
    return magic in (b"\xcf\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xca\xfe\xba\xbe", b"\xbe\xba\xfe\xca")


def deps_of(p: Path) -> list[str]:
    lines = sh("otool", "-L", str(p)).splitlines()[1:]
    return [l.strip().split(" (")[0] for l in lines if l.strip()]


def rpaths_of(p: Path) -> list[str]:
    out, rp = sh("otool", "-l", str(p)).splitlines(), []
    for i, l in enumerate(out):
        if "cmd LC_RPATH" in l:
            m = re.search(r"path (\S+)", out[i + 2])
            if m:
                rp.append(m.group(1))
    return rp


def resolve(ref: str, owner_src: Path) -> Path | None:
    """Caminho real (no Homebrew) de uma dependência, ou None se for do sistema."""
    if ref.startswith("/usr/lib") or ref.startswith("/System"):
        return None
    if ref.startswith(str(BREW)) or ref.startswith("/opt/homebrew"):
        return Path(ref).resolve()
    if ref.startswith("@loader_path/"):
        return (owner_src.parent / ref[len("@loader_path/"):]).resolve()
    if ref.startswith("@rpath/"):
        for rp in rpaths_of(owner_src):
            base = rp.replace("@loader_path", str(owner_src.parent)).replace("@executable_path", str(owner_src.parent))
            cand = Path(base) / ref[len("@rpath/"):]
            if cand.exists():
                return cand.resolve()
    return None


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "bin").mkdir(parents=True)
    (OUT / "lib").mkdir()

    # 1) Python: cópia enxuta do framework, com site-packages próprio
    pydst = OUT / "python"
    shutil.copytree(PYFW, pydst, symlinks=True,
                    ignore=shutil.ignore_patterns("Headers", "include", "share", "__pycache__", "*.pyc", "*.a"))
    stdlib = pydst / f"lib/python{PYVER}"
    for name in PY_DROP:
        t = stdlib / name
        if t.is_symlink() or t.is_file():
            t.unlink()
        elif t.is_dir():
            shutil.rmtree(t)
    for so in (stdlib / "lib-dynload").iterdir():
        if PY_DROP_DYNLOAD.match(so.name):
            so.unlink()
    for b in (pydst / "bin").iterdir():  # só o python; pip, idle e pydoc não servem aqui
        if not b.name.startswith("python"):
            b.unlink()
    for l in list(pydst.rglob("*")):  # nenhum atalho pode apontar para fora (Homebrew)
        if l.is_symlink() and not (l.parent / os.readlink(l)).resolve().is_relative_to(pydst.resolve()):
            l.unlink()

    # 2) pacotes do yt-dlp (e os que o Homebrew deixa em outras pastas, via homebrew_deps.pth)
    site = stdlib / "site-packages"
    site.mkdir(exist_ok=True)
    fontes = [YTDLP_SITE]
    pth = YTDLP_SITE / "homebrew_deps.pth"
    if pth.exists():
        fontes += [Path(p).resolve() for p in re.findall(r"addsitedir\('([^']+)'\)", pth.read_text())]
    for src in dict.fromkeys(fontes):
        for item in src.iterdir():
            if item.name in ("homebrew_deps.pth", "__pycache__") or item.suffix == ".pth":
                continue
            dst = site / item.name
            if item.is_dir():
                shutil.copytree(item, dst, symlinks=False, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            else:
                shutil.copy2(item, dst)

    # arquivos do Homebrew podem vir somente leitura; no pacote precisam ser graváveis pelo dono (assinar, limpar atributos)
    for item in OUT.rglob("*"):
        if not item.is_symlink():
            item.chmod(item.stat().st_mode | 0o200)

    # 3) ferramentas de linha de comando
    for tool in ("ffmpeg", "ffprobe", "deno"):
        shutil.copy2((BREW / "bin" / tool).resolve(), OUT / "bin" / tool)
    wrapper = OUT / "bin" / "yt-dlp"
    wrapper.write_text(
        '#!/bin/sh\n'
        '# yt-dlp com o Python embutido no Compressor EBAC\n'
        'D="$(cd "$(dirname "$0")/.." && pwd)"\n'
        '# sempre o deno do pacote (sem isso o yt-dlp pode achar um deno do Homebrew que não roda aqui)\n'
        f'exec "$D/python/bin/python{PYVER}" -I -m yt_dlp --js-runtimes "deno:$D/bin/deno" "$@"\n'
    )
    wrapper.chmod(0o755)

    # 4) realocar: toda dependência do Homebrew vai para deps/lib (ou é o próprio Python) e vira @loader_path
    origem: dict[Path, Path] = {}  # destino -> fonte no Homebrew (para resolver @rpath/@loader_path)
    for f in OUT.rglob("*"):
        if is_macho(f):
            rel = f.relative_to(OUT)
            if rel.parts[0] == "python":
                origem[f] = PYFW / Path(*rel.parts[1:])
            elif rel.parts[0] == "bin":
                origem[f] = (BREW / "bin" / f.name).resolve()
            if f.parent == site or site in f.parents:
                src_site = next((s for s in fontes if (s / f.relative_to(site)).exists()), YTDLP_SITE)
                origem[f] = src_site / f.relative_to(site)
    destino_de: dict[Path, Path] = {}  # fonte no Homebrew -> destino no pacote
    for d, s in origem.items():
        destino_de[s.resolve()] = d

    fila = list(origem.keys())
    feitos: set[Path] = set()
    while fila:
        f = fila.pop()
        if f in feitos:
            continue
        feitos.add(f)
        src = origem[f]
        for ref in deps_of(f):
            real = resolve(ref, src)
            if real is None or not str(real).startswith(str(BREW.resolve())):
                continue
            alvo = destino_de.get(real)
            if alvo is None:
                alvo = OUT / "lib" / real.name
                shutil.copy2(real, alvo)
                alvo.chmod(0o755)
                origem[alvo] = real
                destino_de[real] = alvo
                fila.append(alvo)
            novo = "@loader_path/" + os.path.relpath(alvo, f.parent)
            if ref != novo:
                sh("install_name_tool", "-change", ref, novo, str(f))
        if f.suffix == ".dylib" or f.name == "Python":
            sh("install_name_tool", "-id", "@loader_path/" + f.name, str(f))
        for rp in rpaths_of(f):  # rpaths absolutos do Homebrew não valem em outro Mac
            if rp.startswith("/opt/homebrew"):
                sh("install_name_tool", "-delete_rpath", rp, str(f))

    # 5) nada pode continuar apontando para o Homebrew
    sobrou = [f"{f}: {r}" for f in OUT.rglob("*") if is_macho(f) for r in deps_of(f) if "/opt/homebrew" in r]
    if sobrou:
        sys.exit("ainda aponta para o Homebrew:\n" + "\n".join(sobrou[:20]))

    # 5b) macOS mínimo: algumas bibliotecas do Homebrew saem marcadas para a versão exata deste Mac (ex.: 27.2),
    # e num Mac com 27.0 ou 27.1 o macOS se recusa a carregá-las (o deno não abria e o YouTube falhava).
    # Elas não usam nada que só exista na versão nova, então baixamos a marca para o piso do resto do pacote.
    marcas: dict[Path, tuple[str, str]] = {}
    for f in OUT.rglob("*"):
        if is_macho(f):
            info = sh("vtool", "-show-build", str(f))
            minos = re.search(r"minos (\S+)", info)
            sdk = re.search(r"sdk (\S+)", info)
            if minos and sdk:
                marcas[f] = (minos.group(1), sdk.group(1))
    def ver(v: str) -> tuple[int, ...]:
        return tuple(int(x) for x in v.split("."))
    piso = PISO_MACOS
    for f, (minos, sdk) in marcas.items():
        if ver(minos) > ver(piso):
            sh("vtool", "-set-build-version", "macos", piso, sdk, "-replace", "-output", str(f), str(f))
            print(f"  macOS mínimo {minos} -> {piso}: {f.relative_to(OUT)}")
    (OUT / "MIN_MACOS").write_text(piso + "\n")

    # 6) assinar de novo cada binário (o install_name_tool invalida a assinatura)
    for f in OUT.rglob("*"):
        if is_macho(f):
            sh("codesign", "--force", "--sign", "-", "--timestamp=none", str(f))

    tam = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file() and not p.is_symlink())
    print(f"deps prontas em {OUT} ({tam / 1e6:.0f} MB, {sum(1 for f in OUT.rglob('*') if is_macho(f))} binários)")


if __name__ == "__main__":
    main()

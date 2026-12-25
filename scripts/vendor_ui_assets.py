"""Empaqueta KaTeX y PDF.js en ``src/mathtutor/ui/static/vendor/`` (spec 05 §9.1).

Descarga el tarball oficial del registro npm, comprueba su integridad SHA-512 contra la que
publica el propio registro y extrae solo los archivos que usa la interfaz:

- KaTeX: ``katex.min.js``, ``katex.min.css`` y ``fonts/*.woff2``;
- PDF.js (``pdfjs-dist``): ``pdf.min.mjs`` y ``pdf.worker.min.mjs``.

Uso: ``python scripts/vendor_ui_assets.py [--version 0.16.22] [--pdfjs-version 6.5.438]
[--solo katex|pdfjs]``.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

REGISTRY = "https://registry.npmjs.org/{package}/{version}"
ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "src" / "mathtutor" / "ui" / "static" / "vendor"
DEST = VENDOR / "katex"
FONTS = (".woff2",)  # el CSS ofrece woff2 primero; Chromium/WebView2 siempre lo soporta
WANTED = ("package/dist/katex.min.js", "package/dist/katex.min.css", "package/LICENSE")
PDFJS_DEST = VENDOR / "pdfjs"
PDFJS_WANTED = (
    "package/build/pdf.min.mjs",
    "package/build/pdf.worker.min.mjs",
    "package/LICENSE",
)


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "mathtutor-vendor-script"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data: bytes = resp.read()
    return data


def _tarball(package: str, version: str) -> bytes | None:
    """Descarga el tarball de npm y lo devuelve solo si su SHA-512 coincide con el publicado."""
    meta = json.loads(_get(REGISTRY.format(package=package, version=version)))
    tarball = _get(meta["dist"]["tarball"])
    algo, _, expected = meta["dist"]["integrity"].partition("-")
    if algo != "sha512":
        sys.stderr.write(f"Integridad inesperada: {algo}\n")
        return None
    got = base64.b64encode(hashlib.sha512(tarball).digest()).decode()
    if got != expected:
        sys.stderr.write("El tarball no coincide con la integridad publicada: abortado.\n")
        return None
    return tarball


def _vendor_pdfjs(version: str) -> int:
    tarball = _tarball("pdfjs-dist", version)
    if tarball is None:
        return 1
    if PDFJS_DEST.exists():
        shutil.rmtree(PDFJS_DEST)
    PDFJS_DEST.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        for member in tar.getmembers():
            if member.isfile() and member.name in PDFJS_WANTED:
                extracted = tar.extractfile(member)
                if extracted is not None:
                    (PDFJS_DEST / Path(member.name).name).write_bytes(extracted.read())
    faltan = [n for n in PDFJS_WANTED if not (PDFJS_DEST / Path(n).name).exists()]
    if faltan:
        sys.stderr.write(f"Faltan archivos de PDF.js en el tarball: {faltan}\n")
        return 1
    sys.stdout.write(f"PDF.js {version} instalado en {PDFJS_DEST}\n")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="0.16.22")
    parser.add_argument("--pdfjs-version", default="6.5.438")
    parser.add_argument("--solo", choices=("katex", "pdfjs"))
    args = parser.parse_args()

    if args.solo != "katex" and _vendor_pdfjs(args.pdfjs_version) != 0:
        return 1
    if args.solo == "pdfjs":
        return 0
    tarball = _tarball("katex", args.version)
    if tarball is None:
        return 1

    if DEST.exists():
        shutil.rmtree(DEST)
    (DEST / "fonts").mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            name = member.name
            if name in WANTED:
                target = DEST / Path(name).name
            elif name.startswith("package/dist/fonts/") and name.endswith(FONTS):
                target = DEST / "fonts" / Path(name).name
            else:
                continue
            extracted = tar.extractfile(member)
            if extracted is not None:
                target.write_bytes(extracted.read())
    sys.stdout.write(f"KaTeX {args.version} instalado en {DEST}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

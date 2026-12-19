"""Empaqueta KaTeX en ``src/mathtutor/ui/static/vendor/katex`` (spec 05 §9.1).

Descarga el tarball oficial del registro npm, comprueba su integridad SHA-512 contra la que
publica el propio registro y extrae solo ``katex.min.js``, ``katex.min.css`` y ``fonts/``.
Uso: ``python scripts/vendor_ui_assets.py [--version 0.16.22]``.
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

REGISTRY = "https://registry.npmjs.org/katex/{version}"
ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "src" / "mathtutor" / "ui" / "static" / "vendor" / "katex"
FONTS = (".woff2",)  # el CSS ofrece woff2 primero; Chromium/WebView2 siempre lo soporta
WANTED = ("package/dist/katex.min.js", "package/dist/katex.min.css", "package/LICENSE")


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "mathtutor-vendor-script"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data: bytes = resp.read()
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="0.16.22")
    args = parser.parse_args()

    meta = json.loads(_get(REGISTRY.format(version=args.version)))
    tarball = _get(meta["dist"]["tarball"])
    algo, _, expected = meta["dist"]["integrity"].partition("-")
    if algo != "sha512":
        sys.stderr.write(f"Integridad inesperada: {algo}\n")
        return 1
    got = base64.b64encode(hashlib.sha512(tarball).digest()).decode()
    if got != expected:
        sys.stderr.write("El tarball no coincide con la integridad publicada: abortado.\n")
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

# Librerías de terceros de la interfaz

Se sirven en local, nunca desde un CDN (spec 05 §9.1), y van versionadas en el repositorio para que
la app funcione sin red.

| Librería | Versión | Licencia | Contenido |
|----------|---------|----------|-----------|
| KaTeX    | 0.16.22 | MIT      | `katex/katex.min.js`, `katex/katex.min.css`, `katex/fonts/*.woff2`, `katex/LICENSE` |
| PDF.js (`pdfjs-dist`) | 6.5.438 | Apache-2.0 | `pdfjs/pdf.min.mjs`, `pdfjs/pdf.worker.min.mjs`, `pdfjs/LICENSE` |

Para actualizar: `python scripts/vendor_ui_assets.py [--version X.Y.Z] [--pdfjs-version A.B.C] [--solo katex|pdfjs]` (descarga el tarball
oficial del registro npm y comprueba su integridad SHA-512 antes de extraer). Sin KaTeX la
interfaz sigue funcionando y muestra las fórmulas como código LaTeX; sin PDF.js el visor ofrece
abrir el PDF en el visor del sistema.

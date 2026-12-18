# Librerías de terceros de la interfaz

La interfaz funciona **sin** nada en esta carpeta: las fórmulas se ven como código LaTeX resaltado.
Para que se rendericen bien hace falta KaTeX, que se empaqueta en local (nunca CDN, spec 05 §9.1):

```bash
python scripts/vendor_ui_assets.py        # descarga KaTeX del registro npm y verifica su hash
```

Resultado esperado: `vendor/katex/katex.min.js`, `katex.min.css` y `fonts/`. La página lo detecta sola
al recargar. Estos archivos no se versionan (`.gitignore`).

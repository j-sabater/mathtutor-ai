#!/usr/bin/env python3
"""Puebla la BD con el currículo base (``make seed``).

Delegado en ``mathtutor seed`` para que haya una única fuente de datos semilla
(``mathtutor.graph.seed``).
"""

from mathtutor.cli.commands import app

if __name__ == "__main__":
    app(["seed"])

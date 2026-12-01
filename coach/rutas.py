"""Dónde vive cada cosa.

Hay dos formas de correr Ottoman:
  - **Desarrollo** (este repositorio): los datos quedan en `datos/` y `modelos/` del repositorio, y la clave en `.env`.
  - **Paquete instalable** (lo que se le pasa a un tester): trae su propio Python en `python/`. Ahí los datos de la
    persona (perfiles, muestras, modelos personales, clave) viven en `%LOCALAPPDATA%\\Ottoman`, fuera de la carpeta
    del programa, para que una actualización (que reemplaza la carpeta del programa) no borre nada.

`OTTOMAN_DATOS` fuerza una carpeta de datos (sirve para probar el modo paquete sin tocar los datos reales).
"""
from __future__ import annotations

import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EMPAQUETADO = (RAIZ / "python" / "python.exe").exists()


def _carpeta_usuario() -> Path:
    propia = os.environ.get("OTTOMAN_DATOS", "").strip()
    if propia:
        return Path(propia)
    local = os.environ.get("LOCALAPPDATA", "").strip()
    return Path(local) / "Ottoman" if local else Path.home() / ".ottoman"


USUARIO = _carpeta_usuario()
MODO_USUARIO = EMPAQUETADO or bool(os.environ.get("OTTOMAN_DATOS", "").strip())

if MODO_USUARIO:
    DATOS = USUARIO / "datos"                 # perfiles, muestras, contador de Gemini, audio temporal
    MODELOS_PERSONALES = USUARIO / "modelos"  # modelos entrenados con los datos de cada persona
    ARCHIVO_CLAVE = USUARIO / "config.env"    # clave de Gemini que pega la persona en la bienvenida
else:
    DATOS = RAIZ / "datos"
    MODELOS_PERSONALES = RAIZ / "modelos"
    ARCHIVO_CLAVE = RAIZ / ".env"

# Modelos que vienen con el programa (solo lectura)
MODELOS_PROGRAMA = RAIZ / "modelos"

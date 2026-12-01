"""Actualizaciones del paquete instalable.

Cada versión publicada es un *Release* de GitHub con una etiqueta `vX.Y.Z` y una nota de cambios en castellano.
Al arrancar, el programa le pregunta a GitHub cuál es la última; si es más nueva que `version.json`, el
dashboard muestra un aviso con la nota y un botón "Actualizar ahora".

Actualizar baja solo el código de esa versión (pocos MB), no Python ni las librerías: reemplaza `coach/`, `web/`
y `version.json`, guarda la versión anterior en `anterior/` y reinicia el servidor. Si la versión nueva necesita
librerías distintas (cambió `requirements.txt`), no se instala sola: el aviso manda a bajar el paquete completo.
Los datos de la persona viven fuera de la carpeta del programa (ver `rutas.py`), así que no se tocan.

Solo se instala en el paquete; en el repositorio de desarrollo las actualizaciones se hacen con git.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import requests

from .rutas import EMPAQUETADO, RAIZ

REPOSITORIO = "franconferreira/ottoman-coach-emocional"
API = f"https://api.github.com/repos/{REPOSITORIO}/releases/latest"
CABECERAS = {"User-Agent": "Ottoman", "Accept": "application/vnd.github+json"}
CARPETAS = ("coach", "web")
CODIGO_REINICIO = 3          # el lanzador vuelve a abrir el servidor cuando sale con este código

_estado: dict = {"disponible": False}
_lock = threading.Lock()


def version_local() -> str:
    try:
        return json.loads((RAIZ / "version.json").read_text(encoding="utf-8"))["version"]
    except Exception:
        return "0.0.0"


def _numero(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def buscar() -> None:
    """Pregunta a GitHub por la última versión publicada (en segundo plano, al arrancar)."""
    global _estado
    try:
        r = requests.get(API, headers=CABECERAS, timeout=8)
        if r.status_code == 404:          # todavía no hay versiones publicadas
            return
        r.raise_for_status()
        d = r.json()
    except Exception:
        return                            # sin internet o GitHub caído: no se avisa nada
    nueva = str(d.get("tag_name") or "").lstrip("vV")
    if not nueva or _numero(nueva) <= _numero(version_local()):
        return
    with _lock:
        _estado = {
            "disponible": True,
            "version": nueva,
            "notas": (d.get("body") or "").strip()[:1200],
            "pagina": d.get("html_url") or f"https://github.com/{REPOSITORIO}/releases/latest",
            "codigo": d.get("zipball_url"),
            "puede_instalar": EMPAQUETADO and bool(d.get("zipball_url")),
        }


def estado() -> dict:
    with _lock:
        return {k: v for k, v in _estado.items() if k != "codigo"}


def instalar(raiz: Path = RAIZ, url: str | None = None) -> dict:
    """Baja el código de la versión nueva y lo pone en lugar del actual. Devuelve la versión instalada."""
    with _lock:
        url = url or _estado.get("codigo")
        version = _estado.get("version")
    if not url:
        raise RuntimeError("No hay una versión nueva para instalar.")
    r = requests.get(url, headers=CABECERAS, timeout=60)
    r.raise_for_status()
    with tempfile.TemporaryDirectory() as tmp:
        zipfile.ZipFile(io.BytesIO(r.content)).extractall(tmp)
        nueva = next(Path(tmp).iterdir())                # GitHub mete todo en una carpeta "usuario-repo-hash"
        if not all((nueva / c).is_dir() for c in CARPETAS) or not (nueva / "version.json").exists():
            raise RuntimeError("La descarga no tiene el formato esperado. Probá más tarde.")
        req_nuevo = (nueva / "requirements.txt").read_text(encoding="utf-8").split()
        req_actual = (raiz / "requirements.txt").read_text(encoding="utf-8").split() \
            if (raiz / "requirements.txt").exists() else req_nuevo
        if sorted(req_nuevo) != sorted(req_actual):
            raise RuntimeError("Esta versión necesita bajar el paquete completo de nuevo: tocá «Ver cómo actualizar».")
        version = version or json.loads((nueva / "version.json").read_text(encoding="utf-8"))["version"]
        # Copia de seguridad de lo actual, por si algo sale mal
        anterior = raiz / "anterior"
        shutil.rmtree(anterior, ignore_errors=True)
        anterior.mkdir()
        for c in CARPETAS:
            if (raiz / c).exists():
                shutil.copytree(raiz / c, anterior / c)
        shutil.copy2(raiz / "version.json", anterior / "version.json") if (raiz / "version.json").exists() else None
        try:
            for c in CARPETAS:
                shutil.rmtree(raiz / c)
                shutil.copytree(nueva / c, raiz / c, ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy2(nueva / "version.json", raiz / "version.json")
        except Exception:
            # Algo falló a mitad de camino: se vuelve a la versión anterior
            for c in CARPETAS:
                shutil.rmtree(raiz / c, ignore_errors=True)
                shutil.copytree(anterior / c, raiz / c)
            if (anterior / "version.json").exists():
                shutil.copy2(anterior / "version.json", raiz / "version.json")
            raise RuntimeError("No pude terminar de actualizar; sigue andando la versión anterior.")
    return {"version": version}


def reiniciar_en(segundos: float = 1.0) -> None:
    """Cierra el servidor con el código que le indica al lanzador que lo vuelva a abrir."""
    def salir():
        time.sleep(segundos)
        os._exit(CODIGO_REINICIO)
    threading.Thread(target=salir, daemon=True).start()

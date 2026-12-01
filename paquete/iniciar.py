"""Lanzador del paquete instalable (lo ejecuta «Abrir Ottoman.bat» con el Python incluido).

- Si Ottoman ya está abierto, solo abre el navegador.
- Abre el servidor y, cuando responde, el navegador (no antes, para no mostrar un error de conexión).
- Si el servidor se cierra para actualizarse (código 3), lo vuelve a abrir solo.
- La primera vez crea un acceso directo «Ottoman» en el Escritorio.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8765"
CODIGO_REINICIO = 3


def responde() -> bool:
    try:
        with urllib.request.urlopen(URL + "/api/estado", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def abrir_navegador_cuando_este() -> None:
    for _ in range(240):                  # hasta 2 minutos: la primera vez carga modelos
        if responde():
            webbrowser.open(URL)
            return
        time.sleep(0.5)
    print("\n  Ottoman está tardando más de lo normal en abrir. Si no aparece, cerrá esta ventana y volvé a intentar.")


def crear_acceso_directo() -> None:
    datos = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Ottoman"
    marca = datos / "acceso_directo_creado"
    if marca.exists():
        return
    lanzador = RAIZ / "Abrir Ottoman.bat"
    icono = RAIZ / "web" / "ottoman.ico"
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
        "[Environment]::GetFolderPath('Desktop') + '\\Ottoman.lnk');"
        f"$s.TargetPath = '{lanzador}'; $s.WorkingDirectory = '{RAIZ}';"
        + (f"$s.IconLocation = '{icono}';" if icono.exists() else "")
        + "$s.WindowStyle = 7; $s.Save()"
    )
    try:
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                       capture_output=True, timeout=20)
        datos.mkdir(parents=True, exist_ok=True)
        marca.write_text("ok", encoding="utf-8")
    except Exception:
        pass                              # sin acceso directo igual se puede abrir desde la carpeta


def main() -> int:
    if responde():
        print("  Ottoman ya estaba abierto: te lo muestro en el navegador.")
        webbrowser.open(URL)
        time.sleep(2)
        return 0
    crear_acceso_directo()
    primera = True
    while True:
        if primera:
            threading.Thread(target=abrir_navegador_cuando_este, daemon=True).start()
        proceso = subprocess.run([sys.executable, "-m", "uvicorn", "coach.servidor:app",
                                  "--host", "127.0.0.1", "--port", "8765", "--log-level", "warning"], cwd=RAIZ)
        if proceso.returncode != CODIGO_REINICIO:
            return proceso.returncode
        print("\n  Actualización instalada. Volviendo a abrir Ottoman…")
        primera = False                    # la página que ya está abierta se recarga sola


if __name__ == "__main__":
    sys.exit(main())

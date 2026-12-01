"""Arma el paquete instalable `dist/Ottoman.zip` para alguien que no sabe de computación.

Uso (desde la raíz del repositorio, con el entorno de desarrollo ya instalado):

    .venv\\Scripts\\python.exe paquete\\empaquetar.py --python-embed C:\\ruta\\python-3.11.9-embed-amd64.zip

El paquete trae su propio Python (la versión "embeddable" oficial de python.org, que no se instala) con todas las
librerías ya copiadas, así que en la otra PC solo hay que descomprimir y hacer doble clic en «Abrir Ottoman».
No incluye datos personales: ni perfiles, ni muestras, ni modelos entrenados, ni la clave de Gemini.

Las librerías se copian del `.venv` de desarrollo (no se descarga nada): sirven porque son de Windows de 64 bits y de
Python 3.11, igual que el Python embebido.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SITE_DESARROLLO = RAIZ / ".venv" / "Lib" / "site-packages"
G1 = Path("entorno") / "sim" / "unitree_mujoco" / "unitree_robots" / "g1"
# Herramientas de instalación que el paquete no usa (y que con sus .pth podrían confundir al Python embebido)
NO_COPIAR = {"pip", "setuptools", "_distutils_hack", "distutils-precedence.pth", "pkg_resources", "wheel"}

LEEME = """OTTOMAN · cómo usarlo
=====================

1. Hacé doble clic en «Abrir Ottoman».
   La primera vez Windows puede mostrar «Windows protegió su PC»: tocá «Más información» y después
   «Ejecutar de todas formas». Es normal con programas que no se compran en una tienda.
2. Se abre una ventana negra (no la cierres mientras uses Ottoman) y, al rato, el navegador.
3. La primera vez te pide tu nombre y la clave que te mandó Franco. Pegala y tocá «Empezar».
4. Cuando el navegador lo pida, permití usar la cámara y el micrófono.

Para salir, cerrá la ventana negra. La próxima vez podés abrirlo desde el acceso directo «Ottoman» del Escritorio.

Tus comentarios: tocá «Exportar mis comentarios» y mandale a Franco el archivo que aparece en tu Escritorio.
"""


def paso(texto: str) -> None:
    print(f"\n» {texto}")


def copiar_site_packages(destino: Path) -> None:
    def ignorar(carpeta, nombres):
        fuera = {n for n in nombres if n in NO_COPIAR or n.startswith(tuple(f"{x}-" for x in NO_COPIAR))}
        return fuera | {n for n in nombres if n == "__pycache__" and "site-packages" not in carpeta}
    shutil.copytree(SITE_DESARROLLO, destino, ignore=ignorar)


def icono(destino: Path) -> None:
    """Ícono con los ojos de Ottoman (celeste sobre fondo oscuro)."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, 248, 248), radius=56, fill=(11, 18, 32, 255))
    for x in (78, 140):
        d.rounded_rectangle((x, 70, x + 38, 186), radius=19, fill=(56, 189, 248, 255))
    img.save(destino, sizes=[(256, 256), (64, 64), (48, 48), (32, 32), (16, 16)])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--python-embed", required=True, type=Path, help="zip «python-3.11.x-embed-amd64.zip» de python.org")
    ap.add_argument("--salida", type=Path, default=RAIZ / "dist")
    ap.add_argument("--sin-zip", action="store_true", help="dejar la carpeta armada sin comprimir (para probar)")
    a = ap.parse_args()

    if not a.python_embed.exists():
        sys.exit(f"No encuentro {a.python_embed}")
    if not SITE_DESARROLLO.exists():
        sys.exit("Falta el entorno de desarrollo (.venv). Abrí primero INICIAR_OTTOMAN.bat una vez.")
    if not (RAIZ / "modelos" / "whisper").exists():
        sys.exit("Falta el modelo de transcripción en modelos/whisper. Abrí Ottoman una vez para que se baje.")
    version = json.loads((RAIZ / "version.json").read_text(encoding="utf-8"))["version"]
    paquete = a.salida / "Ottoman"

    paso(f"Armando Ottoman {version} en {paquete}")
    shutil.rmtree(paquete, ignore_errors=True)
    paquete.mkdir(parents=True)

    paso("Python embebido")
    with zipfile.ZipFile(a.python_embed) as z:
        z.extractall(paquete / "python")
    pth = next((paquete / "python").glob("python3*._pth"))
    zip_std = next((paquete / "python").glob("python3*.zip")).name
    # Rutas donde busca módulos: la librería estándar, las librerías del paquete y la carpeta del programa
    pth.write_text(f"{zip_std}\n.\nLib\\site-packages\n..\nimport site\n", encoding="utf-8")

    paso("Librerías (copiadas del entorno de desarrollo; puede tardar unos minutos)")
    copiar_site_packages(paquete / "python" / "Lib" / "site-packages")

    paso("Programa, simulador y modelos")
    for c in ("coach", "web"):
        shutil.copytree(RAIZ / c, paquete / c, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(RAIZ / G1, paquete / G1)
    (paquete / "modelos").mkdir()
    shutil.copy2(RAIZ / "modelos" / "face_landmarker.task", paquete / "modelos")
    shutil.copytree(RAIZ / "modelos" / "whisper", paquete / "modelos" / "whisper")
    for archivo in ("version.json", "requirements.txt"):
        shutil.copy2(RAIZ / archivo, paquete / archivo)
    for archivo in ("Abrir Ottoman.bat", "iniciar.py"):
        shutil.copy2(RAIZ / "paquete" / archivo, paquete / archivo)
    (paquete / "LEEME.txt").write_text(LEEME, encoding="utf-8-sig")
    icono(paquete / "web" / "ottoman.ico")

    paso("Prueba: el Python del paquete importa todo")
    prueba = subprocess.run(
        [str(paquete / "python" / "python.exe"), "-c",
         "import fastapi, uvicorn, mediapipe, mujoco, cv2, sklearn, faster_whisper, edge_tts; print('ok')"],
        cwd=paquete, capture_output=True, text=True)
    if prueba.returncode != 0 or "ok" not in prueba.stdout:
        print(prueba.stdout, prueba.stderr)
        sys.exit("El paquete no pudo importar sus librerías.")
    print("  ok")

    if a.sin_zip:
        paso(f"Listo (sin comprimir): {paquete}")
        return 0
    paso("Comprimiendo")
    destino = a.salida / "Ottoman.zip"
    destino.unlink(missing_ok=True)
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(paquete.rglob("*")):
            if f.is_file():
                z.write(f, Path("Ottoman") / f.relative_to(paquete))
    paso(f"Listo: {destino} ({destino.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

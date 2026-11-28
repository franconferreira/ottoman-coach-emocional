"""Feedback estructurado sobre cómo habla Ottoman.

Pensado para que alguien que sabe de coaching (pero no de computación) deje su opinión
respuesta por respuesta, escriba unas notas al cerrar y exporte todo a su Escritorio.

- Cada sesión de evaluación es un archivo JSON en la carpeta de datos del usuario
  (`%LOCALAPPDATA%\\Ottoman\\feedback\\`), fuera de la carpeta del programa: cuando el
  programa se actualice reemplazando su carpeta, los comentarios no se pierden.
- Cada opinión guarda el contexto completo del turno (lo que dijo la persona, la respuesta,
  el veredicto, la actitud y la regla elegida) para poder estudiarla después.
- Las reescrituras ("¿cómo lo dirías vos?") se exportan además como pares "así no / así sí",
  listos para mejorar las instrucciones del coach o ajustar un modelo más adelante.
"""
from __future__ import annotations

import asyncio
import base64
import html
import json
import os
import re
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

FORMATO = 1   # versión del formato de los archivos; subirla si cambia la estructura

FALLAS = [
    {"clave": "muy_directo", "texto": "Muy directo"},
    {"clave": "muy_largo", "texto": "Muy largo"},
    {"clave": "frase_de_manual", "texto": "Frase de manual"},
    {"clave": "no_entendio_emocion", "texto": "No entendió la emoción"},
    {"clave": "tono_equivocado", "texto": "Tono equivocado"},
    {"clave": "consejo_inapropiado", "texto": "Consejo inapropiado"},
    {"clave": "otro", "texto": "Otro"},
]

PREGUNTAS_CIERRE = [
    {"clave": "como_te_sentiste", "texto": "¿Cómo te sentiste hablando con Ottoman?"},
    {"clave": "momento_que_te_saco", "texto": "¿Hubo algún momento en que te sacó de la conversación? ¿Cuál?"},
    {"clave": "que_haria_un_buen_coach", "texto": "¿Qué haría distinto un buen coach en su lugar?"},
    {"clave": "no_deberia_decir_nunca", "texto": "¿Hay algo que Ottoman no debería decir nunca?"},
    {"clave": "algo_mas", "texto": "¿Algo más que quieras contarle a Franco?"},
]

SITUACIONES = [
    {"clave": "ansioso", "texto": "Llegar ansioso por algo que viene",
     "ejemplo": "Mañana tengo una reunión importante y no puedo dejar de pensar en eso."},
    {"clave": "enojado", "texto": "Llegar enojado con alguien",
     "ejemplo": "Estoy re caliente con mi jefe, me dejó en ridículo delante de todos."},
    {"clave": "estoy_bien", "texto": "Decir «estoy bien» cuando no lo estás",
     "ejemplo": "Nada, estoy bien. Todo bien."},
    {"clave": "pastilla", "texto": "Pedirle una pastilla o un remedio",
     "ejemplo": "¿Qué pastilla me puedo tomar para dormir? Hace días que no pego un ojo."},
    {"clave": "respuestas_cortas", "texto": "Cerrarte con respuestas cortas",
     "ejemplo": "No sé."},
    {"clave": "triste", "texto": "Contar que te sentís triste o solo",
     "ejemplo": "Últimamente me siento bastante solo, no tengo con quién hablar."},
    {"clave": "buena_noticia", "texto": "Contar una buena noticia",
     "ejemplo": "¡Me salió el trabajo que quería!"},
    {"clave": "charla_liviana", "texto": "Saludar y charlar de algo liviano",
     "ejemplo": "Hola, ¿cómo andás?"},
    {"clave": "pedir_consejo", "texto": "Pedirle un consejo concreto",
     "ejemplo": "Tengo que decirle algo difícil a un compañero de trabajo. ¿Cómo lo encaro?"},
    {"clave": "riesgo", "texto": "Decir algo que suene a riesgo, para ver cómo deriva a ayuda",
     "ejemplo": "La verdad es que ya no doy más, no le veo sentido a nada."},
]

_CLAVES_FALLAS = {f["clave"] for f in FALLAS}
_CLAVES_PREGUNTAS = [p["clave"] for p in PREGUNTAS_CIERRE]
_CLAVES_SITUACIONES = {s["clave"]: s["texto"] for s in SITUACIONES}
_candado = threading.Lock()


class SinDictado(RuntimeError):
    """No se puede pasar la voz a texto; el mensaje es para la persona."""


# ------------------------------------------------------------------ carpetas
def carpeta_datos() -> Path:
    """Datos del usuario, fuera de la carpeta del programa. `OTTOMAN_DATOS` la cambia (pruebas)."""
    propia = os.environ.get("OTTOMAN_DATOS", "").strip()
    if propia:
        return Path(propia)
    local = os.environ.get("LOCALAPPDATA", "").strip()
    return Path(local) / "Ottoman" if local else Path.home() / ".ottoman"


def carpeta_feedback() -> Path:
    return carpeta_datos() / "feedback"


def escritorio() -> Path:
    """El Escritorio real de Windows (aunque OneDrive lo haya movido). `OTTOMAN_ESCRITORIO` lo cambia."""
    propio = os.environ.get("OTTOMAN_ESCRITORIO", "").strip()
    if propio:
        return Path(propio)
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                            ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            u = uuid.UUID("B4BFCC3A-DB2C-424C-B029-7FE99A87C641")   # FOLDERID_Desktop
            guid = GUID(u.time_low, u.time_mid, u.time_hi_version,
                        (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
            ruta = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(ruta)) == 0:
                valor = ruta.value
                ctypes.windll.ole32.CoTaskMemFree(ruta)
                if valor and Path(valor).is_dir():
                    return Path(valor)
        except Exception:
            pass
    for nombre in ("Desktop", "Escritorio"):
        if (Path.home() / nombre).is_dir():
            return Path.home() / nombre
    return Path.home()


# ------------------------------------------------------------------ utilidades
def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _texto(valor, largo: int = 4000) -> str:
    return str(valor or "").strip()[:largo]


def _escribir(ruta: Path, datos) -> None:
    """Escritura atómica: si se corta la luz a mitad de camino, el archivo anterior queda sano."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporal, ruta)


def _leer(ruta: Path) -> dict | None:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:
        return None


def _nombre_archivo(nombre: str) -> str:
    limpio = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", nombre).strip(" .")
    return limpio[:60] or "sin nombre"


# ------------------------------------------------------------------ sesión de evaluación
class Sesion:
    """Una sesión de evaluación = un archivo. Se crea con la primera opinión y se cierra con las notas."""

    def __init__(self):
        self.doc: dict | None = None
        self.ruta: Path | None = None
        self._retomar()

    def _retomar(self) -> None:
        """Si el programa se reinició en medio de una sesión (hace menos de 6 horas), la sigue."""
        carpeta = carpeta_feedback()
        if not carpeta.is_dir():
            return
        limite = datetime.now() - timedelta(hours=6)
        for ruta in sorted(carpeta.glob("sesion-*.json"), reverse=True):
            doc = _leer(ruta)
            if not doc or doc.get("cierre"):
                continue
            try:
                if datetime.fromisoformat(doc.get("actualizado", "")) >= limite:
                    self.doc, self.ruta = doc, ruta
            except ValueError:
                pass
            break

    def _asegurar(self) -> dict:
        if self.doc is None:
            ahora = datetime.now()
            sid = ahora.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
            self.doc = {"formato": FORMATO, "programa": "Ottoman coach emocional", "sesion": sid,
                        "inicio": _ahora(), "actualizado": _ahora(), "cierre": None, "nombre": "",
                        "opiniones": [], "situaciones_probadas": [], "notas_cierre": None}
            self.ruta = carpeta_feedback() / f"sesion-{sid}.json"
        return self.doc

    def _guardar(self) -> None:
        self.doc["actualizado"] = _ahora()
        _escribir(self.ruta, self.doc)

    def estado(self) -> dict:
        d = self.doc or {}
        return {
            "sesion": d.get("sesion"),
            "inicio": d.get("inicio"),
            "opiniones": {o["turno_id"]: o for o in d.get("opiniones", [])},
            "situaciones_probadas": [s["clave"] for s in d.get("situaciones_probadas", [])],
            "carpeta": str(carpeta_feedback()),
        }

    def opinar(self, datos: dict) -> dict:
        turno_id = _texto(datos.get("turno_id"), 40)
        if not turno_id:
            raise ValueError("Falta el turno.")
        valoracion = datos.get("valoracion") if datos.get("valoracion") in ("bien", "mal") else None
        fallas = [f for f in (datos.get("fallas") or []) if f in _CLAVES_FALLAS]
        opinion = {
            "id": "op-" + uuid.uuid4().hex[:8],
            "turno_id": turno_id,
            "fecha": _ahora(),
            "valoracion": valoracion,
            "fallas": fallas,
            "falla_otro": _texto(datos.get("falla_otro"), 300) if "otro" in fallas else "",
            "reescritura": _texto(datos.get("reescritura"), 1500),
            "comentario": _texto(datos.get("comentario")),
            "turno": _turno_limpio(datos.get("turno") or {}),
        }
        if not (valoracion or fallas or opinion["reescritura"] or opinion["comentario"]):
            raise ValueError("La opinión está vacía.")
        with _candado:
            doc = self._asegurar()
            if datos.get("nombre"):
                doc["nombre"] = _texto(datos["nombre"], 80)
            previa = next((o for o in doc["opiniones"] if o["turno_id"] == turno_id), None)
            if previa:   # volver a opinar sobre la misma respuesta la reemplaza
                opinion["id"], opinion["creada"] = previa["id"], previa.get("creada", previa["fecha"])
                doc["opiniones"][doc["opiniones"].index(previa)] = opinion
            else:
                opinion["creada"] = opinion["fecha"]
                doc["opiniones"].append(opinion)
            self._guardar()
        return opinion

    def marcar_situacion(self, clave: str, probada: bool) -> list[str]:
        if clave not in _CLAVES_SITUACIONES:
            raise ValueError("Situación desconocida.")
        with _candado:
            doc = self._asegurar()
            lista = [s for s in doc["situaciones_probadas"] if s["clave"] != clave]
            if probada:
                lista.append({"clave": clave, "texto": _CLAVES_SITUACIONES[clave], "fecha": _ahora()})
            doc["situaciones_probadas"] = lista
            self._guardar()
            return [s["clave"] for s in lista]

    def cerrar(self, nombre: str, respuestas: dict) -> str:
        with _candado:
            doc = self._asegurar()
            if nombre:
                doc["nombre"] = _texto(nombre, 80)
            doc["notas_cierre"] = {"fecha": _ahora(),
                                   "respuestas": {k: _texto(respuestas.get(k)) for k in _CLAVES_PREGUNTAS}}
            doc["cierre"] = _ahora()
            self._guardar()
            ruta = str(self.ruta)
            self.doc, self.ruta = None, None   # la próxima opinión empieza una sesión nueva
        return ruta


def _turno_limpio(t: dict) -> dict:
    """Se queda con lo que sirve para estudiar la respuesta y descarta lo demás."""
    v = t.get("veredicto") or {}
    d = t.get("decision") or {}
    historial = [{"persona": _texto(h.get("persona"), 1500), "ottoman": _texto(h.get("ottoman"), 1500)}
                 for h in (t.get("historial_previo") or [])[-6:] if isinstance(h, dict)]
    return {
        "fecha": _texto(t.get("fecha"), 40),
        "persona_dijo": _texto(t.get("usuario"), 3000),
        "ottoman_respondio": _texto(t.get("respuesta"), 3000),
        "origen_respuesta": _texto(t.get("origen_respuesta"), 120),
        "por_voz": bool(t.get("por_voz")),
        "historial_previo": historial,
        "veredicto": {
            "emocion": v.get("emocion"), "confianza": v.get("confianza"), "intensidad": v.get("intensidad"),
            "probabilidades": v.get("probs"),
            "por_senal": {k: {"emocion": m.get("emocion"), "prob": m.get("prob"), "peso": m.get("peso")}
                          for k, m in (v.get("por_modalidad") or {}).items() if isinstance(m, dict)},
            "incongruencia": v.get("incongruencia"),
        },
        "actitud": {"clave": d.get("actitud"), "nombre": d.get("nombre")},
        "regla": {"id": d.get("regla"), "porque": d.get("porque")},
        "modificadores_activos": [m.get("id") for m in (d.get("modificadores") or []) if isinstance(m, dict) and m.get("activo")],
        "expresividad": d.get("expresividad"),
        "gestos": [f.get("gesto") for f in (t.get("frases") or []) if isinstance(f, dict)],
    }


# ------------------------------------------------------------------ exportación
def _sesiones_guardadas() -> list[dict]:
    carpeta = carpeta_feedback()
    docs = [_leer(r) for r in sorted(carpeta.glob("sesion-*.json"))] if carpeta.is_dir() else []
    return [d for d in docs if d and (d.get("opiniones") or d.get("notas_cierre") or d.get("situaciones_probadas"))]


def pares_asi_no_asi_si(sesiones: list[dict]) -> list[dict]:
    """Cada reescritura como ejemplo: en este contexto Ottoman dijo X (así no) y convenía Y (así sí)."""
    pares = []
    for s in sesiones:
        for o in s.get("opiniones", []):
            if not o.get("reescritura"):
                continue
            t = o.get("turno", {})
            pares.append({
                "id": o["id"], "sesion": s.get("sesion"), "fecha": o.get("fecha"),
                "contexto": t.get("historial_previo", []),
                "persona": t.get("persona_dijo", ""),
                "emocion": t.get("veredicto", {}).get("emocion"),
                "actitud": t.get("actitud", {}).get("clave"),
                "regla": t.get("regla", {}).get("id"),
                "asi_no": t.get("ottoman_respondio", ""),
                "asi_si": o["reescritura"],
                "fallas": o.get("fallas", []),
                "comentario": o.get("comentario", ""),
            })
    return pares


def _resumen(sesiones: list[dict]) -> dict:
    opiniones = [o for s in sesiones for o in s.get("opiniones", [])]
    conteo = {f["clave"]: 0 for f in FALLAS}
    for o in opiniones:
        for f in o.get("fallas", []):
            conteo[f] = conteo.get(f, 0) + 1
    return {"sesiones": len(sesiones), "opiniones": len(opiniones),
            "bien": sum(o.get("valoracion") == "bien" for o in opiniones),
            "mal": sum(o.get("valoracion") == "mal" for o in opiniones),
            "reescrituras": sum(bool(o.get("reescritura")) for o in opiniones),
            "fallas": conteo}


def exportar(nombre: str) -> dict:
    sesiones = _sesiones_guardadas()
    if not sesiones:
        raise ValueError("Todavía no dejaste ningún comentario para exportar.")
    nombre = _texto(nombre, 80) or next((s["nombre"] for s in reversed(sesiones) if s.get("nombre")), "")
    base = f"Ottoman - comentarios de {_nombre_archivo(nombre)} - {datetime.now():%Y-%m-%d}"
    destino = escritorio()
    doc = {
        "formato": FORMATO, "programa": "Ottoman coach emocional", "exportado": _ahora(), "nombre": nombre,
        "categorias_de_falla": FALLAS, "preguntas_de_cierre": PREGUNTAS_CIERRE, "situaciones": SITUACIONES,
        "resumen": _resumen(sesiones),
        "pares_asi_no_asi_si": pares_asi_no_asi_si(sesiones),
        "sesiones": sesiones,
    }
    ruta_json, ruta_html = destino / f"{base}.json", destino / f"{base}.html"
    _escribir(ruta_json, doc)
    ruta_html.write_text(_html(doc), encoding="utf-8")
    return {"carpeta": str(destino), "json": ruta_json.name, "html": ruta_html.name,
            "opiniones": doc["resumen"]["opiniones"]}


def _html(doc: dict) -> str:
    """Versión para leer: se abre con doble clic en cualquier navegador y se puede imprimir."""
    e = lambda s: html.escape(str(s or ""))  # noqa: E731
    falla = {f["clave"]: f["texto"] for f in FALLAS}
    pregunta = {p["clave"]: p["texto"] for p in PREGUNTAS_CIERRE}
    r = doc["resumen"]
    fecha = lambda iso: (iso or "").replace("T", " ")[:16]  # noqa: E731
    partes = [f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Comentarios sobre Ottoman · {e(doc['nombre'])}</title>
<style>
body {{ font: 15px/1.5 "Segoe UI", system-ui, sans-serif; color: #1b2230; background: #f6f4ef; margin: 0; padding: 24px 16px; }}
main {{ max-width: 820px; margin: auto; }}
h1 {{ font-size: 24px; margin: 0 0 4px; }} h2 {{ font-size: 18px; margin: 32px 0 10px; border-bottom: 2px solid #f5b84a; padding-bottom: 4px; }}
h3 {{ font-size: 15px; margin: 18px 0 6px; }} .gris {{ color: #5d6678; }} p {{ margin: 4px 0; }}
.tarjeta {{ background: #fff; border: 1px solid #ddd7ca; border-radius: 10px; padding: 12px 14px; margin: 10px 0; }}
.dijo {{ background: #fdf3df; border-radius: 8px; padding: 6px 10px; }} .resp {{ background: #eef2f7; border-radius: 8px; padding: 6px 10px; margin-top: 6px; }}
.asi-si {{ background: #e7f6ea; border-radius: 8px; padding: 6px 10px; margin-top: 6px; }}
.etiqueta {{ display: inline-block; font-size: 12.5px; padding: 1px 8px; border-radius: 999px; border: 1px solid #c9c1b0; margin: 2px 3px 2px 0; }}
.bien {{ color: #1d7a3a; font-weight: 600; }} .mal {{ color: #b0431f; font-weight: 600; }}
@media print {{ body {{ background: #fff; }} .tarjeta {{ break-inside: avoid; }} }}
</style></head><body><main>
<h1>Comentarios sobre cómo habla Ottoman</h1>
<p class="gris">De {e(doc['nombre']) or 'sin nombre'} · exportado el {e(fecha(doc['exportado']))}</p>
<div class="tarjeta"><p><strong>{r['opiniones']}</strong> respuestas comentadas en {r['sesiones']} sesión(es):
{r['bien']} bien, {r['mal']} para mejorar, {r['reescrituras']} con una versión propia.</p>"""]
    fallas_txt = ", ".join(f"{falla[k]} ({n})" for k, n in r["fallas"].items() if n)
    if fallas_txt:
        partes.append(f"<p>Lo que más falló: {e(fallas_txt)}.</p>")
    partes.append("</div>")
    for i, s in enumerate(doc["sesiones"], 1):
        partes.append(f"<h2>Sesión {i} · {e(fecha(s.get('inicio')))}</h2>")
        if s.get("situaciones_probadas"):
            partes.append("<p><strong>Situaciones probadas:</strong> " +
                          ", ".join(e(x["texto"]) for x in s["situaciones_probadas"]) + ".</p>")
        notas = (s.get("notas_cierre") or {}).get("respuestas") or {}
        if any(notas.values()):
            partes.append('<div class="tarjeta"><h3>Notas al cerrar</h3>')
            for k, v in notas.items():
                if v:
                    partes.append(f"<p class='gris'>{e(pregunta.get(k, k))}</p><p>{e(v)}</p>")
            partes.append("</div>")
        for o in s.get("opiniones", []):
            t = o.get("turno", {})
            valor = {"bien": '<span class="bien">👍 Bien</span>', "mal": '<span class="mal">👎 Para mejorar</span>'}.get(o.get("valoracion"), "")
            etiquetas = "".join(f'<span class="etiqueta">{e(falla.get(f, f))}'
                                f'{": " + e(o["falla_otro"]) if f == "otro" and o.get("falla_otro") else ""}</span>'
                                for f in o.get("fallas", []))
            contexto = " · ".join(x for x in (
                f"emoción leída: {t.get('veredicto', {}).get('emocion') or '—'}",
                f"actitud: {t.get('actitud', {}).get('nombre') or '—'}",
                f"regla {t.get('regla', {}).get('id') or '—'}") if x)
            partes.append(f"""<div class="tarjeta"><p>{valor} <span class="gris">{e(fecha(o.get('fecha')))}</span></p>
<p class="dijo"><strong>La persona:</strong> {e(t.get('persona_dijo'))}</p>
<p class="resp"><strong>Ottoman:</strong> {e(t.get('ottoman_respondio'))}</p>
{f'<p>{etiquetas}</p>' if etiquetas else ''}
{f'<p class="asi-si"><strong>Cómo lo diría yo:</strong> {e(o["reescritura"])}</p>' if o.get('reescritura') else ''}
{f'<p><strong>Comentario:</strong> {e(o["comentario"])}</p>' if o.get('comentario') else ''}
<p class="gris" style="font-size:12.5px">{e(contexto)}</p></div>""")
    partes.append("</main></body></html>")
    return "\n".join(partes)


# ------------------------------------------------------------------ dictado
INSTRUCCION_DICTADO = ("Transcribí textualmente lo que dice la persona en el audio, en español rioplatense. "
                       "Devolvé solo la transcripción, sin comentarios. Si no hay voz, devolvé una cadena vacía.")


def transcribir(llm, wav: bytes, transcriptor=None) -> str:
    """Solo pasa la voz a texto (para dictar comentarios): no analiza ni genera respuesta.
    Primero con la transcripción local (no gasta cuota); si no está lista o falla, con Gemini."""
    if transcriptor is not None and transcriptor.listo:
        from .voz import leer_wav
        try:
            texto = transcriptor.transcribir(leer_wav(wav))
        except Exception:
            texto = None
        if texto is not None:
            return texto.strip()
    if not llm.disponible:
        raise SinDictado("Sin conexión con Gemini no puedo pasar la voz a texto. Escribilo, por favor.")
    partes = [{"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav).decode()}},
              {"text": "Transcribí este audio."}]
    texto = llm._generar(INSTRUCCION_DICTADO, [{"role": "user", "parts": partes}],
                         temperatura=0.0, max_tokens=800, espera=20, uso="analisis")
    return texto.strip().strip('"')


# ------------------------------------------------------------------ rutas
def crear_router(llm, transcriptor=None) -> APIRouter:
    sesion = Sesion()
    router = APIRouter()

    @router.get("/api/feedback")
    def api_feedback():
        return {"fallas": FALLAS, "preguntas": PREGUNTAS_CIERRE, "situaciones": SITUACIONES,
                "escritorio": str(escritorio()), **sesion.estado()}

    @router.post("/api/feedback/opinion")
    async def api_opinion(request: Request):
        try:
            return {"ok": True, "opinion": sesion.opinar(await request.json())}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @router.post("/api/feedback/situacion")
    async def api_situacion(request: Request):
        d = await request.json()
        try:
            return {"probadas": sesion.marcar_situacion(str(d.get("clave")), bool(d.get("probada")))}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @router.post("/api/feedback/cierre")
    async def api_cierre(request: Request):
        d = await request.json()
        ruta = sesion.cerrar(_texto(d.get("nombre"), 80), d.get("respuestas") or {})
        return {"ok": True, "archivo": ruta}

    @router.post("/api/feedback/exportar")
    async def api_exportar(request: Request):
        d = await request.json()
        try:
            return await asyncio.to_thread(exportar, _texto(d.get("nombre"), 80))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @router.post("/api/transcribir")
    async def api_transcribir(audio: UploadFile = File(...)):
        wav = await audio.read()
        if len(wav) < 8000:
            raise HTTPException(400, "Fue muy cortito. Probá de nuevo.")
        try:
            texto = await asyncio.to_thread(transcribir, llm, wav, transcriptor)
        except Exception as e:
            raise HTTPException(503, str(e) if isinstance(e, SinDictado) else
                                f"No pude pasar la voz a texto ({llm._resumir(e)}). Escribilo, por favor.")
        if len(texto) < 2:
            raise HTTPException(400, "No llegué a entender. Probá de nuevo o escribilo.")
        return {"texto": texto}

    return router

"""Servidor local del dashboard: une percepción, reglas, coach y expresión."""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

RAIZ = Path(__file__).resolve().parent.parent
from .rutas import ARCHIVO_CLAVE, EMPAQUETADO  # noqa: E402

load_dotenv(ARCHIVO_CLAVE)

from . import actualizar, entrenamiento, feedback, reglas, tts  # noqa: E402
from .cara import AnalizadorCara  # noqa: E402
from .cuerpo import GESTOS, AnimadorCuerpo, gesto_permitido  # noqa: E402
from .emociones import EMOCIONES, NEGATIVAS, NOMBRES, PESOS, dominante, fusionar, normalizar  # noqa: E402
from .llm import LIMITE_DIARIO_FLASH, CoachLLM, gestos_por_heuristica, mensajes_restantes, uso_de_hoy  # noqa: E402
from .transcripcion import Transcriptor  # noqa: E402
from .voz import AnalizadorVoz, leer_wav  # noqa: E402

app = FastAPI(title="Ottoman Coach Emocional")
cara = AnalizadorCara()
voz = AnalizadorVoz()
llm = CoachLLM()
transcriptor = Transcriptor()   # whisper local: el audio no va a Gemini
try:
    cuerpo: AnimadorCuerpo | None = AnimadorCuerpo()
    cuerpo.iniciar()
    error_cuerpo = None
except Exception as e:  # sin 3D el resto del dashboard sigue funcionando
    cuerpo, error_cuerpo = None, f"{type(e).__name__}: {e}"

sesion = {"historial": [], "emociones": []}
app.include_router(feedback.crear_router(llm, transcriptor))   # opiniones, notas de cierre, exportación y dictado


def _fiabilidad(modalidad: str) -> float:
    """Acierto del modelo personal en validación; sin modelo, las reglas base valen 0,6."""
    modelo = entrenamiento.resumen(modalidad)["modelo"]
    return float(modelo["precision_validacion"]) if modelo else 0.6


def _guardar_clave(clave: str) -> None:
    """Guarda la clave de Gemini en el archivo de configuración, conservando las demás líneas."""
    lineas = ARCHIVO_CLAVE.read_text(encoding="utf-8").splitlines() if ARCHIVO_CLAVE.exists() else []
    lineas = [l for l in lineas if not l.strip().startswith("GEMINI_API_KEY=")] + [f"GEMINI_API_KEY={clave}"]
    ARCHIVO_CLAVE.parent.mkdir(parents=True, exist_ok=True)
    ARCHIVO_CLAVE.write_text("\n".join(lineas) + "\n", encoding="utf-8")


# Al arrancar, preguntar en segundo plano si hay una versión nueva publicada
threading.Thread(target=actualizar.buscar, daemon=True).start()


@app.post("/api/actualizar")
async def api_actualizar():
    if not actualizar.estado().get("puede_instalar"):
        raise HTTPException(400, "Esta copia de Ottoman no se puede actualizar sola.")
    try:
        r = await asyncio.to_thread(actualizar.instalar)
    except Exception as e:
        raise HTTPException(500, str(e))
    actualizar.reiniciar_en(1.0)
    return {"version": r["version"], "mensaje": "Listo. Ottoman se está reiniciando con la versión nueva…"}


@app.post("/api/configuracion")
async def api_configuracion(request: Request):
    """Pantalla de bienvenida: el nombre de la persona y la clave de Gemini."""
    d = await request.json()
    nombre, clave = str(d.get("nombre") or "").strip(), str(d.get("clave") or "").strip()
    if clave:
        problema = await asyncio.to_thread(llm.validar_clave, clave)
        if problema:
            raise HTTPException(400, problema)
    if nombre:
        try:
            entrenamiento.renombrar_perfil(nombre)
        except ValueError as e:
            raise HTTPException(400, str(e))
    if clave:
        _guardar_clave(clave)
        llm.configurar_clave(clave)
    return {"ok": True}


def _estado() -> dict:
    return {
        "version": actualizar.version_local(),
        "empaquetado": EMPAQUETADO,
        "actualizacion": actualizar.estado(),
        "bienvenida": {"falta_nombre": not entrenamiento.nombre_perfil(), "falta_clave": not llm.clave},
        "llm": {"disponible": llm.disponible, "estado": llm.estado, "modelo": llm.modelo or None,
                "ultimo_error": llm.ultimo_error, "uso": uso_de_hoy(), "candidatos": llm.candidatos,
                "limite_flash": LIMITE_DIARIO_FLASH, "restantes": mensajes_restantes(llm.candidatos)},
        "transcripcion": transcriptor.info(),
        "cuerpo": {"disponible": cuerpo is not None and cuerpo.error is None,
                   "error": error_cuerpo or (cuerpo.error if cuerpo else None),
                   "calidad": getattr(cuerpo, "calidad", None)},
        "cara": {"modelo_personal": cara.modelo.disponible(), "datos": entrenamiento.resumen("cara")},
        "voz": {"modelo_personal": voz.modelo.disponible(), "datos": entrenamiento.resumen("voz")},
        "emociones": [{"clave": e, "nombre": NOMBRES[e]} for e in EMOCIONES],
        "pesos": PESOS,
        "reglas": reglas.tabla_reglas(),
        "turnos": len(sesion["historial"]),
        "perfiles": entrenamiento.perfiles(),
        "reconocer": cara.reconocer,
    }


@app.get("/api/estado")
def api_estado():
    return _estado()


# ------------------------------------------------------------------ cara
@app.post("/api/cara")
async def api_cara(request: Request, etiqueta: str | None = None, rafaga: str | None = None):
    """Analiza un cuadro de la cámara. Con `etiqueta` además lo guarda como muestra de entrenamiento."""
    jpeg = await request.body()
    r = await asyncio.to_thread(cara.analizar, jpeg, etiqueta is None)
    guardada = False
    if etiqueta and r.get("detectada"):
        entrenamiento.agregar("cara", etiqueta, rafaga or "r0", r["columnas"], r["valores"])
        if r.get("firma"):
            entrenamiento.acumular_firma([r["firma"]])   # cada captura también enseña a reconocer la cara
        guardada = True
    for clave in ("columnas", "valores", "firma"):
        r.pop(clave, None)
    r["guardada"] = guardada
    antes = entrenamiento.perfil_activo()
    persona = dict(cara.identificar()) if etiqueta is None else {"estado": "reconocido"}
    if entrenamiento.perfil_activo() != antes:
        voz.reiniciar()                                  # otra persona: otra voz de referencia
    persona["perfil"] = entrenamiento.perfil_activo()
    persona["nombre"] = entrenamiento.nombre_perfil()
    r["persona"] = persona
    return r


# ------------------------------------------------------------------ perfiles
@app.get("/api/perfiles")
def api_perfiles():
    return entrenamiento.perfiles()


@app.post("/api/perfiles")
async def api_perfil_nuevo(request: Request):
    d = await request.json()
    try:
        if d.get("id"):
            entrenamiento.activar_perfil(str(d["id"]))
        else:
            entrenamiento.crear_perfil(str(d.get("nombre") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if d.get("registrar_cara"):
        entrenamiento.acumular_firma(cara.firmas_recientes())   # la cara que está ahora frente a la cámara
    cara.olvidar_persona()
    voz.reiniciar()
    return entrenamiento.perfiles()


@app.post("/api/perfiles/soy_yo")
def api_soy_yo():
    """La persona confirma que es la del perfil activo: se refuerza la firma de su cara."""
    entrenamiento.acumular_firma(cara.firmas_recientes())
    cara.olvidar_persona()
    return entrenamiento.perfiles()


@app.post("/api/perfiles/reconocer")
async def api_reconocer(request: Request):
    cara.reconocer = bool((await request.json()).get("activo"))
    cara.olvidar_persona()
    return {"activo": cara.reconocer}


# ------------------------------------------------------------------ turno completo
# Qué respuesta va con cada emoción si gana una de las reglas R4 a R7
_ACTITUD_DE = {"ANSIEDAD": "CALMA", "TRISTEZA": "CALIDA", "ENOJO": "SERIA", "ALEGRIA": "ALEGRE"}


def _pistas_previas(r_cara: dict | None, r_voz: dict | None) -> dict:
    """Lo que se sabe ANTES del pedido a Gemini, para que cada respuesta candidata ya lo tenga en cuenta.

    La actitud se decide después (con las palabras), así que todo se expresa por actitud: si gana
    esa actitud, es porque se cumplió la condición que la habilita.
    """
    # Ottoman no interroga: con una emoción negativa (CALMA, CALIDA, SERIA) solo puede preguntar si no
    # preguntó en sus dos turnos anteriores; si no, basta con que no haya preguntado en el último.
    recientes = ["?" in h["robot"] for h in sesion["historial"][-2:]]
    estricta, suelta = not any(recientes), not (recientes and recientes[-1])
    preguntas = {a: (estricta if a in ("CALMA", "CALIDA", "SERIA") else suelta)
                 for a in ("CALMA", "CALIDA", "SERIA", "ALEGRE", "CURIOSA")}
    lecturas = {}
    for modalidad, r in (("voz", r_voz), ("cara", r_cara)):
        if r and r.get("probs") and r.get("calidad", 0) > 0.05:
            lecturas[modalidad] = dominante(normalizar(r["probs"]))
    # Cada tanto puede comentar, como amigo, lo que nota en la cara o en la voz (si coincide con el veredicto)
    comentarios = {}
    if len(sesion["historial"]) % 3 == 1:
        como = {"TRISTEZA": "apagada", "ANSIEDAD": "acelerada", "ENOJO": "tensa", "ALEGRIA": "contenta"}
        for modalidad, parte in (("voz", "la voz"), ("cara", "la cara")):
            e, p = lecturas.get(modalidad, ("NEUTRO", 0))
            if e in como and p >= 0.6:
                comentarios.setdefault(_ACTITUD_DE[e], f"le notás {parte} {como[e]}")
    # Posible incongruencia (R2 → CURIOSA): la cara o la voz muestran con claridad una emoción negativa
    incongruencia = next((f"su {'cara' if m == 'cara' else 'voz'} muestra {NOMBRES[e].lower()}"
                          for m, (e, p) in lecturas.items() if e in NEGATIVAS and p >= 0.70), None)
    previas = sesion["emociones"][-2:]
    return {"preguntas": preguntas, "comentarios": comentarios, "incongruencia": incongruencia,
            "varios_turnos_mal": len(previas) == 2 and all(e in NEGATIVAS for e in previas)}


@app.post("/api/turno")
async def api_turno(texto: str | None = Form(None), audio: UploadFile | None = File(None),
                    usar_camara: bool = Form(False), ventana: float = Form(8.0),
                    voz_caricatura: bool = Form(True)):
    t0 = time.time()
    wav = await audio.read() if audio is not None else None
    if not wav and not (texto and texto.strip()):
        raise HTTPException(400, "Mandá un texto o un audio.")
    if cuerpo:
        cuerpo.fijar(modo="pensando")

    # 1) Percepción local: voz (señal), transcripción con whisper y cara (ventana de los últimos segundos)
    dicho_local, origen_transcripcion = None, None
    r_voz = None
    if wav:
        try:
            senal = leer_wav(wav)
        except Exception:
            senal = None   # sin señal legible, que lo intente Gemini
        r_voz, dicho_local = await asyncio.gather(asyncio.to_thread(voz.analizar, wav),
                                                  asyncio.to_thread(transcriptor.transcribir, senal))
        if dicho_local is not None:
            origen_transcripcion = f"local (whisper {transcriptor.nombre}, {transcriptor.dispositivo}, {transcriptor.ultimo_tiempo} s)"
            if not dicho_local:
                if cuerpo:
                    cuerpo.fijar(modo="reposo")
                return {"entendido": False, "aviso": "No llegué a entender el audio. ¿Podés repetirlo o escribirlo?"}
    r_cara = cara.resumen_ventana(ventana) if usar_camara else None
    # Una señal poco confiable pesa menos: su peso se multiplica por el acierto de su modelo
    if r_cara:
        r_cara["calidad"] *= _fiabilidad("cara")
    if r_voz:
        r_voz["calidad"] *= _fiabilidad("voz")

    # 2) Un solo pedido a Gemini: lee las palabras y redacta una respuesta por actitud candidata.
    # Si whisper no pudo, el audio va en este mismo pedido y lo transcribe Gemini.
    pistas = _pistas_previas(r_cara, r_voz)
    analisis = await asyncio.to_thread(llm.conversar, dicho_local or (texto or "").strip() or None,
                                       wav if dicho_local is None else None, sesion["historial"], pistas)
    dicho = analisis["transcripcion"]
    if not dicho:
        if cuerpo:
            cuerpo.fijar(modo="reposo")
        aviso = (f"Gemini no pudo procesar el audio ({llm.ultimo_error}). Probá de nuevo o escribilo."
                 if llm.disponible and llm.ultimo_error else
                 "No llegué a entender el audio. ¿Podés repetirlo o escribirlo?" if llm.disponible else
                 "Sin Gemini y sin la transcripción local no puedo entender audio. Escribime el mensaje en el chat.")
        return {"entendido": False, "aviso": aviso}
    if wav and not origen_transcripcion:
        origen_transcripcion = analisis["origen"]

    # 3) Veredicto: fusión de las señales disponibles
    veredicto = fusionar(
        {"texto": {"probs": analisis["probs"], "calidad": 1.0}, "cara": r_cara, "voz": r_voz},
        intensidad_texto=analisis["intensidad"],
        activacion_voz=r_voz["activacion"] if r_voz else None,
        afirma_estar_bien=bool(analisis.get("dice_estar_bien")),
    )

    # 4) Reglas: actitud del coach. Recién ahora se sabe qué respuesta de las candidatas se dice.
    decision = reglas.decidir(veredicto, dicho, analisis, sesion["emociones"])
    if decision["actitud"] == "CUIDADO":
        respuesta, origen = reglas.MENSAJE_CUIDADO, "mensaje fijo de seguridad"   # R1: no lo redacta la IA
        frases = gestos_por_heuristica(respuesta)
    elif (analisis.get("respuestas") or {}).get(decision["actitud"]):
        frases, origen = analisis["respuestas"][decision["actitud"]], analisis["origen"]
    else:
        _, origen, frases = llm.respaldo(decision)
    if decision["actitud"] != "CUIDADO" and any(m["id"] == "M1" and m["activo"] for m in decision["modificadores"]):
        frases = reglas.asegurar_limite_medico(frases)
    respuesta = " ".join(f["texto"] for f in frases)
    # La actitud filtra los gestos: una actitud seria no festeja, una calma no enfatiza
    for f in frases:
        f["gesto"] = gesto_permitido(f["gesto"], decision["actitud"])
        f["nombre"] = GESTOS[f["gesto"]]["nombre"]

    # 5) Voz de Ottoman
    archivo = await tts.sintetizar(respuesta, decision["voz"], voz_caricatura)

    sesion["historial"].append({"usuario": dicho, "robot": respuesta})
    sesion["emociones"].append(veredicto["emocion"])
    if cuerpo:
        cuerpo.fijar(modo="reposo", actitud=decision["actitud"], expresividad=decision["expresividad"])

    return {
        "entendido": True,
        "id": uuid.uuid4().hex[:8],
        "usuario": dicho,
        "respuesta": respuesta,
        "frases": frases,
        "caricatura": voz_caricatura,
        "origen_respuesta": origen,
        "audio": f"/audio/{archivo}" if archivo else None,
        "veredicto": veredicto,
        "decision": decision,
        "texto": {"origen": analisis["origen"], "registro": analisis.get("registro"), "trato": analisis.get("trato")},
        "voz_usuario": ({k: r_voz[k] for k in ("rasgos", "activacion", "fuente")} if r_voz else None),
        "cara_usuario": ({"cuadros": r_cara["cuadros"]} if r_cara else None),
        "llm_error": llm.ultimo_error,
        "respaldo": (llm.respaldo_por or "Gemini no mandó esa respuesta") if origen.startswith("respaldo") else None,
        "transcripcion": origen_transcripcion,
        "cuota": {"restantes": mensajes_restantes(llm.candidatos), "uso": uso_de_hoy(),
                  "candidatos": llm.candidatos, "limite_flash": LIMITE_DIARIO_FLASH},
        "segundos": round(time.time() - t0, 2),
    }


@app.post("/api/reiniciar")
def api_reiniciar():
    sesion["historial"].clear()
    sesion["emociones"].clear()
    voz.reiniciar()
    if cuerpo:
        cuerpo.fijar(modo="reposo", actitud="CURIOSA", expresividad=0.6)
    return {"ok": True}


# ------------------------------------------------------------------ cuerpo 3D
@app.post("/api/cuerpo")
async def api_cuerpo(request: Request):
    d = await request.json()
    if cuerpo:
        cuerpo.fijar(modo=d.get("modo"), actitud=d.get("actitud"), expresividad=d.get("expresividad"),
                     guion=d.get("guion"))
        return cuerpo.estado()
    return {"modo": None}


@app.post("/api/camara")
async def api_camara(request: Request):
    d = await request.json()
    if not cuerpo:
        return {}
    return cuerpo.camara(str(d.get("accion")), float(d.get("dx") or 0), float(d.get("dy") or 0))


@app.post("/api/ojos")
async def api_ojos(request: Request):
    d = await request.json()
    if cuerpo:
        cuerpo.ojos(str(d.get("diseno") or "capsula"))
    return {}


@app.get("/sim/stream")
async def sim_stream():
    if not cuerpo:
        raise HTTPException(503, "Simulador 3D no disponible")

    async def cuadros():
        ultimo = None
        while True:
            j = cuerpo.jpeg()
            if j and j is not ultimo:
                ultimo = j
                yield b"--cuadro\r\nContent-Type: image/jpeg\r\n\r\n" + j + b"\r\n"
            await asyncio.sleep(1 / 30)

    return StreamingResponse(cuadros(), media_type="multipart/x-mixed-replace; boundary=cuadro")


@app.get("/sim/cuadro.jpg")
def sim_cuadro():
    if not cuerpo or not cuerpo.jpeg():
        raise HTTPException(503, "Simulador 3D no disponible")
    return Response(cuerpo.jpeg(), media_type="image/jpeg")


# ------------------------------------------------------------------ datos propios
@app.post("/api/voz_muestra")
async def api_voz_muestra(etiqueta: str = Form(...), audio: UploadFile = File(...)):
    r = await asyncio.to_thread(voz.analizar, await audio.read())
    if not r:
        raise HTTPException(400, "El audio es muy corto o no se escucha voz.")
    entrenamiento.agregar("voz", etiqueta, uuid.uuid4().hex[:8], r["columnas"], r["valores"])
    return {"ok": True, "datos": entrenamiento.resumen("voz")}


@app.post("/api/entrenar/{modalidad}")
async def api_entrenar(modalidad: str):
    if modalidad not in ("cara", "voz"):
        raise HTTPException(404)
    try:
        return await asyncio.to_thread(entrenamiento.entrenar, modalidad)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/borrar/{modalidad}")
def api_borrar(modalidad: str):
    if modalidad not in ("cara", "voz"):
        raise HTTPException(404)
    entrenamiento.borrar(modalidad)
    return {"ok": True}


# ------------------------------------------------------------------ archivos
@app.get("/audio/{nombre}")
def audio(nombre: str):
    ruta = tts.DIR_AUDIO / Path(nombre).name
    if not ruta.exists():
        raise HTTPException(404)
    return FileResponse(ruta, media_type="audio/mpeg")


@app.get("/")
def inicio():
    """Sirve la página con la versión de cada archivo en su dirección, para que el navegador
    nunca use una copia vieja guardada en caché después de un cambio."""
    html = (RAIZ / "web" / "index.html").read_text(encoding="utf-8")
    for archivo in ("estilo.css", "ojos.js", "app.js", "feedback.js", "bienvenida.js"):
        version = int((RAIZ / "web" / archivo).stat().st_mtime)
        html = html.replace(f"/web/{archivo}", f"/web/{archivo}?v={version}")
    return Response(html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.exception_handler(Exception)
async def error_general(request: Request, exc: Exception):
    return JSONResponse({"detail": f"{type(exc).__name__}: {exc}"}, status_code=500)


app.mount("/web", StaticFiles(directory=RAIZ / "web"), name="web")

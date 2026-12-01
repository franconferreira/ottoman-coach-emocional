# Ottoman · coach emocional

Guía para quien trabaje en este repositorio (personas o Claude). Leela entera antes de tocar código.

## Qué es

Ottoman es el robot humanoide Unitree G1 de la UADE convertido en un "pato de goma para las emociones": alguien con
quien hablar de lo que uno siente, sin juicio y sin apuro. El usuario objetivo es una persona a la que le cuesta
contarle a otra gente cómo está y prefiere empezar con un robot.

Ottoman **no es un profesional de la salud**: nunca diagnostica, nunca recomienda medicación ni tratamientos, y ante
señales de riesgo deja el rol de compañero y deriva a ayuda humana (regla R1, mensaje fijo que no redacta la IA).
Esta restricción no se negocia en ningún cambio.

Nació como TPO de Inteligencia Artificial (UADE, 2.º cuatrimestre 2026); hoy sigue como proyecto propio de Franco.

## Cómo correrlo

- Windows: doble clic en `INICIAR_OTTOMAN.bat`. Crea `.venv` e instala `requirements.txt` la primera vez, copia
  `.env.example` a `.env` y abre `http://127.0.0.1:8765`. Corre con `--reload` sobre `coach/`.
- A mano: `.venv\Scripts\python.exe -m uvicorn coach.servidor:app --host 127.0.0.1 --port 8765`
- La clave de Gemini va en `.env` (`GEMINI_API_KEY`). **Nunca** se commitea: el repositorio es público.
- Cámara y micrófono los pide el navegador; en `localhost` funcionan sin https.

## Arquitectura

Un turno: la persona habla o escribe → **percepción** → **veredicto** → **reglas** → **coach** → **expresión**.

| Archivo | Qué hace |
|---|---|
| `coach/servidor.py` | FastAPI. Une todo; `POST /api/turno` es el ciclo completo. Estado global de una sola sesión (un usuario a la vez). |
| `coach/cara.py` | MediaPipe Face Landmarker (52 blendshapes) + reglas base + modelo personal. También la "firma" facial para reconocer a la persona. |
| `coach/voz.py` | Rasgos de la voz (tono, ritmo, pausas, timbre en 20 bandas mel; sin volumen absoluto) + modelo personal. |
| `coach/llm.py` | Gemini, **un pedido por turno**: `conversar()` clasifica las palabras y redacta una respuesta por cada actitud candidata (con un gesto por frase); las reglas eligen después cuál se dice. Streaming (detecta un modelo trabado a los 10 s), cadena de modelos con respaldo, contador de pedidos (`mensajes_restantes()`) y respaldo local sin internet. |
| `coach/transcripcion.py` | Transcripción local de la voz con faster-whisper (`small`; GPU si anda, si no CPU int8). El modelo se baja una vez a `modelos/whisper/`. Si falla, el audio va a Gemini en el mismo pedido. |
| `coach/emociones.py` | Cinco emociones (ALEGRIA, TRISTEZA, ENOJO, ANSIEDAD, NEUTRO) y la fusión: texto 50%, cara 30%, voz 20%, cada señal multiplicada por el acierto de su modelo. |
| `coach/reglas.py` | Sistema de reglas R1–R8 + modificadores M1–M3 que eligen la actitud: CALMA, CALIDA, ALEGRE, SERIA, CURIOSA, CUIDADO. Define voz, ojos y léxico de cada una. |
| `coach/cuerpo.py` | Animación cinemática del G1 en MuJoCo: gestos de cuerpo entero por frase, ojos 3D en la cabeza, cámara movible, fondo "atardecer". |
| `coach/tts.py` | Voz con edge-tts (`es-AR-TomasNeural`). Modo caricatura: tono +20 Hz, velocidad +14%. |
| `coach/entrenamiento.py` | Perfiles por persona, muestras y entrenamiento (regresión logística vs. MLP, validación cruzada por ráfagas). |
| `coach/rutas.py` | Dónde vive cada cosa. En el repositorio, `datos/`, `modelos/` y `.env`; en el paquete instalable (trae `python/`), los datos de la persona van a `%LOCALAPPDATA%\Ottoman` para que las actualizaciones no los borren. `OTTOMAN_DATOS` fuerza otra carpeta (útil para probar una instalación nueva sin tocar tus datos). |
| `coach/actualizar.py` | Busca el último Release de GitHub; si es más nuevo que `version.json`, el dashboard ofrece "Actualizar ahora": baja solo `coach/` y `web/`, guarda la versión anterior en `anterior/` y reinicia (código de salida 3). Si cambió `requirements.txt`, manda a bajar el paquete completo. |
| `paquete/` | `empaquetar.py` arma `dist/Ottoman.zip` (Python embebido + librerías copiadas del `.venv` + programa + modelos, sin datos personales); `Abrir Ottoman.bat` e `iniciar.py` son el lanzador de doble clic. |
| `web/bienvenida.js` | Pantalla de bienvenida (nombre y clave de Gemini, con aviso de qué datos salen de la PC) y aviso de versión nueva. |
| `web/index.html`, `app.js`, `estilo.css` | Dashboard. Los efectos de la voz de caricatura (megáfono, saturación, eco) se aplican en el navegador. |
| `web/ojos.js` | Ojos del panel: nueve diseños, cambio por parpadeo, uno por frase según el gesto. |
| `entorno/` | Simulador de la cátedra. **No se modifica**: el fondo y los ojos se aplican en tiempo de ejecución. |

Datos: `datos/perfiles.json` y `datos/perfiles/<id>/` (muestras numéricas, nunca fotos ni audios);
`modelos/perfiles/<id>/` (modelos entrenados). El perfil `p1` es Franco.

## Decisiones tomadas (no revertir sin hablarlo)

**Cómo habla Ottoman** (`REGLAS_FIJAS` en `llm.py`)
- Amigo jovial y tranquilo, rioplatense con voseo. Nada de tono de consultorio ni de recursos humanos.
- No interroga: si la persona está mal, casi no pregunta y la deja abrirse a su ritmo. Varía los cierres.
- Nunca le dice a la persona cómo está si ella no lo contó. Saludos y charla liviana se contestan como tales.
- 2 o 3 oraciones, 45 palabras como máximo. Sin listas, emojis ni markdown (se dice en voz alta).
- La actitud la deciden las **reglas**, no el modelo de lenguaje: así la decisión es explicable.

**Expresión**
- Voz: la identidad queda fija; la actitud solo mueve un poco velocidad y tono, y cambia el "color".
- Ojos: un solo celeste (`#38bdf8`), sin pupilas, sin latir. Solo cambian de tamaño para enfatizar.
- Cuerpo: Ottoman es diestro; los gestos atados al contenido de cada frase; la actitud filtra cuáles se permiten.

**Interfaz** (paleta "azul noche y ámbar", variables en `estilo.css`)
- Fondo azul oscuro; paneles gris pizarra (se separan por luminosidad).
- Ámbar = acciones y decisiones. Celeste = solo Ottoman. Verde, amarillo y rojo = estado. Colores de emoción = solo el veredicto.

**Gemini**
- Capa gratuita: unos 20 pedidos por día por modelo "flash"; la cuota se reinicia a la medianoche del Pacífico.
- No se hacen pedidos de prueba al arrancar. Antes de un cambio que gaste pedidos en pruebas, avisar.
- Un pedido por turno: análisis + cinco respuestas candidatas (CALMA, CALIDA, ALEGRE, SERIA, CURIOSA). CUIDADO no se
  pide: es el mensaje fijo de R1. M1 se asegura después con una frase fija si la respuesta elegida no deriva.
- No usar `propertyOrdering` en el esquema de respuesta: con objetos anidados Gemini se colgaba.
- El dashboard muestra "Te quedan ~N mensajes hoy" (verde, ámbar con 10 o menos, rojo con 3 o menos) y avisa en
  el chat cuando Ottoman pasa al respaldo local y cuando vuelve Gemini.

**Versiones**
- `version.json` lleva la versión. Para publicar una: subir el número, hacer commit, crear el Release `vX.Y.Z` en
  GitHub con una nota de cambios en castellano simple (la lee el tester en el aviso) y, si cambiaron las librerías,
  adjuntar un `Ottoman.zip` nuevo armado con `paquete/empaquetar.py`.

## Convenciones

- Todo en castellano: código, comentarios, interfaz y commits.
- Commits chicos y descriptivos; una rama por tema. No hacer commit ni push sin que Franco lo pida.
- Nunca commitear `.env`, claves ni datos de otras personas (el repositorio es público).
- Probar en el navegador antes de dar algo por terminado. Si algo no se pudo probar (cámara, micrófono, audio), decirlo.

## Hoja de ruta

Próximo hito: que lo pruebe un profesor de Liderazgo y Negociación (sabe de coaching, no de computación) en su
propia PC y dé feedback sobre cómo habla el coach. Tiene Windows (PC de escritorio y notebook) y **no tiene placa
de video instalada**: todo lo que corra en su máquina tiene que andar en CPU, incluido el 3D en gráficos integrados.
Su Chromebook no está soportada. El "cerebro" en su PC es Gemini: un modelo de lenguaje local no es viable sin placa.

1. **Transcripción local de la voz** (faster-whisper; GPU si hay, CPU si no) para sacar el audio de Gemini,
   **un solo pedido por turno** (analizar y responder juntos) y **cartel claro de cuota** ("te quedan ~N mensajes").
2. **Feedback estructurado** por respuesta: 👍/👎, qué falló (categorías), "cómo lo dirías vos" (reescritura) y
   comentario libre, escrito o dictado. Más notas generales al cerrar la sesión y una lista de situaciones para probar.
   Botón "Exportar mis comentarios" que deja un archivo en el Escritorio. Las reescrituras son ejemplos
   "así no / así sí" para mejorar las instrucciones y, más adelante, ajustar un modelo local.
3. **Paquete para instalar sin saber computación**: zip en un Release de GitHub con Python y dependencias
   incluidos, un doble clic para abrir, pantalla de bienvenida (nombre y clave pegada en un campo), datos guardados
   fuera de la carpeta del programa y aviso de actualización. Guía en PDF con capturas.
4. **Actualizaciones**: el programa compara su versión con el último Release; si hay una nueva, ofrece
   "Actualizar" y baja solo el código (pocos MB), no Python ni las librerías. Si falla, conserva la versión anterior.
5. Con suficientes reescrituras del profesor: evaluar un modelo local ajustado.

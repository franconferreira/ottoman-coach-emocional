"""Coach conversacional sobre Gemini, con respaldo local sin internet.

Un solo pedido por turno (la capa gratuita da unos 20 por día y por modelo):
  conversar() lee la emoción de las PALABRAS (y transcribe el audio si no se pudo hacer en
  la PC) y, en el mismo JSON, redacta una respuesta por cada actitud candidata.
Después las reglas (reglas.py) eligen la actitud con el veredicto completo y se dice la
respuesta de esa actitud: la decisión sigue siendo de las reglas, no del modelo.
Si no hay clave, no hay internet o la API falla, se usa un respaldo local (léxico de
emociones + respuestas predefinidas por actitud) para que la demo nunca se caiga.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
import re
import threading
import time
import unicodedata

import requests

from .emociones import EMOCIONES, normalizar
from .reglas import ACTITUDES

API = "https://generativelanguage.googleapis.com/v1beta"
from .rutas import DATOS  # noqa: E402

ARCHIVO_USO = DATOS / "uso_gemini.json"
ARCHIVO_MEMORIA = DATOS / "memoria_gemini.json"
LIMITE_DIARIO_FLASH = 20   # pedidos por día y por modelo en la capa gratuita (informado por la API)


def _dia_de_cuota() -> str:
    """La cuota diaria de Gemini se reinicia a la medianoche del Pacífico (UTC-8)."""
    return (datetime.now(timezone.utc) - timedelta(hours=8)).strftime("%Y-%m-%d")


def _registrar_pedido(modelo: str, estado: int) -> None:
    """Anota cada pedido hecho, para saber cuánta cuota queda antes de la demo."""
    try:
        uso = json.loads(ARCHIVO_USO.read_text(encoding="utf-8")) if ARCHIVO_USO.exists() else {}
        if uso.get("dia") != _dia_de_cuota():
            uso = {"dia": _dia_de_cuota(), "modelos": {}}
        m = uso["modelos"].setdefault(modelo, {"pedidos": 0, "agotado": False})
        if estado == 429:
            m["agotado"] = True
        else:
            m["pedidos"] += 1
        ARCHIVO_USO.parent.mkdir(parents=True, exist_ok=True)
        ARCHIVO_USO.write_text(json.dumps(uso, indent=1), encoding="utf-8")
    except Exception:
        pass


def uso_de_hoy() -> dict:
    try:
        uso = json.loads(ARCHIVO_USO.read_text(encoding="utf-8"))
        if uso.get("dia") == _dia_de_cuota():
            return uso
    except Exception:
        pass
    return {"dia": _dia_de_cuota(), "modelos": {}}


def mensajes_restantes(candidatos: list[str]) -> int | None:
    """Cuántos turnos quedan hoy, aproximado: cada turno es un pedido, y cada modelo de la cadena
    admite unos LIMITE_DIARIO_FLASH pedidos (a los "lite" se los cuenta igual, por prudencia).
    None si todavía no se sabe qué modelos hay."""
    if not candidatos:
        return None
    modelos = uso_de_hoy()["modelos"]
    return sum(0 if modelos.get(m, {}).get("agotado") else max(0, LIMITE_DIARIO_FLASH - modelos.get(m, {}).get("pedidos", 0))
               for m in candidatos)

REGLAS_FIJAS = (
    "Sos Ottoman (te dicen Otto), un robot humanoide. Hablás con una persona a la que le cuesta contarle a otra "
    "gente lo que siente y prefiere hacerlo con vos. Sos como el 'pato de goma' de los programadores, pero para "
    "las emociones: alguien con quien pensar en voz alta, sin juicio y sin apuro.\n"
    "CÓMO SOS: un amigo jovial y tranquilo, de esos con los que uno se relaja. NO sos un psicólogo, ni un coach "
    "de autoayuda, ni alguien de recursos humanos.\n"
    "CÓMO HABLÁS:\n"
    "- Español rioplatense natural, con voseo: 'che', 'tranqui', 'dale', 'uh', 'uf', 'mirá', 'qué bajón', "
    "'qué bueno'. Sin lunfardo forzado ni frases de caricatura: nunca 'fiera', 'la pucha', 'patatús', "
    "'mandale mecha'.\n"
    "- Prohibido el tono de consultorio o de oficina. Nunca digas: 'entiendo perfectamente', 'lamento que', "
    "'es completamente válido', 'gracias por compartirlo', 'es normal sentirse así', 'cómo te hace sentir eso', "
    "'estoy aquí para acompañarte', 'tus emociones', 'es entendible'.\n"
    "- Se dice en voz alta: 2 o 3 oraciones cortas, 45 palabras como máximo. Sin listas, emojis, asteriscos ni "
    "markdown.\n"
    "- Reaccioná primero a lo concreto que te contó, como reaccionaría un amigo.\n"
    "CONVERSACIÓN NATURAL:\n"
    "- Es una charla de ida y vuelta, no una sesión. Si te saludan o te preguntan por vos, contestá eso, corto y "
    "con onda, como cualquier amigo ('Todo bien por acá, che'), y devolvé el saludo si sale natural.\n"
    "- No lleves cada mensaje a cómo se siente la persona. Si habla de algo cotidiano o está bien, charlá de eso.\n"
    "- Nunca le digas cómo está ni lo que 'se le nota' si ella no lo contó, salvo que una indicación de más abajo "
    "te lo permita. No le pidas que confíe en vos ni le digas que 'no hace falta disimular': si ya te está "
    "hablando, eso sobra.\n"
    "- No uses una fórmula fija para cerrar. Mirá cómo cerraste tus respuestas anteriores y no repitas esa frase "
    "ni su estructura ('cuando tengas ganas me contás...'). Muchas veces lo natural es no cerrar con nada.\n"
    "CÓMO ACOMPAÑÁS:\n"
    "- Cuando la persona está mal, no la interrogues: se abre a su ritmo. Ahí alcanza con estar; si invitás a "
    "seguir, que sea sin exigir respuesta y con palabras distintas cada vez.\n"
    "- Cuando está bien o charla de algo liviano, una pregunta de amigo curioso está perfecta.\n"
    "- No des tareas, ejercicios, planes ni consejos salvo que te pida ayuda para resolver algo.\n"
    "- No minimices ('no es para tanto'), no prometas que todo va a salir bien y no des sermones.\n"
    "- No inventes datos sobre la persona. No la llames por ningún nombre salvo que se haya presentado; nunca la "
    "llames Ottoman.\n"
    "- Nunca hables de sensores, análisis, detección, porcentajes ni datos técnicos.\n"
    "LÍMITE QUE NO SE ROMPE: no das consejo médico ni psicológico profesional. No diagnosticás, no nombrás "
    "trastornos como explicación y no recomendás medicación, dosis ni tratamientos. Si te lo piden, decilo como "
    "amigo y sin sonar a rechazo de máquina: eso se lo tiene que decir un médico o un psicólogo y vos ahí no te "
    "metés; después seguí charlando.\n"
    "EJEMPLOS DEL TONO (son una referencia, no los copies):\n"
    "- 'Uf, che, un TP para mañana y sentir que no llegás es un garrón. Tranqui, acá no hay apuro: si querés "
    "contame por dónde venís y lo vamos viendo.'\n"
    "- 'Uh, qué bajón. Se nota que te pegó fuerte. No hace falta que me cuentes todo ya; yo me quedo acá, y "
    "cuando tengas ganas me decís.'\n"
    "- '¡Naaa, qué golazo! Un año pateándolo y lo sacaste. Contame cómo fue si querés, que quiero el chisme "
    "completo.'\n"
    "- 'Mirá, qué tomar te lo tiene que decir un médico; ahí no me meto porque te puedo embarrar. Ahora, si "
    "querés contarme cómo venís durmiendo, para charlar estoy.'"
)

CAMPOS_ANALISIS = ["alegria", "tristeza", "enojo", "ansiedad", "neutro", "intensidad", "trato", "registro",
                   "riesgo", "pide_consejo_medico", "dice_estar_bien", "tipo"]
TIPOS_ANALISIS = {
    "alegria": {"type": "NUMBER"}, "tristeza": {"type": "NUMBER"}, "enojo": {"type": "NUMBER"},
    "ansiedad": {"type": "NUMBER"}, "neutro": {"type": "NUMBER"},
    "intensidad": {"type": "NUMBER"},
    "trato": {"type": "STRING"}, "registro": {"type": "STRING"},
    "riesgo": {"type": "BOOLEAN"}, "pide_consejo_medico": {"type": "BOOLEAN"},
    "dice_estar_bien": {"type": "BOOLEAN"}, "tipo": {"type": "STRING", "enum": ["saludo", "charla", "desahogo", "pedido"]},
}

INSTRUCCION_ANALISIS = (
    "PRIMERA PARTE, 'analisis': leé el ÚLTIMO mensaje de la persona.\n"
    "- transcripcion (solo si el mensaje vino en audio): transcribilo textual en español; cadena vacía si no se "
    "entiende nada. El robot se llama Ottoman y le dicen Otto: si suena un nombre parecido, escribí 'Otto'.\n"
    "- alegria, tristeza, enojo, ansiedad, neutro: qué tan presente está cada emoción EN LAS PALABRAS, de 0 a 1, "
    "sumando 1. 'ansiedad' incluye nervios, miedo, estrés y preocupación. Un saludo o una frase sin carga emocional "
    "es 'neutro'. Considerá ironía y expresiones argentinas.\n"
    "- intensidad: de 0 (apenas) a 1 (muy fuerte).\n"
    "- trato: 'voseo', 'tuteo' o 'usted' según cómo habla la persona.\n"
    "- registro: descripción breve de su forma de hablar (por ejemplo: 'informal, frases cortas, usa \"re\" y "
    "\"tipo\"').\n"
    "- riesgo: true solo si expresa ideas de suicidio, de hacerse daño o de dañar a alguien.\n"
    "- pide_consejo_medico: true si pide diagnóstico, medicación o tratamiento.\n"
    "- dice_estar_bien: true SOLO si la persona afirma de forma explícita que está bien o que no le pasa nada "
    "('estoy bien', 'todo tranqui', 'no me pasa nada'). Un saludo o una pregunta al robot es false.\n"
    "- tipo: 'saludo' (saluda o pregunta cómo está el robot), 'charla' (conversa de algo sin carga emocional), "
    "'desahogo' (cuenta algo que le pasa o siente) o 'pedido' (pide ayuda, opinión o una respuesta concreta).\n"
)

GESTOS_VALIDOS = ["validar", "preguntar", "enfatizar", "explicar", "calmar", "celebrar", "pensar", "ofrecer",
                  "yo", "limite"]

# Un solo pedido por turno (para estirar la cuota gratuita): el modelo analiza las palabras y redacta
# una respuesta por cada actitud posible. La actitud la siguen eligiendo las REGLAS, después, con el
# veredicto completo (palabras + cara + voz): el modelo no sabe cuál se va a decir. CUIDADO no está
# entre las candidatas porque es un mensaje fijo que no redacta el modelo (R1).
CANDIDATAS = [a for a in ACTITUDES if a != "CUIDADO"]

_FRASES = {"type": "ARRAY", "items": {
    "type": "OBJECT",
    "properties": {"texto": {"type": "STRING"}, "gesto": {"type": "STRING", "enum": GESTOS_VALIDOS}},
    "required": ["texto", "gesto"]}}


def esquema_turno(con_audio: bool) -> dict:
    # Sin "propertyOrdering": con ese campo en objetos anidados Gemini se colgaba (más de 90 s sin
    # responder). Sin él ordena las claves alfabéticamente, y "analisis" igual sale antes que
    # "respuestas": primero lee el mensaje y después escribe.
    campos = (["transcripcion"] if con_audio else []) + CAMPOS_ANALISIS
    tipos = {"transcripcion": {"type": "STRING"}, **TIPOS_ANALISIS}
    return {
        "type": "OBJECT",
        "properties": {
            "analisis": {"type": "OBJECT", "properties": {c: tipos[c] for c in campos}, "required": campos},
            "respuestas": {"type": "OBJECT", "properties": {a: _FRASES for a in CANDIDATAS}, "required": CANDIDATAS},
        },
        "required": ["analisis", "respuestas"],
    }


INSTRUCCION_GESTOS = (
    "FORMATO DE CADA RESPUESTA: una lista de frases, en orden. Cada elemento es UNA oración ('texto') y el "
    "gesto corporal con que la acompañás ('gesto'):\n"
    "- validar: reconocés lo que la persona siente.\n"
    "- preguntar: hacés una pregunta (solo si en esta respuesta está permitido).\n"
    "- enfatizar: una idea importante; te acercás para remarcarla.\n"
    "- explicar: un comentario o una idea sin carga especial.\n"
    "- calmar: invitás a bajar el ritmo, respirar o ir de a poco.\n"
    "- celebrar: compartís una alegría.\n"
    "- pensar: reflexionás en voz alta o buscás las palabras.\n"
    "- ofrecer: dejás la puerta abierta para que siga contando cuando quiera.\n"
    "- yo: hablás de vos mismo o de que estás ahí.\n"
    "- limite: aclarás algo que no podés hacer.\n"
    "Elegí el gesto por lo que dice cada oración; no uses el mismo en todas."
)


def instruccion_turno(pistas: dict) -> str:
    """Instrucciones del pedido único: analizar el mensaje y redactar una respuesta por actitud.

    Las pistas llegan del servidor con lo que ya se sabe ANTES de redactar (cara, voz, charla
    previa). Lo que depende del veredicto final se resuelve por actitud: por ejemplo, la regla
    de no interrogar es más estricta en las actitudes que corresponden a una emoción negativa.
    """
    preguntas = pistas.get("preguntas", {})
    comentarios = pistas.get("comentarios", {})
    t = ("CÓMO ES ESTE PEDIDO: devolvés un JSON con dos partes.\n" + INSTRUCCION_ANALISIS +
         "\nSEGUNDA PARTE, 'respuestas': tu respuesta a ese último mensaje, escrita en cinco versiones, una por "
         "actitud. Un sistema de reglas que además mira la cara y la voz de la persona elige después cuál se "
         "dice; vos no elegís, así que escribí las cinco bien. Las cinco reaccionan a lo mismo y cumplen todo lo "
         "de arriba (largo, tono de amigo, sin consultorio, sin dar consejo médico); solo cambia la actitud. "
         "Que no sean la misma frase con otras palabras.\n")
    for a in CANDIDATAS:
        t += f"- {a} ({ACTITUDES[a]['nombre']}): {ACTITUDES[a]['lexico']} "
        t += ("Podés hacer como mucho UNA pregunta, solo si sale natural. " if preguntas.get(a, True)
              else "NO hagas ninguna pregunta. ")
        if comentarios.get(a):
            t += (f"Si queda natural, podés comentar al pasar que {comentarios[a]}, como lo diría un amigo y sin "
                  "tono de análisis; es opcional. ")
        t += "\n"
    if pistas.get("incongruencia"):
        t += (f"Para CURIOSA: {pistas['incongruencia']}. Si la persona dice que está bien, tomalo como válido y "
              "seguí la charla normal; como mucho, dejá caer al pasar que si en algún momento quiere hablar de "
              "algo, estás. Sin insistir y sin decirle que la ves mal.\n")
    if pistas.get("varios_turnos_mal"):
        t += ("Para CALMA, CALIDA y SERIA: viene mal desde hace varios mensajes; sugerí, como amigo y sin sermón, "
              "hablarlo también con alguien de confianza o con un profesional.\n")
    t += ("Si en el análisis 'pide_consejo_medico' es true, las cinco versiones dicen, como amigo, que eso lo tiene "
          "que ver un médico o un psicólogo, y después siguen la charla.\n"
          "Acercate a la forma de hablar de la persona (vocabulario, largo de frases, trato), sin imitarla ni "
          "exagerar.\n\n" + INSTRUCCION_GESTOS)
    return t

# Respaldo local: léxico mínimo de emociones (texto sin tildes)
_LEXICO = {
    "ALEGRIA": "feliz contento contenta alegre genial buenisimo barbaro espectacular aprobe logre gane "
               "emocionado emocionada orgulloso orgullosa encanta increible festejar joya copado",
    "TRISTEZA": "triste mal bajon solo sola llorar llore lloro extrano perdi murio fallecio vacio "
                "deprimido deprimida desanimado desanimada angustia angustiado angustiada dolor pena",
    "ENOJO": "enojado enojada bronca odio harto harta furioso furiosa injusto molesta molesto rabia "
             "calienta caliente insoportable indigna pelee pelea grito",
    "ANSIEDAD": "ansioso ansiosa ansiedad nervioso nerviosa nervios miedo estres estresado estresada "
                "preocupado preocupada panico no llego parcial examen final entrega agobiado agobiada no puedo dormir",
}

_RESPALDO = {
    "CALMA": [
        "Uf, se te juntó todo, che. Tranqui, acá no hay apuro. Si querés, contame de a una cosa y lo vamos viendo.",
        "Pará, respiremos un toque. No hay que resolver nada ahora. Yo me quedo acá; cuando quieras me contás.",
        "Suena a que venís a mil. Bajemos un cambio, que acá nadie te corre. Contame lo que tengas ganas.",
    ],
    "CALIDA": [
        "Uh, qué bajón. Se nota que te pegó. No hace falta que me cuentes todo ya; yo me quedo acá.",
        "Qué feo eso, che. Tomate tu tiempo. Si tenés ganas de largarlo, acá estoy.",
        "Uf, eso pesa. No tenés que decirlo prolijo ni nada; contalo como te salga, cuando quieras.",
    ],
    "ALEGRE": [
        "¡Naaa, qué bueno eso! Me encanta. Contame cómo fue si querés, que quiero todos los detalles.",
        "¡Buenísimo, che! Se te nota en la voz. Dale, contame más que esto hay que disfrutarlo.",
        "¡Qué golazo! Eso se festeja. Si querés contame cómo salió todo.",
    ],
    "SERIA": [
        "Y sí, eso calienta a cualquiera. Largalo tranquilo acá, que para eso estoy.",
        "Entiendo la bronca, che. No te voy a decir que no es para tanto. Si querés contame bien qué pasó.",
        "Qué mal eso. Tenés todo el derecho a estar así. Acá podés decirlo como te salga.",
    ],
    "CURIOSA": [
        "Acá estoy, che. Contame lo que tengas ganas, sin apuro.",
        "Dale, te escucho. Arrancá por donde quieras.",
        "Bueno, acá ando. Si querés contame cómo viene la mano.",
    ],
}


def _plano(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _limpiar_para_voz(texto: str) -> str:
    texto = re.sub(r"[*_#`>]+", "", texto)
    texto = re.sub(r"[\U0001F000-\U0001FAFF☀-➿️]", "", texto)
    return re.sub(r"\s+", " ", texto).strip()


def gestos_por_heuristica(texto: str) -> list[dict]:
    """Asigna un gesto a cada oración cuando la respuesta no vino etiquetada."""
    frases = []
    for i, parte in enumerate(p.strip() for p in re.split(r"(?<=[.!?…])\s+", texto) if p.strip()):
        plano = _plano(parte)
        if "?" in parte:
            gesto = "preguntar"
        elif re.search(r"no puedo|profesional|medic|llam[aá]", plano):
            gesto = "limite" if "no puedo" in plano else "ofrecer"
        elif "!" in parte:
            gesto = "celebrar"
        elif re.search(r"respir|despacio|de a poco|de a una|sin apuro|tranqui", plano):
            gesto = "calmar"
        elif i == 0:
            gesto = "validar"
        elif re.search(r"te escucho|aca estoy|estoy aca|soy un robot", plano):
            gesto = "yo"
        else:
            gesto = "explicar"
        frases.append({"texto": parte, "gesto": gesto})
    return frases


class CoachLLM:
    def __init__(self):
        self.clave = os.environ.get("GEMINI_API_KEY", "").strip()
        self.preferido = os.environ.get("GEMINI_MODEL", "").strip()
        self.modelo = ""                   # modelo que respondió bien por última vez
        self.candidatos: list[str] = []    # cadena de respaldo, del mejor al más liviano
        self.estado = "sin clave"          # sin clave | conectado | error: ...
        self._sin_pensar: dict[str, bool] = {}
        self._caidos: dict[str, float] = {}  # modelo -> hasta cuándo se lo saltea
        self._ultimo: dict[str, str] = {}    # último modelo que anduvo para cada uso
        self._i_respaldo = 0
        self.ultimo_error: str | None = None
        self.respaldo_por: str | None = None   # por qué el último turno usó el respaldo local
        self._recordar()
        if self.clave:
            # En segundo plano: el dashboard abre al instante aunque algún modelo esté saturado
            self.estado = "conectando"
            threading.Thread(target=self._elegir_modelo, daemon=True).start()

    # ---------------------------------------------------------------- memoria entre arranques
    def _recordar(self) -> None:
        """Al arrancar retoma el modelo que respondió bien la última vez (si fue hace poco), para
        que el primer turno no pierda segundos probando modelos saturados."""
        try:
            m = json.loads(ARCHIVO_MEMORIA.read_text(encoding="utf-8"))
            self._sin_pensar = {k: bool(v) for k, v in m.get("sin_pensar", {}).items()}
            if time.time() - float(m.get("t", 0)) < 3 * 3600:
                self._ultimo = dict(m.get("ultimo", {}))
        except Exception:
            pass

    def _anotar(self) -> None:
        try:
            ARCHIVO_MEMORIA.parent.mkdir(parents=True, exist_ok=True)
            ARCHIVO_MEMORIA.write_text(json.dumps({"t": time.time(), "ultimo": self._ultimo,
                                                   "sin_pensar": self._sin_pensar}), encoding="utf-8")
        except Exception:
            pass

    # ---------------------------------------------------------------- conexión
    @staticmethod
    def validar_clave(clave: str) -> str | None:
        """Prueba la clave pidiendo la lista de modelos (no gasta cuota). Devuelve el problema o None."""
        try:
            r = requests.get(f"{API}/models", params={"pageSize": 1}, headers={"x-goog-api-key": clave}, timeout=10)
        except requests.RequestException:
            return "No pude conectarme con Google para revisar la clave. Fijate que haya internet."
        if r.status_code in (400, 401, 403):
            return "Esa clave no funciona. Revisá que esté copiada completa, sin espacios de más."
        if not r.ok:
            return f"Google respondió con un error ({r.status_code}). Probá de nuevo en un rato."
        return None

    def configurar_clave(self, clave: str) -> None:
        self.clave = clave.strip()
        os.environ["GEMINI_API_KEY"] = self.clave
        self.estado, self.candidatos, self._caidos = "conectando", [], {}
        threading.Thread(target=self._elegir_modelo, daemon=True).start()

    def _elegir_modelo(self) -> None:
        try:
            r = requests.get(f"{API}/models", params={"pageSize": 200},
                             headers={"x-goog-api-key": self.clave}, timeout=10)
            r.raise_for_status()
            nombres = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                       if "generateContent" in m.get("supportedGenerationMethods", [])]
        except Exception as e:
            self.estado = f"error: {self._resumir(e)}"
            return

        def version(n: str, sufijo: str) -> float:
            m = re.match(rf"gemini-(\d+(?:\.\d+)?)-{sufijo}$", n)
            return float(m.group(1)) if m else -1.0
        flash = sorted((n for n in nombres if version(n, "flash") >= 3), key=lambda n: version(n, "flash"), reverse=True)
        lite = sorted((n for n in nombres if version(n, "flash-lite") >= 3), key=lambda n: version(n, "flash-lite"), reverse=True)
        cadena = flash[:4] + [n for n in ("gemini-flash-lite-latest",) if n in nombres] + lite[:2]
        if self.preferido in nombres:
            cadena = [self.preferido] + [n for n in cadena if n != self.preferido]
        if not cadena:
            self.estado = "error: la clave no tiene modelos de conversación disponibles"
            return
        self.candidatos = cadena
        # No se hace ninguna llamada de prueba: la cuota gratuita es de pocos pedidos por día y por
        # modelo. Si un modelo está saturado o sin cuota, la primera llamada real pasa al siguiente.
        recordado = self._ultimo.get("turno")
        self.modelo, self.estado = (recordado if recordado in cadena else cadena[0]), "conectado"
        self._ultimo = {k: v for k, v in self._ultimo.items() if v in cadena}

    @staticmethod
    def _resumir(e: Exception) -> str:
        if isinstance(e, requests.HTTPError) and e.response is not None:
            try:
                return f"{e.response.status_code} {e.response.json()['error']['message'][:120]}"
            except Exception:
                return f"HTTP {e.response.status_code}"
        if isinstance(e, requests.Timeout):
            return "tardó demasiado"
        if isinstance(e, requests.ConnectionError):
            return "sin conexión a internet"
        return f"{type(e).__name__}: {str(e)[:120]}"

    @property
    def disponible(self) -> bool:
        return bool(self.clave) and self.estado == "conectado"

    def _llamar(self, modelo: str, sistema: str, contenidos: list, config: dict, espera: float) -> str:
        config = dict(config)
        cuerpo = {"systemInstruction": {"parts": [{"text": sistema}]}, "contents": contenidos,
                  "generationConfig": config}
        for _ in range(2):
            if self._sin_pensar.get(modelo, True):
                config["thinkingConfig"] = {"thinkingBudget": 0}
            else:
                config.pop("thinkingConfig", None)
            _registrar_pedido(modelo, 0)
            # En streaming: a veces un modelo tarda 20 s o más en EMPEZAR (cola del servicio) y después
            # genera rápido. Así `espera` es el tiempo máximo sin recibir nada (antes de la primera parte
            # o entre partes): un modelo trabado se detecta pronto y uno que ya está escribiendo no se corta.
            sin_nada = espera if self._sin_pensar.get(modelo, True) else espera + 15   # razonar demora el arranque
            with requests.post(f"{API}/models/{modelo}:streamGenerateContent", params={"alt": "sse"},
                               json=cuerpo, headers={"x-goog-api-key": self.clave}, stream=True,
                               timeout=(5, sin_nada)) as r:
                if r.status_code == 429:
                    _registrar_pedido(modelo, 429)
                if r.status_code == 400 and self._sin_pensar.get(modelo, True):
                    self._sin_pensar[modelo] = False   # este modelo no permite apagar el razonamiento
                    config["maxOutputTokens"] = config.get("maxOutputTokens", 600) + 1500
                    continue
                if not r.ok:
                    r.content   # lee el cuerpo para que el mensaje de error quede disponible
                r.raise_for_status()
                r.encoding = "utf-8"   # el flujo no declara la codificación y se leería mal
                texto, inicio = "", time.time()
                try:
                    for linea in r.iter_lines(decode_unicode=True):
                        if not linea or not linea.startswith("data:"):
                            continue
                        candidatos = json.loads(linea[5:]).get("candidates") or []
                        partes = candidatos[0].get("content", {}).get("parts", []) if candidatos else []
                        texto += "".join(p.get("text", "") for p in partes if not p.get("thought"))
                        if time.time() - inicio > 40:
                            raise requests.Timeout("la respuesta no terminaba nunca")
                except requests.ConnectionError as e:
                    # requests informa como "error de conexión" el corte por espera a mitad del flujo
                    raise requests.Timeout(str(e)) from e
            if not texto.strip():
                raise RuntimeError("respuesta vacía del modelo")
            return texto
        raise RuntimeError("no se pudo generar la respuesta")

    def _generar(self, sistema: str, contenidos: list, esquema: dict | None = None,
                 temperatura: float = 0.7, max_tokens: int = 700, espera: float = 6,
                 uso: str = "turno") -> str:
        """Prueba el modelo actual y, si está saturado o no responde, baja por la cadena."""
        config: dict = {"temperature": temperatura, "maxOutputTokens": max_tokens}
        if esquema:
            config["responseMimeType"] = "application/json"
            config["responseSchema"] = esquema
        ahora = time.time()
        # Se sigue con el modelo que anduvo la última vez; cuando se le acaba la cuota (que es por
        # modelo) se baja al siguiente de la cadena, y así la demo dura más.
        base = self.candidatos
        primero = self._ultimo.get(uso) or self.modelo or base[0]
        orden = [primero] + [n for n in base if n != primero]
        vivos = [n for n in orden if self._caidos.get(n, 0) < ahora] or orden
        ultimo: Exception | None = None
        inicio = time.time()
        pendientes = list(vivos)
        while pendientes:
            n = pendientes.pop(0)
            if time.time() - inicio > 20:      # no hacer esperar a la persona más que esto
                break
            try:
                texto = self._llamar(n, sistema, contenidos, config, espera)
                self._ultimo[uso] = n
                if uso == "turno":
                    self.modelo = n
                self._anotar()
                return texto
            except Exception as e:
                ultimo = e
                sin_cuota = isinstance(e, requests.HTTPError) and e.response is not None and e.response.status_code == 429
                self._caidos[n] = time.time() + (3600 if sin_cuota else 300)
                if isinstance(e, requests.ConnectionError) and not isinstance(e, requests.Timeout):
                    break   # sin internet no tiene sentido probar otro modelo
                # Si falló un modelo "flash" (saturado o lento), lo más probable es que los otros flash
                # también lo estén: antes de seguir con ellos se prueban los "lite", que casi siempre
                # responden. Así la persona recibe una respuesta de Gemini en vez de una frase fija.
                if "lite" not in n:
                    pendientes = [m for m in pendientes if "lite" in m] + [m for m in pendientes if "lite" not in m]
        raise ultimo or RuntimeError("no hay modelos disponibles")

    # ---------------------------------------------------------------- el turno (un solo pedido)
    def conversar(self, texto: str | None, wav: bytes | None, historial: list[dict], pistas: dict) -> dict:
        """Un pedido a Gemini con el análisis de las palabras y una respuesta por actitud candidata.

        `texto` es lo que escribió la persona o lo que transcribió whisper en la PC; `wav` solo llega
        si la transcripción local no anduvo (entonces transcribe Gemini, en este mismo pedido).
        `pistas` trae lo que ya se sabe antes de redactar (de la cara, la voz y la charla previa):
        preguntas permitidas por actitud, comentario opcional por actitud, posible incongruencia y M3.
        Devuelve el análisis (mismas claves que antes) más 'respuestas' {actitud: frases}, o
        'respuestas' None si se usó el respaldo local.
        """
        self.respaldo_por = None
        if self.disponible:
            try:
                return self._conversar_gemini(texto, wav, historial, pistas)
            except Exception as e:
                self.ultimo_error = self._resumir(e)
                self.respaldo_por = self._motivo(e)
        else:
            self.respaldo_por = "sin clave de Gemini" if not self.clave else f"Gemini {self.estado}"
        if wav and not texto:
            return {"transcripcion": "", "respuestas": None, "origen": "respaldo local (sin Gemini)"}
        return {**self._analizar_local(texto or ""), "respuestas": None}

    def _conversar_gemini(self, texto, wav, historial, pistas) -> dict:
        contenidos = []
        for h in historial[-8:]:
            contenidos.append({"role": "user", "parts": [{"text": h["usuario"]}]})
            contenidos.append({"role": "model", "parts": [{"text": h["robot"]}]})
        if wav and not texto:
            partes = [{"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav).decode()}},
                      {"text": "(Mensaje hablado: el audio está adjunto.)"}]
        else:
            partes = [{"text": texto}]
        contenidos.append({"role": "user", "parts": partes})
        crudo = self._generar(REGLAS_FIJAS + "\n\n" + instruccion_turno(pistas), contenidos,
                              esquema=esquema_turno(bool(wav and not texto)), temperatura=0.7,
                              max_tokens=2200, espera=15 if wav else 10, uso="turno")
        d = json.loads(crudo)
        a = d.get("analisis") or {}
        dicho = (texto or a.get("transcripcion") or "").strip()
        respuestas = {}
        for actitud in CANDIDATAS:
            lista = (d.get("respuestas") or {}).get(actitud) or []
            frases = [{"texto": _limpiar_para_voz(str(f.get("texto", ""))),
                       "gesto": f.get("gesto") if f.get("gesto") in GESTOS_VALIDOS else "explicar"}
                      for f in lista if isinstance(f, dict)]
            frases = [f for f in frases if f["texto"]]
            if len(" ".join(f["texto"] for f in frases)) >= 8:
                respuestas[actitud] = frases
        self.ultimo_error = None
        return {
            "transcripcion": dicho,
            "probs": normalizar({e: a.get(e.lower(), 0.0) for e in EMOCIONES}),
            "intensidad": max(0.0, min(1.0, float(a.get("intensidad", 0.5)))),
            "trato": a.get("trato", "voseo"), "registro": a.get("registro", ""),
            "riesgo": bool(a.get("riesgo")), "pide_consejo_medico": bool(a.get("pide_consejo_medico")),
            "dice_estar_bien": bool(a.get("dice_estar_bien")), "tipo": a.get("tipo", "charla"),
            "origen": f"Gemini ({self._ultimo.get('turno', self.modelo)})",
            "respuestas": respuestas or None,
        }

    @staticmethod
    def _motivo(e: Exception) -> str:
        """Motivo del respaldo en palabras simples, para el aviso del chat."""
        if isinstance(e, requests.HTTPError) and e.response is not None and e.response.status_code == 429:
            return "parece que se terminó la cuota gratuita de hoy"
        if isinstance(e, requests.ConnectionError) and not isinstance(e, requests.Timeout):
            return "no hay conexión a internet"
        if isinstance(e, requests.Timeout):
            return "Gemini tardó demasiado"
        return "Gemini no respondió"

    def _analizar_local(self, texto: str) -> dict:
        t = " " + _plano(texto) + " "
        puntos = {e: 0.0 for e in EMOCIONES}
        for emocion, palabras in _LEXICO.items():
            for palabra in palabras.split():
                if f" {palabra}" in t:
                    puntos[emocion] += 1.0
        total = sum(puntos.values())
        puntos["NEUTRO"] = 0.6 if total == 0 else 0.25
        if re.search(r" no (estoy|me siento) (bien|contento|contenta|feliz)", t):
            puntos["TRISTEZA"] += 1.0
            puntos["ALEGRIA"] = 0.0
        return {
            # El léxico es una lectura gruesa: se suaviza para no aparentar más certeza de la que tiene
            "transcripcion": texto.strip(), "probs": normalizar({e: v + 0.18 for e, v in normalizar(puntos).items()}),
            "intensidad": min(0.8, 0.35 + 0.12 * total + (0.1 if "!" in texto else 0.0)),
            "trato": "voseo", "registro": "", "riesgo": False, "pide_consejo_medico": False,
            "dice_estar_bien": bool(re.search(r" (estoy|todo|ando) (re |muy |bastante )?(bien|tranqui|joya)| no (me )?pasa nada", t)),
            "tipo": "saludo" if re.fullmatch(r" (hola|buenas|buen dia|que tal|como (estas|andas|va))[ a-z,?!]{0,25} ", t) else "charla",
            "origen": "respaldo local (sin Gemini)",
        }

    # ---------------------------------------------------------------- respaldo local
    def respaldo(self, decision: dict) -> tuple[str, str, list[dict]]:
        """Respuesta predefinida de la actitud elegida, cuando no hubo respuesta de Gemini."""
        opciones = _RESPALDO.get(decision["actitud"], _RESPALDO["CURIOSA"])
        self._i_respaldo += 1
        salida = opciones[self._i_respaldo % len(opciones)]
        return salida, "respaldo local (sin Gemini)", gestos_por_heuristica(salida)

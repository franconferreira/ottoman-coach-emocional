"""Transcripción local de la voz con faster-whisper, para que el audio no vaya a Gemini.

Así cada turno hablado gasta un solo pedido de la cuota gratuita (solo texto) y la voz de la
persona no sale de la computadora. Usa la placa de video si hay una que funcione; si no, la CPU.

Elección del modelo: medido en CPU (int8) con frases de 3 a 6 segundos en castellano, en un
Ryzen 7 5800X: "base" tarda ~0,5 s pero se equivoca seguido ("renovioso", "no lo puedo creer,
es que voy a ver") y una vez se quedó repitiendo y tardó 6,5 s; "small" tarda 1,6 a 1,9 s y
transcribe bien. En una PC más modesta "small" debería andar en 3 a 5 s, que todavía es
aceptable para una charla. Se puede cambiar con OTTOMAN_WHISPER (tiny, base, small, medium).

Si el modelo no está listo o falla, `transcribir()` devuelve None y el audio va a Gemini
como antes, dentro del mismo pedido único del turno.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DIR_MODELOS = RAIZ / "modelos" / "whisper"   # se descarga una vez (~460 MB para "small")
# Pista para el reconocedor: el nombre del robot y el tono de charla
PISTA = "Charla informal con Otto, un robot. Hola Otto, ¿cómo andás?"


class Transcriptor:
    def __init__(self):
        self.nombre = os.environ.get("OTTOMAN_WHISPER", "small").strip() or "small"
        self.modelo = None
        self.dispositivo: str | None = None
        self.estado = "cargando"            # cargando | listo | error: ...
        self.ultimo_tiempo: float | None = None
        threading.Thread(target=self._cargar, daemon=True).start()

    def _cargar(self) -> None:
        try:
            import numpy as np
            from faster_whisper import WhisperModel
        except Exception as e:
            self.estado = f"error: falta faster-whisper ({type(e).__name__})"
            return
        DIR_MODELOS.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        intentos = []
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                intentos.append(("cuda", "float16"))
        except Exception:
            pass
        intentos.append(("cpu", "int8"))
        ultimo = None
        for dispositivo, calculo in intentos:
            try:
                m = WhisperModel(self.nombre, device=dispositivo, compute_type=calculo,
                                 download_root=str(DIR_MODELOS))
                # Prueba corta: con placa de video, las librerías de CUDA recién fallan al usarla
                segmentos, _ = m.transcribe(np.zeros(8000, dtype=np.float32), language="es", beam_size=1)
                list(segmentos)
                self.modelo, self.dispositivo = m, dispositivo
                self.estado = "listo"
                return
            except Exception as e:
                ultimo = e
        self.estado = f"error: {type(ultimo).__name__}: {str(ultimo)[:120]}"

    @property
    def listo(self) -> bool:
        return self.modelo is not None

    def transcribir(self, senal) -> str | None:
        """Señal mono float32 a 16 kHz -> texto. None si no se pudo (y entonces decide Gemini)."""
        if not self.listo or senal is None or len(senal) < 1600:
            return None
        try:
            t = time.time()
            segmentos, _ = self.modelo.transcribe(
                senal, language="es", beam_size=1, vad_filter=True,
                condition_on_previous_text=False, initial_prompt=PISTA)
            texto = " ".join(s.text.strip() for s in segmentos).strip()
            self.ultimo_tiempo = round(time.time() - t, 2)
            return texto
        except Exception as e:
            self.estado = f"error: {type(e).__name__}: {str(e)[:120]}"
            return None

    def info(self) -> dict:
        return {"modelo": self.nombre, "estado": self.estado, "dispositivo": self.dispositivo,
                "ultimo_segundos": self.ultimo_tiempo}

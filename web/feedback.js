/* Feedback estructurado: opinar sobre cada respuesta de Ottoman, situaciones para probar,
   notas al cerrar la sesión y exportación al Escritorio. Usa las funciones de app.js
   ($, api, mensaje, avisar, st, disp, empezarGrabacion, terminarGrabacion). */
(() => {
  const fb = { config: null, opiniones: {}, historial: [], dictando: null };
  const json = (cuerpo) => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo) });
  const ICONO_MIC = '<svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path fill="currentColor" d="M12 15a4 4 0 0 0 4-4V6a4 4 0 0 0-8 0v5a4 4 0 0 0 4 4Zm6-4a6 6 0 0 1-12 0H4a8 8 0 0 0 7 7.9V22h2v-3.1A8 8 0 0 0 20 11h-2Z"/></svg>';
  const el = (etiqueta, clase, texto) => {
    const e = document.createElement(etiqueta);
    if (clase) e.className = clase;
    if (texto != null) e.textContent = texto;
    return e;
  };

  /* ---------- Nombre de quien evalúa (va en el archivo exportado) ---------- */
  function nombreGuardado() {
    try { const n = localStorage.getItem("fb_nombre"); if (n) return n; } catch (e) {}
    return "";
  }
  function guardarNombre(n) { try { if (n) localStorage.setItem("fb_nombre", n); } catch (e) {} }
  function nombrePerfil() {
    const p = st.info?.perfiles;
    return p?.lista.find((x) => x.id === p.activo)?.nombre || "";
  }

  /* ---------- Campo de texto con botón para dictar ---------- */
  function campoConDictado(placeholder, filas = 2, valor = "") {
    const caja = el("div", "fb-con-dictado");
    const area = el("textarea"); area.rows = filas; area.placeholder = placeholder; area.value = valor; area.maxLength = 4000;
    const boton = el("button", "boton fb-dictar"); boton.type = "button";
    boton.innerHTML = ICONO_MIC + "<span>Dictar</span>";
    boton.title = "Tocá, hablá y volvé a tocar. Lo que digas se agrega al texto.";
    const estado = el("p", "fb-estado");
    boton.onclick = () => dictar(area, boton, estado);
    caja.append(area, boton);
    const envoltura = el("div", "fb-campo-dictado"); envoltura.append(caja, estado);
    envoltura.area = area;
    return envoltura;
  }

  function dictar(area, boton, estado) {
    if (fb.dictando?.boton === boton) { terminarGrabacion(); return; }
    if (st.grabando) return;
    if (!disp.mic.activa) { estado.textContent = "El micrófono está apagado. Encendelo arriba, en «Micrófono», o escribilo."; return; }
    empezarGrabacion("dictado");
    if (!st.grabando) return;
    fb.dictando = { area, boton, estado };
    boton.classList.add("grabando"); boton.querySelector("span").textContent = "Listo";
    estado.textContent = "Te escucho… tocá «Listo» cuando termines (hasta 40 segundos).";
  }

  async function alTerminarDictado({ wav, dur }) {
    const d = fb.dictando; fb.dictando = null;
    if (!d) return;
    d.boton.classList.remove("grabando"); d.boton.querySelector("span").textContent = "Dictar";
    if (dur < 0.7) { d.estado.textContent = "Fue muy cortito. Probá de nuevo."; return; }
    d.boton.disabled = true; d.estado.textContent = "Pasando tu voz a texto…";
    try {
      const datos = new FormData(); datos.append("audio", wav, "dictado.wav");
      const r = await api("/api/transcribir", { method: "POST", body: datos });
      d.area.value = (d.area.value.trim() ? d.area.value.trim() + " " : "") + r.texto;
      d.estado.textContent = "Listo. Podés corregirlo si hace falta.";
    } catch (e) { d.estado.textContent = e.message; }
    d.boton.disabled = false;
  }

  /* ---------- Opinión sobre una respuesta ---------- */
  function alResponder(elemento, r, porVoz) {
    const turno = {
      id: r.id, fecha: new Date().toLocaleString("sv").replace(" ", "T"), usuario: r.usuario, respuesta: r.respuesta,
      origen_respuesta: r.origen_respuesta, por_voz: porVoz, veredicto: r.veredicto, frases: r.frases,
      decision: { actitud: r.decision.actitud, nombre: r.decision.nombre, regla: r.decision.regla, porque: r.decision.porque,
                  expresividad: r.decision.expresividad, modificadores: r.decision.modificadores },
      historial_previo: fb.historial.slice(-6),
    };
    fb.historial.push({ persona: r.usuario, ottoman: r.respuesta });
    const barra = el("div", "fb-barra");
    const boton = el("button", "fb-boton"); boton.type = "button";
    barra.append(boton); elemento.after(barra);
    pintarBoton(boton, turno.id);
    boton.onclick = () => {
      const abierto = barra.querySelector(".fb-form");
      if (abierto) { abierto.remove(); barra.classList.remove("abierta"); return; }
      barra.classList.add("abierta"); barra.append(formulario(turno, barra, boton));
      barra.scrollIntoView({ block: "nearest", behavior: "smooth" });
    };
  }

  function pintarBoton(boton, id) {
    const hecha = fb.opiniones[id];
    boton.classList.toggle("guardada", !!hecha);
    boton.textContent = hecha ? "✓ Opinión guardada · cambiar" : "Opinar sobre esta respuesta";
  }

  function formulario(turno, barra, boton) {
    const previa = fb.opiniones[turno.id] || {};
    const f = el("div", "fb-form");
    let valoracion = previa.valoracion || null;

    f.append(el("p", "fb-pregunta", "¿Cómo estuvo esta respuesta?"));
    const pulgares = el("div", "fb-opciones");
    for (const [v, txt] of [["bien", "👍 Bien"], ["mal", "👎 Se puede mejorar"]]) {
      const b = el("button", "fb-opcion", txt); b.type = "button"; b.dataset.v = v;
      b.classList.toggle("activa", valoracion === v);
      b.onclick = () => {
        valoracion = valoracion === v ? null : v;
        pulgares.querySelectorAll("button").forEach((x) => x.classList.toggle("activa", x.dataset.v === valoracion));
      };
      pulgares.append(b);
    }
    f.append(pulgares);

    const tit = el("p", "fb-pregunta", "¿Qué falló? ");
    tit.append(el("span", "apagado", "Marcá todo lo que corresponda."));
    f.append(tit);
    const fallas = el("div", "fb-opciones");
    const otro = el("input", "fb-otro"); otro.type = "text"; otro.maxLength = 300; otro.placeholder = "¿Qué otra cosa falló?";
    otro.value = previa.falla_otro || "";
    for (const falla of fb.config.fallas) {
      const etiqueta = el("label", "fb-opcion");
      const casilla = el("input"); casilla.type = "checkbox"; casilla.value = falla.clave;
      casilla.checked = (previa.fallas || []).includes(falla.clave);
      etiqueta.classList.toggle("activa", casilla.checked);
      casilla.onchange = () => {
        etiqueta.classList.toggle("activa", casilla.checked);
        if (falla.clave === "otro") { otro.hidden = !casilla.checked; if (casilla.checked) otro.focus(); }
      };
      etiqueta.append(casilla, document.createTextNode(falla.texto));
      fallas.append(etiqueta);
    }
    otro.hidden = !(previa.fallas || []).includes("otro");
    f.append(fallas, otro);

    f.append(el("p", "fb-pregunta", "¿Cómo lo dirías vos?"));
    const reescritura = el("textarea", "fb-reescritura"); reescritura.rows = 3; reescritura.maxLength = 1500;
    reescritura.placeholder = "Escribí la respuesta que te hubiera gustado escuchar de Ottoman.";
    reescritura.value = previa.reescritura || "";
    const copiar = el("button", "fb-enlace", "Empezar desde lo que dijo Ottoman"); copiar.type = "button";
    copiar.onclick = () => { reescritura.value = turno.respuesta; reescritura.focus(); };
    f.append(reescritura, copiar);

    f.append(el("p", "fb-pregunta", "Comentario"));
    const comentario = campoConDictado("Lo que quieras agregar: por qué, qué esperabas, qué te pasó al leerlo…", 2, previa.comentario || "");
    f.append(comentario);

    const estado = el("p", "fb-estado");
    const acciones = el("div", "fila");
    const guardar = el("button", "boton primario", "Guardar opinión"); guardar.type = "button";
    const cancelar = el("button", "boton suave", "Cancelar"); cancelar.type = "button";
    acciones.append(guardar, cancelar);
    f.append(estado, acciones);

    const cerrar = () => {
      if (fb.dictando && f.contains(fb.dictando.boton)) terminarGrabacion();
      f.remove(); barra.classList.remove("abierta");
    };
    cancelar.onclick = cerrar;
    guardar.onclick = async () => {
      const marcadas = [...fallas.querySelectorAll("input:checked")].map((c) => c.value);
      const datos = {
        turno_id: turno.id, valoracion, fallas: marcadas, falla_otro: otro.value.trim(),
        reescritura: reescritura.value.trim(), comentario: comentario.area.value.trim(),
        nombre: nombreGuardado(), turno,
      };
      if (datos.reescritura === turno.respuesta.trim()) datos.reescritura = "";   // sin cambios no es una reescritura
      if (!datos.valoracion && !marcadas.length && !datos.reescritura && !datos.comentario) {
        estado.textContent = "Elegí 👍 o 👎, marcá algo o escribí un comentario antes de guardar."; return;
      }
      guardar.disabled = true; estado.textContent = "Guardando…";
      try {
        const r = await api("/api/feedback/opinion", json(datos));
        fb.opiniones[turno.id] = r.opinion;
        pintarBoton(boton, turno.id); pintarContador(); cerrar();
      } catch (e) { estado.textContent = "No se pudo guardar: " + e.message; guardar.disabled = false; }
    };
    return f;
  }

  /* ---------- Panel de evaluación ---------- */
  function pintarContador() {
    const n = Object.keys(fb.opiniones).length;
    $("fb-contador").textContent = n === 1 ? "1 respuesta comentada" : `${n} respuestas comentadas`;
  }

  function pintarSituaciones(probadas) {
    const lista = $("fb-situaciones-lista"); lista.innerHTML = "";
    const marcadas = new Set(probadas);
    for (const s of fb.config.situaciones) {
      const li = el("li");
      const etiqueta = el("label", "casilla");
      const casilla = el("input"); casilla.type = "checkbox"; casilla.checked = marcadas.has(s.clave);
      casilla.onchange = async () => {
        try {
          const r = await api("/api/feedback/situacion", json({ clave: s.clave, probada: casilla.checked }));
          pintarCuenta(r.probadas.length);
        } catch (e) { casilla.checked = !casilla.checked; avisar("No se pudo guardar: " + e.message); }
      };
      etiqueta.append(casilla, el("span", null, s.texto));
      const ejemplo = el("button", "fb-enlace fb-ejemplo", `«${s.ejemplo}»`); ejemplo.type = "button";
      ejemplo.title = "Escribirlo en el chat (no se envía hasta que toques Enviar)";
      ejemplo.onclick = () => {
        const t = $("texto"); if (t.disabled) return;
        t.value = s.ejemplo; t.focus(); t.dispatchEvent(new Event("input"));
      };
      li.append(etiqueta, ejemplo); lista.append(li);
    }
    pintarCuenta(marcadas.size);
  }
  function pintarCuenta(n) { $("fb-situaciones-cuenta").textContent = `· ${n} de ${fb.config.situaciones.length} probadas`; }

  async function cargar() {
    fb.config = await api("/api/feedback");
    fb.opiniones = fb.config.opiniones || {};
    pintarSituaciones(fb.config.situaciones_probadas);
    pintarContador();
  }

  /* ---------- Exportar ---------- */
  function pedirNombre() {
    let n = nombreGuardado();
    if (!n) {
      n = (prompt("¿Cómo te llamás? Tu nombre va en el nombre del archivo.", nombrePerfil()) || "").trim();
      guardarNombre(n);
    }
    return n;
  }
  async function exportar(nombre) {
    const aviso = $("fb-exportado"), boton = $("btn-exportar");
    boton.disabled = true; aviso.hidden = false; aviso.className = "fb-aviso"; aviso.textContent = "Exportando…";
    try {
      const r = await api("/api/feedback/exportar", json({ nombre }));
      aviso.className = "fb-aviso ok";
      aviso.innerHTML = "";
      aviso.append(
        el("strong", null, "Listo. Tus comentarios quedaron en el Escritorio:"),
        el("span", "fb-archivo", `«${r.html}» para leerlos vos`),
        el("span", "fb-archivo", `«${r.json}» para mandárselo a Franco`),
        el("span", "apagado", `Carpeta: ${r.carpeta}`));
      avisar(`Exporté ${r.opiniones} ${r.opiniones === 1 ? "opinión" : "opiniones"} al Escritorio. Mandale a Franco el archivo «${r.json}».`);
    } catch (e) { aviso.className = "fb-aviso mal"; aviso.textContent = e.message; }
    boton.disabled = false;
  }

  /* ---------- Notas al cerrar la sesión ---------- */
  const camposNotas = {};
  function abrirNotas() {
    const dlg = $("dlg-notas"), cont = $("notas-preguntas");
    cont.innerHTML = "";
    for (const p of fb.config.preguntas) {
      const etiqueta = el("div", "fb-campo");
      etiqueta.append(el("span", null, p.texto));
      const campo = campoConDictado("", 3);
      camposNotas[p.clave] = campo.area;
      etiqueta.append(campo); cont.append(etiqueta);
    }
    $("notas-nombre").value = nombreGuardado() || nombrePerfil();
    dlg.showModal();
  }
  async function guardarNotas(yExportar) {
    const nombre = $("notas-nombre").value.trim();
    if (!nombre) { $("notas-nombre").focus(); $("notas-nombre").placeholder = "Poné tu nombre, así Franco sabe de quién son"; return; }
    guardarNombre(nombre);
    if (fb.dictando) terminarGrabacion();
    const respuestas = Object.fromEntries(Object.entries(camposNotas).map(([k, a]) => [k, a.value.trim()]));
    for (const id of ["notas-guardar", "notas-guardar-exportar"]) $(id).disabled = true;
    try {
      await api("/api/feedback/cierre", json({ nombre, respuestas }));
      $("dlg-notas").close();
      avisar("Gracias. Tus notas quedaron guardadas. Si seguís charlando, las opiniones nuevas van a una sesión nueva.");
      await cargar();
      document.querySelectorAll(".fb-barra .fb-boton").forEach((b) => { b.classList.remove("guardada"); b.textContent = "Opinar sobre esta respuesta"; });
      if (yExportar) await exportar(nombre);
    } catch (e) { alert("No se pudieron guardar las notas: " + e.message); }
    for (const id of ["notas-guardar", "notas-guardar-exportar"]) $(id).disabled = false;
  }

  async function iniciar() {
    try { await cargar(); } catch (e) { $("panel-evaluacion").hidden = true; return; }
    $("btn-terminar").onclick = abrirNotas;
    $("btn-exportar").onclick = () => { const n = pedirNombre(); exportar(n); };
    $("notas-cerrar").onclick = () => { if (fb.dictando) terminarGrabacion(); $("dlg-notas").close(); };
    $("notas-guardar").onclick = () => guardarNotas(false);
    $("notas-guardar-exportar").onclick = () => guardarNotas(true);
    $("btn-nueva").addEventListener("click", () => { fb.historial = []; });
  }

  window.Feedback = { alResponder, alTerminarDictado };
  iniciar();
})();

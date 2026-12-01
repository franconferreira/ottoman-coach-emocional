/* Pantalla de bienvenida y avisos de actualización.
   La bienvenida aparece la primera vez (falta el nombre o la clave de Gemini): pide el nombre y la clave, y
   cuenta en palabras simples qué datos salen de la computadora. El aviso de actualización aparece cuando hay
   una versión nueva publicada. */
(function () {
  const $ = (id) => document.getElementById(id);
  const json = (ruta, datos) => fetch(ruta, { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify(datos || {}) })
    .then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.detail || `Error ${r.status}`); return d; });

  function mostrarBienvenida(estado) {
    const b = estado.bienvenida;
    if (!b || (!b.falta_nombre && !b.falta_clave)) return;
    try { if (!b.falta_nombre && sessionStorage.getItem("ottoman_sin_clave") === "si") return; } catch (e) {}
    const dlg = $("dlg-bienvenida");
    $("bv-campo-nombre").hidden = !b.falta_nombre;
    $("bv-campo-clave").hidden = !b.falta_clave;
    $("bv-sin-clave").hidden = !b.falta_clave;
    $("bv-error").textContent = "";
    dlg.showModal();
    (b.falta_nombre ? $("bv-nombre") : $("bv-clave")).focus();
  }

  async function empezar(conClave) {
    const datos = {};
    if (!$("bv-campo-nombre").hidden) {
      datos.nombre = $("bv-nombre").value.trim();
      if (!datos.nombre) { $("bv-error").textContent = "Escribí tu nombre para empezar."; $("bv-nombre").focus(); return; }
    }
    if (conClave && !$("bv-campo-clave").hidden) {
      datos.clave = $("bv-clave").value.trim();
      if (!datos.clave) { $("bv-error").textContent = "Pegá la clave que te mandó Franco, o tocá «Seguir sin clave»."; $("bv-clave").focus(); return; }
    }
    $("bv-empezar").disabled = true; $("bv-empezar").textContent = "Revisando…"; $("bv-error").textContent = "";
    try {
      await json("/api/configuracion", datos);
      if (!conClave) { try { sessionStorage.setItem("ottoman_sin_clave", "si"); } catch (e) {} }
      $("dlg-bienvenida").close();
      location.reload();
    } catch (e) {
      $("bv-error").textContent = e.message;
    } finally {
      $("bv-empezar").disabled = false; $("bv-empezar").textContent = "Empezar";
    }
  }

  function mostrarActualizacion(estado) {
    const a = estado.actualizacion;
    const caja = $("aviso-actualizacion");
    if (!a || !a.disponible) { caja.hidden = true; return; }
    $("act-titulo").textContent = `Hay una versión nueva de Ottoman (${a.version}).`;
    $("act-notas").textContent = a.notas || "";
    $("act-boton").hidden = !a.puede_instalar;
    $("act-enlace").hidden = a.puede_instalar;
    $("act-enlace").href = a.pagina || "#";
    caja.hidden = false;
  }

  async function actualizar() {
    const boton = $("act-boton");
    boton.disabled = true; boton.textContent = "Bajando la versión nueva…";
    try {
      const r = await json("/api/actualizar");
      $("act-titulo").textContent = r.mensaje;
      boton.hidden = true;
      // El programa se reinicia solo: esperar a que vuelva y recargar la página
      const vuelta = setInterval(async () => {
        try { const e = await fetch("/api/estado").then((x) => x.json()); if (e.version === r.version) { clearInterval(vuelta); location.reload(); } } catch (e) {}
      }, 1500);
    } catch (e) {
      $("act-titulo").textContent = e.message; boton.disabled = false; boton.textContent = "Probar de nuevo";
    }
  }

  let iniciada = false;
  window.Bienvenida = {
    iniciar(estado) {
      if (iniciada) return;
      iniciada = true;
      $("bv-empezar").onclick = () => empezar(true);
      $("bv-sin-clave").onclick = () => empezar(false);
      $("dlg-bienvenida").addEventListener("cancel", (ev) => ev.preventDefault());   // Escape no la cierra sin datos
      $("act-boton").onclick = actualizar;
      $("act-cerrar").onclick = () => ($("aviso-actualizacion").hidden = true);
      $("version").textContent = estado.version ? `v${estado.version}` : "";
      mostrarBienvenida(estado);
      mostrarActualizacion(estado);
    },
    actualizar: mostrarActualizacion,
  };
  // Este archivo carga después de app.js: si app.js ya pidió el estado antes de que esto existiera,
  // la bienvenida se arranca sola acá (si no, la arranca app.js; las dos llamadas no se pisan).
  fetch("/api/estado").then((r) => r.json()).then((e) => window.Bienvenida.iniciar(e)).catch(() => {});
})();

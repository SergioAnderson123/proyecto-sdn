"use strict";
// War Room: pruebas del plan (R4/R5) con un clic y vistas en vivo de reglas, integrador y sesiones.
// Se carga despues de app.js y reutiliza lineaConsola, limpiarConsola, verTab y toast.

let CATALOGO = [], RESULTADOS = {}, pruebaSel = null, ocupado = false, pestanaLanzador = "R5";
let vistaActual = "mapa", swSel = "switch-borde", filtroRegla = "todas", paquetesPrevios = {}, cargandoVista = false;

const esc = t => String(t ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const $ = id => document.getElementById(id);
const pedir = (url, cuerpo) => fetch(url, cuerpo === undefined ? {} :
  { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo) }).then(x => x.json());

// ---------------------------------------------------------------- pruebas
async function iniciarPruebas() {
  const r = await pedir("/api/pruebas");
  CATALOGO = r.pruebas; RESULTADOS = r.resultados || {}; ocupado = !!r.en_curso;
  verLanzador("R5");
}

function verLanzador(cual) {
  pestanaLanzador = cual;
  document.querySelectorAll("#lanzador-tabs button").forEach(b => b.classList.toggle("sel", b.dataset.l === cual));
  $("zona-pruebas").classList.toggle("oculto", cual === "libre");
  $("zona-libre").classList.toggle("oculto", cual !== "libre");
  if (cual === "libre") return;
  const lista = CATALOGO.filter(p => p.req === cual);
  if (!pruebaSel || pruebaSel.req !== cual) pruebaSel = lista[0];
  pintarPruebas();
}

function pintarPruebas() {
  $("lista-pruebas").innerHTML = CATALOGO.filter(p => p.req === pestanaLanzador).map(p => {
    const res = RESULTADOS[p.clave];
    const marca = res ? `<span class="res ${res.ok ? "ok" : "mal"}">${res.ok ? "✔" : "✖"}</span>` : "";
    return `<div class="item-prueba ${p === pruebaSel ? "sel" : ""}" data-clave="${p.clave}">
      <span class="num-prueba">${p.n}</span><span class="nom">${esc(p.nombre)}</span>${marca}</div>`;
  }).join("");
  const p = pruebaSel; if (!p) return;
  const res = RESULTADOS[p.clave];
  $("detalle-prueba").innerHTML =
    `<div class="que">${esc(p.que)}</div>
     <div class="meta">${p.esperado === "bloqueo" ? `Espera: sid ${p.sid}` : "Espera: sin bloqueo"} · desde ${esc(p.origenes.join(" y "))}</div>
     ${p.aviso ? `<div class="aviso-prueba">${esc(p.aviso)}</div>` : ""}
     <details><summary>Ver comandos</summary>${p.comandos.map(c => `<code><b>${esc(c.vm)}</b> ${esc(c.cmd)}</code>`).join("")}</details>
     ${res ? `<div class="veredicto ${res.ok ? "ok" : "mal"}">${esc(res.texto)}</div>` : ""}`;
  $("btn-prueba").disabled = $("btn-recuperar").disabled = ocupado;
  $("btn-prueba-stop").disabled = !ocupado;
}

async function lanzarPrueba() {
  if (!pruebaSel) return;
  const r = await pedir("/api/prueba/lanzar", { clave: pruebaSel.clave });
  if (!r.ok) { toast(r.mensaje); lineaConsola("[rechazado] " + r.mensaje, "stop"); }
}
async function pararPrueba() { await pedir("/api/prueba/detener", {}); }
async function recuperarLab() {
  if (!confirm("¿Recuperar el laboratorio? Quita los bloqueos de R5, las reglas por MAC de h1/h2 y vuelve a autenticarlos.")) return;
  const r = await pedir("/api/recuperar", {});
  if (!r.ok) toast(r.mensaje);
}
function pruebaInicio() { ocupado = true; limpiarConsola(); verTab("consola"); pintarPruebas(); }
function pruebaFin(d) {
  ocupado = false;
  if (d.resultado) { RESULTADOS[d.resultado.clave] = d.resultado; toast(d.resultado.texto); }
  pintarPruebas(); cargarVista();
}

// ---------------------------------------------------------------- vistas del centro
function verVista(nombre) {
  vistaActual = nombre;
  document.querySelectorAll("#vistas button").forEach(b => b.classList.toggle("sel", b.dataset.v === nombre));
  ["reglas", "integrador", "sesiones"].forEach(v => $("vista-" + v).classList.toggle("oculto", v !== nombre));
  cargarVista();
}

async function cargarVista() {
  if (vistaActual === "mapa" || cargandoVista) return;
  cargandoVista = true;
  try {
    const nombre = vistaActual, r = await pedir("/api/" + nombre);
    if (nombre === vistaActual) ({ reglas: pintarReglas, integrador: pintarIntegrador, sesiones: pintarSesiones })[nombre](r);
  } catch (e) { toast("no se pudo leer la vista: " + e.message); }
  cargandoVista = false;
}

function pintarReglas(r) {
  const cont = $("vista-reglas");
  if (!r.ok) { cont.innerHTML = "<div class='vacio'>ONOS no respondió. Revisa ONOS_PASS y que node-ctrl-2 esté arriba.</div>"; return; }
  const nombres = Object.keys(r.switches);
  if (!nombres.includes(swSel)) swSel = nombres[0];
  const todas = r.switches[swSel] || [];
  const filas = todas.filter(f => filtroRegla === "todas" || f.tipo === filtroRegla);
  const chips = nombres.map(n => {
    const b = r.switches[n].filter(f => f.tipo === "bloqueo").length;
    return `<button class="${n === swSel ? "sel" : ""}" data-sw="${n}">${n}${b ? ` <span class="chip">${b}</span>` : ""}</button>`;
  }).join("");
  const filtros = [["todas", "Todas"], ["bloqueo", "Bloqueos"], ["espejo", "Espejo al IDS"]].map(([k, t]) =>
    `<button class="${k === filtroRegla ? "sel" : ""}" data-filtro="${k}">${t} (${todas.filter(f => k === "todas" || f.tipo === k).length})</button>`).join("");
  const cuerpo = filas.map(f => {
    const clave = swSel + f.tabla + f.prioridad + f.match.join(), antes = paquetesPrevios[clave];
    paquetesPrevios[clave] = f.paquetes;
    return `<tr class="t-${f.tipo}"><td class="num">${f.tabla}</td><td class="num">${f.prioridad}</td>
      <td class="match">${f.match.map(m => `<code>${esc(m)}</code>`).join("") || "<code>*</code>"}</td>
      <td>${esc(f.accion)}</td><td class="num ${antes !== undefined && f.paquetes > antes ? "sube" : ""}">${f.paquetes.toLocaleString()}</td>
      <td class="app">${esc(f.app.replace("org.onosproject.", "").replace("org.campus.", ""))}</td></tr>`;
  }).join("");
  const arriba = cont.scrollTop;
  cont.innerHTML = `<div class="barra-vista">${chips}</div><div class="barra-vista">${filtros}</div>
    <table class="tabla-vista"><thead><tr><th>tabla</th><th>prio</th><th>coincide con</th><th>acción</th><th>paquetes</th><th>app</th></tr></thead>
    <tbody>${cuerpo || "<tr><td colspan='6' class='vacio'>Sin reglas de este tipo.</td></tr>"}</tbody></table>`;
  cont.scrollTop = arriba;
}

function pintarIntegrador(r) {
  const clase = l => /BLOQUEO/.test(l) ? "b" : /revocada|LIBERADA|VENCIDA/.test(l) ? "r" : /TCAM|ERROR|WARN/.test(l) ? "w" : "";
  $("vista-integrador").innerHTML = "<div class='dos-logs'>" + Object.entries(r.sensores).map(([s, lineas]) =>
    `<div class="log"><h2>${esc(s)}</h2><div class="log-cuerpo mono">${lineas.map(l => `<div class="${clase(l)}">${esc(l)}</div>`).join("")
      || "<div class='vacio'>Sin eventos.</div>"}</div></div>`).join("") + "</div>";
  document.querySelectorAll(".log-cuerpo").forEach(c => c.scrollTop = c.scrollHeight);
}

function pintarSesiones(r) {
  const cont = $("vista-sesiones");
  if (!r.ok) { cont.innerHTML = "<div class='vacio'>El Policy Mapper no respondió.</div>"; return; }
  const equipos = { "fa:16:3e:b6:96:08": "h1-profesor", "fa:16:3e:71:08:66": "h2-alumno" };
  const macs = [...new Set([...Object.keys(equipos), ...Object.keys(r.sesiones)])];
  cont.innerHTML = `<table class="tabla-vista"><thead><tr><th>equipo</th><th>MAC</th><th>estado</th><th>usuario</th><th>rol</th><th>VLAN</th><th>switch</th></tr></thead><tbody>`
    + macs.map(m => {
      const s = r.sesiones[m];
      return `<tr><td>${esc(equipos[m] || "–")}</td><td class="mono">${esc(m)}</td>
        <td><span class="pill ${s ? "up" : "down"}">${s ? "con sesión" : "SIN sesión"}</span></td>
        <td>${esc(s?.username || "–")}</td><td>${esc(s?.rol || "–")}</td><td class="num">${esc(s?.vlan ?? "–")}</td><td class="mono">${esc(s?.dpid || "–")}</td></tr>`;
    }).join("") + "</tbody></table>";
}

$("lista-pruebas").addEventListener("click", ev => {
  const el = ev.target.closest("[data-clave]"); if (!el) return;
  pruebaSel = CATALOGO.find(p => p.clave === el.dataset.clave); pintarPruebas();
});
$("vista-reglas").addEventListener("click", ev => {
  const b = ev.target.closest("button"); if (!b) return;
  if (b.dataset.sw) swSel = b.dataset.sw;
  if (b.dataset.filtro) filtroRegla = b.dataset.filtro;
  cargarVista();
});
document.querySelectorAll("#lanzador-tabs button").forEach(b => b.addEventListener("click", () => verLanzador(b.dataset.l)));
document.querySelectorAll("#vistas button").forEach(b => b.addEventListener("click", () => verVista(b.dataset.v)));
setInterval(cargarVista, 4000);
iniciarPruebas();

"use strict";
// War Room de R5 — render del dashboard SOC. Solo presentacion: consume los MISMOS endpoints y eventos que antes
// (/api/topologia, /events con snapshot/ataque/..., POST /api/ataque/*). No cambia ninguna logica del backend.

const NS = "http://www.w3.org/2000/svg";
const W = 158, H = 58, SX = 1.26, SY = 1.15;      // tamaño de tarjeta y escala de las posiciones logicas
const COLOR = { control: "#ffb020", seguridad: "#4ea1ff", borde: "#2bd46a", core: "#2bd46a",
  acceso: "#38c6e0", host: "#ff4d5e", objetivo: "#a884ff", nube: "#7488aa" };
const EST = { UP: "#2bd46a", DOWN: "#ff4d5e", ALERT: "#ffb020" };

// iconos (paths en viewBox 24x24, trazo). por plano y por host especial.
const IC = {
  shield: "M12 2l8 3v6c0 5-3.6 8.6-8 11-4.4-2.4-8-6-8-11V5l8-3z",
  server: "M4 4h16v6H4zM4 14h16v6H4zM7 7h.5M7 17h.5",
  switch: "M3 7h18v4H3zM3 13h18v4H3zM7 9v.5M11 9v.5M15 9v.5M7 15v.5M11 15v.5M15 15v.5",
  db: "M12 3c4.4 0 8 1.3 8 3s-3.6 3-8 3-8-1.3-8-3 3.6-3 8-3zM4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
  skull: "M4 5h16v12H4zM7 9l3 3-3 3M13 16h4",
  laptop: "M5 6h14v9H5zM3 18h18l-1-2H4z",
  cloud: "M7 17a4 4 0 01-.5-8 5 5 0 019.5-1 3.5 3.5 0 011 6.9",
};
function iconoDe(n) {
  if (n.id === "internet") return IC.cloud;
  if (n.id === "host-jhon") return IC.skull;
  if (n.plano === "host") return IC.laptop;
  if (n.plano === "seguridad") return IC.shield;
  if (n.plano === "objetivo") return IC.db;
  if (n.plano === "control") return IC.server;
  if (n.plano.startsWith("core") || n.plano === "acceso" || n.plano === "borde") return IC.switch;
  return IC.server;
}
// iconos y severidad de cada perfil de ataque
const IC_ATK = {
  nmap: "M11 4a7 7 0 105 12l4 4M11 4a7 7 0 010 14",
  syn: "M13 2L4 14h6l-1 8 9-12h-6z",
  sqlmap: "M12 3c4 0 7 1.3 7 3s-3 3-7 3-7-1.3-7-3 3-3 7-3zM5 6v12c0 1.7 3 3 7 3s7-1.3 7-3V6",
  icmp: "M3 12h4l2 7 4-15 2 8h6",
};
const SEV = { nmap: "recon", syn: "alto", sqlmap: "alto", icmp: "medio" };

let NODOS = {}, ENLACES = [], PERFILES = [], VECINOS = {};
let perfilSel = null, origenActivo = null, atacando = false, ultimoSnapshot = null, dropsPrevios = {};

async function init() {
  reloj(); setInterval(reloj, 1000);
  const r = await fetch("/api/topologia").then(x => x.json());
  document.getElementById("modo").textContent = r.modo === "mock" ? "MOCK MODE" : "REAL";
  document.getElementById("modo").className = "badge " + r.modo;
  dibujar(r.topologia);
  lanzador(r);
  conectarSSE();
}

// ---------------------------------------------------------------- reloj
function reloj() {
  const d = new Date();
  const f = x => String(x).padStart(2, "0");
  document.getElementById("reloj-local").textContent = `${f(d.getHours())}:${f(d.getMinutes())}:${f(d.getSeconds())}`;
  document.getElementById("reloj-utc").textContent = `UTC ${f(d.getUTCHours())}:${f(d.getUTCMinutes())}:${f(d.getUTCSeconds())}`;
}

// ---------------------------------------------------------------- SVG
function px(n) { return { x: n.x * SX, y: n.y * SY }; }
function centro(n) { const p = px(n); return { x: p.x + W / 2, y: p.y + H / 2 }; }
function el(tag, attrs) { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; }

function dibujar(topo) {
  const porId = {}; topo.nodos.forEach(n => porId[n.id] = n);
  ENLACES = topo.enlaces;
  topo.nodos.forEach(n => { VECINOS[n.id] = new Set(); });
  topo.enlaces.forEach(e => { VECINOS[e.de].add(e.a); VECINOS[e.a].add(e.de); });

  // grupos (contenedores de plano)
  grupo(porId, ["node-ctrl-1", "node-ctrl-2", "node-ctrl-3"], "Plano de control");
  grupo(porId, ["node-sec-1", "node-sec-2"], "Seguridad R5");
  grupo(porId, ["sw-core-1", "sw-core-2", "sw-acc-1", "sw-acc-2"], "Core & acceso");

  // enlaces
  const gE = document.getElementById("enlaces");
  topo.enlaces.forEach(e => {
    const a = centro(porId[e.de]), b = centro(porId[e.a]);
    const l = el("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y, class: "enlace " + e.kind });
    l.dataset.de = e.de; l.dataset.a = e.a; e._el = l; gE.appendChild(l);
  });

  // nodos
  const gN = document.getElementById("nodos");
  topo.nodos.forEach(n => {
    const p = px(n), acc = COLOR[n.plano] || "#889";
    const g = el("g", { class: "nodo", transform: `translate(${p.x},${p.y})` });
    g.appendChild(el("rect", { class: "tarj", width: W, height: H, rx: 12 }));
    g.appendChild(el("rect", { class: "acento", x: 0, y: 8, width: 4, height: H - 16, rx: 2, fill: acc }));
    const ico = el("g", { class: "ic", transform: "translate(15,17) scale(1)", stroke: acc });
    ico.appendChild(el("path", { d: iconoDe(n), transform: "scale(0.92)" }));
    g.appendChild(ico);
    const t = el("text", { class: "label", x: 46, y: n.nota ? 26 : 34 }); t.textContent = n.label; g.appendChild(t);
    if (n.nota) { const s = el("text", { class: "nota", x: 46, y: 40 }); s.textContent = n.nota; g.appendChild(s); }
    if (n.id !== "internet") g.appendChild(el("circle", { class: "led", cx: W - 13, cy: 14, r: 4, fill: "#394a66" }));
    g.addEventListener("click", () => abrirDrawer(n.id));
    g.addEventListener("mouseenter", () => resaltar(n.id));
    g.addEventListener("mouseleave", quitarResaltado);
    gN.appendChild(g);
    NODOS[n.id] = { datos: n, g, led: g.querySelector(".led") };
  });
}

function grupo(porId, ids, titulo) {
  const g = document.getElementById("grupos");
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
  ids.forEach(id => { const p = px(porId[id]); x0 = Math.min(x0, p.x); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x + W); y1 = Math.max(y1, p.y + H); });
  const pad = 20;
  g.appendChild(el("rect", { class: "grupo-rect", x: x0 - pad, y: y0 - pad - 14, width: x1 - x0 + 2 * pad, height: y1 - y0 + 2 * pad + 14, rx: 16 }));
  const lbl = el("text", { class: "grupo-lbl", x: x0 - pad + 6, y: y0 - pad - 2 }); lbl.textContent = titulo; g.appendChild(lbl);
}

// hover: resalta los enlaces del nodo y atenua el resto
function resaltar(id) {
  const vec = VECINOS[id] || new Set();
  for (const nid in NODOS) NODOS[nid].g.classList.toggle("apagado", nid !== id && !vec.has(nid) && nid !== "internet");
  NODOS[id].g.classList.remove("apagado"); NODOS[id].g.classList.add("resaltado");
  ENLACES.forEach(e => {
    const toca = e.de === id || e.a === id;
    e._el.classList.toggle("resaltado", toca); e._el.classList.toggle("apagado", !toca);
  });
}
function quitarResaltado() {
  for (const nid in NODOS) NODOS[nid].g.classList.remove("apagado", "resaltado");
  ENLACES.forEach(e => e._el.classList.remove("resaltado", "apagado"));
}

// flujo de ataque animado + badge DROP en el borde
const RUTA_FLUJO = [["host-jhon", "sw-edge"], ["sw-edge", "sw-core-1"], ["sw-edge", "sw-core-2"], ["sw-core-1", "server"], ["sw-core-2", "server"]];
function marca(de, a) { return ENLACES.find(e => (e.de === de && e.a === a) || (e.de === a && e.a === de)); }
function actualizarFlujo() {
  const hayDrops = ultimoSnapshot && (ultimoSnapshot.drops || []).length > 0;
  RUTA_FLUJO.forEach(([de, a]) => { const e = marca(de, a); if (e) e._el.classList.remove("flujo"); });
  quitarBadgeDrop();
  if (!atacando) return;
  // el primer tramo (atacante -> borde) siempre fluye; los de aguas abajo solo si aun no hay bloqueo
  const e0 = marca("host-jhon", "sw-edge"); if (e0) e0._el.classList.add("flujo");
  if (!hayDrops) {
    RUTA_FLUJO.slice(1).forEach(([de, a]) => { const e = marca(de, a); if (e) e._el.classList.add("flujo"); });
  } else {
    badgeDrop();   // el trafico llego al borde y ahi se corta: badge DROP
  }
}
function badgeDrop() {
  if (document.getElementById("badge-drop") || !NODOS["sw-edge"]) return;
  const c = centro(NODOS["sw-edge"].datos);
  const g = el("g", { id: "badge-drop", class: "drop-badge", transform: `translate(${c.x - 20},${c.y - 46})` });
  g.appendChild(el("rect", { width: 46, height: 18, rx: 4 }));
  const t = el("text", { x: 23, y: 13, "text-anchor": "middle" }); t.textContent = "DROP"; g.appendChild(t);
  document.getElementById("nodos").appendChild(g);
}
function quitarBadgeDrop() { const b = document.getElementById("badge-drop"); if (b) b.remove(); }

// ---------------------------------------------------------------- lanzador (cards de perfil)
function lanzador(r) {
  PERFILES = r.perfiles;
  const selO = document.getElementById("origen");
  r.hosts.forEach(h => { const o = document.createElement("option"); o.value = o.textContent = h; selO.appendChild(o); });
  document.getElementById("destino").value = r.destino_por_defecto || "";
  const cont = document.getElementById("cards-perfil");
  r.perfiles.forEach((p, i) => {
    const sev = SEV[p.clave] || "medio";
    const d = document.createElement("div");
    d.className = "card-perfil" + (i === 0 ? " sel" : "");
    d.dataset.clave = p.clave;
    d.innerHTML = `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="${IC_ATK[p.clave] || ""}"/></svg>`
      + `<div class="txt"><span class="nom">${p.nombre}</span><span class="sev ${sev}">${sev}</span></div>`;
    d.title = p.descripcion + " · requiere: " + p.herramienta;
    d.onclick = () => { document.querySelectorAll(".card-perfil").forEach(c => c.classList.remove("sel")); d.classList.add("sel"); perfilSel = p.clave; };
    cont.appendChild(d);
    if (i === 0) perfilSel = p.clave;
  });
}
async function lanzar() {
  limpiarConsola();
  const cuerpo = { origen: val("origen"), perfil: perfilSel, destino: val("destino") };
  const r = await fetch("/api/ataque/lanzar", { method: "POST", body: JSON.stringify(cuerpo) }).then(x => x.json());
  if (!r.ok) { toast(r.mensaje); lineaConsola("[rechazado] " + r.mensaje, "stop"); }
}
async function detener() { if (origenActivo) await fetch("/api/ataque/detener", { method: "POST", body: JSON.stringify({ origen: origenActivo }) }); }
function val(id) { return document.getElementById(id).value; }

// ---------------------------------------------------------------- SSE
function conectarSSE() {
  const es = new EventSource("/events");
  es.onopen = () => vivo(true); es.onerror = () => vivo(false);
  es.addEventListener("snapshot", e => aplicar(JSON.parse(e.data)));
  es.addEventListener("ataque_inicio", e => { const d = JSON.parse(e.data); origenActivo = d.origen; atacando = true; botones(true); actualizarFlujo();
    lineaConsola(`▶ ${d.perfil} desde ${d.origen} → ${d.destino}`, "cmd"); });
  es.addEventListener("ataque", e => lineaConsola(JSON.parse(e.data).linea));
  es.addEventListener("ataque_fin", e => { origenActivo = null; atacando = false; botones(false); actualizarFlujo(); lineaConsola("— fin —", "fin"); });
  es.addEventListener("aviso", e => toast(JSON.parse(e.data).texto));
}
function vivo(ok) {
  const l = document.getElementById("live");
  l.className = "live" + (ok ? "" : " off");
  document.getElementById("live-txt").textContent = ok ? "LIVE" : "OFFLINE";
}

function aplicar(s) {
  ultimoSnapshot = s;
  // nodos
  let up = 0;
  for (const [id, e] of Object.entries(s.nodos || {})) {
    const n = NODOS[id]; if (!n) continue; n.estado = e;
    if (e === "UP") up++;
    if (n.led) n.led.setAttribute("fill", EST[e] || "#394a66");
    n.g.classList.toggle("alert", e === "ALERT");
    n.g.classList.toggle("apagado-estado", false);
  }
  // DROPs
  const filas = s.drops || [], tb = document.getElementById("drops");
  tb.innerHTML = filas.map(d => {
    const clave = d.ip + "@" + d.switch, prev = dropsPrevios[clave];
    const nuevo = prev === undefined, sube = prev !== undefined && d.paquetes > prev;
    return `<tr class="${nuevo ? "nuevo" : ""}"><td class="ip">${d.ip}</td><td>${d.switch}</td>` +
      `<td class="num">${d.prioridad}</td><td class="num"><span class="paq-badge ${sube ? "sube" : ""}">${d.paquetes}</span></td></tr>`;
  }).join("");
  dropsPrevios = {}; filas.forEach(d => dropsPrevios[d.ip + "@" + d.switch] = d.paquetes);
  document.getElementById("drops-n").textContent = filas.length ? filas.length : "";
  document.getElementById("drops-vacio").style.display = filas.length ? "none" : "block";
  // KPIs
  document.getElementById("kpi-nodos").textContent = up;
  const al = Object.values((s.telemetria || {}).sensores || {}).reduce((a, v) => a + (v.alertas_ultimo_minuto || 0), 0);
  document.getElementById("kpi-alertas").textContent = al;
  document.getElementById("kpi-drops").textContent = filas.length;
  // salud + flujo + drawer
  salud(s.telemetria || {});
  actualizarFlujo();
  if (drawerAbierto) refrescarDrawer();
}

function salud(t) {
  document.getElementById("onos").innerHTML = (t.onos || []).map(c =>
    `<div class="fila"><span class="k">${c.id}</span><span class="pill ${c.estado === "READY" ? "up" : "down"}">${c.estado}</span></div>`).join("");
  document.getElementById("sensores").innerHTML = Object.entries(t.sensores || {}).map(([id, v]) => {
    const chips = Object.entries(v.docker || {}).map(([c, e]) => `<span class="pill ${e === "up" ? "up" : "down"}">${c.replace("r5-", "")}</span>`).join("");
    return `<div class="sensor"><div class="cab"><b>${id}</b><span class="k">${v.alertas_ultimo_minuto ?? "–"} alertas/min</span></div><div class="chips">${chips}</div></div>`;
  }).join("");
}

// ---------------------------------------------------------------- consola
function lineaConsola(txt, clase) {
  const c = document.getElementById("consola"), d = document.createElement("div");
  if (!clase && txt.startsWith("$ ")) clase = "cmd";
  if (!clase && /\b(DROP|ALERT|CRITICAL|bloqueado|filtrados)\b/i.test(txt)) clase = "danger";
  if (!clase && txt.startsWith("[STOP]")) clase = "stop";
  if (clase === "cmd") { d.className = "cmd"; d.innerHTML = colorIPs(txt); }
  else { d.className = clase || "l"; d.innerHTML = colorIPs(txt); }
  c.appendChild(d);
  while (c.children.length > 500) c.removeChild(c.firstChild);
  c.scrollTop = c.scrollHeight;
}
function colorIPs(t) {
  return t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/(\d{1,3}(?:\.\d{1,3}){3})/g, '<span class="ip">$1</span>');
}
function limpiarConsola() { document.getElementById("consola").innerHTML = ""; }
function copiarConsola() { navigator.clipboard?.writeText(document.getElementById("consola").innerText).then(() => toast("consola copiada")); }
function botones(c) { document.getElementById("btn-lanzar").disabled = c; document.getElementById("btn-stop").disabled = !c; }

// ---------------------------------------------------------------- drawer
let drawerAbierto = null;
function abrirDrawer(id) { drawerAbierto = id; document.getElementById("drawer").classList.add("abierto"); refrescarDrawer(); }
function cerrarDrawer() { drawerAbierto = null; document.getElementById("drawer").classList.remove("abierto"); }
function refrescarDrawer() {
  const id = drawerAbierto, n = NODOS[id]; if (!n) return;
  document.getElementById("d-nombre").textContent = n.datos.label;
  document.getElementById("d-sub").textContent = `${n.datos.plano}${n.datos.nota ? " · " + n.datos.nota : ""} — estado ${n.estado || "?"}`;
  let html = ""; const s = ultimoSnapshot || {};
  const sens = (s.telemetria && s.telemetria.sensores && s.telemetria.sensores[id]) || null;
  if (sens) {
    html += "<div class='tarjeta'><h2>Contenedores</h2>" + Object.entries(sens.docker || {}).map(([c, e]) =>
      `<div class="fila"><span class="k">${c}</span><span class="pill ${e === "up" ? "up" : "down"}">${e}</span></div>`).join("") + "</div>";
    html += `<div class='tarjeta'><h2>Métricas</h2>
      <div class="fila"><span class="k">alertas/min</span><span class="num">${sens.alertas_ultimo_minuto ?? "–"}</span></div>
      <div class="fila"><span class="k">paquetes cap.</span><span class="num mono">${sens.paquetes_capturados ?? "–"}</span></div>
      <div class="fila"><span class="k">bloqueo p95</span><span class="num">${sens.bloqueo_ms_p95 ?? "–"} ms</span></div></div>`;
  }
  const mis = (s.drops || []).filter(d => d.switch === id);
  if (mis.length) html += "<div class='tarjeta'><h2>DROPs en este switch</h2>" + mis.map(d =>
    `<div class="fila"><span class="ip mono" style="color:var(--drop)">${d.ip}</span><span class="num">${d.paquetes} paq.</span></div>`).join("") + "</div>";
  if (!html) html = "<div class='vacio'>Sin detalle adicional para este nodo.</div>";
  document.getElementById("d-cuerpo").innerHTML = html;
}

// ---------------------------------------------------------------- toast
let toastT = null;
function toast(txt) { const el = document.getElementById("toast"); el.textContent = txt; el.classList.add("ver");
  clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove("ver"), 3800); }

init();

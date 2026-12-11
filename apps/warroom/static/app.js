"use strict";
// War Room de R5 — render del dashboard SOC. Solo presentacion: consume los MISMOS endpoints y eventos que antes
// (/api/topologia, /events con snapshot/ataque/..., POST /api/ataque/*). No cambia ninguna logica del backend.

const NS = "http://www.w3.org/2000/svg";
const W = 158, H = 58;                               // tamaño de la tarjeta de cada nodo
const CLAVE_POS = "warroom.posiciones.v3";           // posiciones movidas a mano (se guardan en el navegador)
const COLOR = { control: "#b45309", seguridad: "#1d4ed8", borde: "#15803d", core: "#15803d",
  acceso: "#0e7490", host: "#cf1f36", objetivo: "#6d28d9", nube: "#64748b" };
const EST = { UP: "#16a34a", DOWN: "#dc2626", ALERT: "#d97706" };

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
  if (n.id === "vm-atacante") return IC.skull;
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
function px(n) { return { x: n.x, y: n.y }; }
function centro(n) { const p = px(n); return { x: p.x + W / 2, y: p.y + H / 2 }; }
function el(tag, attrs) { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; }

let PORID = {};
function dibujar(topo) {
  const porId = {}; topo.nodos.forEach(n => porId[n.id] = n);
  PORID = porId;
  const guardadas = leerPosiciones();
  topo.nodos.forEach(n => { n.x0 = n.x; n.y0 = n.y; const g = guardadas[n.id]; if (g) { n.x = g[0]; n.y = g[1]; } });
  ENLACES = topo.enlaces;
  topo.nodos.forEach(n => { VECINOS[n.id] = new Set(); });
  topo.enlaces.forEach(e => { VECINOS[e.de].add(e.a); VECINOS[e.a].add(e.de); });

  dibujarGrupos();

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
    if (n.id !== "internet") g.appendChild(el("circle", { class: "led", cx: W - 13, cy: 14, r: 4, fill: "#a8b3c5" }));
    g.dataset.id = n.id;
    g.addEventListener("mouseenter", () => resaltar(n.id));
    g.addEventListener("mouseleave", quitarResaltado);
    gN.appendChild(g);
    NODOS[n.id] = { datos: n, g, led: g.querySelector(".led") };
  });
  activarArrastre();
  ajustarVista();
}

function dibujarGrupos() {
  document.getElementById("grupos").replaceChildren();
  grupo(PORID, ["node-ctrl-1", "node-ctrl-2", "node-ctrl-3"], "Plano de control");
  grupo(PORID, ["node-sec-1", "node-sec-2"], "Seguridad R5");
  grupo(PORID, ["sw-core-1", "sw-core-2", "sw-acc-1", "sw-acc-2"], "Core & acceso");
}

// ---------------------------------------------------------------- mover nodos, desplazar y hacer zoom
let arrastre = null;
function leerPosiciones() { try { return JSON.parse(localStorage.getItem(CLAVE_POS)) || {}; } catch (e) { return {}; } }
function guardarPosiciones() {
  const p = {}; Object.values(PORID).forEach(n => { if (n.x !== n.x0 || n.y !== n.y0) p[n.id] = [Math.round(n.x), Math.round(n.y)]; });
  try { localStorage.setItem(CLAVE_POS, JSON.stringify(p)); } catch (e) { /* sin almacenamiento: solo dura la sesion */ }
}
function moverNodo(id) {
  const n = PORID[id], c = centro(n);
  NODOS[id].g.setAttribute("transform", `translate(${n.x},${n.y})`);
  ENLACES.forEach(e => {
    if (e.de === id) { e._el.setAttribute("x1", c.x); e._el.setAttribute("y1", c.y); }
    if (e.a === id) { e._el.setAttribute("x2", c.x); e._el.setAttribute("y2", c.y); }
  });
  dibujarGrupos();
  if (id === "switch-borde") { quitarBadgeDrop(); actualizarFlujo(); }
}
function activarArrastre() {
  const svg = document.getElementById("svg");
  const punto = ev => { const p = svg.createSVGPoint(); p.x = ev.clientX; p.y = ev.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); };
  svg.addEventListener("pointerdown", ev => {
    if (ev.button !== 0) return;
    const g = ev.target.closest(".nodo"), p = punto(ev);
    arrastre = { id: g ? g.dataset.id : null, cx: ev.clientX, cy: ev.clientY, movido: false, vb: vista(), escala: svg.getScreenCTM().a };
    if (g) { const n = PORID[arrastre.id]; arrastre.dx = p.x - n.x; arrastre.dy = p.y - n.y; }
    svg.setPointerCapture(ev.pointerId);
  });
  svg.addEventListener("pointermove", ev => {
    if (!arrastre) return;
    const dx = ev.clientX - arrastre.cx, dy = ev.clientY - arrastre.cy;
    if (!arrastre.movido && Math.hypot(dx, dy) < 4) return;
    arrastre.movido = true; svg.classList.add("arrastrando"); quitarResaltado();
    if (arrastre.id) {
      const p = punto(ev), n = PORID[arrastre.id];
      n.x = p.x - arrastre.dx; n.y = p.y - arrastre.dy; moverNodo(arrastre.id);
    } else {
      const v = arrastre.vb; ponerVista(v.x - dx / arrastre.escala, v.y - dy / arrastre.escala, v.w, v.h);
    }
  });
  const soltar = ev => {
    if (!arrastre) return;
    if (arrastre.id && !arrastre.movido && ev.type === "pointerup") abrirDrawer(arrastre.id);
    else if (arrastre.id) guardarPosiciones();
    arrastre = null; svg.classList.remove("arrastrando");
  };
  svg.addEventListener("pointerup", soltar); svg.addEventListener("pointercancel", soltar);
  svg.addEventListener("wheel", ev => {
    ev.preventDefault();
    const p = punto(ev), v = vista(), f = ev.deltaY > 0 ? 1.1 : 1 / 1.1, w = v.w * f;
    if (w < 400 || w > 5000) return;
    ponerVista(p.x - (p.x - v.x) * f, p.y - (p.y - v.y) * f, w, v.h * f);
  }, { passive: false });
}
function vista() { const b = document.getElementById("svg").viewBox.baseVal; return { x: b.x, y: b.y, w: b.width, h: b.height }; }
function ponerVista(x, y, w, h) { document.getElementById("svg").setAttribute("viewBox", `${x} ${y} ${w} ${h}`); }
function ajustarVista() {                              // encuadra todos los nodos, esten donde esten
  const ns = Object.values(PORID); if (!ns.length) return;
  const x0 = Math.min(...ns.map(n => n.x)) - 30, y0 = Math.min(...ns.map(n => n.y)) - 45;
  const x1 = Math.max(...ns.map(n => n.x + W)) + 30, y1 = Math.max(...ns.map(n => n.y + H)) + 55;
  ponerVista(x0, y0, x1 - x0, y1 - y0);
}
function restablecerPosiciones() {
  try { localStorage.removeItem(CLAVE_POS); } catch (e) { /* nada que borrar */ }
  Object.values(PORID).forEach(n => { n.x = n.x0; n.y = n.y0; moverNodo(n.id); });
  ajustarVista();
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
  if (arrastre) return;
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
const RUTA_FLUJO = [["vm-atacante", "switch-borde"], ["switch-borde", "sw-core-1"], ["switch-borde", "sw-core-2"], ["sw-core-1", "server"], ["sw-core-2", "server"]];
function marca(de, a) { return ENLACES.find(e => (e.de === de && e.a === a) || (e.de === a && e.a === de)); }
function actualizarFlujo() {
  const hayDrops = ultimoSnapshot && (ultimoSnapshot.drops || []).length > 0;
  RUTA_FLUJO.forEach(([de, a]) => { const e = marca(de, a); if (e) e._el.classList.remove("flujo"); });
  quitarBadgeDrop();
  if (!atacando) return;
  // el primer tramo (atacante -> borde) siempre fluye; los de aguas abajo solo si aun no hay bloqueo
  const e0 = marca("vm-atacante", "switch-borde"); if (e0) e0._el.classList.add("flujo");
  if (!hayDrops) {
    RUTA_FLUJO.slice(1).forEach(([de, a]) => { const e = marca(de, a); if (e) e._el.classList.add("flujo"); });
  } else {
    badgeDrop();   // el trafico llego al borde y ahi se corta: badge DROP
  }
}
function badgeDrop() {
  if (document.getElementById("badge-drop") || !NODOS["switch-borde"]) return;
  const c = centro(NODOS["switch-borde"].datos);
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
  es.addEventListener("ataque_inicio", e => { const d = JSON.parse(e.data); origenActivo = d.origen; atacando = true; botones(true); actualizarFlujo(); verTab("consola");
    lineaConsola(`▶ ${d.perfil} desde ${d.origen} → ${d.destino}`, "cmd"); });
  es.addEventListener("ataque", e => lineaConsola(JSON.parse(e.data).linea));
  es.addEventListener("ataque_fin", e => { origenActivo = null; atacando = false; botones(false); actualizarFlujo(); lineaConsola("— fin —", "fin"); });
  es.addEventListener("aviso", e => toast(JSON.parse(e.data).texto));
  es.addEventListener("prueba_inicio", () => pruebaInicio());                 // pruebas.js
  es.addEventListener("prueba_fin", e => pruebaFin(JSON.parse(e.data)));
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
    if (n.led) n.led.setAttribute("fill", EST[e] || "#a8b3c5");
    n.g.classList.toggle("alert", e === "ALERT");
    n.g.classList.toggle("apagado-estado", false);
  }
  // DROPs
  const filas = s.drops || [], tb = document.getElementById("drops");
  tb.innerHTML = filas.map(d => {
    const clave = d.ip + "@" + d.switch, prev = dropsPrevios[clave];
    const nuevo = prev === undefined, sube = prev !== undefined && d.paquetes > prev;
    return `<tr class="${nuevo ? "nuevo" : ""}"><td class="ip">${d.ip}</td><td>${d.switch}</td><td>${d.firma || "–"}${d.por === "destino" ? " (por destino)" : ""}</td>` +
      `<td class="num">${d.prioridad}</td><td class="num"><span class="paq-badge ${sube ? "sube" : ""}">${d.paquetes}</span></td>` +
      `<td class="num">${d.mitigacion_ms != null ? d.mitigacion_ms + " ms" : "–"}</td>` +
      `<td><button class="btn-fila" data-ip="${d.ip}" title="Quita el DROP de ${d.ip} en todos los switches">Quitar</button></td></tr>`;
  }).join("");
  dropsPrevios = {}; filas.forEach(d => dropsPrevios[d.ip + "@" + d.switch] = d.paquetes);
  document.getElementById("drops-n").textContent = filas.length ? filas.length : "";
  document.getElementById("drops-vacio").style.display = filas.length ? "none" : "block";
  document.getElementById("btn-exportar").disabled = document.getElementById("btn-quitar-todos").disabled = !filas.length;
  // KPIs
  document.getElementById("kpi-nodos").textContent = up;
  const al = Object.values((s.telemetria || {}).sensores || {}).reduce((a, v) => a + (v.alertas_ultimo_minuto || 0), 0);
  document.getElementById("kpi-alertas").textContent = al;
  document.getElementById("kpi-drops").textContent = filas.length;
  const p95 = Math.max(0, ...Object.values((s.telemetria || {}).sensores || {}).map(v => v.bloqueo_ms_p95 || 0));
  document.getElementById("kpi-p95").textContent = p95 ? Math.round(p95) : "–";
  renderSpark(al);
  renderAlertas(s);
  renderHistorial(s);
  // salud + flujo + drawer
  salud(s.telemetria || {});
  actualizarFlujo();
  if (drawerAbierto) refrescarDrawer();
}

// ---------------------------------------------------------------- alertas recientes, sparkline e historial
function renderAlertas(s) {
  const al = s.alertas || [], cont = document.getElementById("alertas-lista");
  if (!cont) return;
  document.getElementById("alertas-n").textContent = al.length || "";
  document.getElementById("alertas-vacio").style.display = al.length ? "none" : "block";
  cont.innerHTML = al.map(a => `<div class="alerta sev${a.sev}">
    <div class="a-top"><span class="a-firma">${a.firma}</span><span class="a-sev">sev ${a.sev}</span></div>
    <div class="a-bot mono">${a.hora} · ${a.origen} → ${a.destino}:${a.puerto}</div></div>`).join("");
}

let histSpark = [];
function renderSpark(v) {
  const sp = document.getElementById("spark"); if (!sp) return;
  histSpark.push(v); if (histSpark.length > 32) histSpark.shift();
  const max = Math.max(1, ...histSpark), n = histSpark.length;
  const pts = histSpark.map((y, i) => `${(n < 2 ? 0 : (i / (n - 1)) * 64).toFixed(1)},${(17 - (y / max) * 15).toFixed(1)}`).join(" ");
  sp.innerHTML = `<polyline points="${pts}" fill="none" stroke="var(--acento2)" stroke-width="1.3" vector-effect="non-scaling-stroke"/>`;
}

let historial = [], dropsAnteriores = new Set(), histIniciado = false;
function renderHistorial(s) {
  const ahora = new Set((s.drops || []).map(d => d.ip + "@" + d.switch));
  const porClave = {}; (s.drops || []).forEach(d => porClave[d.ip + "@" + d.switch] = d);
  if (histIniciado) {                                 // no inundar con los que ya existian al abrir el SOC
    ahora.forEach(k => { if (!dropsAnteriores.has(k)) { const d = porClave[k]; agregarHist("BLOQUEO", d.ip, d.switch, d.firma); } });
    dropsAnteriores.forEach(k => { if (!ahora.has(k)) { const [ip, sw] = k.split("@"); agregarHist("LIBERADA", ip, sw); } });
  }
  dropsAnteriores = ahora; histIniciado = true;
  const cont = document.getElementById("historial"); if (!cont) return;
  document.getElementById("historial-vacio").style.display = historial.length ? "none" : "block";
  cont.innerHTML = historial.slice(0, 14).map(e => `<div class="hist ${e.tipo === "BLOQUEO" ? "b" : "l"}">
    <span class="h-t mono">${e.hora}</span><span class="h-tipo">${e.tipo}</span>
    <span class="h-d mono">${e.ip}@${e.sw}</span>${e.firma ? `<span class="h-f">${e.firma}</span>` : ""}</div>`).join("");
}
function agregarHist(tipo, ip, sw, firma) {
  historial.unshift({ tipo, ip, sw, firma, hora: new Date().toLocaleTimeString() });
  if (historial.length > 80) historial.pop();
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
  const caja = document.getElementById("tab-consola"); caja.scrollTop = caja.scrollHeight;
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
  const esp = (s.espejo && s.espejo[id]) || null;
  if (esp) html += `<div class='tarjeta'><h2>Espejo al IDS</h2>
    <div class="fila"><span class="k">reglas</span><span class="num">${esp.reglas}</span></div>
    <div class="fila"><span class="k">paquetes copiados</span><span class="num mono">${(esp.paquetes ?? 0).toLocaleString()}</span></div></div>`;
  const mis = (s.drops || []).filter(d => d.switch === id);
  if (mis.length) {
    html += `<div class='tarjeta'><h2>Reglas DROP en este switch <span class="chip">${mis.length}</span></h2>`
      + mis.map(reglaHtml).join("")
      + `<button class="btn-export" onclick="exportarSwitch('${id}')">⬇ Exportar incidentes (.md)</button></div>`;
  }
  else if (/^(borde|core|acceso)/.test(n.datos.plano)) html += "<div class='tarjeta'><h2>Reglas DROP en este switch</h2><div class='vacio'>Ninguna activa.</div></div>";
  if (!html) html = "<div class='vacio'>Sin detalle adicional para este nodo.</div>";
  document.getElementById("d-cuerpo").innerHTML = html;
}

// desbloquear una IP (accion de escritura; el DROP desaparece en el siguiente snapshot)
function desbloquearIP(ip) {
  if (!confirm(`¿Quitar el DROP de ${ip}? Se retira de todos los switches.`)) return;
  pedirDesbloqueo(ip);
}
function quitarTodos() {
  const ips = [...new Set(((ultimoSnapshot || {}).drops || []).map(d => d.ip))];
  if (ips.length && confirm(`¿Quitar el DROP de ${ips.join(", ")}?`)) ips.forEach(pedirDesbloqueo);
}
function pedirDesbloqueo(ip) {
  toast(`Quitando el bloqueo de ${ip}…`);
  fetch("/api/desbloquear", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ip }) })
    .then(r => r.json()).then(j => toast(j.ok ? `Desbloqueada ${ip}` : "Error: " + (j.mensaje || "")))
    .catch(() => toast("Error de red al desbloquear"));
}

// exportar los incidentes del switch como Markdown (para pegar en el informe)
function exportarIncidentes() { exportarSwitch(null); }
function exportarSwitch(id) {
  const s = ultimoSnapshot || {}, mis = (s.drops || []).filter(d => !id || d.switch === id);
  let md = `# Incidentes en ${id || "todos los switches"}\n\nGenerado: ${new Date().toLocaleString()}\n\n`;
  mis.forEach(d => {
    md += `## DROP ${d.ip} en ${d.switch}\n`;
    if (d.firma) md += `- Ataque: ${d.firma}${d.sid ? ` (sid ${d.sid})` : ""}\n`;
    if (d.destino) md += `- Destino: ${d.destino}\n`;
    if (d.hora) md += `- Detectado: ${d.hora}\n`;
    if (d.mitigacion_ms != null) md += `- Mitigado en: ${d.mitigacion_ms} ms\n`;
    md += `- Acción: ${d.accion || "DROP"} · prioridad ${d.prioridad} · tabla ${d.tabla}\n`;
    md += `- Paquetes descartados: ${d.paquetes} · bytes: ${d.bytes}\n`;
    md += `- Vida: ${d.vida_s} s · timeout: ${d.permanente ? "permanente" : d.timeout_s + " s"} · estado: ${d.estado}\n`;
    md += `- Flow id: ${d.flow_id} · deviceId: ${d.deviceId}\n`;
    if (d.match && d.match.length) md += `- Match: ${d.match.join(" , ")}\n`;
    md += "\n";
  });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([md], { type: "text/markdown" }));
  a.download = `incidentes_${id || "todos"}_${Date.now()}.md`; a.click();
  URL.revokeObjectURL(a.href); toast("incidentes exportados");
}

// una regla DROP de ONOS con TODOS sus datos + el contexto del ataque que la causo + boton desbloquear
function reglaHtml(d) {
  const fila = (k, v, cls) => (v === null || v === undefined || v === "")
    ? "" : `<div class="fila"><span class="k">${k}</span><span class="num ${cls || ""}">${v}</span></div>`;
  const vida = d.vida_s != null ? d.vida_s + " s" : null;
  const tout = d.timeout_s != null ? (d.permanente ? "permanente" : d.timeout_s + " s de inactividad") : null;
  let h = "<div class='regla'>";
  h += `<div class="regla-cab"><span class="ip mono" style="color:var(--drop)">${d.ip ?? "?"}</span>`
     + `<span class="pill-accion">${d.accion || "DROP"}</span></div>`;
  // contexto del incidente: que ataque lo causo, hacia donde y en cuanto se mitigo
  if (d.firma) {
    h += `<div class="incidente"><div class="firma">${d.firma}${d.sid ? ` <span class="sid">sid ${d.sid}</span>` : ""}</div>`;
    if (d.destino) h += `<div class="hacia mono">${d.ip} → ${d.destino}</div>`;
    h += "</div>";
    h += fila("detectado", d.hora, "mono chico");
    h += fila("mitigado en", d.mitigacion_ms != null ? d.mitigacion_ms + " ms" : null, "ok");
  }
  h += fila("prioridad", d.prioridad);
  h += fila("paquetes descartados", d.paquetes != null ? d.paquetes.toLocaleString() : null, "mono");
  h += fila("bytes", d.bytes ? d.bytes.toLocaleString() : d.bytes, "mono");
  h += fila("vida", vida);
  h += fila("timeout", tout);
  h += fila("estado", d.estado);
  h += fila("tabla", d.tabla);
  h += fila("flow id", d.flow_id, "mono chico");
  h += fila("deviceId", d.deviceId, "mono chico");
  if (d.match && d.match.length)
    h += `<div class="fila col"><span class="k">match</span><div class="match">`
       + d.match.map(m => `<code>${m}</code>`).join("") + "</div></div>";
  h += `<button class="btn-desb" onclick="desbloquearIP('${d.ip}')">⏿ Desbloquear ${d.ip}</button>`;
  h += "</div>";
  return h;
}

// ---------------------------------------------------------------- pestañas y botones de la tabla
function verTab(nombre) {
  document.querySelectorAll(".tabs button[data-tab]").forEach(b => b.classList.toggle("sel", b.dataset.tab === nombre));
  ["consola", "alertas", "historial"].forEach(t => document.getElementById("tab-" + t).classList.toggle("oculto", t !== nombre));
}
document.querySelectorAll(".tabs button[data-tab]").forEach(b => b.addEventListener("click", () => verTab(b.dataset.tab)));
document.getElementById("drops").addEventListener("click", ev => { const b = ev.target.closest("button[data-ip]"); if (b) desbloquearIP(b.dataset.ip); });

// ---------------------------------------------------------------- toast
let toastT = null;
function toast(txt) { const el = document.getElementById("toast"); el.textContent = txt; el.classList.add("ver");
  clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove("ver"), 3800); }

init();

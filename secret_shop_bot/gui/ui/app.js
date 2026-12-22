// Secret Shop Bot: a página. Toda regra fica no Python (gui/controller.py); aqui só se desenha o estado que
// poll() devolve e se repassam os cliques. window.pywebview.api é a ponte criada pelo pywebview.
// Tudo dentro de uma função: nomes globais (como $ ou api) colidem com o script que o pywebview injeta e
// derrubam a ponte com o Python.
(function () {
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const STEPS = ["verify", "test", "real"];
const POLL_MS = 200;
const MAX_LOG = 5000;

let api = null;
let since = 0;
let formDirty = true;
let logEntries = [];          // [seq, levelno, text]
let logLevel = 20;
let shown = {};               // last rendered pieces, to touch the DOM only on change
let targets = [];             // [{name, price}]
let keys = {};

// --- ícones ---------------------------------------------------------------------------------------
function svg(name) {
  const paths = (window.ICON_PATHS || {})[name] || [];
  return `<svg viewBox="0 -960 960 960" aria-hidden="true">${paths.map(d => `<path d="${d}"/>`).join("")}</svg>`;
}
function paintIcons(root = document) {
  $$("i[data-icon]", root).forEach(i => {
    if (i.dataset.painted !== i.dataset.icon) { i.innerHTML = svg(i.dataset.icon); i.dataset.painted = i.dataset.icon; }
  });
}
function iconEl(name, cls = "") { return `<i data-icon="${name}" class="${cls}"></i>`; }
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

// --- números ---------------------------------------------------------------------------------------
function parseNum(s) { const t = String(s ?? "").replace(/[.,\s]/g, ""); return /^\d+$/.test(t) ? parseInt(t, 10) : null; }
function money(v) { return v === null || v === undefined ? "?" : Number(v).toLocaleString("pt-BR"); }
function compact(v) {
  if (v >= 1e6) return (v / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + "M";
  if (v >= 1e4) return (v / 1e3).toLocaleString("pt-BR", { maximumFractionDigits: 1 }) + "k";
  return money(v);
}
function when(stamp) {   // "AAAA-MM-DD HH:MM" -> "14:32" hoje, senão "21/12 14:32"
  if (!stamp) return "";
  const [d, t] = stamp.split(" ");
  const today = new Date().toISOString().slice(0, 10);
  return d === today ? t : `${d.slice(8, 10)}/${d.slice(5, 7)} ${t}`;
}

// --- formulário ------------------------------------------------------------------------------------
function readForm() {
  const f = {};
  $$("[data-field]").forEach(el => { f[el.dataset.field] = el.value.trim(); });
  f.targets = $$("#targets input:checked").map(el => el.value);
  return f;
}

function fillForm(init) {
  const f = init.form;
  $("#backend").innerHTML = Object.entries(init.backends).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("");
  $$("[data-field]").forEach(el => { el.value = f[el.dataset.field] ?? ""; });
  $("#targets").innerHTML = init.targets.map(t => `
    <label class="check-row"><input type="checkbox" value="${esc(t.name)}" ${f.targets.includes(t.name) ? "checked" : ""}>
      <span>${esc(t.name)}</span><span class="price muted mono">${money(t.price)} gold</span></label>`).join("");
}

function formChanged() {
  formDirty = true;
  const f = readForm();
  const nTest = parseNum(f.test_refreshes), nReal = parseNum(f.real_refreshes);
  $('[data-action="test"] .label').textContent = nTest ? `Testar ${nTest} refreshes` : "Testar";
  $('[data-action="real"] .label').textContent = nReal ? `Rodar ${nReal} refreshes` : "Rodar de verdade";
  const sky = parseNum(f.min_skystones), gold = parseNum(f.min_gold);
  $("#limits-text").textContent = `${sky === null ? "sem piso" : compact(sky)} sky · ${gold === null ? "sem piso" : compact(gold)} gold`;
  const short = f.targets.map(n => n.split(" ")[0]);
  $("#targets-chip").textContent = short.length ? "Alvos: " + short.join(" + ") : "Nenhum alvo marcado";
  ["test_refreshes", "real_refreshes", "min_skystones", "min_gold", "gold", "skystones"].forEach(k => {
    const el = $(`[data-field="${k}"]`);
    el.classList.toggle("invalid", el.value.trim() !== "" && parseNum(el.value) === null);
  });
}

// --- abas ------------------------------------------------------------------------------------------
function selectTab(name) {
  $$('[role="tab"]').forEach(t => t.setAttribute("aria-selected", t.dataset.tab === name ? "true" : "false"));
  $$('[role="tabpanel"]').forEach(p => { p.hidden = p.id !== `tab-${name}`; });
}

// --- registro --------------------------------------------------------------------------------------
function levelClass(lv) { return lv >= 40 ? "l-error" : lv >= 30 ? "l-warning" : lv >= 20 ? "l-info" : "l-debug"; }

function appendLog(entries, rebuild = false) {
  const box = $("#log");
  if (rebuild) box.textContent = "";
  const frag = document.createDocumentFragment();
  for (const [, lv, text] of entries) {
    if (lv < logLevel) continue;
    const div = document.createElement("div");
    div.className = levelClass(lv);
    div.textContent = text;
    frag.appendChild(div);
  }
  box.appendChild(frag);
  while (box.childElementCount > MAX_LOG) box.firstElementChild.remove();
  if ($("#log-follow").checked) box.scrollTop = box.scrollHeight;
}

function addLogs(lines) {
  if (!lines.length) return;
  since = lines[lines.length - 1][0];
  logEntries.push(...lines);
  if (logEntries.length > MAX_LOG) logEntries = logEntries.slice(-MAX_LOG);
  appendLog(lines);
}

// --- desenho do estado -----------------------------------------------------------------------------
function changed(key, value) {
  const s = JSON.stringify(value);
  if (shown[key] === s) return false;
  shown[key] = s;
  return true;
}

function renderSteps(st) {
  const busy = st.busy;
  const nextIndex = STEPS.indexOf(st.next) + 1;
  $("#flow-progress").textContent = busy && st.active_text ? st.active_text : `Próximo: passo ${nextIndex} de 3`;
  for (const key of STEPS) {
    const card = $(`.step[data-step="${key}"]`);
    const isNext = !busy && st.next === key;
    const active = st.active === key;
    const done = (key === "verify" && st.verify === "ok") || (key === "test" && !!st.dry_done);
    const fail = key === "verify" && st.verify === "fail";
    card.classList.toggle("is-next", isNext);
    card.classList.toggle("is-active", active);
    card.classList.toggle("is-done", done && !active && !isNext);
    card.classList.toggle("is-fail", fail && !active && !isNext);
    const badge = $(".badge", card);
    const badgeHtml = done && !active ? iconEl("check") : fail && !active ? iconEl("close") : String(STEPS.indexOf(key) + 1);
    if (badge.dataset.html !== badgeHtml) { badge.innerHTML = badgeHtml; badge.dataset.html = badgeHtml; }
    let pill = ["", ""];
    if (active) pill = ["busy", iconEl("progress_activity", "spin") + esc(st.active_text)];
    else if (isNext) pill = ["next", "Próximo"];
    else if (key === "verify" && st.verify === "ok") pill = ["ok", "Sistema pronto"];
    else if (fail) pill = ["fail", "Com problema"];
    else if (key === "test" && st.dry_done) pill = ["ok", "Feito " + esc(when(st.dry_done))];
    const p = $(".step-pill", card);
    if (p.dataset.html !== pill.join("|")) { p.dataset.kind = pill[0]; p.innerHTML = pill[1]; p.dataset.html = pill.join("|"); }
    paintIcons(card);
    const btn = $(".btn", card);
    btn.classList.toggle("btn-primary", isNext);
    btn.disabled = busy;
  }
  $$("[data-field], #targets input, #save").forEach(el => { el.disabled = busy; });
}

function renderBanner(b) {
  if (!changed("banner", b)) return;
  const el = $("#banner");
  el.dataset.kind = b.kind;
  const icons = { warn: "warning", ok: "check_circle", error: "error", info: "info" };
  const i = $("#banner-icon");
  i.dataset.icon = icons[b.kind] || "info";
  paintIcons(el);
  $("#banner-text").textContent = b.text;
}

function renderChecks(checks) {
  if (!changed("checks", checks)) return;
  if (!checks.length) return;
  const icons = { ok: "check_circle", warn: "warning", fail: "error" };
  $("#checks").innerHTML = checks.map(c => `
    <div class="check" data-status="${c.status}">
      <span class="name">${iconEl(icons[c.status] || "info")}<span>${esc(c.label)}</span></span>
      <span class="result">${esc(c.message) || (c.status === "ok" ? "ok" : "")}</span>
      ${c.status !== "ok" && c.hint ? `<span class="hint">O que fazer: ${esc(c.hint)}</span>` : ""}
    </div>`).join("");
  paintIcons($("#checks"));
}

async function renderImage(st) {
  if (!changed("image", st.image_seq)) return;
  const box = $("#vision-box");
  const uri = st.has_image ? await api.image() : null;
  if (uri) {
    box.innerHTML = `<img src="${uri}" alt="Captura anotada do jogo" title="Abrir imagem">`;
    $("img", box).addEventListener("click", () => api.open("image"));
  } else {
    box.innerHTML = `${iconEl("screenshot_monitor")}<span class="muted small">${st.image_seq ? "Sem imagem: a verificação parou antes da captura" : "Sem captura ainda"}</span>`;
    paintIcons(box);
  }
  $("#open-image").disabled = !uri;
}

function renderSession(s) {
  $("#session-empty").hidden = !!s;
  $("#session").hidden = !s;
  if (!s || !changed("session", s)) return;
  const dry = s.mode === "test";
  const mode = $("#session-mode");
  mode.textContent = dry ? "Teste sem gastar" : s.running ? "Modo real: gastando skystones e gold" : "Modo real";
  mode.classList.toggle("real", !dry);
  $("#session-state").textContent = s.state;
  $(".session-buttons").hidden = !s.running;
  const pause = $("#pause");
  pause.disabled = !s.running || s.stopping;
  $("i", pause).dataset.icon = s.paused ? "play_arrow" : "pause";
  $("span", pause).textContent = s.paused ? "Retomar" : "Pausar";
  $("#stop").disabled = !s.running || s.stopping;
  paintIcons(pause);
  const max = s.max || 0;
  $("#progress-text").textContent = `Refresh ${s.refreshes} / ${max || "∞"}`;
  $("#progress-fill").style.width = max ? `${Math.min(100, (100 * s.refreshes) / max)}%` : "0";
  $("#elapsed").textContent = s.elapsed;
  const sim = dry ? '<span class="sub">simulado</span>' : "";
  const cards = [
    `<div class="stat"><span>Refreshes</span><span class="value">${s.refreshes}</span><span class="sub">de ${max || "∞"}</span></div>`,
    ...Object.entries(s.bought).map(([name, n], i) => `
      <div class="stat"><span>${esc(name)}</span><span class="value" style="color:${i % 2 ? "var(--tertiary)" : "var(--primary)"}">${n}</span>
      <span class="sub">${dry ? "o teste não compra" : "compras"}</span></div>`),
    `<div class="stat"><span>Skystones gastos</span><span class="value">${money(s.skystones_spent)}</span>${sim}</div>`,
    `<div class="stat"><span>Gold gasto</span><span class="value">${money(s.gold_spent)}</span>${sim}</div>`,
  ];
  $("#stats").innerHTML = cards.join("");
  $("#balance").textContent = `skystones ${money(s.skystones)} · gold ${money(s.gold)}${dry ? "  (simulado)" : ""}`;
  $("#cancelled-label").hidden = $("#cancelled").hidden = !dry;
  $("#cancelled").textContent = String(s.cancelled);
  $("#open-session").disabled = !s.dir;
  $("#open-report").hidden = !s.report;
  $("#keys-hint").textContent = s.running ? `Atalhos: ${keys.pause} pausa · ${keys.panic} para` : "";
  const sum = $("#summary");
  sum.hidden = !s.summary.length;
  sum.textContent = s.summary.join("\n");
}

function renderDialogs(st) {
  const confirmDlg = $("#confirm-dialog");
  if (st.confirm && !confirmDlg.open) {
    $("#confirm-lines").innerHTML = st.confirm.lines.map(l => `<li class="${l.startsWith("ATENÇÃO") ? "warn" : ""}">${esc(l)}</li>`).join("");
    $("#confirm-dry").hidden = st.confirm.dry_done;
    $("#confirm-buttons").innerHTML = st.confirm.dry_done
      ? `<button class="btn btn-danger" data-choice="run">Sim, começar</button><button class="btn" data-choice="cancel">Cancelar</button>`
      : `<button class="btn btn-primary" data-choice="test">Fazer o teste primeiro</button>
         <button class="btn btn-danger" data-choice="run">Rodar mesmo assim</button><button class="btn" data-choice="cancel">Cancelar</button>`;
    confirmDlg.showModal();
  } else if (!st.confirm && confirmDlg.open) {
    confirmDlg.close();
  }
  const closeDlg = $("#close-dialog");
  if (st.close_prompt && !closeDlg.open) closeDlg.showModal();
  else if (!st.close_prompt && closeDlg.open) closeDlg.close();
  if (st.notice && changed("notice", st.notice.seq)) showNotice(st.notice.title, st.notice.text);
}

function showNotice(title, text) {
  $("#notice-title").textContent = title;
  $("#notice-text").textContent = text;
  const d = $("#notice-dialog");
  if (!d.open) d.showModal();
}

function render(st) {
  renderSteps(st);
  renderBanner(st.banner);
  renderChecks(st.checks);
  renderImage(st);
  renderSession(st.session);
  renderDialogs(st);
  if (changed("tab", st.tab.seq) && st.tab.seq > 0) selectTab(st.tab.name);
}

// --- laço -------------------------------------------------------------------------------------------
async function tick() {
  try {
    const form = formDirty ? readForm() : null;
    formDirty = false;
    const r = await api.poll(since, form);
    addLogs(r.logs);
    render(r.state);
  } catch (e) {
    console.error(e);
  } finally {
    setTimeout(tick, POLL_MS);
  }
}

// --- ligações ---------------------------------------------------------------------------------------
function wire() {
  $$("[data-action]").forEach(b => b.addEventListener("click", async () => {
    const r = await api.start(b.dataset.action, readForm());
    if (r && r.error) {
      showNotice("Configuração", r.error);
      selectTab("config");
    }
  }));
  $$('[role="tab"]').forEach(t => t.addEventListener("click", () => selectTab(t.dataset.tab)));
  $("#limits-adjust").addEventListener("click", () => selectTab("config"));
  document.addEventListener("input", e => { if (e.target.closest("[data-field], #targets")) formChanged(); });
  document.addEventListener("change", e => { if (e.target.closest("[data-field], #targets")) formChanged(); });
  $("#save").addEventListener("click", async () => {
    const r = await api.save(readForm());
    if (r && r.error) showNotice("Salvar como padrão", r.error);
  });
  $("#open-image").addEventListener("click", () => api.open("image"));
  $("#open-session").addEventListener("click", () => api.open("session"));
  $("#open-report").addEventListener("click", () => api.open("report"));
  $("#open-runs").addEventListener("click", () => api.open("runs"));
  $("#pause").addEventListener("click", () => api.pause());
  $("#stop").addEventListener("click", () => api.stop());
  $("#confirm-buttons").addEventListener("click", e => {
    const b = e.target.closest("[data-choice]");
    if (b) { $("#confirm-dialog").close(); api.confirm(b.dataset.choice); }
  });
  $("#confirm-dialog").addEventListener("cancel", e => { e.preventDefault(); $("#confirm-dialog").close(); api.confirm("cancel"); });
  $$("[data-close]").forEach(b => b.addEventListener("click", () => { $("#close-dialog").close(); api.close(b.dataset.close === "1"); }));
  $("#close-dialog").addEventListener("cancel", e => { e.preventDefault(); $("#close-dialog").close(); api.close(false); });
  $("#notice-ok").addEventListener("click", () => $("#notice-dialog").close());
  $("#log-level").addEventListener("change", e => { logLevel = parseInt(e.target.value, 10); appendLog(logEntries, true); });
  $("#log-copy").addEventListener("click", () => api.copy($("#log").innerText));
  $("#log-clear").addEventListener("click", () => { logEntries = []; $("#log").textContent = ""; });
}

let booted = false;
async function boot(bridge) {
  if (booted) return;
  booted = true;
  api = bridge;
  paintIcons();
  wire();
  const init = await api.initial();
  $("#version").textContent = "v" + init.version;
  targets = init.targets;
  keys = init.keys;
  fillForm(init);
  formChanged();
  tick();
  const art = await api.art();
  if (art) { const img = $("#art-img"); img.src = art; img.hidden = false; }
}

if (location.search.includes("mock")) {
  // Prévia sem Python: tests/ui_mock.js simula a API (usado para conferir o visual no navegador).
  const s = document.createElement("script");
  s.src = "../../../tests/ui_mock.js";
  s.onload = () => boot(window.MOCK_API);
  document.body.appendChild(s);
} else {
  window.addEventListener("pywebviewready", () => boot(window.pywebview.api));
  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.initial === "function") {
    boot(window.pywebview.api);  // the event may have fired before this script ran
  }
}
})();

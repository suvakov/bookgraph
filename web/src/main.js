// App shell: hash router, library, book view (graph + side panel / bottom sheet + reader), filters, theme, modal.
import { aboutHtml, portraitHtml } from "./about.js";
import { analysisView, cardNet, compareView, corpusStrip, DEFAULT_COMPARE } from "./analysis.js";
import { hideTip } from "./charts.js";
import { createGraph } from "./graph.js";
import { characterPanel, overviewPanel, relationPanel } from "./panels.js";
import { loadChapter, nameMatcher, readerView } from "./reader.js";
import { esc, GITHUB_ICON, h, REPO, TYPE_GROUPS } from "./util.js";

const BASE = import.meta.env.BASE_URL;
const app = document.getElementById("app");
const $ = (id) => document.getElementById(id);
const mobile = matchMedia("(max-width: 760px)");

let book = null; // { slug, data, ctx, graph }
let kindFilter = "all";
let userHidden = false; // the side panel / sheet was closed with ✕
let compareState = { ...DEFAULT_COMPARE };
let analysisState = {};
const dataCache = new Map(); // slug -> graph.json (the Graph and Analysis tabs share it)
let indexCache = null;
let analysisData = null; // the book shown on the Analysis tab (no graph is open there)

async function loadIndex() {
  if (!indexCache) indexCache = await (await fetch(`${BASE}data/index.json`)).json();
  return indexCache;
}

async function loadData(slug) {
  if (!dataCache.has(slug)) {
    const res = await fetch(`${BASE}data/${slug}/graph.json`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const text = await res.text();
    const data = JSON.parse(text);
    data._bytes = text.length;
    for (const c of data.characters) if (c.portrait) c.portraitUrl = `${BASE}data/${slug}/${c.portrait}`;
    dataCache.set(slug, data);
  }
  return dataCache.get(slug);
}

// Header tabs: Books | Compare on the library, Graph | Analysis in a book.
function setTabs(items, active) {
  const nav = $("view-tabs");
  nav.hidden = !items;
  if (!items) return;
  nav.innerHTML = items.map(([id, label, href]) =>
    `<a href="${href}" role="tab" aria-selected="${id === active}"${id === active ? ' aria-current="page"' : ""}>${label}</a>`).join("");
}

// ---------------------------------------------------------------- theme

$("btn-theme").onclick = () => {
  const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t;
  localStorage.setItem("bg-theme", t);
  book?.graph.restyle();
};

// ---------------------------------------------------------------- modal

const modal = $("modal");
function openModal(html, cls = "") {
  modal.querySelector(".modal-body").innerHTML = html;
  modal.querySelector(".modal-card").className = `modal-card ${cls}`;
  modal.hidden = false;
  document.body.classList.add("modal-open");
  modal.querySelector(".modal-body").scrollTop = 0;
  modal.querySelector(".modal-x").focus({ preventScroll: true });
}
function closeModal() {
  modal.hidden = true;
  document.body.classList.remove("modal-open");
}
modal.addEventListener("click", (e) => e.target.closest("[data-close]") && closeModal());
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (!modal.hidden) closeModal();
  else document.body.classList.remove("filters-open");
});
let methodCache = null; // method.json: models, prompts and schemas per pipeline stage
const showAbout = async () => {
  if (!methodCache) methodCache = await fetch(`${BASE}data/method.json`).then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
  openModal(aboutHtml(book?.data ?? analysisData, methodCache), "wide");
};
$("btn-about").onclick = showAbout;
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-about]")) return showAbout();
  const p = e.target.closest("[data-portrait]");
  if (p && book) openModal(portraitHtml(book.ctx.chars[p.dataset.portrait], book.data), "portrait");
});

// ---------------------------------------------------------------- filters popover (phones)

$("btn-filters").onclick = () => document.body.classList.toggle("filters-open");
$("tb-close").onclick = () => document.body.classList.remove("filters-open");

// ---------------------------------------------------------------- routing
// #/                      library
// #/b/<slug>              book overview
// #/b/<slug>/c/<id>       character         (+ /e/<evidence id> opens the reader)
// #/b/<slug>/r/<a-b>      relationship      (+ /e/<evidence id>)
// #/b/<slug>/p/<pid>      reader at a paragraph
// #/b/<slug>/analysis     network analysis of the book
// #/compare               books compared by their network measures
function parseHash() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  if (parts[0] === "compare") return { view: "compare" };
  if (parts[0] !== "b" || !parts[1]) return { view: "library" };
  if (parts[2] === "analysis") return { view: "analysis", slug: parts[1] };
  const r = { view: "book", slug: parts[1] };
  if (parts[2] === "c" || parts[2] === "r") r.sel = { type: parts[2] === "c" ? "char" : "rel", id: parts[3] };
  if (parts[2] === "p") r.pid = parts[3];
  if (parts[4] === "e") r.ev = parts[5];
  return r;
}

const bookHref = (slug) => `#/b/${slug}`;

async function route() {
  closeModal();
  document.body.classList.remove("filters-open");
  hideTip();
  const r = parseHash();
  if (r.view === "library") return showLibrary();
  if (r.view === "compare") return showCompare();
  if (r.view === "analysis") return showAnalysis(r.slug);
  try {
    if (!book || book.slug !== r.slug) await openBook(r.slug);
  } catch (e) {
    app.innerHTML = `<div class="error">Could not load “${esc(r.slug)}”: ${esc(e.message)}. <a href="#/">Back to the library</a></div>`;
    return;
  }
  await showBook(r);
}

// ---------------------------------------------------------------- library

function leaveBook() {
  analysisData = null;
  book?.graph.destroy();
  book = null;
  $("toolbar").hidden = true;
  $("btn-filters").hidden = true;
}

async function showLibrary() {
  leaveBook();
  $("book-title").textContent = "";
  setTabs([["books", "Books", "#/"], ["compare", "Compare", "#/compare"]], "books");
  document.title = "BookGraph";
  let idx;
  try {
    idx = await loadIndex();
  } catch {
    app.innerHTML = `<div class="error">No exported books found. Run <code>bookgraph export &lt;book&gt;</code> first.</div>`;
    return;
  }
  app.innerHTML = h`<div class="library">
    <section class="lib-hero">
      <h1>Who's who in the classics</h1>
      <p>Character networks of Project Gutenberg books, built passage by passage. Every relationship is backed by quotes
        you can open in the original text.</p>
      <div class="hero-links">
        <button class="link-btn" data-about>How this was made →</button>
        <a class="link-btn gh-link" href="${REPO}" target="_blank" rel="noopener">${GITHUB_ICON} Source code on GitHub</a>
      </div>
    </section>
    ${corpusStrip(idx)}
    <div class="cards">${idx.books.map((b) => h`
      <a class="card" href="${bookHref(b.slug)}">
        <div class="covers">${(b.covers || []).map((p) => `<img src="${BASE}data/${b.slug}/${p}" alt="" loading="lazy">`).join("")}</div>
        <div class="card-body">
          <div class="card-title">${esc(b.title)}</div>
          <div class="muted">${esc(b.author)}</div>
          <div class="card-stats"><span><b>${b.characters}</b> characters</span><span><b>${b.relations}</b> relationships</span><span><b>${b.evidence}</b> quotes</span></div>
          ${cardNet(b)}
          <div class="card-top">${b.top.map(esc).join(" · ")}</div>
        </div>
      </a>`).join("")}</div>
  </div>`;
}

// ---------------------------------------------------------------- compare & analysis

// Re-rendering a view after a toggle keeps the scroll position of its scrolling container.
const keepScroll = (sel, fn) => () => {
  const top = app.querySelector(sel)?.scrollTop ?? 0;
  fn();
  const el = app.querySelector(sel);
  if (el) el.scrollTop = top;
};

async function showCompare() {
  leaveBook();
  $("book-title").textContent = "";
  setTabs([["books", "Books", "#/"], ["compare", "Compare", "#/compare"]], "compare");
  document.title = "Compare · BookGraph";
  const idx = await loadIndex();
  const render = keepScroll(".compare", () => compareView(app, idx, compareState, (st) => { compareState = st; render(); }));
  render();
  window.scrollTo(0, 0);
}

async function showAnalysis(slug) {
  leaveBook();
  let data;
  try {
    data = await loadData(slug);
  } catch (e) {
    app.innerHTML = `<div class="error">Could not load “${esc(slug)}”: ${esc(e.message)}. <a href="#/">Back to the library</a></div>`;
    return;
  }
  analysisData = data;
  const idx = await loadIndex().catch(() => null);
  $("book-title").innerHTML = h`<a href="${bookHref(slug)}">${esc(data.book.title)}</a> <span class="muted by">${esc(data.book.author)}</span>`;
  setTabs([["graph", "Graph", bookHref(slug)], ["analysis", "Analysis", `${bookHref(slug)}/analysis`]], "analysis");
  document.title = `${data.book.title} · Analysis · BookGraph`;
  if (analysisState.slug !== slug) analysisState = { slug };
  const render = keepScroll(".analysis", () => analysisView(app, data, idx, slug, analysisState, (st) => { analysisState = st; render(); }));
  render();
  window.scrollTo(0, 0);
}

// ---------------------------------------------------------------- book

const ICON = {
  fit: `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/></svg>`,
  physics: `<svg viewBox="0 0 24 24" width="17" height="17"><circle cx="12" cy="12" r="2.4" fill="currentColor"/><g stroke="currentColor" stroke-width="1.5" fill="none"><ellipse cx="12" cy="12" rx="9.5" ry="3.8"/><ellipse cx="12" cy="12" rx="9.5" ry="3.8" transform="rotate(60 12 12)"/><ellipse cx="12" cy="12" rx="9.5" ry="3.8" transform="rotate(-60 12 12)"/></g></svg>`,
  shake: `<svg viewBox="0 0 24 24" width="16" height="16"><path d="M4 7h12l-3-3M20 17H8l3 3" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  up: `<svg viewBox="0 0 24 24" width="18" height="18"><path d="M6 15l6-6 6 6" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round"/></svg>`,
};

async function openBook(slug) {
  const data = await loadData(slug);
  const lastCh = data.chapters.length - 1;
  const ctx = {
    data,
    chars: Object.fromEntries(data.characters.map((c) => [c.id, c])),
    rels: Object.fromEntries(data.relations.map((r) => [r.id, r])),
    ev: Object.fromEntries(data.evidence.map((e) => [e.id, e])),
    relsOf: {},
    filters: { minWeight: 0, mainOnly: false, upTo: lastCh, types: new Set(Object.keys(TYPE_GROUPS)) },
    cites: new Map(),
    nm: nameMatcher(data.characters),
    bookHref: () => bookHref(slug),
    charHref: (id) => `${bookHref(slug)}/c/${id}`,
    relHref: (id) => `${bookHref(slug)}/r/${id}`,
    evHref: null, // set per view (evidence opens in the context of the current selection)
  };
  for (const r of data.relations) {
    (ctx.relsOf[r.a] ||= []).push(r);
    (ctx.relsOf[r.b] ||= []).push(r);
  }
  for (const list of Object.values(ctx.relsOf)) list.sort((x, y) => y.weight - x.weight);

  book?.graph.destroy();
  userHidden = false;
  app.innerHTML = `<div class="book">
    <div id="graph-wrap">
      <div id="graph"></div>
      <div class="graph-ctl" role="toolbar" aria-label="Graph controls">
        <button data-g="in" title="Zoom in" aria-label="Zoom in">+</button>
        <button data-g="out" title="Zoom out" aria-label="Zoom out">−</button>
        <button data-g="fit" title="Fit to screen" aria-label="Fit to screen">${ICON.fit}</button>
        <button data-g="physics" title="Live physics on / off" aria-label="Live physics">${ICON.physics}</button>
        <button data-g="shake" title="Shake the layout" aria-label="Shake the layout">${ICON.shake}</button>
      </div>
      <button id="side-open" class="fab" hidden>☰ Details</button>
    </div>
    <aside id="side" data-state="open">
      <div class="sheet-bar">
        <span class="grip" aria-hidden="true"></span>
        <span class="sheet-title"></span>
        <button class="icon-btn sheet-size mobile-only" aria-label="Expand or shrink">${ICON.up}</button>
        <button class="icon-btn sheet-x" aria-label="Close panel">✕</button>
      </div>
      <div id="side-body"></div>
    </aside>
  </div>`;
  const graph = createGraph($("graph"), data, {
    onSelectChar: (id) => (location.hash = ctx.charHref(id)),
    onSelectRel: (id) => (location.hash = ctx.relHref(id)),
    onClear: () => (location.hash = bookHref(slug)),
  });
  book = { slug, data, ctx, graph };
  window.__bookgraph = book; // handy for debugging in the console
  setupToolbar();
  setupGraphControls();
  setupSheet();
  graph.render(ctx.filters);
  document.title = `${data.book.title} · BookGraph`;
  $("book-title").innerHTML = h`<a href="${bookHref(slug)}">${esc(data.book.title)}</a> <span class="muted by">${esc(data.book.author)}</span>`;
  setTabs([["graph", "Graph", bookHref(slug)], ["analysis", "Analysis", `${bookHref(slug)}/analysis`]], "graph");
}

function setupGraphControls() {
  const { graph } = book;
  const ctl = app.querySelector(".graph-ctl");
  const phys = ctl.querySelector('[data-g="physics"]');
  const syncPhys = () => {
    phys.classList.toggle("on", graph.physics());
    phys.setAttribute("aria-pressed", String(graph.physics()));
  };
  syncPhys();
  ctl.onclick = (e) => {
    const b = e.target.closest("button[data-g]");
    if (!b) return;
    const g = b.dataset.g;
    if (g === "in") graph.zoom(1.3);
    else if (g === "out") graph.zoom(1 / 1.3);
    else if (g === "fit") graph.fit();
    else if (g === "shake") graph.shake();
    else if (g === "physics") graph.setPhysics(!graph.physics()), syncPhys();
  };
}

// ------------------------------------------------ side panel: a column on desktop, a bottom sheet on phones
// states: "open" | "peek" (phones: only the title bar shows) | "hidden"

function setSheet(state) {
  const side = $("side");
  if (!side) return;
  if (state === "peek" && !mobile.matches) state = "open";
  side.dataset.state = state;
  $("side-open").hidden = state !== "hidden";
}

function setupSheet() {
  const side = $("side"), bar = side.querySelector(".sheet-bar");
  side.querySelector(".sheet-x").onclick = (e) => {
    e.stopPropagation();
    userHidden = true;
    if (location.hash !== bookHref(book.slug)) location.hash = bookHref(book.slug);
    else setSheet("hidden");
  };
  side.querySelector(".sheet-size").onclick = (e) => {
    e.stopPropagation();
    setSheet(side.dataset.state === "open" ? "peek" : "open");
  };
  $("side-open").onclick = () => {
    userHidden = false;
    setSheet("open");
  };
  // Phones: tap the bar to expand / shrink it, or swipe it up / down.
  let y0 = null, moved = false;
  bar.addEventListener("pointerdown", (e) => {
    if (!mobile.matches || e.target.closest("button")) return;
    y0 = e.clientY, moved = false;
    bar.setPointerCapture(e.pointerId);
  });
  bar.addEventListener("pointermove", (e) => {
    if (y0 != null && Math.abs(e.clientY - y0) > 8) moved = true;
  });
  bar.addEventListener("pointerup", (e) => {
    if (y0 == null) return;
    const dy = e.clientY - y0, st = side.dataset.state;
    y0 = null;
    if (!moved) return setSheet(st === "open" ? "peek" : "open");
    if (dy < -30) setSheet("open");
    else if (dy > 30) {
      if (st === "open") setSheet("peek");
      else (userHidden = true), setSheet("hidden");
    }
  });
  mobile.onchange = () => book && setSheet($("side").dataset.state);
}

function setupToolbar() {
  const { ctx, data, graph } = book;
  const f = ctx.filters;
  $("toolbar").hidden = false;
  $("btn-filters").hidden = false;
  $("char-list").innerHTML = data.characters.map((c) => `<option value="${esc(c.name)}">`).join("");
  const w = $("f-weight"), m = $("f-main"), ch = $("f-ch"), out = $("f-ch-out");
  w.value = f.minWeight;
  m.checked = f.mainOnly;
  ch.max = data.chapters.length - 1;
  ch.value = f.upTo;
  const chText = () => {
    const c = data.chapters[f.upTo];
    out.textContent = f.upTo === data.chapters.length - 1 ? "the end" : `${c.label} ${c.title || ""}`.trim();
    ch.style.setProperty("--fill", `${(100 * f.upTo) / Math.max(1, data.chapters.length - 1)}%`);
  };
  const wOut = $("f-weight-out");
  const wFill = () => {
    w.style.setProperty("--fill", `${(100 * f.minWeight) / 0.6}%`);
    wOut.textContent = f.minWeight > 0 ? f.minWeight.toFixed(2) : "all";
  };
  chText();
  wFill();
  const rerender = (relayout) => {
    graph.render(f, { relayout });
    showBook(parseHash());
  };
  w.oninput = () => { f.minWeight = +w.value; wFill(); rerender(true); };
  m.onchange = () => { f.mainOnly = m.checked; rerender(true); };
  ch.oninput = () => { f.upTo = +ch.value; chText(); rerender(false); };
  ch.onchange = () => rerender(true);
  $("f-types").innerHTML = Object.entries(TYPE_GROUPS).map(([k, g]) =>
    `<button class="chip on" data-type="${k}">${esc(g.label)}</button>`).join("");
  $("f-types").onclick = (e) => {
    const b = e.target.closest("button[data-type]");
    if (!b) return;
    const k = b.dataset.type;
    f.types.has(k) ? f.types.delete(k) : f.types.add(k);
    b.classList.toggle("on", f.types.has(k));
    rerender(true);
  };
  $("search").value = "";
  $("search").onchange = (e) => {
    const q = e.target.value.trim().toLowerCase();
    if (!q) return;
    const c = data.characters.find((c) => c.name.toLowerCase() === q)
      || data.characters.find((c) => [c.name, ...c.aliases].some((n) => n.toLowerCase().includes(q)));
    if (c) {
      document.body.classList.remove("filters-open");
      location.hash = ctx.charHref(c.id);
      e.target.value = "";
      e.target.blur();
      if (!mobile.matches) graph.center(c.id);
    }
  };
}

async function showBook(r) {
  const { ctx, data, graph } = book;
  const side = $("side"), body = $("side-body");
  const sel = r.sel && (r.sel.type === "char" ? ctx.chars[r.sel.id] : ctx.rels[r.sel.id]) ? r.sel : null;
  graph.highlight(sel);
  const selKey = sel ? `${sel.type}:${sel.id}` : "";
  const changed = selKey !== book.lastSel;
  if (changed) kindFilter = "all";
  const wasSel = !!book.lastSel;
  book.lastSel = selKey;
  ctx.cites = new Map();
  const here = sel ? (sel.type === "char" ? ctx.charHref(sel.id) : ctx.relHref(sel.id)) : bookHref(book.slug);
  ctx.evHref = (id) => `${here}/e/${id}`;

  // Sheet state and title. Phones start (and return to) the overview as a peeking bar, so the graph stays visible.
  if (sel || r.ev || r.pid) {
    userHidden = false;
    setSheet("open");
  } else if (userHidden) setSheet("hidden");
  else if (!book.shown || (changed && wasSel)) setSheet("peek");
  else if (side.dataset.state === "hidden") setSheet("open");
  book.shown = true;
  side.querySelector(".sheet-title").textContent = !sel ? "Overview"
    : sel.type === "char" ? ctx.chars[sel.id].name : `${ctx.chars[ctx.rels[sel.id].a].name} & ${ctx.chars[ctx.rels[sel.id].b].name}`;
  // On phones the sheet covers the lower part of the graph: keep the selection in the visible top part.
  if (sel && changed && mobile.matches) graph.center(sel.id, { y: 0.12 });

  // Side panel (always rendered: it also defines the evidence order used by the reader's prev/next)
  let html;
  if (!sel) html = overviewPanel(ctx);
  else if (sel.type === "char") html = characterPanel(ctx, ctx.chars[sel.id]);
  else html = relationPanel(ctx, ctx.rels[sel.id], kindFilter);
  const navList = sel?.type === "rel" ? ctx.evList : [...ctx.cites.keys()];

  if (!r.ev && !r.pid) {
    const reopened = side.classList.contains("reading");
    side.classList.remove("reading");
    body.innerHTML = html;
    if (changed || reopened) body.scrollTop = 0;
    wirePanel(body, r);
    return;
  }
  // Reader
  const ev = r.ev ? ctx.ev[r.ev] : null;
  const pid = ev ? ev.para : r.pid;
  const chIdx = data.chapters.findIndex((c) => c.p_first <= pid && pid <= c.p_last);
  if (chIdx < 0) {
    body.innerHTML = `<div class="error">Paragraph ${esc(pid)} not found.</div>`;
    return;
  }
  side.classList.add("reading");
  body.innerHTML = `<div class="loading">Loading ${esc(data.chapters[chIdx].label)}…</div>`;
  const list = await loadChapter(BASE, book.slug, chIdx);
  if (parseHash().ev !== r.ev || parseHash().pid !== r.pid) return; // navigated away meanwhile
  const rows = { chIdx, list, byId: Object.fromEntries(list.map((p) => [p.id, p])) };
  let nav = null;
  const i = ev ? navList.indexOf(ev.id) : -1;
  if (i >= 0) nav = { pos: i + 1, total: navList.length, prev: navList[i - 1], next: navList[i + 1] };
  ctx.backHref = here;
  body.innerHTML = readerView(ctx, rows, { pid, ev, nav });
  wireReader(body, here);
  const el = document.getElementById(pid), box = body.querySelector(".reader-text");
  if (el && box) box.scrollTop = el.offsetTop - box.offsetTop - box.clientHeight / 3;
}

function wirePanel(body, r) {
  body.querySelector(".kind-filter")?.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-kind]");
    if (!b) return;
    kindFilter = b.dataset.kind;
    showBook(r);
  });
}

function wireReader(body, here) {
  const { ctx, slug } = book;
  body.querySelectorAll(".ev-nav button[data-go]").forEach((b) =>
    b.addEventListener("click", () => b.dataset.go && (location.hash = `${here}/e/${b.dataset.go}`)));
  body.querySelectorAll(".ch-nav button[data-ch]").forEach((b) =>
    b.addEventListener("click", () => {
      const c = book.data.chapters[+b.dataset.ch];
      if (c) location.hash = `${bookHref(slug)}/p/${c.p_first}`;
    }));
  body.querySelector(".reader-text").addEventListener("click", (e) => {
    const nm = e.target.closest(".nm");
    if (nm) return (location.hash = ctx.charHref(nm.dataset.char));
    const p = e.target.closest("a.pid");
    if (p) {
      e.preventDefault();
      history.replaceState(null, "", `${bookHref(slug)}/p/${p.dataset.pid}`);
    }
  });
}

window.addEventListener("hashchange", route);
route();

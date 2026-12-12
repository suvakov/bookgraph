// Network statistics views: corpus summary (library), Compare tab (books against each other), Analysis tab (one book).
// Numbers come from bookgraph/network.py via graph.json `network` and index.json `books[].network`.
import { fmtNum, hbars, mountTips, scatter, bars } from "./charts.js";
import { avatar } from "./panels.js";
import { communityColor, esc, h } from "./util.js";

const pct = (x) => (x == null ? "–" : `${Math.round(x * 100)}%`);
const f2 = (x) => fmtNum(x, 2);
const f3 = (x) => (x == null ? "–" : x.toFixed(3));

/** Every metric the views can show: label, how to read it, formatting, whether a log axis suits it. */
export const METRICS = {
  words: { label: "Words", short: "Words", fmt: fmtNum, log: true, help: "Length of the book." },
  nodes: { label: "Characters in the network", short: "Characters", fmt: fmtNum, log: true,
    help: "Characters with at least one relationship." },
  edges: { label: "Relationships", short: "Relationships", fmt: fmtNum, log: true,
    help: "Pairs of characters who interact or are related in the text." },
  per10k: { label: "Characters per 10,000 words", short: "Chars / 10k words", fmt: f2,
    help: "How crowded the book is for its length." },
  mean_degree: { label: "Mean degree ⟨k⟩", short: "Mean degree", fmt: f2,
    help: "Average number of relationships per character." },
  max_degree: { label: "Largest degree", short: "Max degree", fmt: fmtNum, help: "Relationships of the best-connected character." },
  hub_share: { label: "Hub dominance", short: "Hub dominance", fmt: pct, tick: pct,
    help: "Share of all other characters that the best-connected character is linked to." },
  density: { label: "Density", short: "Density", fmt: f3, log: true,
    help: "Share of all possible character pairs that are actually related." },
  avg_clustering: { label: "Clustering coefficient", short: "Clustering", fmt: f3,
    help: "How often two people a character knows also know each other (average over characters)." },
  transitivity: { label: "Transitivity", short: "Transitivity", fmt: f3,
    help: "Share of connected triples that close into triangles, over the whole graph." },
  avg_path: { label: "Mean path length", short: "Path length", fmt: f2,
    help: "Average number of steps between two characters, in the largest connected group." },
  diameter: { label: "Diameter", short: "Diameter", fmt: fmtNum, help: "Longest shortest path between two characters." },
  modularity: { label: "Modularity Q", short: "Modularity", fmt: f3,
    help: "How cleanly the cast splits into communities. Above ~0.3 the book has clearly separate circles." },
  communities: { label: "Communities", short: "Communities", fmt: fmtNum,
    help: "Groups of characters who mostly interact with each other (Louvain, two or more members)." },
  assortativity: { label: "Degree assortativity", short: "Assortativity", fmt: f3,
    help: "Do well-connected characters link to each other (> 0) or to minor ones (< 0)? Negative means hub-and-spoke." },
  lcc_share: { label: "Largest connected group", short: "Connected", fmt: pct, tick: pct,
    help: "Share of characters that can reach each other through relationships." },
  small_world_sigma: { label: "Small-world σ", short: "Small-world σ", fmt: f2, log: true,
    help: "Clustering relative to a random graph, divided by path length relative to a random graph. Above 1 is a small world." },
};

const rowOf = (b) => ({ ...b.network, words: b.words, per10k: b.network?.nodes && b.words ? (b.network.nodes / b.words) * 1e4 : null });
const median = (xs) => {
  const v = xs.filter((x) => x != null).sort((a, b) => a - b);
  return v.length ? (v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2) : null;
};
const shortTitle = (t) => t.replace(/^(The|A) /, "").replace(/[;:,].*$/, "").replace(/^Adventures of /, "")
  .replace(/^Alice's Adventures in Wonderland$/, "Alice").replace(/^Picture of /, "").replace(/ Or$/, "");

// ---------------------------------------------------------------- library summary strip

export function corpusStrip(idx) {
  const books = idx.books.filter((b) => b.network);
  if (!books.length) return "";
  const rows = books.map(rowOf);
  const sum = (k) => idx.books.reduce((s, b) => s + (b[k] || 0), 0);
  const tile = (v, label, help) => `<div class="stat" title="${esc(help || "")}"><b>${v}</b><span>${label}</span></div>`;
  return h`<section class="corpus">
    <div class="stat-row corpus-stats">
      ${tile(idx.books.length, "books")}
      ${tile(fmtNum(sum("words")), "words")}
      ${tile(fmtNum(sum("characters")), "characters")}
      ${tile(fmtNum(sum("relations")), "relationships")}
      ${tile(fmtNum(sum("evidence")), "quotes")}
      ${tile(f2(median(rows.map((r) => r.mean_degree))), "median mean degree", METRICS.mean_degree.help)}
      ${tile(f2(median(rows.map((r) => r.avg_clustering))), "median clustering", METRICS.avg_clustering.help)}
      ${tile(f2(median(rows.map((r) => r.avg_path))), "median path length", METRICS.avg_path.help)}
    </div>
    <p class="muted small">Every book is a small world: characters are on average only ${fmtNum(Math.min(...rows.map((r) => r.avg_path)), 1)}–${fmtNum(Math.max(...rows.map((r) => r.avg_path)), 1)} steps apart, and friends of
      a friend know each other far more often than chance (median clustering ${f2(median(rows.map((r) => r.avg_clustering)))}
      against ~${f2(median(rows.map((r) => r.random_clustering)))} for a random graph of the same size).
      <a href="#/compare">Compare the books →</a></p>
  </section>`;
}

export function cardNet(b) {
  const n = b.network;
  if (!n) return "";
  return `<div class="card-net" title="Mean degree · clustering coefficient · modularity">
    <span>⟨k⟩ <b>${f2(n.mean_degree)}</b></span><span>C <b>${f2(n.avg_clustering)}</b></span><span>Q <b>${f2(n.modularity)}</b></span></div>`;
}

// ---------------------------------------------------------------- Compare tab

const PRESETS = [
  { id: "cast", name: "Cast vs length", x: "words", y: "nodes",
    note: "Casts grow more slowly than books: roughly as length to the power 0.8 (r = 0.88), so doubling the length adds about 70% more characters." },
  { id: "degree", name: "Degree vs clustering", x: "mean_degree", y: "avg_clustering",
    note: "Books where characters have more relationships also close more triangles (r = 0.65). Pride and Prejudice is the tightest social world; Les Misérables, the Odyssey and Moby Dick, full of characters met once, are the loosest." },
  { id: "density", name: "Size vs density", x: "nodes", y: "density",
    note: "Density falls roughly as 1/n: characters keep a similar number of ties however big the cast. The line is ⟨k⟩ = 4.",
    ref: { f: (n) => 4 / (n - 1), label: "⟨k⟩ = 4" } },
  { id: "small", name: "Small world", x: "nodes", y: "avg_path",
    note: "Path length grows only with the logarithm of the cast, and stays below a random graph's ln n / ln ⟨k⟩ at ⟨k⟩ = 4 (dashed line): a few protagonists link everyone.",
    ref: { f: (n) => Math.log(n) / Math.log(4), label: "random, ⟨k⟩ = 4" } },
  { id: "comm", name: "Communities", x: "nodes", y: "modularity",
    note: "Bigger casts split into more separate circles (r = 0.74). Les Misérables scores highest, then the Sherlock Holmes stories and Don Quixote, where each adventure has its own cast; Pride and Prejudice is one close-knit circle." },
  { id: "hubs", name: "Hubs", x: "hub_share", y: "assortativity",
    note: "Every book is hub-and-spoke: assortativity is negative, so main characters link to minor ones more than to each other. Further right, one protagonist reaches more of the cast; Tom Sawyer, Peter Pan and Dorian Gray each reach about two-thirds; War and Peace, with no single centre, sits furthest left." },
];

export function compareView(root, idx, state, onChange) {
  const books = idx.books.filter((b) => b.network);
  const p = PRESETS.find((x) => x.id === state.preset);
  const xk = state.x, yk = state.y;
  const X = METRICS[xk], Y = METRICS[yk];
  const opts = (sel) => Object.entries(METRICS).map(([k, m]) => `<option value="${k}"${k === sel ? " selected" : ""}>${esc(m.label)}</option>`).join("");
  root.innerHTML = h`<div class="compare">
    <section class="lib-hero slim">
      <h1>Compare the books</h1>
      <p>Each dot is a book's character network. Pick a view, or choose any two measures. Hover a dot for all its numbers;
        click to open the book's network analysis.</p>
    </section>
    <div class="cmp-controls">
      <div class="seg" role="tablist">${PRESETS.map((x) => `<button role="tab" data-preset="${x.id}" aria-selected="${x.id === state.preset}">${esc(x.name)}</button>`).join("")}</div>
      <div class="cmp-axes">
        <label>Y <select data-axis="y">${opts(yk)}</select></label>
        <label class="ctl switch small"><input type="checkbox" data-log="y"${state.yLog ? " checked" : ""}><span class="track"></span> log</label>
        <label>X <select data-axis="x">${opts(xk)}</select></label>
        <label class="ctl switch small"><input type="checkbox" data-log="x"${state.xLog ? " checked" : ""}><span class="track"></span> log</label>
      </div>
    </div>
    <div class="chart-card">
      <div class="chart-head"><b>${esc(Y.label)}</b> <span class="muted">against</span> <b>${esc(X.label)}</b></div>
      <div id="cmp-chart" class="chart-box"></div>
      <p class="muted small">${p ? esc(p.note) : `${esc(Y.help)} ${esc(X.help)}`}</p>
    </div>
    <div class="chart-card">
      <div class="chart-head"><b>All measures</b> <span class="muted">click a column to sort, a row to open the book</span></div>
      <div class="table-wrap">${compareTable(books, state)}</div>
    </div>
    <div class="chart-card glossary"><div class="chart-head"><b>What the measures mean</b></div>
      <dl class="facts-grid">${Object.values(METRICS).map((m) => `<dt>${esc(m.label)}</dt><dd>${esc(m.help)}</dd>`).join("")}</dl></div>
  </div>`;

  const draw = () => {
    const box = root.querySelector("#cmp-chart");
    const w = box.clientWidth || 640;
    const pts = books.map((b) => {
      const r = rowOf(b);
      return { x: r[xk], y: r[yk], label: shortTitle(b.title), href: `#/b/${b.slug}/analysis`, prio: r.nodes,
        tip: bookTip(b, r, [xk, yk]) };
    });
    const ref = p?.ref && p.x === xk && p.y === yk ? (() => {
      const xs = pts.map((q) => q.x).filter(Boolean);
      return { ...p.ref, x0: Math.min(...xs), x1: Math.max(...xs) };
    })() : null;
    const { svg, tips } = scatter(pts, { width: w, height: Math.min(460, Math.max(300, w * 0.6)), xLabel: X.label, yLabel: Y.label,
      xLog: state.xLog, yLog: state.yLog, xFmt: X.tick, yFmt: Y.tick, refLine: ref });
    box.innerHTML = svg;
    box._tips = tips;
  };
  draw();
  mountTips(root.querySelector("#cmp-chart"), new Proxy([], { get: (_, i) => root.querySelector("#cmp-chart")._tips?.[i] }));
  const box0 = root.querySelector("#cmp-chart");
  const ro = new ResizeObserver(() => (box0.isConnected ? draw() : ro.disconnect()));
  ro.observe(box0);

  root.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
    const q = PRESETS.find((x) => x.id === b.dataset.preset);
    onChange({ ...state, preset: q.id, x: q.x, y: q.y, xLog: !!METRICS[q.x].log, yLog: !!METRICS[q.y].log });
  }));
  root.querySelectorAll("[data-axis]").forEach((s) => s.addEventListener("change", () => {
    const k = s.value, ax = s.dataset.axis;
    onChange({ ...state, preset: null, [ax]: k, [`${ax}Log`]: !!METRICS[k].log });
  }));
  root.querySelectorAll("[data-log]").forEach((c) => c.addEventListener("change", () =>
    onChange({ ...state, [`${c.dataset.log}Log`]: c.checked })));
  root.querySelectorAll("th[data-sort]").forEach((th) => th.addEventListener("click", () =>
    onChange({ ...state, sort: th.dataset.sort, desc: state.sort === th.dataset.sort ? !state.desc : true })));
  root.querySelectorAll("tr[data-href]").forEach((tr) => tr.addEventListener("click", () => (location.hash = tr.dataset.href)));
}

function bookTip(b, r, keys) {
  const show = [...new Set([...keys, "nodes", "mean_degree", "avg_clustering", "avg_path", "modularity"])];
  return `<div class="tip-title">${esc(b.title)}</div><div class="tip-sub">${esc(b.author)}</div>
    <table class="tip-table">${show.map((k) => `<tr${keys.includes(k) ? ' class="on"' : ""}><td>${esc(METRICS[k].short)}</td><td>${esc(METRICS[k].fmt(r[k]))}</td></tr>`).join("")}</table>
    <div class="tip-sub">Hub: ${esc(b.network.hub)}</div>`;
}

const TABLE_COLS = ["words", "nodes", "edges", "mean_degree", "density", "avg_clustering", "avg_path", "diameter",
  "modularity", "communities", "assortativity", "hub_share", "small_world_sigma"];

function compareTable(books, state) {
  const rows = books.map((b) => ({ b, r: rowOf(b) }));
  const k = state.sort;
  if (k) rows.sort((a, c) => ((k === "title" ? a.b.title.localeCompare(c.b.title) : (a.r[k] ?? -1e9) - (c.r[k] ?? -1e9)) * (state.desc ? -1 : 1)));
  const arrow = (c) => (state.sort === c ? (state.desc ? " ↓" : " ↑") : "");
  return `<table class="data-table"><thead><tr><th data-sort="title">Book${arrow("title")}</th>${TABLE_COLS.map((c) =>
    `<th data-sort="${c}" title="${esc(METRICS[c].help)}">${esc(METRICS[c].short)}${arrow(c)}</th>`).join("")}<th>Hub</th></tr></thead>
    <tbody>${rows.map(({ b, r }) => `<tr data-href="#/b/${b.slug}/analysis" tabindex="0"><td>${esc(shortTitle(b.title))}</td>${TABLE_COLS.map((c) =>
      `<td>${esc(METRICS[c].fmt(r[c]))}</td>`).join("")}<td>${esc(b.network.hub)}</td></tr>`).join("")}</tbody></table>`;
}

export const DEFAULT_COMPARE = { preset: "cast", x: "words", y: "nodes", xLog: true, yLog: true, sort: "nodes", desc: true };

// ---------------------------------------------------------------- Analysis tab (one book)

export function analysisView(root, data, idx, slug, state, onChange) {
  const n = data.network;
  if (!n?.edges) {
    root.innerHTML = `<div class="error">No network statistics in this export. Run <code>bookgraph export ${esc(slug)}</code>.</div>`;
    return;
  }
  const chars = Object.fromEntries(data.characters.map((c) => [c.id, c]));
  const corpus = (idx?.books || []).filter((b) => b.network).map(rowOf);
  const self = { ...n, words: data.book.n_words, per10k: data.book.n_words ? (n.nodes / data.book.n_words) * 1e4 : null };
  const tileKeys = ["nodes", "edges", "mean_degree", "density", "avg_clustering", "transitivity", "avg_path", "diameter",
    "modularity", "communities", "assortativity", "hub_share", "lcc_share", "small_world_sigma"];
  const tile = (k) => {
    const M = METRICS[k], med = median(corpus.map((r) => r[k]));
    return `<div class="mtile" title="${esc(M.help)}"><span class="mtile-label">${esc(M.label)}</span>
      <b>${esc(M.fmt(self[k]))}</b>
      <span class="mtile-help">${esc(M.help)}</span>
      ${corpus.length > 1 && med != null ? `<span class="mtile-cmp">corpus median ${esc(M.fmt(med))}</span>` : ""}</div>`;
  };
  const top = n.node_stats.slice();
  const k = state.sort || "degree";
  // natural order: names A-Z, numbers high to low; clicking the same column again flips it
  top.sort((a, b) => (k === "name" ? chars[a.id].name.localeCompare(chars[b.id].name) : (b[k] ?? -1) - (a[k] ?? -1)) * (state.flip ? -1 : 1));
  const shown = state.all ? top : top.slice(0, 15);
  const arrow = (c) => (k === c ? ((c === "name") !== !!state.flip ? " ↑" : " ↓") : "");
  const cols = [["degree", "Degree", "Number of relationships"], ["strength", "Strength", "Sum of relationship weights"],
    ["betweenness", "Betweenness", "Share of shortest paths between others that pass through this character: the go-betweens"],
    ["closeness", "Closeness", "1 / average distance to everyone else in the connected group"],
    ["clustering", "Clustering", "How many of this character's acquaintances know each other"]];

  root.innerHTML = h`<div class="analysis">
    <section class="lib-hero slim">
      <h1>${esc(data.book.title)}</h1>
      <p>The character network as a graph: ${n.nodes} characters, ${n.edges} relationships.
        ${esc(n.hub)} is the hub, linked to ${pct(n.hub_share)} of the others.
        ${n.small_world_sigma > 1 ? `Like every book here it is a small world: clustering is ${fmtNum(n.avg_clustering / n.random_clustering, 1)}× a random graph's, at a similar path length.` : ""}</p>
    </section>
    <div class="mtiles">${tileKeys.map(tile).join("")}</div>
    <div class="chart-grid">
      <div class="chart-card">
        <div class="chart-head"><b>Degree distribution</b>
          <div class="seg small"><button data-deg="hist" aria-selected="${state.deg !== "ccdf"}">Histogram</button><button data-deg="ccdf" aria-selected="${state.deg === "ccdf"}">Log-log tail</button></div></div>
        <div id="deg-chart" class="chart-box"></div>
        <p class="muted small">${state.deg === "ccdf"
          ? "Share of characters with at least k relationships, on log-log axes. A straight line would mean a scale-free, power-law tail; book casts usually bend down instead: a few hubs, then a cut-off."
          : "How many characters have k relationships. Most characters touch only one or two others; a handful of protagonists hold the network together."}</p>
      </div>
      <div class="chart-card">
        <div class="chart-head"><b>Clustering vs degree</b></div>
        <div id="ck-chart" class="chart-box"></div>
        <p class="muted small">Each dot is a character. Minor characters sit inside one tight circle (high clustering); hubs bridge circles that do not know each other, so their clustering falls as degree rises.</p>
      </div>
    </div>
    <div class="chart-grid">
      <div class="chart-card">
        <div class="chart-head"><b>Communities</b> <span class="muted">modularity Q = ${f3(n.modularity)}</span></div>
        <div id="comm-chart"></div>
        <p class="muted small">Groups found by Louvain clustering, the same colours as the graph. Each is named after its best-connected member.</p>
      </div>
      <div class="chart-card">
        <div class="chart-head"><b>Compared with the other books</b></div>
        <div id="pos-chart" class="chart-box"></div>
        <p class="muted small">This book (highlighted) among the corpus: mean degree against clustering. <a href="#/compare">More comparisons →</a></p>
      </div>
    </div>
    <div class="chart-card">
      <div class="chart-head"><b>Most central characters</b> <span class="muted">click a column to sort</span></div>
      <div class="table-wrap"><table class="data-table central">
        <thead><tr><th data-csort="name">Character${arrow("name")}</th>${cols.map(([c, l, t]) => `<th data-csort="${c}" title="${esc(t)}">${l}${arrow(c)}</th>`).join("")}</tr></thead>
        <tbody>${shown.map((s) => {
          const c = chars[s.id];
          return `<tr data-href="#/b/${slug}/c/${s.id}" tabindex="0"><td class="who">${avatar(c, "sm")}<span>${esc(c.name)}</span></td>
            <td>${s.degree}</td><td>${f2(s.strength)}</td><td>${f3(s.betweenness)}</td><td>${f3(s.closeness)}</td><td>${f3(s.clustering)}</td></tr>`;
        }).join("")}</tbody></table></div>
      ${top.length > 15 ? `<button class="link-btn" data-all>${state.all ? "Show top 15" : `Show all ${top.length}`}</button>` : ""}
    </div>
  </div>`;

  const draw = () => {
    // degree distribution
    const dbox = root.querySelector("#deg-chart");
    const w = dbox.clientWidth || 560;
    if (state.deg === "ccdf") {
      const total = n.nodes;
      let acc = total;
      const pts = n.degree_hist.map(([kk, cnt]) => {
        const p = { x: kk, y: acc / total, label: null, tip: `<b>${kk}+ relationships</b><br>${acc} characters (${pct(acc / total)})` };
        acc -= cnt;
        return p;
      });
      const r = scatter(pts, { width: w, height: 280, xLabel: "Degree k", yLabel: "Share with degree ≥ k", xLog: true, yLog: true,
        labels: false, yFmt: (v) => (v >= 0.01 ? pct(v) : `${(v * 100).toFixed(1)}%`) });
      dbox.innerHTML = r.svg; dbox._tips = r.tips;
    } else {
      const byK = Object.fromEntries(n.degree_hist);
      const maxK = Math.max(...n.degree_hist.map((d) => d[0]));
      const data = [];
      for (let kk = 1; kk <= maxK; kk++) {
        const names = n.node_stats.filter((s) => s.degree === kk).map((s) => chars[s.id].name);
        if (byK[kk] || kk <= 12) data.push({ x: kk, y: byK[kk] || 0,
          tip: `<b>${kk} relationship${kk === 1 ? "" : "s"}</b>: ${byK[kk] || 0} character${byK[kk] === 1 ? "" : "s"}` +
            (names.length && names.length <= 6 ? `<br><span class="muted">${names.map(esc).join(", ")}</span>` : "") });
      }
      const r = bars(data, { width: w, height: 280, xLabel: "Degree k (number of relationships)", yLabel: "Characters" });
      dbox.innerHTML = r.svg; dbox._tips = r.tips;
    }
    // clustering vs degree
    const cbox = root.querySelector("#ck-chart");
    const cw = cbox.clientWidth || 560;
    const byDeg = [...n.node_stats].sort((a, b) => b.degree - a.degree);
    const labelled = new Set(byDeg.slice(0, 6).map((s) => s.id));
    const r2 = scatter(n.node_stats.filter((s) => s.degree >= 2).map((s) => ({
      x: s.degree, y: s.clustering, r: 4, label: labelled.has(s.id) ? chars[s.id].name.replace(/^(Mr|Mrs|Miss|Dr|Captain)\.? /, "").split(" ")[0] : null,
      prio: s.degree, href: `#/b/${slug}/c/${s.id}`,
      tip: `<b>${esc(chars[s.id].name)}</b><br>${s.degree} relationships · clustering ${f3(s.clustering)} · betweenness ${f3(s.betweenness)}` })),
    { width: cw, height: 280, xLabel: "Degree k", yLabel: "Clustering", xLog: true, zeroY: true, xFmt: fmtNum });
    cbox.innerHTML = r2.svg; cbox._tips = r2.tips;
    // corpus position
    const pbox = root.querySelector("#pos-chart");
    if (idx?.books?.length > 1) {
      const pw = pbox.clientWidth || 560;
      const r3 = scatter(idx.books.filter((b) => b.network).map((b) => ({ x: b.network.mean_degree, y: b.network.avg_clustering,
        label: shortTitle(b.title), hi: b.slug === slug, prio: b.slug === slug ? 1e9 : b.network.nodes, href: `#/b/${b.slug}/analysis`,
        r: b.slug === slug ? 7 : 5, tip: bookTip(b, rowOf(b), ["mean_degree", "avg_clustering"]) })),
      { width: pw, height: 280, xLabel: METRICS.mean_degree.label, yLabel: METRICS.avg_clustering.label });
      pbox.innerHTML = r3.svg; pbox._tips = r3.tips;
    }
  };
  draw();
  const tipsOf = (id) => new Proxy([], { get: (_, i) => root.querySelector(id)?._tips?.[i] });
  ["#deg-chart", "#ck-chart", "#pos-chart"].forEach((id) => mountTips(root.querySelector(id), tipsOf(id)));
  const sizes = n.community_sizes.filter(([, s]) => s >= 2).slice(0, 12);
  const hub = (c) => n.node_stats.find((s) => s.community === c);
  const hb = hbars(sizes.map(([c, s]) => ({ label: `${chars[hub(c)?.id]?.name ?? `Group ${c + 1}`}'s circle`, value: s,
    color: communityColor(c), tip: `<b>${s} characters</b><br>${n.node_stats.filter((x) => x.community === c).slice(0, 8)
      .map((x) => esc(chars[x.id].name)).join(", ")}${s > 8 ? "…" : ""}` })));
  const cc = root.querySelector("#comm-chart");
  cc.innerHTML = hb.html;
  mountTips(cc, hb.tips);
  const box0 = root.querySelector("#deg-chart");
  const ro = new ResizeObserver(() => (box0.isConnected ? draw() : ro.disconnect()));
  ro.observe(box0);

  root.querySelectorAll("[data-deg]").forEach((b) => b.addEventListener("click", () => onChange({ ...state, deg: b.dataset.deg })));
  root.querySelectorAll("th[data-csort]").forEach((th) => th.addEventListener("click", () => {
    const c = th.dataset.csort;
    onChange({ ...state, sort: c, flip: c === (state.sort || "degree") ? !state.flip : false });
  }));
  root.querySelector("[data-all]")?.addEventListener("click", () => onChange({ ...state, all: !state.all }));
  root.querySelectorAll("tr[data-href]").forEach((tr) => tr.addEventListener("click", () => (location.hash = tr.dataset.href)));
}

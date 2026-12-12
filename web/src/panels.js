// Side panels: book overview, character, relationship (with evidence browser).
import { communityColor, esc, fmtSent, h, KIND_LABEL, prettyType, sentimentColor } from "./util.js";

/** Round thumbnail: the portrait if there is one, else the initial on the community colour. */
export function avatar(c, cls = "") {
  return c.portraitUrl
    ? `<img class="av ${cls}" src="${c.portraitUrl}" alt="" loading="lazy">`
    : `<span class="av ${cls}" style="background:${communityColor(c.community)}">${esc((c.name.replace(/^the /i, "")[0] || "?").toUpperCase())}</span>`;
}

const CITE = /\[((?:[er]\d{4,5}\s*,?\s*)+)\]/g;

/** Text with [e00123, e00456] citations -> escaped HTML with numbered chips. */
export function cited(text, ctx) {
  if (!text) return "";
  let out = "";
  let last = 0;
  for (const m of text.matchAll(CITE)) {
    out += esc(text.slice(last, m.index));
    const ids = m[1].split(/[\s,]+/).filter((id) => ctx.ev[id]);
    out += ids.map((id) => chip(id, ctx)).join("");
    last = m.index + m[0].length;
  }
  return out + esc(text.slice(last));
}

function chip(id, ctx) {
  if (!ctx.cites.has(id)) ctx.cites.set(id, ctx.cites.size + 1);
  const e = ctx.ev[id];
  const later = e.ch > ctx.filters.upTo ? " later" : "";
  return `<a class="cite${later}" href="${ctx.evHref(id)}" title="${esc(`${chLabel(ctx, e.ch)}: “${e.quote}”`)}">${ctx.cites.get(id)}</a>`;
}

const chLabel = (ctx, ch) => ctx.data.chapters[ch]?.label?.replace(/\.$/, "") ?? ch;
const statusBadge = (e) =>
  e.status === "exact" ? `<span class="ok" title="quote found verbatim in the text">✓</span>`
    : `<span class="ok approx" title="quote matched approximately (${esc(e.status)})">≈</span>`;

function sparkBars(values, { color = () => "#4e79a7", height = 34, title = () => "", marks = [] } = {}) {
  const n = values.length || 1, w = 100 / n, max = Math.max(1, ...values.map((v) => Math.abs(v.v ?? v)));
  const bars = values.map((v, i) => {
    const val = v.v ?? v, bh = (Math.abs(val) / max) * (height - 4);
    return `<rect x="${i * w + w * 0.12}" y="${height - 2 - bh}" width="${w * 0.76}" height="${bh}" style="fill:${color(v, i)}"><title>${esc(title(v, i))}</title></rect>`;
  }).join("");
  const mk = marks.map((m) => `<g><title>${esc(m.title)}</title><rect x="${m.i * w + w * 0.3}" y="0" width="${w * 0.4}" height="3" fill="currentColor"/></g>`).join("");
  return `<svg class="spark" viewBox="0 0 100 ${height}" preserveAspectRatio="none">${bars}${mk}</svg>`;
}

// ---------------------------------------------------------------- overview

export function overviewPanel(ctx) {
  const d = ctx.data, b = d.book;
  const main = d.characters.filter((c) => c.main);
  const others = d.characters.filter((c) => !c.main && c.first_ch <= ctx.filters.upTo).slice(0, 24);
  return h`
    <div class="panel">
      <div class="ov-head">
        <h2 class="book-h">${esc(b.title)}</h2>
        <p class="muted">${esc(b.author)}</p>
        <div class="stat-row">
          <div><b>${d.chapters.length}</b><span>chapters</span></div>
          <div><b>${d.characters.length}</b><span>characters</span></div>
          <div><b>${d.relations.length}</b><span>relationships</span></div>
          <div><b>${d.evidence.length}</b><span>quotes</span></div>
        </div>
      </div>
      <p class="hint">Tap a character or a line in the graph. Drag characters around; every relationship opens the quotes behind it.</p>
      <h3>Main characters</h3>
      <div class="cast">${main.map((c) => h`
        <a class="cast-card" href="${ctx.charHref(c.id)}" style="--c:${communityColor(c.community)}">
          ${avatar(c, "lg")}<span class="cast-name">${esc(c.name)}</span>
          <span class="cast-role">${esc(c.role || c.description || "")}</span></a>`).join("")}</div>
      ${others.length ? h`<h3>Also in the story</h3><div class="pills">${others.map((c) =>
        `<a class="pill" href="${ctx.charHref(c.id)}">${avatar(c, "xs")}${esc(c.name)}</a>`).join("")}</div>` : ""}
      <h3>Reading the graph</h3>
      <ul class="legend">
        <li><span class="sw" style="background:${sentimentColor(0.8)}"></span>friendly
            <span class="sw" style="background:${sentimentColor(0)}"></span>neutral
            <span class="sw" style="background:${sentimentColor(-0.8)}"></span>hostile <span class="muted">— line colour</span></li>
        <li><span class="sw thick"></span> line width = how much they interact</li>
        <li><span class="sw dashed"></span> family <span class="sw dotted"></span> added by the whole-book review</li>
        <li>Node colour = community (who spends time together) · size = importance · ▢ group · ◇ animal · ⬡ other being</li>
      </ul>
      <button class="link-btn" data-about>How this was made: pipeline, models, scores and portraits →</button>
      <p class="muted small">Source: <a href="${esc(b.source)}" target="_blank" rel="noopener">Project Gutenberg #${b.id}</a>.</p>
    </div>`;
}

// ---------------------------------------------------------------- character

export function characterPanel(ctx, c) {
  const d = ctx.data;
  const rels = (ctx.relsOf[c.id] || []).filter((r) => r.first_ch <= ctx.filters.upTo);
  const phys = c.physical.map((id) => ctx.ev[id]).filter((e) => e && e.ch <= ctx.filters.upTo);
  const names = [...c.aliases, ...c.epithets.map((e) => `“${e}”`)];
  const spark = sparkBars(c.chapters, {
    title: (v, i) => `${d.chapters[i].label} ${d.chapters[i].title || ""}: ${v} mentions`,
    color: (v, i) => (i <= ctx.filters.upTo ? communityColor(c.community) : "var(--spark-off)"),
  });
  return h`
    <div class="panel">
      <div class="crumbs"><a href="${ctx.bookHref()}">← overview</a></div>
      ${c.portraitUrl ? h`<button class="hero" data-portrait="${c.id}" style="--c:${communityColor(c.community)}" title="Show the image prompt">
          <img src="${c.portraitUrl}" alt="Portrait of ${esc(c.name)}">
          <span class="hero-text"><span class="hero-name">${esc(c.name)}</span>${c.role ? `<span class="hero-role">${esc(c.role)}</span>` : ""}</span>
          <span class="hero-badge">AI portrait · prompt ⓘ</span></button>`
        : h`<h2><span class="dot big" style="background:${communityColor(c.community)}"></span>${esc(c.name)}</h2>
          ${c.role ? `<p class="role">${esc(c.role)}</p>` : ""}`}
      ${names.length ? `<p class="muted small">Also: ${esc(names.join(", "))}</p>` : ""}
      ${spoilerNote(ctx)}
      <p>${c.summary ? cited(c.summary, ctx) : esc(c.description)}</p>
      ${c.traits?.length ? h`<h3>Traits</h3><ul class="traits">${c.traits.map((t) =>
        `<li>${esc(t.trait)} ${t.evidence.filter((id) => ctx.ev[id]).map((id) => chip(id, ctx)).join("")}</li>`).join("")}</ul>` : ""}
      ${c.appearance ? `<h3>Appearance</h3><p>${cited(c.appearance, ctx)}</p>` : ""}
      <h3>Appears in</h3>${spark}
      <p class="muted small">${c.mentions} mentions · in ${c.chapters.filter(Boolean).length} of ${d.chapters.length} chapters · first in ${esc(chLabel(ctx, c.first_ch))}</p>
      <h3>Relationships (${rels.length})</h3>
      <ul class="list rels">${rels.map((r) => {
        const o = ctx.chars[r.a === c.id ? r.b : r.a];
        return h`<li><a class="rel-row" href="${ctx.relHref(r.id)}">${avatar(o, "sm")}
          <span class="rel-txt"><span class="rel-name">${esc(o.name)}</span>
          <span class="muted">${esc(r.label || r.facts.map(prettyType).join(", ") || `${r.episodes} episodes`)}</span></span>
          <span class="sbar" style="--s:${sentimentColor(r.sentiment)}" title="sentiment ${fmtSent(r.sentiment)}"></span></a></li>`;
      }).join("")}</ul>
      ${phys.length ? h`<h3>Physical evidence</h3>${evidenceList(ctx, phys, "physical")}` : ""}
    </div>`;
}

function spoilerNote(ctx) {
  return ctx.filters.upTo < ctx.data.chapters.length - 1
    ? `<p class="spoiler">Spoiler mode: the graph and evidence stop at ${esc(chLabel(ctx, ctx.filters.upTo))}, but written summaries cover the whole book.</p>` : "";
}

// ---------------------------------------------------------------- relation

export function relationPanel(ctx, r, kindFilter = "all") {
  const d = ctx.data, A = ctx.chars[r.a], B = ctx.chars[r.b];
  const all = [...r.evidence, ...(r.review?.evidence || []), ...(r.doubts || []).map((x) => x.evidence)]
    .map((id) => ctx.ev[id]).filter((e) => e && e.ch <= ctx.filters.upTo)
    .sort((x, y) => (x.para < y.para ? -1 : x.para > y.para ? 1 : 0));
  const kinds = {};
  for (const e of all) kinds[kindOf(e)] = (kinds[kindOf(e)] || 0) + 1;
  const shown = kindFilter === "all" ? all : all.filter((e) => kindOf(e) === kindFilter);
  ctx.evList = shown.map((e) => e.id);

  const byCh = new Map(r.timeline.map((t) => [t.ch, t]));
  const tl = d.chapters.map((_, i) => ({ v: byCh.get(i)?.n || 0, s: byCh.get(i)?.sentiment }));
  const marks = (r.arc || []).map((a) => ({ i: a.ch, title: `${chLabel(ctx, a.ch)}: ${a.change}` }));
  const spark = sparkBars(tl, {
    color: (v, i) => (i <= ctx.filters.upTo ? sentimentColor(v.s) : "var(--spark-off)"),
    title: (v, i) => `${d.chapters[i].label}: ${v.v} interactions, sentiment ${fmtSent(v.s)}`, marks,
  });
  const rv = r.review;
  return h`
    <div class="panel">
      <div class="crumbs"><a href="${ctx.bookHref()}">← overview</a> ·
        <a href="${ctx.charHref(A.id)}">${esc(A.name)}</a> · <a href="${ctx.charHref(B.id)}">${esc(B.name)}</a></div>
      <div class="pair"><a href="${ctx.charHref(A.id)}">${avatar(A, "md")}</a><span class="pair-line" style="--s:${sentimentColor(r.sentiment)}"></span><a href="${ctx.charHref(B.id)}">${avatar(B, "md")}</a></div>
      <h2 class="pair-h">${esc(A.name)} <span class="muted">&amp;</span> ${esc(B.name)}</h2>
      ${r.label ? `<p class="role">${esc(r.label)}</p>` : ""}
      <div class="chips static">${(r.types || []).map((t) => `<span class="chip">${esc(prettyType(t))}</span>`).join("")}
        <span class="chip sent" style="border-color:${sentimentColor(r.sentiment)}">sentiment ${fmtSent(r.sentiment)}</span>
        ${r.episodes ? `<span class="chip">${r.episodes} episodes</span>` : ""}</div>
      ${rv ? reviewBox(ctx, r) : ""}
      ${(r.doubts || []).map((x) => `<p class="doubt">⚠ The whole-book review doubts this link: ${esc(x.reason)} ${chip(x.evidence, ctx)}</p>`).join("")}
      ${spoilerNote(ctx)}
      ${r.summary ? `<p>${cited(r.summary, ctx)}</p>` : ""}
      ${r.a_to_b ? `<p><b>${esc(A.name)} → ${esc(B.name)}:</b> ${cited(r.a_to_b, ctx)}</p>` : ""}
      ${r.b_to_a ? `<p><b>${esc(B.name)} → ${esc(A.name)}:</b> ${cited(r.b_to_a, ctx)}</p>` : ""}
      ${r.timeline.length ? `<h3>Over the story</h3>${spark}<p class="muted small">Bar height = interactions per chapter, colour = sentiment, ▬ = turning point.</p>` : ""}
      ${r.arc?.length ? h`<ul class="arc">${r.arc.filter((a) => a.ch <= ctx.filters.upTo).map((a) =>
        `<li><span class="muted">${esc(chLabel(ctx, a.ch))}</span> ${esc(a.change)} ${a.evidence.filter((id) => ctx.ev[id]).map((id) => chip(id, ctx)).join("")}</li>`).join("")}</ul>` : ""}
      ${r.facts.length ? h`<h3>Stated facts</h3><ul class="facts">${r.facts.map((f) => {
        const [x, rel, y] = f.split(" ");
        return `<li>${esc(ctx.chars[x]?.name)} <i>${esc(prettyType(rel))}</i> ${esc(ctx.chars[y]?.name)}</li>`;
      }).join("")}</ul>` : ""}
      <h3>Evidence (${all.length})</h3>
      <div class="chips kind-filter">${["all", ...Object.keys(kinds)].map((k) =>
        `<button data-kind="${k}" class="chip ${k === kindFilter ? "on" : ""}">${esc(k)}${k === "all" ? "" : ` ${kinds[k]}`}</button>`).join("")}</div>
      ${evidenceList(ctx, shown)}
    </div>`;
}

function reviewBox(ctx, r) {
  const o = r.review.original;
  const changes = [];
  if (o) {
    if (o.label !== r.label) changes.push(`label “${esc(o.label || "–")}” → “${esc(r.label)}”`);
    const ot = new Set(o.types || []), nt = new Set(r.types || []);
    const add = [...nt].filter((t) => !ot.has(t)), del = [...ot].filter((t) => !nt.has(t));
    if (add.length || del.length)
      changes.push(`types ${del.map((t) => `<s>${esc(prettyType(t))}</s>`).concat(add.map((t) => `<b>${esc(prettyType(t))}</b>`)).join(" ")}`);
    if (Math.abs((o.sentiment ?? 0) - (r.sentiment ?? 0)) >= 0.05)
      changes.push(`sentiment ${fmtSent(o.sentiment)} → ${fmtSent(r.sentiment)}`);
    if (o.facts?.length)
      changes.push(`dropped stated fact${o.facts.length > 1 ? "s" : ""}: ${o.facts.map((f) => {
        const [x, rel, y] = f.split(" ");
        return `<s>${esc(ctx.chars[x]?.name)} ${esc(prettyType(rel))} ${esc(ctx.chars[y]?.name)}</s>`;
      }).join("; ")}`);
  }
  const head = o ? "Corrected by the whole-book review" : "Added by the whole-book review (missed by the passage-level extraction)";
  const reasons = r.review.evidence.map((id) => `<li>${esc(ctx.ev[id]?.description)} ${chip(id, ctx)}</li>`).join("");
  return `<div class="review">✎ <b>${head}</b>${changes.length ? `<div class="small">${changes.join(" · ")}</div>` : ""}<ul>${reasons}</ul></div>`;
}

const kindOf = (e) => (e.type === "interaction" ? e.kind : e.type);

/** One-line "who / what" for an evidence item. */
export function evWho(ctx, e) {
  return e.type === "interaction" ? `${ctx.chars[e.a]?.name} → ${ctx.chars[e.b]?.name}`
    : e.type === "fact" ? `${ctx.chars[e.src]?.name} is ${e.relation} ${ctx.chars[e.dst]?.name}`
    : e.type === "physical" ? `${ctx.chars[e.char]?.name}: ${e.trait}${e.temporary ? " (temporary)" : ""}`
    : `review (${prettyType(e.op)}): ${ctx.chars[e.a]?.name} & ${ctx.chars[e.b]?.name}`;
}

export function evidenceList(ctx, items) {
  return h`<ol class="evidence">${items.map((e) => {
    const who = evWho(ctx, e);
    const desc = e.type === "interaction" || e.type === "review" ? e.description : "";
    return h`<li class="ev ${e.disputed ? "disputed" : ""}" id="li-${e.id}">
      <a href="${ctx.evHref(e.id)}">
        <div class="ev-head"><span class="kind k-${kindOf(e)}">${esc(kindOf(e))}</span>
          <span class="muted">${esc(chLabel(ctx, e.ch))}</span> ${statusBadge(e)}
          ${e.type === "interaction" ? `<span class="sdot" style="background:${sentimentColor(e.s_ab)}" title="sentiment ${fmtSent(e.s_ab)}"></span>` : ""}</div>
        <div class="ev-who">${esc(who)}</div>
        ${desc ? `<div class="ev-desc">${esc(desc)}</div>` : ""}
        <blockquote>${esc(e.quote)}</blockquote>
        ${e.disputed ? `<div class="ev-disputed">Disputed: ${esc(e.disputed)}</div>` : ""}
      </a></li>`;
  }).join("")}</ol>`;
}

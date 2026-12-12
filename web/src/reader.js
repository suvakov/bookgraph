// Reader: one chapter of the book, scrolled to a paragraph, quote highlighted, names marked.
import { evWho } from "./panels.js";
import { communityColor, esc, h, normMap } from "./util.js";

const chapterCache = new Map();

export async function loadChapter(base, slug, idx) {
  const key = `${slug}/${idx}`;
  if (!chapterCache.has(key)) {
    chapterCache.set(key, fetch(`${base}data/${slug}/ch/${idx}.json`).then((r) => {
      if (!r.ok) throw new Error(`chapter ${idx}: HTTP ${r.status}`);
      return r.json();
    }));
  }
  return chapterCache.get(key);
}

/** One regex for all character names/aliases; "the …" names match with either case of "The". */
export function nameMatcher(characters) {
  const owner = new Map();
  for (const c of [...characters].sort((x, y) => y.importance - x.importance)) {
    for (const n of [c.name, ...c.aliases]) {
      if (n.length >= 3 && !owner.has(n)) owner.set(n, c.id);
    }
  }
  const names = [...owner.keys()].sort((a, b) => b.length - a.length);
  const pat = names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/^the /i, "[Tt]he ")).join("|");
  const re = new RegExp(`(?<![\\p{L}])(?:${pat})(?![\\p{L}])`, "gu");
  const lookup = (m) => owner.get(m) ?? owner.get(m.replace(/^The /, "the ")) ?? owner.get(m.replace(/^the /, "The "));
  return { re, lookup };
}

/** Find the quote in a paragraph: exact (normalized), else the longest of its "…"/sentence pieces. */
export function findQuote(text, quote) {
  if (!quote) return null;
  const T = normMap(text);
  const tryFind = (q) => {
    const n = normMap(q).out.trim().replace(/^["']|["']$/g, "").trim();
    if (n.length < 6) return null;
    const i = T.out.indexOf(n);
    return i < 0 ? null : [T.map[i], T.map[i + n.length - 1] + 1];
  };
  const whole = tryFind(quote);
  if (whole) return [whole];
  const pieces = quote.split(/\s*(?:\.\.\.|…|["“”])\s*/).filter((p) => p.trim().length >= 6);
  const found = pieces.map(tryFind).filter(Boolean);
  return found.length ? found : null;
}

function renderPara(p, ranges, nm, focus, chars) {
  const text = p.text;
  const names = [];
  for (const m of text.matchAll(nm.re)) {
    const id = nm.lookup(m[0]);
    if (id) names.push([m.index, m.index + m[0].length, id]);
  }
  const cuts = new Set([0, text.length]);
  for (const [a, b] of ranges || []) cuts.add(a), cuts.add(b);
  for (const [a, b] of names) cuts.add(a), cuts.add(b);
  const pts = [...cuts].sort((x, y) => x - y);
  let html = "";
  for (let i = 0; i < pts.length - 1; i++) {
    const [a, b] = [pts[i], pts[i + 1]];
    let seg = esc(text.slice(a, b));
    const nmHit = names.find(([x, y]) => x <= a && b <= y);
    if (nmHit) {
      const c = chars[nmHit[2]];
      const cls = focus[0] === c.id ? "n-a" : focus[1] === c.id ? "n-b" : "n-o";
      seg = `<span class="nm ${cls}" style="--c:${communityColor(c.community)}" data-char="${c.id}" title="${esc(c.name)}">${seg}</span>`;
    }
    if ((ranges || []).some(([x, y]) => x <= a && b <= y)) seg = `<mark>${seg}</mark>`;
    html += seg;
  }
  const sp = p.speaker ? `<span class="speaker">${esc(p.speaker)}.</span> ` : "";
  return `<p id="${p.id}" class="para ${p.kind || ""}${ranges ? " hit" : ""}"><a class="pid" href="#" data-pid="${p.id}">${p.id.slice(1).replace(/^0+/, "")}</a>${sp}${html}</p>`;
}

export function readerView(ctx, rows, { pid, ev, nav }) {
  const d = ctx.data;
  const ch = d.chapters[rows.chIdx];
  const focus = ev ? [ev.a ?? ev.src ?? ev.char, ev.b ?? ev.dst] : [];
  const ranges = ev ? findQuote(rows.byId[ev.para]?.text || "", ev.quote) : null;
  const paras = rows.list.map((p) => renderPara(p, p.id === pid ? ranges || [[0, 0]] : null, ctx.nm, focus, ctx.chars)).join("");
  const navBar = nav ? h`<div class="ev-nav">
      <button data-go="${nav.prev ?? ""}" ${nav.prev ? "" : "disabled"}>‹ prev</button>
      <span>evidence ${nav.pos} of ${nav.total}</span>
      <button data-go="${nav.next ?? ""}" ${nav.next ? "" : "disabled"}>next ›</button></div>` : "";
  const evBox = ev ? h`<div class="ev-ctx">
      <div class="ev-who">${esc(evWho(ctx, ev))}</div>
      ${ev.description ? `<div class="ev-desc">${esc(ev.description)}</div>` : ""}
      ${ev.disputed ? `<div class="ev-disputed">Disputed: ${esc(ev.disputed)}</div>` : ""}
      ${ranges ? "" : `<div class="muted small">Quote not located exactly; the paragraph is highlighted.</div>`}
    </div>` : "";
  return h`<div class="reader">
    <div class="reader-head">
      <a class="back" href="${ctx.backHref}">← back</a>
      <span class="ch-title">${esc(ch.label)} ${esc(ch.title || "")}</span>
      <span class="ch-nav">
        <button data-ch="${rows.chIdx - 1}" ${rows.chIdx > 0 ? "" : "disabled"}>‹ chapter</button>
        <button data-ch="${rows.chIdx + 1}" ${rows.chIdx < d.chapters.length - 1 ? "" : "disabled"}>chapter ›</button>
      </span>
    </div>
    ${navBar}${evBox}
    <div class="reader-text">${paras}</div>
  </div>`;
}

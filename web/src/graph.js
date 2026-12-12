// Character graph: Cytoscape for drawing, d3-force for a live physics layout.
import cytoscape from "cytoscape";
import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from "d3-force";
import { communityColor, esc, isFamily, sentimentColor, typeGroupsOf } from "./util.js";

/** Relation weight as of chapter `upTo` (spoiler mode): scaled by the share of episodes seen so far. */
export function weightAt(rel, upTo, lastCh) {
  if (upTo >= lastCh || !rel.timeline?.length) return rel.weight;
  const total = rel.timeline.reduce((s, t) => s + t.n, 0);
  const seen = rel.timeline.filter((t) => t.ch <= upTo).reduce((s, t) => s + t.n, 0);
  return total ? rel.weight * (Math.log1p(seen) / Math.log1p(total)) : rel.weight;
}

export function visibleElements(data, f) {
  const lastCh = data.chapters.length - 1;
  const chars = data.characters.filter((c) => c.first_ch <= f.upTo && (!f.mainOnly || c.main));
  const ids = new Set(chars.map((c) => c.id));
  const rels = data.relations
    .map((r) => ({ r, w: weightAt(r, f.upTo, lastCh) }))
    .filter(({ r, w }) =>
      ids.has(r.a) && ids.has(r.b) && r.first_ch <= f.upTo &&
      (w >= f.minWeight || (r.source === "review" && f.minWeight <= 0.3)) &&
      typeGroupsOf(r).some((g) => f.types.has(g)));
  // Drop characters left without any visible relation (unless they are main characters).
  const linked = new Set(rels.flatMap(({ r }) => [r.a, r.b]));
  return { chars: chars.filter((c) => linked.has(c.id) || c.main), rels };
}

const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const nodeSize = (c) => Math.max(c.portraitUrl ? 34 : 0, 14 + 46 * Math.sqrt(c.importance));

function styles() {
  const label = cssVar("--g-label"), outline = cssVar("--g-outline"), ring = cssVar("--g-ring"), focus = cssVar("--g-focus");
  return [
    {
      selector: "node",
      style: {
        width: "data(size)", height: "data(size)", "background-color": "data(color)",
        "border-width": 2, "border-color": ring, label: "data(label)", "font-size": "data(font)",
        "font-family": "ui-sans-serif, system-ui, sans-serif", "font-weight": 500, color: label,
        "text-valign": "bottom", "text-margin-y": 4, "text-outline-color": outline, "text-outline-width": 2.5,
        "min-zoomed-font-size": 7, "transition-property": "opacity, border-width", "transition-duration": "150ms",
      },
    },
    { selector: "node[kind = 'group']", style: { shape: "round-rectangle" } },
    { selector: "node[kind = 'animal']", style: { shape: "round-diamond" } },
    { selector: "node[kind != 'person'][kind != 'group'][kind != 'animal']", style: { shape: "round-hexagon" } },
    {
      // portraits: a round picture framed in the community colour
      selector: "node[image]",
      style: { shape: "ellipse", "background-image": "data(image)", "background-fit": "cover",
               "border-width": 3, "border-color": "data(color)" },
    },
    {
      selector: "edge",
      style: { width: "data(width)", "line-color": "data(color)", "curve-style": "bezier", opacity: 0.8,
               "transition-property": "opacity", "transition-duration": "150ms" },
    },
    { selector: "edge.family", style: { "line-style": "dashed", "line-dash-pattern": [8, 4] } },
    { selector: "edge.review", style: { "line-style": "dotted" } },
    { selector: ".faded", style: { opacity: 0.1, "text-opacity": 0.2 } },
    { selector: ".dim", style: { opacity: 0.12, "text-opacity": 0.15 } },
    { selector: "node.hover", style: { "border-width": 4, "border-color": focus, "z-index": 20 } },
    { selector: "edge.hover", style: { opacity: 1, "z-index": 20 } },
    { selector: "node:selected, node.focus", style: { "border-color": focus, "border-width": 4, "z-index": 10 } },
    { selector: "edge:selected", style: { "line-color": focus, opacity: 1, "z-index": 10 } },
  ];
}

export function createGraph(container, data, { onSelectChar, onSelectRel, onClear }) {
  const cy = cytoscape({
    container, minZoom: 0.15, maxZoom: 3.5, wheelSensitivity: 0.3, boxSelectionEnabled: false, style: styles(),
  });
  const chars = Object.fromEntries(data.characters.map((c) => [c.id, c]));
  const rels = Object.fromEntries(data.relations.map((r) => [r.id, r]));
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const nodes = {}; // id -> simulation node {id, x, y, r, community, el}; kept across renders so positions persist
  let current = { chars: [], rels: [] };
  let physics = !reduceMotion;
  let firstFit = true;

  const sim = forceSimulation([])
    .alphaDecay(0.035)
    .velocityDecay(0.35)
    .force("charge", forceManyBody().strength((d) => -320 - 1300 * d.imp).distanceMax(1000))
    .force("collide", forceCollide((d) => d.r + 18).strength(0.85))
    .force("x", forceX(0))
    .force("y", forceY(0))
    .force("community", communityForce(0.06))
    .on("tick", sync)
    .on("end", () => {
      if (firstFit) {
        firstFit = false;
        cy.animate({ fit: { eles: cy.elements(), padding: 40 } }, { duration: 500 });
      }
    })
    .stop();

  function sync() {
    cy.batch(() => {
      for (const c of current.chars) {
        const d = nodes[c.id];
        if (d?.el && !d.el.grabbed()) d.el.position({ x: d.x, y: d.y });
      }
    });
  }

  /** Pulls members of a community towards their centroid, so groups read as clusters. */
  function communityForce(strength) {
    let ns = [];
    const f = (alpha) => {
      const cen = {};
      for (const d of ns) {
        if (d.community < 0) continue;
        const c = (cen[d.community] ||= { x: 0, y: 0, n: 0 });
        c.x += d.x, c.y += d.y, c.n++;
      }
      for (const d of ns) {
        const c = cen[d.community];
        if (!c || c.n < 2) continue;
        d.vx += (c.x / c.n - d.x) * strength * alpha;
        d.vy += (c.y / c.n - d.y) * strength * alpha;
      }
    };
    f.initialize = (n) => (ns = n);
    return f;
  }

  /** Start a node next to an already placed neighbour (or on its community's slice of a circle). */
  function place(c, rlist) {
    const nb = rlist.map(({ r }) => nodes[r.a === c.id ? r.b : r.a]).filter((d) => d && d.x != null);
    if (nb.length) {
      const x = nb.reduce((s, d) => s + d.x, 0) / nb.length, y = nb.reduce((s, d) => s + d.y, 0) / nb.length;
      return { x: x + (Math.random() - 0.5) * 80, y: y + (Math.random() - 0.5) * 80 };
    }
    const a = (Math.max(0, c.community) * 2.4 + Math.random() * 0.8) % (2 * Math.PI), rad = 150 + Math.random() * 250;
    return { x: Math.cos(a) * rad, y: Math.sin(a) * rad };
  }

  function render(filters, { relayout = true } = {}) {
    current = visibleElements(data, filters);
    const byChar = {};
    for (const x of current.rels) (byChar[x.r.a] ||= []).push(x), (byChar[x.r.b] ||= []).push(x);
    const fresh = [];
    for (const c of current.chars) {
      if (!nodes[c.id]) {
        nodes[c.id] = { id: c.id, community: c.community, imp: c.importance, r: nodeSize(c) / 2 };
        fresh.push(c);
      }
    }
    for (const c of fresh) Object.assign(nodes[c.id], place(c, byChar[c.id] || []));

    const els = [];
    for (const c of current.chars) {
      els.push({
        group: "nodes",
        data: {
          id: c.id, label: c.name, kind: c.kind, size: nodeSize(c), font: 9 + 7 * Math.sqrt(c.importance),
          color: communityColor(c.community), ...(c.portraitUrl ? { image: c.portraitUrl } : {}),
        },
        position: { x: nodes[c.id].x, y: nodes[c.id].y },
      });
    }
    for (const { r, w } of current.rels) {
      const cls = [isFamily(r) ? "family" : "", r.source === "review" ? "review" : ""].join(" ").trim();
      els.push({
        group: "edges",
        data: { id: r.id, source: r.a, target: r.b, width: 1 + 9 * Math.max(w, 0.05), w, color: sentimentColor(r.sentiment) },
        classes: cls,
      });
    }
    cy.batch(() => {
      cy.elements().remove();
      cy.add(els);
    });
    for (const c of current.chars) nodes[c.id].el = cy.getElementById(c.id);

    const simNodes = current.chars.map((c) => nodes[c.id]);
    const deg = {};
    for (const { r } of current.rels) deg[r.a] = (deg[r.a] || 0) + 1, deg[r.b] = (deg[r.b] || 0) + 1;
    const links = current.rels.map(({ r, w }) => ({ source: r.a, target: r.b, w: Math.min(1, w / 0.5) }));
    sim.nodes(simNodes).force("link", forceLink(links).id((d) => d.id)
      .distance((l) => 70 + 210 * (1 - l.w) + l.source.r + l.target.r)
      .strength((l) => (0.3 + 0.7 * l.w) / Math.min(deg[l.source.id], deg[l.target.id])));

    // Gravity shaped like the canvas, so the layout fills it (a tall phone screen gets a tall graph).
    const W = cy.width() || 800, H = cy.height() || 600, g = 0.03;
    sim.force("x").strength(g * Math.max(1, H / W)).x(0);
    sim.force("y").strength(g * Math.max(1, W / H)).y(0);

    if (firstFit) {
      // First open: mostly settle off-screen, then let the last stretch play out on screen.
      sim.alpha(1);
      for (let i = 0; i < (physics ? 160 : 400); i++) sim.tick();
      sync();
      cy.fit(undefined, 40);
      if (physics) sim.alpha(0.25).restart();
      else firstFit = false;
    } else if (relayout || fresh.length) {
      if (physics) sim.alpha(relayout ? 0.5 : 0.25).restart();
      else settleAnimated(0.5);
    }
  }

  /** Physics off: run the simulation to rest at once and animate nodes to the result. */
  function settleAnimated(alpha) {
    sim.alpha(alpha);
    for (let i = 0; i < 300; i++) sim.tick();
    cy.batch(() => sim.nodes().forEach((d) => d.el.animate({ position: { x: d.x, y: d.y } }, { duration: 450 })));
  }

  function setPhysics(on) {
    physics = on;
    if (on) sim.alpha(0.3).restart();
    else sim.stop();
  }

  /** Scatter the nodes a bit and let them find their places again. */
  function shake() {
    for (const d of sim.nodes()) d.x += (Math.random() - 0.5) * 200, d.y += (Math.random() - 0.5) * 200;
    if (physics) {
      firstFit = true;
      sim.alpha(0.9).restart();
    } else {
      settleAnimated(0.9);
      setTimeout(() => cy.animate({ fit: { eles: cy.elements(), padding: 40 } }, { duration: 400 }), 480);
    }
  }

  function highlight(sel) {
    cy.elements().removeClass("faded focus").unselect();
    if (!sel) return;
    if (sel.type === "char") {
      const n = cy.getElementById(sel.id);
      if (!n.length) return;
      cy.elements().not(n.closedNeighborhood()).addClass("faded");
      n.addClass("focus");
    } else if (sel.type === "rel") {
      const e = cy.getElementById(sel.id);
      if (!e.length) return;
      cy.elements().not(e.union(e.connectedNodes())).addClass("faded");
      e.select();
    }
  }

  /** Bring a node (or both ends of an edge) into view; `y` = where on the canvas (0..1 of its height). */
  function center(id, { y = 0.5 } = {}) {
    const el = cy.getElementById(id);
    if (!el.length) return;
    const z = Math.max(cy.zoom(), 0.9), p = el.isEdge() ? el.midpoint() : el.position();
    cy.animate({ zoom: z, pan: { x: cy.width() / 2 - p.x * z, y: cy.height() * y - p.y * z } }, { duration: 350 });
  }

  // ------------------------------------------------------------ interaction
  cy.on("tap", "node", (e) => onSelectChar(e.target.id()));
  cy.on("tap", "edge", (e) => onSelectRel(e.target.id()));
  cy.on("tap", (e) => e.target === cy && onClear());

  cy.on("grab", "node", (e) => {
    const d = nodes[e.target.id()];
    d.fx = d.x, d.fy = d.y;
    if (physics) sim.alphaTarget(0.25).restart();
  });
  cy.on("drag", "node", (e) => {
    const d = nodes[e.target.id()], p = e.target.position();
    d.fx = d.x = p.x, d.fy = d.y = p.y;
  });
  cy.on("free", "node", (e) => {
    const d = nodes[e.target.id()];
    sim.alphaTarget(0);
    d.fx = d.fy = null;
  });

  // Hover (mouse only): light up the neighbourhood and show a small card.
  const tip = document.createElement("div");
  tip.className = "tip";
  tip.hidden = true;
  container.parentElement.appendChild(tip);
  const showTip = (html, e) => {
    tip.innerHTML = html;
    tip.hidden = false;
    const p = e.renderedPosition || { x: 0, y: 0 };
    const x = Math.min(p.x + 16, container.clientWidth - tip.offsetWidth - 8);
    const y = p.y - tip.offsetHeight - 14 < 8 ? p.y + 22 : p.y - tip.offsetHeight - 14;
    tip.style.transform = `translate(${Math.max(8, x)}px, ${y}px)`;
  };
  const hideTip = () => (tip.hidden = true);
  const isMouse = (e) => !e.originalEvent || e.originalEvent.pointerType !== "touch";
  cy.on("mouseover", "node", (e) => {
    if (!isMouse(e)) return;
    const n = e.target, c = chars[n.id()];
    cy.elements().not(n.closedNeighborhood()).addClass("dim");
    n.addClass("hover");
    container.style.cursor = "pointer";
    showTip(`<div class="tip-c">${c.portraitUrl ? `<img src="${c.portraitUrl}" alt="">` : ""}<div>
      <b>${esc(c.name)}</b>${c.role ? `<div class="tip-role">${esc(c.role)}</div>` : ""}
      <div class="tip-meta">${n.degree()} visible relationships · ${c.mentions} mentions</div></div></div>`, e);
  });
  cy.on("mouseover", "edge", (e) => {
    if (!isMouse(e)) return;
    const ed = e.target, r = rels[ed.id()];
    cy.elements().not(ed.union(ed.connectedNodes())).addClass("dim");
    ed.addClass("hover");
    container.style.cursor = "pointer";
    showTip(`<b>${esc(chars[r.a].name)} &amp; ${esc(chars[r.b].name)}</b>
      ${r.label ? `<div class="tip-role">${esc(r.label)}</div>` : ""}
      <div class="tip-meta">${r.episodes || 0} episodes · weight ${ed.data("w").toFixed(2)}</div>`, e);
  });
  cy.on("mouseout", "node, edge", () => {
    cy.elements().removeClass("dim hover");
    container.style.cursor = "";
    hideTip();
  });
  cy.on("pan zoom grab tapstart", hideTip);

  // Keep the canvas in sync when the side panel changes width (reader open/close, sheet).
  let lastW = container.clientWidth;
  const ro = new ResizeObserver(() => {
    if (cy.destroyed() || !container.isConnected) return;
    cy.resize();
    if (Math.abs(container.clientWidth - lastW) > 40) cy.fit(undefined, 40);
    lastW = container.clientWidth;
  });
  ro.observe(container);

  return {
    cy, render, highlight, center, shake, setPhysics,
    physics: () => physics,
    visible: () => current,
    fit: () => cy.animate({ fit: { eles: cy.elements(), padding: 40 } }, { duration: 350 }),
    zoom: (k) => cy.animate({ zoom: { level: cy.zoom() * k, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } } }, { duration: 200 }),
    restyle: () => cy.style(styles()),
    destroy: () => { ro.disconnect(); sim.stop(); cy.destroy(); tip.remove(); },
  };
}

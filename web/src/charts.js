// Small SVG charts (scatter, bars) with hover tooltips. Plain strings, themed by CSS variables:
// --series-1 marks, --series-2 highlight, --fg / --muted text, --line grid. No chart library.
import { esc } from "./util.js";

const FONT = 12;

function niceStep(span, count) {
  const raw = span / Math.max(1, count);
  const p = 10 ** Math.floor(Math.log10(raw));
  const f = raw / p;
  return (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * p;
}

/** Linear or log scale over [d0, d1] -> [r0, r1] with ticks. */
export function scale(values, r0, r1, { log = false, zero = false, pad = 0.06 } = {}) {
  let v = values.filter((x) => x != null && isFinite(x) && (!log || x > 0));
  if (!v.length) v = [log ? 1 : 0, 1];
  let d0 = Math.min(...v), d1 = Math.max(...v);
  if (log) {
    let l0 = Math.log10(d0), l1 = Math.log10(d1);
    if (l1 - l0 < 0.3) { l0 -= 0.15; l1 += 0.15; }
    const span = l1 - l0;
    l0 -= span * pad; l1 += span * pad;
    const f = (x) => r0 + ((Math.log10(x) - l0) / (l1 - l0)) * (r1 - r0);
    const ticks = [];
    for (let e = Math.floor(l0); e <= Math.ceil(l1); e++) {
      for (const m of l1 - l0 > 2.2 ? [1] : [1, 2, 5]) {
        const t = m * 10 ** e;
        if (Math.log10(t) >= l0 && Math.log10(t) <= l1) ticks.push(t);
      }
    }
    f.ticks = ticks;
    return f;
  }
  if (zero) d0 = Math.min(0, d0);
  if (d1 === d0) { d1 += 1; d0 -= zero ? 0 : 1; }
  const span = d1 - d0;
  if (!zero || d0 < 0) d0 -= span * pad;
  d1 += span * pad;
  const step = niceStep(d1 - d0, 5);
  const f = (x) => r0 + ((x - d0) / (d1 - d0)) * (r1 - r0);
  f.dec = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
  f.ticks = [];
  for (let t = Math.ceil(d0 / step) * step; t <= d1 + 1e-9; t += step) f.ticks.push(+t.toFixed(10));
  return f;
}

export function fmtNum(x, digits = 2) {
  if (x == null || !isFinite(x)) return "–";
  const a = Math.abs(x);
  if (a >= 1e6) return `${(x / 1e6).toFixed(2).replace(/\.?0+$/, "")}M`;
  if (a >= 10000) return `${Math.round(x / 1000)}k`;
  if (a >= 1000) return `${(x / 1000).toFixed(1).replace(/\.0$/, "")}k`;
  if (Number.isInteger(x)) return String(x);
  return a >= 100 ? x.toFixed(0) : a >= 10 ? x.toFixed(1) : x.toFixed(digits);
}

// --- tooltips: marks carry data-tip="<index>", the HTML lives in a per-chart array
let tipEl = null;
export function mountTips(root, tips) {
  if (!tipEl) {
    tipEl = document.createElement("div");
    tipEl.className = "tip chart-tip";
    tipEl.hidden = true;
    document.body.appendChild(tipEl);
  }
  const show = (e) => {
    const m = e.target.closest("[data-tip]");
    if (!m || !root.contains(m)) return;
    tipEl.innerHTML = tips[+m.dataset.tip] ?? "";
    tipEl.hidden = false;
    const r = m.getBoundingClientRect();
    const tw = tipEl.offsetWidth, th = tipEl.offsetHeight;
    let x = r.left + r.width / 2 - tw / 2, y = r.top - th - 10;
    if (y < 8) y = r.bottom + 10;
    x = Math.max(8, Math.min(innerWidth - tw - 8, x));
    tipEl.style.left = `${x}px`;
    tipEl.style.top = `${y}px`;
    root.querySelectorAll(".hot").forEach((n) => n.classList.remove("hot"));
    root.querySelectorAll(`[data-tip="${m.dataset.tip}"]`).forEach((n) => n.classList.add("hot"));
  };
  const hide = (e) => {
    if (e.relatedTarget?.closest?.("[data-tip]")) return;
    tipEl.hidden = true;
    root.querySelectorAll(".hot").forEach((n) => n.classList.remove("hot"));
  };
  root.addEventListener("pointerover", show);
  root.addEventListener("pointerout", hide);
  root.addEventListener("focusin", show);
  root.addEventListener("focusout", hide);
}
export const hideTip = () => tipEl && (tipEl.hidden = true);

const tickFmt = (s) => (t) => (s.dec != null && Math.abs(t) < 1000 ? t.toFixed(s.dec) : fmtNum(t));

function axes(x, y, { W, H, m, xLabel, yLabel, xFmt, yFmt, xTicks, yTicks }) {
  xFmt ||= tickFmt(x);
  yFmt ||= tickFmt(y);
  const out = [];
  for (const t of yTicks ?? y.ticks) {
    const py = y(t);
    out.push(`<line class="grid" x1="${m.l}" x2="${W - m.r}" y1="${py}" y2="${py}"/>`,
      `<text class="tick" x="${m.l - 8}" y="${py + 4}" text-anchor="end">${esc(yFmt(t))}</text>`);
  }
  for (const t of xTicks ?? x.ticks) {
    const px = x(t);
    out.push(`<text class="tick" x="${px}" y="${H - m.b + 18}" text-anchor="middle">${esc(xFmt(t))}</text>`);
  }
  out.push(`<line class="axis" x1="${m.l}" x2="${W - m.r}" y1="${H - m.b}" y2="${H - m.b}"/>`,
    `<text class="axis-label" x="${m.l + (W - m.l - m.r) / 2}" y="${H - 6}" text-anchor="middle">${esc(xLabel)}</text>`,
    `<text class="axis-label" transform="translate(14 ${m.t + (H - m.t - m.b) / 2}) rotate(-90)" text-anchor="middle">${esc(yLabel)}</text>`);
  return out.join("");
}

/** Greedy label placement: try right, left, above, below; drop a label that collides everywhere. */
function placeLabels(items, bounds) {
  const boxes = items.map((p) => ({ x0: p.px - p.r, x1: p.px + p.r, y0: p.py - p.r, y1: p.py + p.r }));
  const hit = (b) => boxes.some((o) => b.x0 < o.x1 && b.x1 > o.x0 && b.y0 < o.y1 && b.y1 > o.y0);
  const out = [];
  for (const p of [...items].sort((a, b) => (b.prio ?? 0) - (a.prio ?? 0))) {
    if (!p.label) continue;
    const w = p.label.length * FONT * 0.56, h = FONT + 2;
    const cands = [
      [p.px + p.r + 4, p.py + 4, "start", p.px + p.r + 4, p.py - h / 2],
      [p.px - p.r - 4, p.py + 4, "end", p.px - p.r - 4 - w, p.py - h / 2],
      [p.px, p.py - p.r - 5, "middle", p.px - w / 2, p.py - p.r - 5 - h + 3],
      [p.px, p.py + p.r + FONT + 2, "middle", p.px - w / 2, p.py + p.r + 3],
    ];
    for (const [tx, ty, anchor, bx, by] of cands) {
      const b = { x0: bx, x1: bx + w, y0: by, y1: by + h };
      if (b.x0 < bounds.x0 || b.x1 > bounds.x1 || b.y0 < bounds.y0 || b.y1 > bounds.y1 || hit(b)) continue;
      boxes.push(b);
      out.push({ ...p, tx, ty, anchor });
      break;
    }
  }
  return out;
}

/**
 * points: [{x, y, label, tip (HTML), href, hi (highlight), prio, r}]
 * returns {svg, tips}
 */
export function scatter(points, { width = 640, height = 400, xLabel = "", yLabel = "", xLog = false, yLog = false,
  xFmt, yFmt, labels = true, zeroY = false, zeroX = false, refLine = null } = {}) {
  const W = Math.max(300, width), H = height;
  const m = { l: 58, r: 16, t: 14, b: 46 };
  const pts = points.filter((p) => p.x != null && p.y != null && (!xLog || p.x > 0) && (!yLog || p.y > 0));
  const x = scale(pts.map((p) => p.x), m.l, W - m.r, { log: xLog, zero: zeroX });
  const xsData = pts.map((p) => p.x);
  const refYs = refLine ? [Math.min(...xsData), Math.max(...xsData)].map(refLine.f) : [];
  const y = scale([...pts.map((p) => p.y), ...refYs], H - m.b, m.t, { log: yLog, zero: zeroY });
  const tips = [];
  const marks = pts.map((p) => ({ ...p, px: x(p.x), py: y(p.y), r: p.r ?? 5 }));
  let ref = "";
  if (refLine) {
    const seg = [];
    for (let i = 0; i <= 40; i++) {
      const xv = xLog ? 10 ** (Math.log10(refLine.x0) + (Math.log10(refLine.x1) - Math.log10(refLine.x0)) * i / 40)
        : refLine.x0 + (refLine.x1 - refLine.x0) * i / 40;
      const yv = refLine.f(xv);
      if (yv == null || !isFinite(yv) || (yLog && yv <= 0)) continue;
      const py = y(yv);
      if (py < m.t || py > H - m.b) continue;
      seg.push(`${x(xv).toFixed(1)},${py.toFixed(1)}`);
    }
    if (seg.length > 1) ref = `<polyline class="ref" points="${seg.join(" ")}"/>` +
      (refLine.label ? `<text class="ref-label" x="${seg.at(-1).split(",")[0] - 4}" y="${+seg.at(-1).split(",")[1] - 6}" text-anchor="end">${esc(refLine.label)}</text>` : "");
  }
  const dots = marks.map((p, i) => {
    tips.push(p.tip ?? esc(p.label ?? ""));
    const body = `<circle class="dot${p.hi ? " hi" : ""}" cx="${p.px.toFixed(1)}" cy="${p.py.toFixed(1)}" r="${p.r}"/>` +
      `<circle class="hit" cx="${p.px.toFixed(1)}" cy="${p.py.toFixed(1)}" r="${Math.max(12, p.r + 6)}" data-tip="${i}"${p.href ? ` tabindex="0"` : ""}/>`;
    return p.href ? `<a href="${esc(p.href)}" aria-label="${esc(p.label ?? "")}">${body}</a>` : body;
  });
  const placed = labels ? placeLabels(marks, { x0: m.l, x1: W - m.r, y0: m.t - 4, y1: H - m.b }) : [];
  const lab = placed.map((p) => `<text class="dlabel${p.hi ? " hi" : ""}" x="${p.tx.toFixed(1)}" y="${p.ty.toFixed(1)}" text-anchor="${p.anchor}" data-tip="${marks.indexOf(marks.find((q) => q.label === p.label))}">${esc(p.label)}</text>`);
  const svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(`${yLabel} against ${xLabel}`)}">
    ${axes(x, y, { W, H, m, xLabel, yLabel, xFmt, yFmt })}${ref}${dots.join("")}${lab.join("")}</svg>`;
  return { svg, tips };
}

/**
 * Vertical bars at numeric x (histogram-like). bars: [{x, y, tip, label}]
 */
export function bars(data, { width = 640, height = 260, xLabel = "", yLabel = "", xFmt, yFmt } = {}) {
  const W = Math.max(300, width), H = height;
  const m = { l: 48, r: 12, t: 12, b: 44 };
  const xs = data.map((d) => d.x);
  const x0 = Math.min(...xs) - 0.5, x1 = Math.max(...xs) + 0.5;
  const bw = (W - m.l - m.r) / (x1 - x0);
  const x = (v) => m.l + (v - x0) * bw;
  x.ticks = [];
  const step = niceStep(x1 - x0, Math.min(10, Math.floor((W - m.l - m.r) / 44)));
  for (let t = Math.ceil(Math.max(1, x0) / step) * step; t <= x1; t += step) x.ticks.push(t);
  if (!x.ticks.length) x.ticks = xs;
  const y = scale(data.map((d) => d.y), H - m.b, m.t, { zero: true, pad: 0.08 });
  const tips = [];
  const gap = Math.min(2, bw * 0.2);
  const rects = data.map((d, i) => {
    tips.push(d.tip ?? `${d.x}: ${d.y}`);
    const px = x(d.x - 0.5) + gap / 2, w = Math.max(1, bw - gap), top = y(d.y), base = y(0);
    const r = Math.min(4, w / 2, base - top);
    const path = `M${px},${base}V${top + r}Q${px},${top} ${px + r},${top}H${px + w - r}Q${px + w},${top} ${px + w},${top + r}V${base}Z`;
    return `<path class="bar" d="${path}"/><rect class="hit" x="${px - gap / 2}" y="${m.t}" width="${bw}" height="${base - m.t}" data-tip="${i}"/>`;
  });
  const svg = `<svg class="chart" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${esc(yLabel)} by ${esc(xLabel)}">
    ${axes(x, y, { W, H, m, xLabel, yLabel, xFmt, yFmt })}${rects.join("")}</svg>`;
  return { svg, tips };
}

/** Horizontal labelled bars: [{label, value, color, tip}] */
export function hbars(data, { fmt = fmtNum } = {}) {
  const max = Math.max(...data.map((d) => d.value), 1);
  const tips = data.map((d) => d.tip ?? `${esc(d.label)}: ${fmt(d.value)}`);
  const html = `<div class="hbars">${data.map((d, i) => `
    <div class="hbar-row" data-tip="${i}">
      <span class="hbar-label">${d.color ? `<i class="sw" style="background:${d.color}"></i>` : ""}${esc(d.label)}</span>
      <span class="hbar-track"><span class="hbar" style="width:${(100 * d.value / max).toFixed(1)}%"></span></span>
      <span class="hbar-val">${esc(fmt(d.value))}</span>
    </div>`).join("")}</div>`;
  return { html, tips };
}
